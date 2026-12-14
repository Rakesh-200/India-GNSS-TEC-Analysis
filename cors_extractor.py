from __future__ import annotations

import json
import re
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import sync_playwright


# ============================================================
# CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

SENSOR_MAP_URL = (
    "http://103.205.244.106/Map/SensorMap.aspx"
)

# Dedicated folder for CORS station information
CORS_DIR = BASE_DIR / "CORS Stations"

CORS_DIR.mkdir(
    parents=True,
    exist_ok=True
)

# JSON output files
OUTPUT_FILE = CORS_DIR / "soi_cors_stations.json"

REPORT_FILE = CORS_DIR / "cors_extraction_report.json"

MAX_STATIONS = 650

WAIT_MS = 900


# ============================================================
# CONVERT DMS COORDINATES TO DECIMAL DEGREES
# ============================================================

def dms_to_decimal(direction, degrees, minutes, seconds):
    """
    Convert degrees, minutes, seconds to decimal degrees.
    """

    decimal = (
        float(degrees)
        + float(minutes) / 60
        + float(seconds) / 3600
    )

    if direction.upper() in ("S", "W"):
        decimal = -decimal

    return round(decimal, 7)


# ============================================================
# EXTRACT STATION DETAILS FROM POPUP
# ============================================================

def extract_station(text):
    """
    Extract station name, code, coordinates and height.
    """

    text = re.sub(r"\s+", " ", text)

    station_match = re.search(
        r"\bStation\s*:\s*(.*?)\s+Station\s+code\s*:",
        text,
        re.IGNORECASE
    )

    code_match = re.search(
        r"\bStation\s+code\s*:\s*([A-Za-z0-9_-]+)",
        text,
        re.IGNORECASE
    )

    coordinate_pattern = (
        r"([NSEW])\s*"
        r"(\d{1,3})\s*[°º]\s*"
        r"(\d{1,2})\s*['′]\s*"
        r"(\d+(?:\.\d+)?)\s*[\"″]?"
    )

    latitude_match = re.search(
        r"\bLat\s*:\s*" + coordinate_pattern,
        text,
        re.IGNORECASE
    )

    longitude_match = re.search(
        r"\bLon\s*:\s*" + coordinate_pattern,
        text,
        re.IGNORECASE
    )

    height_match = re.search(
        r"\bHeight\s*:\s*(-?\d+(?:\.\d+)?)",
        text,
        re.IGNORECASE
    )

    if not all([
        station_match,
        code_match,
        latitude_match,
        longitude_match
    ]):
        return None

    lat_direction, lat_deg, lat_min, lat_sec = (
        latitude_match.groups()
    )

    lon_direction, lon_deg, lon_min, lon_sec = (
        longitude_match.groups()
    )

    latitude = dms_to_decimal(
        lat_direction,
        lat_deg,
        lat_min,
        lat_sec
    )

    longitude = dms_to_decimal(
        lon_direction,
        lon_deg,
        lon_min,
        lon_sec
    )

    # Validate coordinate ranges
    if not (5 <= latitude <= 38):
        return None

    if not (67 <= longitude <= 99):
        return None

    return {
        "station": station_match.group(1).strip(),
        "code": code_match.group(1).strip(),
        "latitude": latitude,
        "longitude": longitude,
        "height": (
            float(height_match.group(1))
            if height_match
            else None
        ),
        "source": SENSOR_MAP_URL
    }


# ============================================================
# EXTRACT STATIONS FROM PUBLIC JSON RESPONSES
# ============================================================

def extract_json_stations(data, stations):
    """
    Recursively inspect public JSON responses.
    """

    if isinstance(data, list):

        for item in data:
            extract_json_stations(item, stations)

    elif isinstance(data, dict):

        normalized = {
            str(key).lower(): value
            for key, value in data.items()
        }

        def get_value(*keys):

            for key in keys:

                value = normalized.get(key)

                if value is not None and value != "":
                    return value

            return None

        latitude = get_value(
            "latitude",
            "lat",
            "stationlat"
        )

        longitude = get_value(
            "longitude",
            "lon",
            "lng",
            "stationlon"
        )

        station_name = get_value(
            "stationname",
            "station_name",
            "name",
            "station"
        )

        station_code = get_value(
            "stationcode",
            "station_code",
            "code"
        )

        if all(
            value is not None
            for value in (
                latitude,
                longitude,
                station_name,
                station_code
            )
        ):

            try:

                latitude = float(latitude)
                longitude = float(longitude)

                if (
                    5 <= latitude <= 38
                    and 67 <= longitude <= 99
                ):

                    code = str(station_code).strip()

                    if code:

                        stations[code] = {
                            "station": str(station_name).strip(),
                            "code": code,
                            "latitude": round(latitude, 7),
                            "longitude": round(longitude, 7),
                            "height": None,
                            "source": SENSOR_MAP_URL
                        }

            except (ValueError, TypeError):
                pass

        for value in data.values():
            extract_json_stations(value, stations)


# ============================================================
# CAPTURE STATION POPUP
# ============================================================

def capture_station_popup(page):
    """
    Search browser frames for station information.
    """

    selectors = [
        ".olPopupContent",
        ".leaflet-popup-content",
        ".ol-popup",
        "[class*='popup']",
        "[id*='Popup']",
        "[id*='popup']"
    ]

    for frame in page.frames:

        for selector in selectors:

            try:

                elements = frame.locator(selector)

                count = min(
                    elements.count(),
                    10
                )

                for index in range(count):

                    element = elements.nth(index)

                    if not element.is_visible():
                        continue

                    text = element.inner_text(
                        timeout=1500
                    )

                    station = extract_station(text)

                    if station:
                        return station

            except Exception:
                continue

        try:

            text = frame.locator("body").inner_text(
                timeout=1500
            )

            station = extract_station(text)

            if station:
                return station

        except Exception:
            continue

    return None


# ============================================================
# SAVE STATIONS
# ============================================================

def save_stations(stations):
    """
    Save station information to the CORS Stations folder.
    """

    records = sorted(
        stations.values(),
        key=lambda item: item["code"]
    )

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            records,
            file,
            indent=4,
            ensure_ascii=False
        )

    print(
        f"\nSaved {len(records)} stations."
    )

    print(f"Output: {OUTPUT_FILE}")


# ============================================================
# MAIN AUTOMATED EXTRACTION
# ============================================================

def main():

    print("\n======================================")
    print("SURVEY OF INDIA CORS DATA EXTRACTOR")
    print("======================================")

    stations = {}

    diagnostics = []

    network_stats = {
        "json_responses": 0,
        "stations_from_json": 0
    }

    # Load previously extracted stations
    if OUTPUT_FILE.exists():

        try:

            with open(
                OUTPUT_FILE,
                "r",
                encoding="utf-8"
            ) as file:

                existing_stations = json.load(file)

            for station in existing_stations:

                code = station.get("code")

                if code:
                    stations[code] = station

            print(
                f"Loaded {len(stations)} existing stations."
            )

        except (OSError, ValueError) as error:

            diagnostics.append(
                f"Could not load existing stations: {error}"
            )

    with sync_playwright() as playwright:

        browser = playwright.chromium.launch(
            headless=False
        )

        context = browser.new_context(
            viewport={
                "width": 1500,
                "height": 900
            }
        )

        page = context.new_page()

        # ----------------------------------------------------
        # CAPTURE PUBLIC NETWORK RESPONSES
        # ----------------------------------------------------

        def handle_response(response):

            try:

                if response.request.resource_type not in (
                    "xhr",
                    "fetch"
                ):
                    return

                source_host = urlparse(
                    SENSOR_MAP_URL
                ).hostname

                response_host = urlparse(
                    response.url
                ).hostname

                if response_host != source_host:
                    return

                content_type = response.headers.get(
                    "content-type",
                    ""
                ).lower()

                if "json" not in content_type:
                    return

                data = response.json()

                previous_count = len(stations)

                extract_json_stations(
                    data,
                    stations
                )

                network_stats["json_responses"] += 1

                network_stats["stations_from_json"] += (
                    len(stations) - previous_count
                )

            except Exception:
                pass

        page.on(
            "response",
            handle_response
        )

        # ----------------------------------------------------
        # OPEN SOI SENSOR MAP
        # ----------------------------------------------------

        print("\nOpening SOI CORS Sensor Map...")

        try:

            page.goto(
                SENSOR_MAP_URL,
                wait_until="domcontentloaded",
                timeout=60000
            )

            page.wait_for_timeout(4000)

            print("Sensor Map loaded.")

            # ------------------------------------------------
            # DISCOVER STATION LIST
            # ------------------------------------------------

            candidates = []

            for frame in page.frames:

                try:

                    elements = frame.locator(
                        "select option, "
                        "[role='option'], "
                        "select ~ div li"
                    )

                    count = elements.count()

                    if 20 <= count <= 1500:

                        candidates.append(
                            (frame, elements, count)
                        )

                except Exception:
                    continue

            # ------------------------------------------------
            # AUTOMATIC STATION SELECTION
            # ------------------------------------------------

            if candidates:

                frame, elements, count = max(
                    candidates,
                    key=lambda item: item[2]
                )

                count = min(
                    count,
                    MAX_STATIONS
                )

                print(
                    f"\nFound {count} potential station entries."
                )

                print(
                    "Starting automatic extraction...\n"
                )

                for index in range(count):

                    try:

                        element = elements.nth(index)

                        station_label = element.inner_text(
                            timeout=1500
                        ).strip()

                        if not station_label:
                            continue

                        tag_name = element.evaluate(
                            "(element) => "
                            "element.tagName.toLowerCase()"
                        )

                        if tag_name == "option":

                            element.evaluate(
                                """(element) => {
                                    element.selected = true;

                                    element.parentElement.dispatchEvent(
                                        new Event(
                                            'change',
                                            {bubbles: true}
                                        )
                                    );
                                }"""
                            )

                        else:

                            element.click(
                                timeout=2500
                            )

                        page.wait_for_timeout(
                            WAIT_MS
                        )

                        station = capture_station_popup(
                            page
                        )

                        if station:

                            stations[
                                station["code"]
                            ] = station

                            print(
                                f"[{index + 1}/{count}] "
                                f"{station['station']} "
                                f"({station['code']})"
                            )

                        elif index < 5:

                            diagnostics.append(
                                "No popup detected for "
                                f"{station_label}"
                            )

                    except Exception as error:

                        if len(diagnostics) < 20:

                            diagnostics.append(
                                f"Entry {index}: "
                                f"{type(error).__name__}"
                            )

            else:

                diagnostics.append(
                    "No recognizable station-list "
                    "controls were found."
                )

                print(
                    "\nStation list could not be "
                    "automatically identified."
                )

            print(
                "\nExtraction attempt completed."
            )

        except Exception as error:

            diagnostics.append(
                f"Extraction error: {error}"
            )

            print(
                f"\nError: {error}"
            )

        finally:

            browser.close()

    # --------------------------------------------------------
    # SAVE RESULTS
    # --------------------------------------------------------

    save_stations(stations)

    report = {
        "source": SENSOR_MAP_URL,
        "total_stations": len(stations),
        "network_statistics": network_stats,
        "diagnostics": diagnostics
    }

    with open(
        REPORT_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            report,
            file,
            indent=4
        )

    print(
        f"Diagnostic report: {REPORT_FILE}"
    )

    if not stations:

        print(
            "\nNo verified station coordinates extracted."
        )

        print(
            "Check the diagnostic report for details."
        )

    else:

        print(
            "\nSOI CORS station extraction completed."
        )


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    main()