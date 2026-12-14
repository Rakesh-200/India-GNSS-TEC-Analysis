"""
INDIA GNSS TEC AND HISTORICAL ANOMALY MAPPING
=============================================

Author: Rakesh Ghosh

Features:
    - Dynamic observation date
    - BKG GNSS RINEX observations
    - Satellite-wise phase-leveled STEC
    - Historical robust anomaly detection
    - Parallel station processing
    - Progress bar with ETA
    - EPSG:7755 to EPSG:4326 conversion
    - India outline and state boundaries
    - IDW interpolation
    - All CORS station markers
    - Highlight stations with actual observations
    - Shared station legend
    - Separate TEC and anomaly colorbars
    - One final PNG

Scientific limitations:
    STEC is not DCB-corrected.
    Anomaly estimates are exploratory.
    No earthquake prediction is performed.
"""

import argparse
import datetime as dt
import json
import logging

from collections import defaultdict
from concurrent.futures import (
    ThreadPoolExecutor,
    as_completed
)

from pathlib import Path

import numpy as np

import matplotlib
matplotlib.use("Agg")

import matplotlib.pyplot as plt

from matplotlib.colors import (
    Normalize,
    TwoSlopeNorm
)

from matplotlib.lines import Line2D
from matplotlib.path import Path as MplPath

from pyproj import CRS, Transformer
from scipy.spatial import cKDTree
from tqdm import tqdm

import india_tec_downloader as downloader


# ============================================================
# PROJECT CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

BOUNDARY_FILE = (
    BASE_DIR
    / "boundaries"
    / "india_states.geojson"
)

CORS_DIR = BASE_DIR / "CORS Stations"

OUTPUT_DIR = BASE_DIR / "maps"


# ============================================================
# GEOGRAPHICAL CONFIGURATION
# ============================================================

MIN_LAT = 6.0
MAX_LAT = 38.0

MIN_LON = 68.0
MAX_LON = 98.0

GRID_RESOLUTION = 0.15


# ============================================================
# DEFAULT PROCESSING SETTINGS
# ============================================================

DEFAULT_MAX_STATIONS = 10

DEFAULT_BASELINE_DAYS = 7

DEFAULT_MIN_BASELINE_DAYS = 3

DEFAULT_WORKERS = 3

DEFAULT_RADIUS_KM = 450


# ============================================================
# LOGGING
# ============================================================

logging.basicConfig(
    level=logging.WARNING,
    format=(
        "%(asctime)s | "
        "%(levelname)s | "
        "%(message)s"
    )
)

logger = logging.getLogger(
    "INDIA_TEC_ANOMALY"
)


# ============================================================
# DYNAMIC DATE SELECTION
# ============================================================

def select_date(date_argument=None):

    if not date_argument:

        print()
        print("=" * 60)
        print("INDIA GNSS TEC AND ANOMALY ANALYSIS")
        print("=" * 60)

        date_argument = input(
            "Enter observation date (YYYY-MM-DD): "
        ).strip()

    selected_date = dt.date.fromisoformat(
        date_argument
    )

    today = dt.datetime.now(
        dt.timezone.utc
    ).date()

    if selected_date > today:

        raise ValueError(
            "Observation date cannot be in the future."
        )

    return selected_date


# ============================================================
# LOAD AND TRANSFORM INDIA BOUNDARIES
# ============================================================

def load_boundaries():

    if not BOUNDARY_FILE.exists():

        raise FileNotFoundError(
            f"India boundary file missing: {BOUNDARY_FILE}"
        )

    with BOUNDARY_FILE.open(
        encoding="utf-8-sig"
    ) as file:

        geojson = json.load(file)

    crs_information = (
        geojson.get("crs") or {}
    )

    source_crs = (
        crs_information
        .get("properties", {})
        .get("name", "EPSG:4326")
    )

    transformer = Transformer.from_crs(
        CRS.from_user_input(source_crs),
        "EPSG:4326",
        always_xy=True
    )

    polygons = []

    def transform_ring(coordinates):

        coordinates = np.asarray(
            coordinates,
            dtype=float
        )

        longitude, latitude = transformer.transform(
            coordinates[:, 0],
            coordinates[:, 1]
        )

        return np.column_stack((
            longitude,
            latitude
        ))

    def extract_geometry(geometry):

        if not geometry:
            return

        geometry_type = geometry.get("type")

        coordinates = geometry.get(
            "coordinates",
            []
        )

        if geometry_type == "Polygon":

            polygons.append([
                transform_ring(ring)
                for ring in coordinates
            ])

        elif geometry_type == "MultiPolygon":

            for polygon in coordinates:

                polygons.append([
                    transform_ring(ring)
                    for ring in polygon
                ])

        elif geometry_type == "GeometryCollection":

            for item in geometry.get(
                "geometries",
                []
            ):

                extract_geometry(item)

    if geojson.get("type") == "FeatureCollection":

        for feature in geojson.get(
            "features",
            []
        ):

            extract_geometry(
                feature.get("geometry")
            )

    elif geojson.get("type") == "Feature":

        extract_geometry(
            geojson.get("geometry")
        )

    else:

        extract_geometry(geojson)

    if not polygons:

        raise ValueError(
            "No India polygons found in GeoJSON."
        )

    all_coordinates = np.concatenate([
        polygon[0]
        for polygon in polygons
        if polygon and len(polygon[0])
    ])

    valid_coordinates = all_coordinates[
        np.isfinite(all_coordinates).all(axis=1)
    ]

    inside_india_region = (
        (valid_coordinates[:, 0] > 65)
        & (valid_coordinates[:, 0] < 100)
        & (valid_coordinates[:, 1] > 5)
        & (valid_coordinates[:, 1] < 40)
    )

    if not inside_india_region.any():

        raise ValueError(
            "Transformed boundaries are outside India. "
            f"Check source CRS: {source_crs}"
        )

    print(
        f"India boundary CRS: {source_crs}"
    )

    print(
        f"Transformed polygons: {len(polygons)}"
    )

    return polygons


# ============================================================
# INDIA GEOGRAPHIC MASK
# ============================================================

def create_india_mask(
    longitude_grid,
    latitude_grid,
    polygons
):

    points = np.column_stack((
        longitude_grid.ravel(),
        latitude_grid.ravel()
    ))

    mask = np.zeros(
        len(points),
        dtype=bool
    )

    for polygon in polygons:

        if not polygon:
            continue

        exterior = polygon[0]

        if len(exterior) < 3:
            continue

        inside = MplPath(
            exterior
        ).contains_points(points)

        for hole in polygon[1:]:

            if len(hole) >= 3:

                inside &= ~MplPath(
                    hole
                ).contains_points(points)

        mask |= inside

    mask = mask.reshape(
        longitude_grid.shape
    )

    if not mask.any():

        raise ValueError(
            "India geographic mask is empty."
        )

    return mask


# ============================================================
# LOAD ALL CORS STATION COORDINATES
# ============================================================

def load_cors_stations():

    stations = {}

    def extract_records(data):

        if isinstance(data, list):

            for item in data:
                extract_records(item)

        elif isinstance(data, dict):

            latitude = next(
                (
                    data[key]
                    for key in (
                        "latitude",
                        "lat",
                        "Latitude",
                        "LAT"
                    )
                    if key in data
                ),
                None
            )

            longitude = next(
                (
                    data[key]
                    for key in (
                        "longitude",
                        "lon",
                        "lng",
                        "Longitude",
                        "LON"
                    )
                    if key in data
                ),
                None
            )

            try:

                latitude = float(latitude)
                longitude = float(longitude)

                if (
                    MIN_LAT <= latitude <= MAX_LAT
                    and MIN_LON <= longitude <= MAX_LON
                ):

                    key = (
                        round(latitude, 5),
                        round(longitude, 5)
                    )

                    stations[key] = (
                        latitude,
                        longitude
                    )

            except (TypeError, ValueError):
                pass

            for value in data.values():

                if isinstance(value, (list, dict)):
                    extract_records(value)

    if CORS_DIR.exists():

        for file in CORS_DIR.rglob("*.json"):

            if file.name.startswith(
                "IGS_India_STEC_"
            ):
                continue

            try:

                with file.open(
                    encoding="utf-8-sig"
                ) as handle:

                    extract_records(
                        json.load(handle)
                    )

            except Exception as error:

                logger.warning(
                    "Skipping %s: %s",
                    file.name,
                    error
                )

    return list(stations.values())


# ============================================================
# EXTRACT SATELLITE-WISE MEASUREMENTS
# ============================================================

def extract_measurements(result):

    stec = result.get(
        "median_smoothed_slant_tec_tecu"
    )

    if stec is None:

        stec = result.get(
            "median_uncalibrated_slant_tec_tecu"
        )

    if stec is None:

        raise ValueError(
            "Station STEC measurement unavailable."
        )

    bins = defaultdict(list)

    for satellite in result.get(
        "satellites",
        []
    ):

        satellite_id = satellite.get(
            "satellite"
        )

        if not satellite_id:
            continue

        for arc in satellite.get(
            "arcs",
            []
        ):

            try:

                start = dt.datetime.fromisoformat(
                    str(
                        arc["start_utc"]
                    ).replace("Z", "+00:00")
                )

                end = dt.datetime.fromisoformat(
                    str(
                        arc["end_utc"]
                    ).replace("Z", "+00:00")
                )

                midpoint = (
                    start + (end - start) / 2
                )

                value = float(
                    arc["median_smoothed_stec_tecu"]
                )

                if np.isfinite(value):

                    bins[
                        (satellite_id, midpoint.hour)
                    ].append(value)

            except (
                KeyError,
                TypeError,
                ValueError
            ):
                continue

    hourly = {

        key: float(np.median(values))

        for key, values in bins.items()
    }

    return float(stec), hourly


# ============================================================
# PROCESS ONE STATION
# ============================================================

def process_station(
    station,
    selected_date,
    directory_data
):

    rinex_url = (
        downloader.locate_rinex_file(
            station,
            selected_date,
            directory_data
        )
    )

    if not rinex_url:
        return None

    result = (
        downloader.process_rinex_observations(
            rinex_url,
            station,
            selected_date
        )
    )

    stec, hourly = extract_measurements(
        result
    )

    return {

        "station_id": station["station_id"],

        "station": station,

        "stec": stec,

        "hourly": hourly
    }


# ============================================================
# PARALLEL DAILY GNSS PROCESSING
# ============================================================

def process_observation_day(
    stations,
    selected_date,
    workers=3
):

    try:

        directory_data = (
            downloader.read_bkg_directory(
                selected_date
            )
        )

    except Exception as error:

        logger.warning(
            "%s: BKG archive unavailable: %s",
            selected_date,
            error
        )

        return {}

    results = {}

    with ThreadPoolExecutor(
        max_workers=workers
    ) as executor:

        futures = {

            executor.submit(
                process_station,
                station,
                selected_date,
                directory_data
            ): station["station_id"]

            for station in stations
        }

        for future in as_completed(futures):

            station_id = futures[future]

            try:

                result = future.result()

                if result:

                    results[station_id] = {

                        "station": result["station"],

                        "stec": result["stec"],

                        "hourly": result["hourly"]
                    }

            except Exception as error:

                logger.warning(
                    "%s | %s: %s",
                    selected_date,
                    station_id,
                    error
                )

    return results


# ============================================================
# HISTORICAL ANOMALY CALCULATION
# ============================================================

def calculate_anomalies(
    target_data,
    historical_data,
    minimum_days
):

    anomalies = []

    for station_id, target in target_data.items():

        z_scores = []

        for key, observed in target[
            "hourly"
        ].items():

            historical_values = [

                day[station_id]["hourly"][key]

                for day in historical_data

                if (
                    station_id in day
                    and key in day[station_id]["hourly"]
                )
            ]

            if len(historical_values) < minimum_days:
                continue

            median = float(
                np.median(historical_values)
            )

            mad = float(
                np.median(
                    np.abs(
                        np.asarray(historical_values)
                        - median
                    )
                )
            )

            robust_sigma = max(
                1.4826 * mad,
                2.0
            )

            z = (
                observed - median
            ) / robust_sigma

            if np.isfinite(z):
                z_scores.append(z)

        if len(z_scores) < 3:
            continue

        station = target["station"]

        anomalies.append({

            "station_id": station_id,

            "latitude": station["latitude"],

            "longitude": station["longitude"],

            "value": float(
                np.median(z_scores)
            )
        })

    return anomalies


# ============================================================
# GEOGRAPHIC COORDINATE CONVERSION
# ============================================================

def geographic_xyz(latitude, longitude):

    latitude = np.deg2rad(latitude)
    longitude = np.deg2rad(longitude)

    return np.column_stack((

        np.cos(latitude) * np.cos(longitude),

        np.cos(latitude) * np.sin(longitude),

        np.sin(latitude)
    ))


# ============================================================
# IDW INTERPOLATION
# ============================================================

def interpolate_idw(
    stations,
    longitude_grid,
    latitude_grid,
    india_mask,
    radius_km
):

    grid = np.full(
        longitude_grid.shape,
        np.nan
    )

    if len(stations) < 3:
        return grid

    station_latitudes = np.array([
        station["latitude"]
        for station in stations
    ])

    station_longitudes = np.array([
        station["longitude"]
        for station in stations
    ])

    values = np.array([
        station["value"]
        for station in stations
    ])

    coordinates = geographic_xyz(
        station_latitudes,
        station_longitudes
    )

    query_coordinates = geographic_xyz(
        latitude_grid[india_mask],
        longitude_grid[india_mask]
    )

    k = min(5, len(stations))

    distances, indices = cKDTree(
        coordinates
    ).query(
        query_coordinates,
        k=k
    )

    distances = np.asarray(
        distances
    ).reshape(-1, k)

    indices = np.asarray(
        indices
    ).reshape(-1, k)

    distances_km = (
        2
        * 6371
        * np.arcsin(
            np.clip(
                distances / 2,
                0,
                1
            )
        )
    )

    weights = (
        1
        /
        np.maximum(
            distances_km,
            1
        ) ** 2
    )

    interpolated = (
        np.sum(
            weights * values[indices],
            axis=1
        )
        /
        np.sum(weights, axis=1)
    )

    interpolated[
        distances_km[:, 0] > radius_km
    ] = np.nan

    grid[india_mask] = interpolated

    return grid


# ============================================================
# GENERATE COMBINED MAP
# ============================================================

def generate_combined_map(
    selected_date,
    target_data,
    anomaly_data,
    cors_stations,
    polygons,
    radius_km
):

    print("\nGenerating combined India map...")

    longitude_values = np.arange(
        MIN_LON,
        MAX_LON + GRID_RESOLUTION / 2,
        GRID_RESOLUTION
    )

    latitude_values = np.arange(
        MIN_LAT,
        MAX_LAT + GRID_RESOLUTION / 2,
        GRID_RESOLUTION
    )

    longitude_grid, latitude_grid = np.meshgrid(
        longitude_values,
        latitude_values
    )

    india_mask = create_india_mask(
        longitude_grid,
        latitude_grid,
        polygons
    )

    stec_stations = [

        {

            "station_id": station_id,

            "latitude": result["station"]["latitude"],

            "longitude": result["station"]["longitude"],

            "value": result["stec"]
        }

        for station_id, result in target_data.items()
    ]

    stec_grid = interpolate_idw(
        stec_stations,
        longitude_grid,
        latitude_grid,
        india_mask,
        radius_km
    )

    anomaly_grid = interpolate_idw(
        anomaly_data,
        longitude_grid,
        latitude_grid,
        india_mask,
        radius_km
    )

    fig, axes = plt.subplots(
        1,
        2,
        figsize=(17, 9),
        sharex=True,
        sharey=True
    )

    fig.suptitle(
        "INDIA | GNSS TEC AND HISTORICAL DEVIATION\n"
        f"Observation Date: {selected_date} UTC",
        fontsize=15,
        fontweight="bold"
    )

    for ax in axes:

        ax.set_xlim(MIN_LON, MAX_LON)
        ax.set_ylim(MIN_LAT, MAX_LAT)

        ax.set_aspect(
            "equal",
            adjustable="box"
        )

        ax.set_xlabel("Longitude (°E)")

        ax.grid(alpha=0.12)

    axes[0].set_ylabel(
        "Latitude (°N)"
    )

    # --------------------------------------------------------
    # LEFT MAP: STEC
    # --------------------------------------------------------

    if np.isfinite(stec_grid).any():

        minimum = float(
            np.nanmin(stec_grid)
        )

        maximum = float(
            np.nanmax(stec_grid)
        )

        if maximum - minimum < 0.01:

            minimum -= 1
            maximum += 1

        image = axes[0].pcolormesh(
            longitude_grid,
            latitude_grid,
            np.ma.masked_invalid(stec_grid),
            cmap="turbo",
            shading="auto",
            norm=Normalize(
                vmin=minimum,
                vmax=maximum
            ),
            zorder=1
        )

        fig.colorbar(
            image,
            ax=axes[0],
            orientation="horizontal",
            fraction=0.045,
            pad=0.08,
            label="Uncalibrated STEC (TECU)"
        )

    else:

        axes[0].text(
            0.5,
            0.5,
            "Insufficient interpolation coverage",
            transform=axes[0].transAxes,
            ha="center",
            va="center"
        )

    # --------------------------------------------------------
    # RIGHT MAP: ANOMALIES
    # --------------------------------------------------------

    if np.isfinite(anomaly_grid).any():

        image = axes[1].pcolormesh(
            longitude_grid,
            latitude_grid,
            np.ma.masked_invalid(anomaly_grid),
            cmap="RdBu_r",
            shading="auto",
            norm=TwoSlopeNorm(
                vmin=-3,
                vcenter=0,
                vmax=3
            ),
            zorder=1
        )

        fig.colorbar(
            image,
            ax=axes[1],
            orientation="horizontal",
            fraction=0.045,
            pad=0.08,
            extend="both",
            label="Exploratory Robust Deviation (Z-score)"
        )

    else:

        axes[1].text(
            0.5,
            0.5,
            "Insufficient matched historical data",
            transform=axes[1].transAxes,
            ha="center",
            va="center"
        )

    axes[0].set_title(
        f"INTERPOLATED STEC\n"
        f"Stations: {len(stec_stations)}"
    )

    axes[1].set_title(
        f"HISTORICAL TEC DEVIATION\n"
        f"Stations: {len(anomaly_data)}"
    )

    # --------------------------------------------------------
    # INDIA OUTLINE AND STATIONS
    # --------------------------------------------------------

    for ax in axes:

        for polygon in polygons:

            for ring in polygon:

                ax.plot(
                    ring[:, 0],
                    ring[:, 1],
                    color="#292929",
                    linewidth=0.7,
                    zorder=5
                )

        if cors_stations:

            ax.scatter(
                [s[1] for s in cors_stations],
                [s[0] for s in cors_stations],
                s=8,
                c="#00A86B",
                edgecolors="white",
                linewidths=0.15,
                zorder=6
            )

        if stec_stations:

            ax.scatter(
                [
                    s["longitude"]
                    for s in stec_stations
                ],
                [
                    s["latitude"]
                    for s in stec_stations
                ],
                s=85,
                c="#FF1744",
                edgecolors="black",
                linewidths=0.9,
                zorder=8
            )

            for station in stec_stations:

                ax.annotate(
                    station["station_id"][:4],
                    (
                        station["longitude"],
                        station["latitude"]
                    ),
                    xytext=(4, 4),
                    textcoords="offset points",
                    fontsize=7,
                    zorder=9
                )

    # --------------------------------------------------------
    # SHARED LEGEND
    # --------------------------------------------------------

    legend_handles = [

        Line2D(
            [0],
            [0],
            marker="o",
            linestyle="None",
            color="white",
            markerfacecolor="#00A86B",
            markersize=7,
            label=(
                f"CORS/IGS Locations "
                f"({len(cors_stations)})"
            )
        ),

        Line2D(
            [0],
            [0],
            marker="o",
            linestyle="None",
            color="white",
            markerfacecolor="#FF1744",
            markeredgecolor="black",
            markersize=9,
            label=(
                f"IGS Stations With STEC "
                f"({len(stec_stations)})"
            )
        )
    ]

    fig.legend(
        handles=legend_handles,
        loc="lower center",
        bbox_to_anchor=(0.5, 0.05),
        ncol=2
    )

    fig.text(
        0.5,
        0.012,
        (
            "Exploratory visualization | "
            "STEC is not DCB-corrected | "
            "No earthquake inference"
        ),
        ha="center",
        fontsize=8
    )

    fig.subplots_adjust(
        left=0.055,
        right=0.985,
        top=0.88,
        bottom=0.16,
        wspace=0.08
    )

    OUTPUT_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    output_file = (
        OUTPUT_DIR
        / f"India_TEC_Combined_{selected_date}.png"
    )

    fig.savefig(
        output_file,
        dpi=250,
        facecolor="white"
    )

    plt.close(fig)

    return output_file


# ============================================================
# MAIN
# ============================================================

def main():

    parser = argparse.ArgumentParser(
        description=(
            "Fast Indian GNSS TEC and historical "
            "anomaly mapping."
        )
    )

    parser.add_argument(
        "--date",
        default=None,
        help="YYYY-MM-DD; prompted if omitted"
    )

    parser.add_argument(
        "--max-stations",
        type=int,
        default=DEFAULT_MAX_STATIONS
    )

    parser.add_argument(
        "--baseline-days",
        type=int,
        default=DEFAULT_BASELINE_DAYS
    )

    parser.add_argument(
        "--min-baseline-days",
        type=int,
        default=DEFAULT_MIN_BASELINE_DAYS
    )

    parser.add_argument(
        "--workers",
        type=int,
        default=DEFAULT_WORKERS
    )

    parser.add_argument(
        "--radius-km",
        type=float,
        default=DEFAULT_RADIUS_KM
    )

    args = parser.parse_args()

    if args.max_stations < 1:

        parser.error(
            "--max-stations must be positive."
        )

    if args.workers not in range(1, 5):

        parser.error(
            "--workers must be between 1 and 4."
        )

    if not (
        1 <= args.min_baseline_days
        <= args.baseline_days
        <= 60
    ):

        parser.error(
            "Invalid historical baseline settings."
        )

    if not (
        0 < args.radius_km <= 1000
    ):

        parser.error(
            "Invalid interpolation radius."
        )

    selected_date = select_date(
        args.date
    )

    print()
    print("=" * 60)
    print("INDIA GNSS TEC AND ANOMALY ANALYSIS")
    print("=" * 60)

    print(
        f"Observation date: {selected_date}"
    )

    print(
        f"Historical baseline: {args.baseline_days} days"
    )

    print(
        f"Parallel workers: {args.workers}"
    )

    # --------------------------------------------------------
    # LOAD GEOGRAPHIC DATA
    # --------------------------------------------------------

    print("\nLoading India boundaries...")

    polygons = load_boundaries()

    print("Loading CORS stations...")

    cors_stations = load_cors_stations()

    print(
        f"CORS station markers: {len(cors_stations)}"
    )

    # --------------------------------------------------------
    # DISCOVER IGS STATIONS
    # --------------------------------------------------------

    print("\nDiscovering Indian IGS stations...")

    records, source = (
        downloader.fetch_igs_station_metadata()
    )

    stations = (
        downloader.discover_indian_stations(
            records,
            active_days=10
        )
    )

    stations = [
        station
        for station in stations
        if station.get("gps_supported")
    ][:args.max_stations]

    if not stations:

        raise RuntimeError(
            "No Indian GPS-capable IGS stations found."
        )

    print(
        f"IGS stations selected: {len(stations)}"
    )

    # --------------------------------------------------------
    # BUILD DYNAMIC OBSERVATION DATES
    # --------------------------------------------------------

    observation_dates = [
        selected_date
    ]

    observation_dates.extend([
        selected_date - dt.timedelta(days=offset)

        for offset in range(
            args.baseline_days,
            0,
            -1
        )
    ])

    # --------------------------------------------------------
    # PROCESS OBSERVATIONS WITH PROGRESS BAR
    # --------------------------------------------------------

    daily_results = {}

    print()
    print("Starting GNSS processing...")
    print("Press Ctrl+C to stop.")
    print()

    for day in tqdm(
        observation_dates,
        desc="GNSS Processing",
        unit="day",
        dynamic_ncols=True
    ):

        daily_results[day] = process_observation_day(
            stations,
            day,
            workers=args.workers
        )

        tqdm.write(
            f"{day}: "
            f"{len(daily_results[day])}/"
            f"{len(stations)} stations processed"
        )

    # --------------------------------------------------------
    # TARGET DATA
    # --------------------------------------------------------

    target_data = daily_results[
        selected_date
    ]

    if not target_data:

        raise RuntimeError(
            "No usable observations for selected date."
        )

    # --------------------------------------------------------
    # HISTORICAL BASELINE
    # --------------------------------------------------------

    historical_data = [
        daily_results[day]
        for day in observation_dates[1:]
    ]

    # --------------------------------------------------------
    # CALCULATE ANOMALIES
    # --------------------------------------------------------

    print("\nCalculating historical anomalies...")

    anomaly_data = calculate_anomalies(
        target_data,
        historical_data,
        args.min_baseline_days
    )

    # --------------------------------------------------------
    # GENERATE FINAL MAP
    # --------------------------------------------------------

    output_file = generate_combined_map(
        selected_date,
        target_data,
        anomaly_data,
        cors_stations,
        polygons,
        args.radius_km
    )

    print()
    print("=" * 60)
    print("PROCESSING COMPLETED")
    print("=" * 60)

    print(
        f"STEC stations: {len(target_data)}"
    )

    print(
        f"Anomaly stations: {len(anomaly_data)}"
    )

    print(
        f"CORS markers: {len(cors_stations)}"
    )

    print()
    print("Final map:")
    print(output_file)

    print()
    print(
        "Only the final PNG was generated."
    )


# ============================================================
# EXECUTION
# ============================================================

if __name__ == "__main__":

    try:

        main()

    except KeyboardInterrupt:

        print()
        print(
            "Processing stopped by Ctrl+C."
        )

        raise SystemExit(130)