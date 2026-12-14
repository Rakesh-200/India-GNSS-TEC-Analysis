"""
EARTHQUAKE ANALYSIS PROJECT CONFIGURATION
=========================================

Author: Rakesh Ghosh

Features:
    - Portable project directory
    - No hardcoded Windows paths
    - Automatic directory creation
    - Compatible with Windows, Linux and macOS
    - NASA CDDIS TEC provider configuration
    - Preserves existing module dependencies
"""

from pathlib import Path


# ============================================================
# PROJECT BASE DIRECTORY
# ============================================================

# Automatically detects the directory containing config.py.
# Works regardless of where the GitHub repository is cloned.

BASE_DIR = Path(__file__).resolve().parent


# ============================================================
# DATA DIRECTORY
# ============================================================

DATA_DIR = BASE_DIR / "data"


# ============================================================
# LOG DIRECTORY
# ============================================================

LOG_DIR = BASE_DIR / "logs"


# ============================================================
# OUTPUT MAP DIRECTORY
# ============================================================

MAP_DIR = BASE_DIR / "maps"


# ============================================================
# GEOGRAPHIC BOUNDARIES
# ============================================================

BOUNDARY_DIR = BASE_DIR / "boundaries"

INDIA_BOUNDARY_FILE = (
    BOUNDARY_DIR / "india_states.geojson"
)


# ============================================================
# GNSS STATION DIRECTORY
# ============================================================

CORS_DIR = BASE_DIR / "CORS Stations"


# ============================================================
# AUTOMATIC DIRECTORY CREATION
# ============================================================

for directory in (
    DATA_DIR,
    LOG_DIR,
    MAP_DIR,
    CORS_DIR
):
    directory.mkdir(
        parents=True,
        exist_ok=True
    )


# ============================================================
# NASA CDDIS TEC PROVIDER
# ============================================================

TEC_PROVIDER = {

    "name": "CD",

    "base_url": (
        "https://cddis.nasa.gov/archive/gnss/"
        "products/ionex"
    ),

    "timeout_seconds": 60,

    "max_retries": 3
}


# ============================================================
# INDIA GEOGRAPHICAL EXTENT
# ============================================================

INDIA_BOUNDS = {

    "min_lat": 6.0,

    "max_lat": 38.0,

    "min_lon": 68.0,

    "max_lon": 98.0
}


# ============================================================
# IGS STATION API
# ============================================================

IGS_API_URL = (
    "https://network.igs.org/api/public/stations/"
)


# ============================================================
# BKG GNSS RINEX ARCHIVE
# ============================================================

BKG_ARCHIVE_URL = (
    "https://igs.bkg.bund.de/root_ftp/IGS/obs/"
)


# ============================================================
# DEFAULT GNSS PROCESSING SETTINGS
# ============================================================

GNSS_SETTINGS = {

    "max_stations": 10,

    "parallel_workers": 3,

    "baseline_days": 7,

    "minimum_baseline_days": 3,

    "interpolation_radius_km": 450,

    "grid_resolution": 0.15
}


# ============================================================
# GPS FREQUENCIES
# ============================================================

GPS_FREQUENCIES = {

    "L1": 1575.42e6,

    "L2": 1227.60e6
}


# ============================================================
# SCIENTIFIC CONSTANTS
# ============================================================

SPEED_OF_LIGHT = 299792458.0

EARTH_RADIUS_KM = 6371.0

TECU_CONVERSION = 1e16


# ============================================================
# CONFIGURATION VALIDATION
# ============================================================

def validate_configuration():

    required_directories = [
        DATA_DIR,
        LOG_DIR,
        MAP_DIR,
        CORS_DIR
    ]

    for directory in required_directories:

        if not directory.exists():

            raise FileNotFoundError(
                f"Required directory missing: {directory}"
            )

    return True


# ============================================================
# EXECUTION
# ============================================================

if __name__ == "__main__":

    validate_configuration()

    print("=" * 55)
    print("EARTHQUAKE PROJECT CONFIGURATION")
    print("=" * 55)

    print(f"Project directory: {BASE_DIR}")
    print(f"Data directory: {DATA_DIR}")
    print(f"Log directory: {LOG_DIR}")
    print(f"Map directory: {MAP_DIR}")
    print(f"CORS directory: {CORS_DIR}")

    print(f"India boundary: {INDIA_BOUNDARY_FILE}")

    print()
    print("Configuration validated successfully.")
