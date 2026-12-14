"""
INDIA IGS GNSS TEC DOWNLOADER
Author: Rakesh Ghosh

Features:
- Indian IGS station discovery
- IGS API pagination
- Free BKG RINEX downloads
- GPS L1/L2 code and carrier-phase processing
- Satellite-wise slant TEC
- Cycle-slip detection
- Carrier-phase leveling
- India station map
- JSON results

Note:
STEC remains uncalibrated.
Satellite/receiver DCB and VTEC corrections are not implemented.
"""

import argparse
import datetime as dt
import json
import logging
import re
import tempfile
import time
import urllib.request

from pathlib import Path
from urllib.parse import (
    urljoin,
    urlparse,
    parse_qsl,
    urlencode,
    urlunparse
)

import numpy as np


# ============================================================
# CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

STATION_DIR = BASE_DIR / "CORS Stations"
MAP_DIR = BASE_DIR / "maps"
LOG_DIR = BASE_DIR / "logs"

BOUNDARY_FILE = (
    BASE_DIR / "boundaries" / "india_states.geojson"
)

STATION_FILE = (
    STATION_DIR / "IGS_India_Stations.json"
)

MAP_FILE = (
    MAP_DIR / "IGS_India_Stations.png"
)

for directory in (STATION_DIR, MAP_DIR, LOG_DIR):
    directory.mkdir(parents=True, exist_ok=True)


IGS_API_URL = (
    "https://network.igs.org/api/public/stations/"
)

BKG_ARCHIVE_URL = (
    "https://igs.bkg.bund.de/root_ftp/IGS/obs/"
)

MIN_LAT = 6.0
MAX_LAT = 38.0
MIN_LON = 68.0
MAX_LON = 98.0

MAX_RETRIES = 3
MAX_API_PAGES = 300

NETWORK_TIMEOUT = 60
DOWNLOAD_TIMEOUT = 180

MIN_ARC_SAMPLES = 10
MAX_GAP_SECONDS = 120
SLIP_THRESHOLD_TECU = 5.0
PHASE_JUMP_THRESHOLD_TECU = 15.0

SPEED_OF_LIGHT = 299792458.0

GPS_L1 = 1575.42e6
GPS_L2 = 1227.60e6

TEC_FACTOR = (
    GPS_L1**2 * GPS_L2**2
    / (
        40.3
        * (GPS_L1**2 - GPS_L2**2)
        * 1e16
    )
)


# ============================================================
# LOGGING
# ============================================================

logging.basicConfig(
    level=logging.INFO,
    format=(
        "%(asctime)s | %(levelname)s | %(message)s"
    ),
    handlers=[
        logging.StreamHandler(),
        logging.FileHandler(
            LOG_DIR / "india_tec_downloader.log",
            encoding="utf-8"
        )
    ]
)

logger = logging.getLogger("INDIA_TEC")


# ============================================================
# NETWORK REQUEST
# ============================================================

def download_bytes(url, timeout=NETWORK_TIMEOUT):

    last_error = None

    for attempt in range(1, MAX_RETRIES + 1):

        try:

            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": "IndiaTECResearch/3.0",
                    "Accept": "*/*"
                }
            )

            with urllib.request.urlopen(
                request,
                timeout=timeout
            ) as response:

                return response.read(), response.headers

        except (OSError, TimeoutError) as error:

            last_error = error

            logger.warning(
                "Download attempt %d/%d failed: %s",
                attempt,
                MAX_RETRIES,
                error
            )

            if attempt < MAX_RETRIES:
                time.sleep(attempt * 3)

    raise RuntimeError(
        f"Network request failed: {url}: {last_error}"
    )


# ============================================================
# DATE UTILITIES
# ============================================================

def current_utc_date():

    return dt.datetime.now(
        dt.timezone.utc
    ).date()


def parse_date(value):

    try:
        return dt.date.fromisoformat(str(value)[:10])

    except (ValueError, TypeError):
        return None


# ============================================================
# API PAGINATION
# ============================================================

def update_url_query(url, **parameters):

    parsed = urlparse(url)

    query = dict(parse_qsl(parsed.query))

    query.update({
        key: str(value)
        for key, value in parameters.items()
    })

    return urlunparse(
        parsed._replace(query=urlencode(query))
    )


def extract_next_link(header):

    if not header:
        return None

    for section in header.split(","):

        if re.search(
            r"""rel\s*=\s*["']?next["']?""",
            section,
            re.IGNORECASE
        ):

            match = re.search(
                r"<([^>]+)>",
                section
            )

            if match:
                return match.group(1)

    return None


def fetch_igs_station_metadata():

    logger.info("Connecting to IGS station API...")

    next_url = IGS_API_URL

    all_stations = []

    visited_urls = set()
    visited_pages = set()

    for page_number in range(1, MAX_API_PAGES + 1):

        if next_url in visited_urls:
            raise RuntimeError(
                "Repeated IGS pagination URL."
            )

        visited_urls.add(next_url)

        content, headers = download_bytes(next_url)

        response = json.loads(
            content.decode("utf-8-sig")
        )

        if isinstance(response, list):

            stations = response
            metadata = {}

        elif isinstance(response, dict):

            metadata = response
            stations = None

            for key in ("data", "results", "stations"):

                if isinstance(response.get(key), list):

                    stations = response[key]
                    break

        else:

            raise RuntimeError(
                "Unsupported IGS API response."
            )

        if stations is None:
            raise RuntimeError(
                "No station list in API response."
            )

        if not stations:
            return all_stations, IGS_API_URL

        signature = tuple(
            str(s.get("name", ""))
            for s in stations
            if isinstance(s, dict)
        )

        if signature in visited_pages:
            raise RuntimeError(
                "Repeated IGS API page detected."
            )

        visited_pages.add(signature)

        all_stations.extend(stations)

        logger.info(
            "IGS page %d: %d records | Total: %d",
            page_number,
            len(stations),
            len(all_stations)
        )

        links = metadata.get("links") or {}

        next_page = None

        if isinstance(links, dict):
            next_page = links.get("next")

        if not next_page:
            next_page = metadata.get("next")

        if not next_page:
            next_page = extract_next_link(
                headers.get("Link")
            )

        if next_page:

            next_url = urljoin(
                next_url,
                str(next_page)
            )

            continue

        pagination = (
            metadata.get("pagination")
            or metadata.get("meta")
            or {}
        )

        if isinstance(pagination, dict):

            current = pagination.get(
                "current_page",
                pagination.get("page")
            )

            last = pagination.get(
                "last_page",
                pagination.get("total_pages")
            )

            if current is not None and last is not None:

                if int(current) >= int(last):
                    return all_stations, IGS_API_URL

                next_url = update_url_query(
                    IGS_API_URL,
                    page=int(current) + 1
                )

                continue

        if len(stations) == 20:

            next_url = update_url_query(
                IGS_API_URL,
                page=page_number + 1
            )

            continue

        return all_stations, IGS_API_URL

    raise RuntimeError(
        "Maximum IGS API page limit reached."
    )


# ============================================================
# DISCOVER INDIAN STATIONS
# ============================================================

def discover_indian_stations(records, active_days=10):

    today = current_utc_date()

    discovered = {}

    for station in records:

        if not isinstance(station, dict):
            continue

        station_id = str(
            station.get("name") or ""
        ).upper().strip()

        country = str(
            station.get("country") or ""
        ).upper().strip()

        coordinates = station.get("llh")

        if not station_id:
            continue

        if not isinstance(coordinates, (list, tuple)):
            continue

        if len(coordinates) < 2:
            continue

        try:

            latitude = float(coordinates[0])
            longitude = float(coordinates[1])

        except (ValueError, TypeError):
            continue

        inside_region = (
            MIN_LAT <= latitude <= MAX_LAT
            and MIN_LON <= longitude <= MAX_LON
        )

        indian_station = (
            country in ("IN", "IND", "INDIA")
            or station_id.endswith("IND")
        )

        if not (inside_region and indian_station):
            continue

        dates = [
            parse_date(station.get(key))
            for key in (
                "last_rinex2",
                "last_rinex3",
                "last_rinex4"
            )
        ]

        valid_dates = [
            date for date in dates if date
        ]

        last_rinex = (
            max(valid_dates)
            if valid_dates
            else None
        )

        age = (
            (today - last_rinex).days
            if last_rinex
            else None
        )

        if age is not None and 0 <= age <= active_days:
            status = "ACTIVE"

        elif age is not None and 0 <= age <= 30:
            status = "RECENT"

        elif age is not None and age > 30:
            status = "STALE"

        else:
            status = "UNKNOWN"

        systems = station.get(
            "satellite_system"
        ) or []

        if isinstance(systems, str):
            systems = re.split(r"[,;+ ]+", systems)

        systems = [
            str(system).upper()
            for system in systems
        ]

        discovered[station_id] = {

            "station_id": station_id,
            "station_code": station_id[:4],

            "city": station.get("city", ""),
            "state": station.get("state", ""),
            "country": country,

            "latitude": latitude,
            "longitude": longitude,

            "receiver": station.get(
                "receiver_type", ""
            ),

            "satellite_systems": systems,

            "gps_supported": "GPS" in systems,

            "last_rinex_date": (
                last_rinex.isoformat()
                if last_rinex
                else None
            ),

            "days_since_last_rinex": age,
            "activity_status": status,

            "historical_rinex_verified": False,
            "dual_frequency_verified": False,

            "station_url": (
                "https://network.igs.org/" + station_id
            )
        }

    stations = list(discovered.values())

    stations.sort(
        key=lambda s: (
            s["activity_status"] != "ACTIVE",
            s["station_id"]
        )
    )

    logger.info(
        "Discovered %d Indian IGS stations.",
        len(stations)
    )

    return stations


# ============================================================
# SAVE STATION INVENTORY
# ============================================================

def save_station_inventory(
    stations,
    source,
    selected_date
):

    inventory = {

        "source": source,

        "analysis_date": selected_date.isoformat(),

        "generated_utc": dt.datetime.now(
            dt.timezone.utc
        ).isoformat(),

        "total_stations": len(stations),

        "stations": stations
    }

    STATION_FILE.write_text(
        json.dumps(
            inventory,
            indent=4,
            ensure_ascii=False
        ),
        encoding="utf-8"
    )

    logger.info(
        "Station inventory saved: %s",
        STATION_FILE
    )


# ============================================================
# INDIA BOUNDARIES
# ============================================================

def draw_india_boundaries(ax):

    if not BOUNDARY_FILE.exists():

        logger.warning(
            "India boundary file missing: %s",
            BOUNDARY_FILE
        )

        return

    with BOUNDARY_FILE.open(
        encoding="utf-8-sig"
    ) as file:

        geojson = json.load(file)

    def draw_ring(coordinates):

        if len(coordinates) < 2:
            return

        ax.plot(
            [point[0] for point in coordinates],
            [point[1] for point in coordinates],
            color="#444444",
            linewidth=0.6,
            zorder=2
        )

    for feature in geojson.get("features", []):

        geometry = feature.get("geometry") or {}

        geometry_type = geometry.get("type")
        coordinates = geometry.get("coordinates", [])

        if geometry_type == "Polygon":

            for ring in coordinates:
                draw_ring(ring)

        elif geometry_type == "MultiPolygon":

            for polygon in coordinates:
                for ring in polygon:
                    draw_ring(ring)


# ============================================================
# STATION MAP
# ============================================================

def generate_station_map(stations, selected_date):

    import matplotlib

    matplotlib.use("Agg")

    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(10, 11))

    draw_india_boundaries(ax)

    colors = {
        "ACTIVE": "#16A34A",
        "RECENT": "#EAB308",
        "STALE": "#DC2626",
        "UNKNOWN": "#888888"
    }

    for status, color in colors.items():

        selected = [
            station
            for station in stations
            if station["activity_status"] == status
        ]

        if not selected:
            continue

        ax.scatter(
            [s["longitude"] for s in selected],
            [s["latitude"] for s in selected],
            s=55,
            c=color,
            edgecolors="black",
            linewidths=0.5,
            label=status,
            zorder=5
        )

    for station in stations:

        ax.annotate(
            station["station_code"],
            (
                station["longitude"],
                station["latitude"]
            ),
            xytext=(4, 4),
            textcoords="offset points",
            fontsize=7
        )

    ax.set_xlim(MIN_LON, MAX_LON)
    ax.set_ylim(MIN_LAT, MAX_LAT)

    ax.set_xlabel("Longitude (°E)")
    ax.set_ylabel("Latitude (°N)")

    ax.set_title(
        "INDIAN IGS GNSS STATIONS\n"
        f"Research Date: {selected_date}\n"
        "Latest RINEX Reporting Status"
    )

    ax.grid(alpha=0.25, linestyle="--")

    if stations:
        ax.legend(loc="lower left")

    fig.tight_layout()

    fig.savefig(
        MAP_FILE,
        dpi=300,
        bbox_inches="tight"
    )

    plt.close(fig)

    logger.info(
        "Station map saved: %s",
        MAP_FILE
    )


# ============================================================
# BKG RINEX ARCHIVE
# ============================================================

def build_rinex_archive_search(
    station,
    selected_date
):

    year = selected_date.year

    doy = selected_date.timetuple().tm_yday

    directory = (
        f"{BKG_ARCHIVE_URL}"
        f"{year}/{doy:03d}/"
    )

    station_id = station["station_id"]

    pattern = re.compile(
        re.escape(station_id)
        + rf"_[RS]_{year}{doy:03d}0000_01D_"
        + r"[0-9A-Z]+_MO\.crx\.gz",
        re.IGNORECASE
    )

    return directory, pattern


def read_bkg_directory(selected_date):

    year = selected_date.year
    doy = selected_date.timetuple().tm_yday

    directory = (
        f"{BKG_ARCHIVE_URL}{year}/{doy:03d}/"
    )

    logger.info(
        "Reading BKG archive: %s",
        directory
    )

    content, headers = download_bytes(directory)

    html = content.decode(
        "utf-8",
        errors="replace"
    )

    filenames = re.findall(
        r"""href\s*=\s*["']([^"']+)["']""",
        html,
        re.IGNORECASE
    )

    logger.info(
        "BKG archive links found: %d",
        len(filenames)
    )

    return directory, filenames


def locate_rinex_file(
    station,
    selected_date,
    directory_data=None
):

    directory, pattern = build_rinex_archive_search(
        station,
        selected_date
    )

    if directory_data is None:

        directory_data = read_bkg_directory(
            selected_date
        )

    directory_url, filenames = directory_data

    matches = sorted(
        filename.split("/")[-1]
        for filename in filenames
        if pattern.fullmatch(
            filename.split("/")[-1]
        )
    )

    if not matches:
        return None

    return urljoin(directory, matches[0])


# ============================================================
# SATELLITE-WISE STEC PROCESSING
# ============================================================

def satellite_wise_stec(
    observations,
    min_arc_samples=MIN_ARC_SAMPLES,
    slip_threshold_tecu=SLIP_THRESHOLD_TECU,
    max_gap_seconds=MAX_GAP_SECONDS
):

    # Matching code and carrier-phase observations.
    # Frequencies must correspond to GPS L1 and L2.

    observation_pairs = [

        ("C1C", "C2W", "L1C", "L2W"),
        ("C1W", "C2W", "L1W", "L2W"),
        ("C1C", "C2L", "L1C", "L2L"),
        ("C1C", "C2X", "L1C", "L2X"),
        ("C1C", "C2S", "L1C", "L2S"),
        ("C1W", "C2X", "L1W", "L2X"),
        ("C1", "P2", "L1", "L2"),
        ("P1", "P2", "L1", "L2")
    ]

    available = set(observations.data_vars)

    selected_pair = next(
        (
            pair
            for pair in observation_pairs
            if all(field in available for field in pair)
        ),
        None
    )

    if selected_pair is None:

        raise ValueError(
            "No supported GPS code/carrier-phase "
            f"observation combination. Available: "
            f"{sorted(available)}"
        )

    logger.info(
        "Selected observation fields: %s",
        selected_pair
    )

    times = np.asarray(
        observations.time.values
    ).astype("datetime64[ns]")

    satellites = [
        str(sv)
        for sv in observations.sv.values
    ]

    satellite_results = []

    for satellite in satellites:

        if not satellite.startswith("G"):
            continue

        try:

            p1, p2, l1, l2 = [
                np.asarray(
                    observations[field]
                    .sel(sv=satellite)
                    .values,
                    dtype=float
                )
                for field in selected_pair
            ]

        except (KeyError, ValueError):
            continue

        # Code-derived STEC in TECU.

        code_stec = TEC_FACTOR * (p2 - p1)

        # Carrier-phase geometry-free TEC.
        # Carrier phases are in cycles.
        # The sign is opposite to the code delay.

        phase_stec = TEC_FACTOR * (
            (SPEED_OF_LIGHT / GPS_L1) * l1
            - (SPEED_OF_LIGHT / GPS_L2) * l2
        )

        valid = (
            np.isfinite(code_stec)
            & np.isfinite(phase_stec)
            & (p1 > 1e6)
            & (p2 > 1e6)
            & (np.abs(code_stec) < 500)
            & (np.abs(phase_stec) < 1e7)
        )

        indices = np.flatnonzero(valid)

        if indices.size == 0:
            continue

        # ----------------------------------------------------
        # CYCLE-ETECTION
        # ----------------------------------------------------

        arcs = []

        start = 0
        cycle_slips = 0

        for position in range(1, len(indices)):

            previous = indices[position - 1]
            current = indices[position]

            gap_seconds = (
                times[current] - times[previous]
            ) / np.timedelta64(1, "s")

            phase_change = (
                phase_stec[current]
                - phase_stec[previous]
            )

            code_change = (
                code_stec[current]
                - code_stec[previous]
            )

            phase_code_difference = abs(
                phase_change - code_change
            )

            time_gap = (
                gap_seconds <= 0
                or gap_seconds > max_gap_seconds
            )

            possible_cycle_slip = (
                phase_code_difference > slip_threshold_tecu
                or abs(phase_change)
                > PHASE_JUMP_THRESHOLD_TECU
            )

            if time_gap or possible_cycle_slip:

                arcs.append(
                    indices[start:position]
                )

                start = position

                if (
                    possible_cycle_slip
                    and not time_gap
                ):
                    cycle_slips += 1

        arcs.append(indices[start:])

        # ----------------------------------------------------
        # PHASE-TO-CODE LEVELING
        # ----------------------------------------------------

        arc_results = []
        all_smoothed_values = []

        for arc in arcs:

            if len(arc) < min_arc_samples:
                continue

            # Estimate phase ambiguity offset from
            # the median code-minus-phase difference.

            leveling_offset = float(
                np.median(
                    code_stec[arc]
                    - phase_stec[arc]
                )
            )

            smoothed_stec = (
                phase_stec[arc]
                + leveling_offset
            )

            arc_results.append({

                "start_utc": str(times[arc[0]]),

                "end_utc": str(times[arc[-1]]),

                "samples": int(len(arc)),

                "median_raw_code_stec_tecu": float(
                    np.median(code_stec[arc])
                ),

                "median_smoothed_stec_tecu": float(
                    np.median(smoothed_stec)
                ),

                "phase_level_offset_tecu": (
                    leveling_offset
                )
            })

            all_smoothed_values.append(
                smoothed_stec
            )

        if not all_smoothed_values:
            continue

        values = np.concatenate(
            all_smoothed_values
        )

        satellite_results.append({

            "satellite": satellite,

            "valid_samples": int(values.size),

            "cycle_slips_detected": cycle_slips,

            "usable_arcs": len(arc_results),

            "median_smoothed_stec_tecu": float(
                np.median(values)
            ),

            "mean_smoothed_stec_tecu": float(
                np.mean(values)
            ),

            "std_smoothed_stec_tecu": float(
                np.std(values)
            ),

            "arcs": arc_results
        })

        logger.info(
            "%s | Samples: %d | Arcs: %d | "
            "Possible slips: %d | STEC: %.2f TECU",
            satellite,
            values.size,
            len(arc_results),
            cycle_slips,
            float(np.median(values))
        )

    if not satellite_results:

        raise ValueError(
            "No usable GPS satellite tracking arcs."
        )

    return selected_pair, satellite_results


# ============================================================
# DOWNLOAD AND PROCESS RINEX
# ============================================================

def process_rinex_observations(
    rinex_url,
    station,
    selected_date
):

    import georinex as gr
    import hatanaka

    logger.info(
        "Downloading BKG RINEX: %s",
        station["station_id"]
    )

    compressed_data, headers = download_bytes(
        rinex_url,
        timeout=DOWNLOAD_TIMEOUT
    )

    logger.info(
        "Downloaded %.2f MB",
        len(compressed_data) / (1024 * 1024)
    )

    with tempfile.TemporaryDirectory(
        prefix="india_igs_"
    ) as temporary_directory:

        temporary_directory = Path(
            temporary_directory
        )

        observation_file = (
            temporary_directory / "station.rnx"
        )

        logger.info(
            "Decompressing Compact RINEX..."
        )

        observation_file.write_bytes(
            hatanaka.decompress(
                compressed_data
            )
        )

        logger.info(
            "Reading GPS code and carrier-phase data..."
        )

        observations = gr.load(
            str(observation_file),
            use="G"
        )

        selected_pair, satellite_results = (
            satellite_wise_stec(observations)
        )

        total_samples = sum(
            satellite["valid_samples"]
            for satellite in satellite_results
        )

        total_slips = sum(
            satellite["cycle_slips_detected"]
            for satellite in satellite_results
        )

        station_median = float(
            np.median([
                satellite["median_smoothed_stec_tecu"]
                for satellite in satellite_results
            ])
        )

        return {

            "station_id": station["station_id"],

            "latitude": station["latitude"],

            "longitude": station["longitude"],

            "date": selected_date.isoformat(),

            "rinex_url": rinex_url,

            "observation_pair": list(
                selected_pair[:2]
            ),

            "phase_observation_pair": list(
                selected_pair[2:]
            ),

            "valid_samples": total_samples,

            "satellites_processed": len(
                satellite_results
            ),

            "cycle_slips_detected": total_slips,

            "median_uncalibrated_slant_tec_tecu": (
                station_median
            ),

            "median_smoothed_slant_tec_tecu": (
                station_median
            ),

            "satellites": satellite_results,

            "method": (
                "Satellite-wise phase-to-code leveling "
                "using median offsets per tracking arc"
            ),

            "bias_corrected": False,

            "vtec_calculated": False,

            "warning": (
                "Preliminary uncalibrated slant TEC. "
                "No satellite or receiver DCB correction."
            )
        }


# ============================================================
# SAVE TEC RESULTS
# ============================================================

def save_tec_results(results, selected_date):

    output_file = (
        STATION_DIR
        / f"IGS_India_STEC_{selected_date}.json"
    )

    output = {

        "date": selected_date.isoformat(),

        "source": "BKG GNSS Data Center",

        "method": (
            "Satellite-wise GPS code and carrier-phase "
            "STEC with phase-to-code leveling"
        ),

        "warning": (
            "Uncalibrated slant TEC. "
            "Not calibrated vertical TEC or "
            "earthquake anomaly data."
        ),

        "total_processed_stations": len(results),

        "observations": results
    }

    output_file.write_text(
        json.dumps(
            output,
            indent=4,
            ensure_ascii=False
        ),
        encoding="utf-8"
    )

    logger.info(
        "STEC results saved: %s",
        output_file
    )


# ============================================================
# MAIN PROCESSING WORKFLOW
# ============================================================

def download_india_tec(
    selected_date,
    active_days=10,
    max_stations=10,
    stations_only=False
):

    logger.info("=" * 45)
    logger.info("INDIA IGS GNSS TEC DOWNLOADER")
    logger.info("=" * 45)

    logger.info(
        "Selected date: %s",
        selected_date
    )

    # STEP 1: Discover stations.

    records, source = fetch_igs_station_metadata()

    stations = discover_indian_stations(
        records,
        active_days
    )

    if not stations:

        raise RuntimeError(
            "No Indian IGS stations discovered."
        )

    # STEP 2: Save inventory and map.

    save_station_inventory(
        stations,
        source,
        selected_date
    )

    generate_station_map(
        stations,
        selected_date
    )

    if stations_only:

        logger.info(
            "Station discovery completed."
        )

        return

    # STEP 3: Read BKG directory once.

    directory_data = read_bkg_directory(
        selected_date
    )

    # STEP 4: Select GPS-capable stations.

    gps_stations = [
        station
        for station in stations
        if station["gps_supported"]
    ][:max_stations]

    results = []

    successful = 0
    failed = 0
    unavailable = 0

    # STEP 5: Process each station.

    for station in gps_stations:

        station_id = station["station_id"]

        logger.info("-" * 45)

        logger.info(
            "Processing station: %s",
            station_id
        )

        try:

            rinex_url = locate_rinex_file(
                station,
                selected_date,
                directory_data
            )

            if not rinex_url:

                unavailable += 1

                logger.warning(
                    "%s: RINEX unavailable.",
                    station_id
                )

                continue

            station[
                "historical_rinex_verified"
            ] = True

            result = process_rinex_observations(
                rinex_url,
                station,
                selected_date
            )

            station[
                "dual_frequency_verified"
            ] = True

            results.append(result)

            successful += 1

            logger.info(
                "%s | Satellites: %d | "
                "Possible slips: %d | "
                "Median STEC: %.2f TECU",
                station_id,
                result["satellites_processed"],
                result["cycle_slips_detected"],
                result["median_smoothed_slant_tec_tecu"]
            )

        except Exception:

            failed += 1

            logger.exception(
                "Processing failed for %s",
                station_id
            )

    # STEP 6: Save results.

    save_station_inventory(
        stations,
        source,
        selected_date
    )

    if results:

        save_tec_results(
            results,
            selected_date
        )

    else:

        logger.warning(
            "No usable satellite-wise STEC results."
        )

    # STEP 7: Summary.

    logger.info("=" * 45)
    logger.info("PROCESSING SUMMARY")
    logger.info("=" * 45)

    logger.info(
        "Indian stations discovered: %d",
        len(stations)
    )

    logger.info(
        "Stations selected: %d",
        len(gps_stations)
    )

    logger.info(
        "Successfully processed: %d",
        successful
    )

    logger.info(
        "Processing failures: %d",
        failed
    )

    logger.info(
        "RINEX unavailable: %d",
        unavailable
    )

    logger.info(
        "Processing completed."
    )


# ============================================================
# MAIN
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Indian IGS satellite-wise STEC processing "
            "using BKG RINEX observations."
        )
    )

    parser.add_argument(
        "--date",
        required=True,
        type=dt.date.fromisoformat,
        help="Observation date YYYY-MM-DD"
    )

    parser.add_argument(
        "--active-days",
        type=int,
        default=10
    )

    parser.add_argument(
        "--max-stations",
        type=int,
        default=10
    )

    parser.add_argument(
        "--stations-only",
        action="store_true"
    )

    # Legacy arguments retained for compatibility.

    parser.add_argument("--name")
    parser.add_argument("--email")
    parser.add_argument("--affiliation")

    args = parser.parse_args()

    if args.date > current_utc_date():

        parser.error(
            "Observation date cannot be in the future."
        )

    if args.active_days < 1:

        parser.error(
            "--active-days must be positive."
        )

    if args.max_stations < 1:

        parser.error(
            "--max-stations must be positive."
        )

    download_india_tec(
        selected_date=args.date,
        active_days=args.active_days,
        max_stations=args.max_stations,
        stations_only=args.stations_only
    )


# ============================================================
# EXECUTION
# ============================================================

if __name__ == "__main__":
    main()