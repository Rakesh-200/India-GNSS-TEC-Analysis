from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
import cartopy.crs as ccrs

from cartopy.mpl.path import shapely_to_path
from matplotlib.colors import Normalize
from matplotlib.patches import PathPatch

from pyproj import CRS, Transformer
from scipy.interpolate import RegularGridInterpolator

from shapely.geometry import Point, shape
from shapely.ops import transform, unary_union
from shapely.prepared import prep

from config import DATA_DIR
from downloader import TECDownloader
from parser import IONEXParser


# ============================================================
# CONFIGURATION
# ============================================================

BASE_DIR = Path(__file__).resolve().parent

DATA_DIR = Path(DATA_DIR).resolve()

MAP_DIR = BASE_DIR / "maps"

BOUNDARY_FILE = (
    BASE_DIR / "boundaries" / "india_states.geojson"
)

CORS_FILE = (
    BASE_DIR / "CORS Stations" / "soi_cors_stations.json"
)

# West, East, South, North
MAP_EXTENT = (67, 99, 5, 38)

MAP_RESOLUTION = 600

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

logger = logging.getLogger(__name__)


# ============================================================
# LOAD AND TRANSFORM INDIA BOUNDARIES
# ============================================================

def load_india_boundaries():

    if not BOUNDARY_FILE.is_file():
        raise FileNotFoundError(
            f"Boundary GeoJSON not found: {BOUNDARY_FILE}"
        )

    logger.info(
        "Loading India boundaries: %s",
        BOUNDARY_FILE
    )

    with BOUNDARY_FILE.open(
        encoding="utf-8-sig"
    ) as file:
        data = json.load(file)

    if data.get("type") != "FeatureCollection":
        raise ValueError(
            "Boundary file must be a GeoJSON FeatureCollection."
        )

    crs_info = data.get("crs")

    source_name = (
        (crs_info or {})
        .get("properties", {})
        .get("name")
        or "EPSG:4326"
    )

    source_crs = CRS.from_user_input(source_name)

    target_crs = CRS.from_epsg(4326)

    logger.info(
        "Transforming boundary CRS: %s -> EPSG:4326",
        source_crs.to_string()
    )

    transformer = Transformer.from_crs(
        source_crs,
        target_crs,
        always_xy=True
    )

    state_geometries = []

    for feature in data.get("features", []):

        geometry_data = feature.get("geometry")

        if not geometry_data:
            continue

        geometry = shape(geometry_data)

        if geometry.is_empty:
            continue

        if geometry.geom_type not in (
            "Polygon",
            "MultiPolygon"
        ):
            continue

        # Transform EPSG:7755 to WGS84
        geometry = transform(
            transformer.transform,
            geometry
        )

        if not geometry.is_valid:
            geometry = geometry.buffer(0)

        if geometry.is_empty:
            continue

        if geometry.geom_type in (
            "Polygon",
            "MultiPolygon"
        ):
            state_geometries.append(geometry)

    if not state_geometries:
        raise ValueError(
            "No usable state or UT polygons found."
        )

    india_geometry = unary_union(
        state_geometries
    )

    west, south, east, north = india_geometry.bounds

    logger.info(
        "Boundary coordinates: "
        "Longitude %.3f to %.3f | "
        "Latitude %.3f to %.3f",
        west,
        east,
        south,
        north
    )

    if not (
        60 <= west < east <= 105
        and 0 <= south < north <= 40
    ):
        raise ValueError(
            "Transformed boundaries are outside "
            "the expected India geographical region. "
            "Verify the source CRS."
        )

    logger.info(
        "Loaded %d state/UT polygon features.",
        len(state_geometries)
    )

    return india_geometry, state_geometries


# ============================================================
# LOAD SOI CORS STATIONS
# ============================================================

def load_cors_stations(india_geometry):

    if not CORS_FILE.is_file():

        logger.warning(
            "CORS station JSON not found: %s",
            CORS_FILE
        )

        return []

    with CORS_FILE.open(
        encoding="utf-8-sig"
    ) as file:
        records = json.load(file)

    if not isinstance(records, list):
        raise ValueError(
            "CORS station JSON must contain a list."
        )

    prepared_india = prep(india_geometry)

    seen_codes = set()

    valid_stations = []

    for station in records:

        if not isinstance(station, dict):
            continue

        try:

            code = str(
                station["code"]
            ).strip()

            latitude = float(
                station["latitude"]
            )

            longitude = float(
                station["longitude"]
            )

        except (
            KeyError,
            ValueError,
            TypeError
        ):
            continue

        if not code:
            continue

        if code in seen_codes:
            continue

        if not (
            np.isfinite(latitude)
            and np.isfinite(longitude)
        ):
            continue

        if not (
            MAP_EXTENT[0] <= longitude <= MAP_EXTENT[1]
            and MAP_EXTENT[2] <= latitude <= MAP_EXTENT[3]
        ):
            continue

        point = Point(
            longitude,
            latitude
        )

        if not prepared_india.covers(point):
            continue

        seen_codes.add(code)

        valid_stations.append(
            {
                "code": code,
                "latitude": latitude,
                "longitude": longitude
            }
        )

    logger.info(
        "Valid SOI CORS stations: %d",
        len(valid_stations)
    )

    return valid_stations


# ============================================================
# CALCULATE DAILY AVERAGE TEC
# ============================================================

def calculate_daily_average(df):

    required_columns = [
        "timestamp",
        "latitude",
        "longitude",
        "tec"
    ]

    missing_columns = set(
        required_columns
    ).difference(df.columns)

    if missing_columns:
        raise ValueError(
            f"Missing columns: {sorted(missing_columns)}"
        )

    df = df[required_columns].copy()

    df["timestamp"] = pd.to_datetime(
        df["timestamp"],
        errors="coerce",
        utc=True
    )

    for column in (
        "latitude",
        "longitude",
        "tec"
    ):

        df[column] = pd.to_numeric(
            df[column],
            errors="coerce"
        )

    df = df.replace(
        [np.inf, -np.inf],
        np.nan
    )

    df = df.dropna(
        subset=required_columns
    )

    if df.empty:
        raise ValueError(
            "No valid TEC measurements available."
        )

    target_date = df["timestamp"].min().date()

    # Exclude the next day's 00:00 UTC endpoint
    daily_data = df[
        df["timestamp"].dt.date == target_date
    ]

    hourly_count = daily_data[
        "timestamp"
    ].nunique()

    if hourly_count != 24:

        logger.warning(
            "Expected 24 hourly epochs, found %d.",
            hourly_count
        )

    daily_average = (
        daily_data.groupby(
            ["latitude", "longitude"],
            as_index=False
        )["tec"]
        .mean()
    )

    logger.info(
        "Observation date: %s",
        target_date
    )

    logger.info(
        "Hourly epochs: %d",
        hourly_count
    )

    logger.info(
        "TEC measurements: %d",
        len(daily_data)
    )

    return daily_average, target_date, hourly_count


# ============================================================
# INTERPOLATE TEC DATA
# ============================================================

def interpolate_tec(daily_average):

    grid = daily_average.pivot_table(
        index="latitude",
        columns="longitude",
        values="tec",
        aggfunc="mean"
    )

    grid = grid.sort_index()

    grid = grid.sort_index(axis=1)

    latitudes = grid.index.to_numpy(
        dtype=float
    )

    longitudes = grid.columns.to_numpy(
        dtype=float
    )

    values = grid.to_numpy(
        dtype=float
    )

    if (
        len(latitudes) < 2
        or len(longitudes) < 2
    ):
        raise ValueError(
            "Insufficient TEC grid coordinates."
        )

    interpolator = RegularGridInterpolator(
        (latitudes, longitudes),
        values,
        method="linear",
        bounds_error=False,
        fill_value=np.nan
    )

    fine_longitudes, fine_latitudes = np.meshgrid(
        np.linspace(
            MAP_EXTENT[0],
            MAP_EXTENT[1],
            MAP_RESOLUTION
        ),
        np.linspace(
            MAP_EXTENT[2],
            MAP_EXTENT[3],
            MAP_RESOLUTION
        )
    )

    points = np.column_stack(
        (
            fine_latitudes.ravel(),
            fine_longitudes.ravel()
        )
    )

    smooth_tec = interpolator(
        points
    ).reshape(
        fine_latitudes.shape
    )

    return (
        fine_longitudes,
        fine_latitudes,
        smooth_tec
    )


# ============================================================
# GENERATE INDIA TEC MAP
# ============================================================

def generate_india_tec_map(df):

    daily_average, target_date, hourly_count = (
        calculate_daily_average(df)
    )

    india_geometry, state_geometries = (
        load_india_boundaries()
    )

    cors_stations = load_cors_stations(
        india_geometry
    )

    lon_grid, lat_grid, tec_values = (
        interpolate_tec(daily_average)
    )

    valid_values = tec_values[
        np.isfinite(tec_values)
    ]

    if valid_values.size == 0:
        raise ValueError(
            "No valid TEC values available for plotting."
        )

    vmin = float(valid_values.min())

    vmax = float(valid_values.max())

    if vmin == vmax:
        vmax = vmin + 0.01

    fig = plt.figure(
        figsize=(11, 12),
        facecolor="white"
    )

    ax = fig.add_subplot(
        111,
        projection=ccrs.PlateCarree()
    )

    ax.set_extent(
        MAP_EXTENT,
        crs=ccrs.PlateCarree()
    )

    try:

        # ----------------------------------------------------
        # TEC HEATMAP
        # ----------------------------------------------------

        mesh = ax.pcolormesh(
            lon_grid,
            lat_grid,
            tec_values,
            cmap="turbo",
            norm=Normalize(
                vmin=vmin,
                vmax=vmax
            ),
            shading="auto",
            transform=ccrs.PlateCarree(),
            zorder=2
        )

        # ----------------------------------------------------
        # CLIP TEC TO INDIA
        # ----------------------------------------------------

        india_path = shapely_to_path(
            india_geometry
        )

        clip_patch = PathPatch(
            india_path,
            transform=(
                ccrs.PlateCarree()
                ._as_mpl_transform(ax)
            ),
            facecolor="none"
        )

        mesh.set_clip_path(
            clip_patch
        )

        # ----------------------------------------------------
        # STATE AND UT BOUNDARIES
        # ----------------------------------------------------

        ax.add_geometries(
            state_geometries,
            crs=ccrs.PlateCarree(),
            facecolor="none",
            edgecolor="#555555",
            linewidth=0.45,
            zorder=5
        )

        # ----------------------------------------------------
        # INDIA NATIONAL OUTLINE
        # ----------------------------------------------------

        ax.add_geometries(
            [india_geometry],
            crs=ccrs.PlateCarree(),
            facecolor="none",
            edgecolor="black",
            linewidth=1.6,
            zorder=6
        )

        # ----------------------------------------------------
        # SOI CORS STATION DOTS
        # ----------------------------------------------------

        if cors_stations:

            station_longitudes = [
                station["longitude"]
                for station in cors_stations
            ]

            station_latitudes = [
                station["latitude"]
                for station in cors_stations
            ]

            ax.scatter(
                station_longitudes,
                station_latitudes,
                s=17,
                color="#00E676",
                edgecolors="black",
                linewidths=0.4,
                alpha=0.95,
                transform=ccrs.PlateCarree(),
                zorder=10,
                label=(
                    f"SOI CORS Stations "
                    f"({len(cors_stations)})"
                )
            )

            ax.legend(
                loc="lower left",
                fontsize=9,
                facecolor="white",
                framealpha=0.95
            )

        # ----------------------------------------------------
        # LATITUDE AND LONGITUDE GRID
        # ----------------------------------------------------

        gridlines = ax.gridlines(
            draw_labels=True,
            linewidth=0.4,
            linestyle="--",
            alpha=0.35
        )

        gridlines.top_labels = False

        gridlines.right_labels = False

        # ----------------------------------------------------
        # MAP TITLE
        # ----------------------------------------------------

        formatted_date = target_date.strftime(
            "%d-%m-%Y"
        )

        ax.set_title(
            "INDIA | IONOSPHERIC TOTAL ELECTRON CONTENT\n"
            f"Observation Date: {formatted_date}\n"
            f"Daily Average TEC | {hourly_count} UTC Epochs",
            fontsize=13,
            fontweight="bold",
            pad=18
        )

        # ----------------------------------------------------
        # TEC COLORBAR
        # ----------------------------------------------------

        colorbar = fig.colorbar(
            mesh,
            ax=ax,
            orientation="horizontal",
            shrink=0.85,
            pad=0.07
        )

        colorbar.set_label(
            "Daily Average Total Electron Content (TECU)"
        )

        # ----------------------------------------------------
        # DATA SOURCE INFORMATION
        # ----------------------------------------------------

        fig.text(
            0.5,
            0.025,
            "TEC: NASA CDDIS IONEX | "
            "Boundaries: SOI/NWIC GeoJSON | "
            "Dots: SOI CORS station locations",
            ha="center",
            fontsize=8,
            color="#444444"
        )

        # ----------------------------------------------------
        # SAVE FINAL PNG
        # ----------------------------------------------------

        MAP_DIR.mkdir(
            parents=True,
            exist_ok=True
        )

        output_file = (
            MAP_DIR /
            f"India_TEC_{target_date:%Y-%m-%d}.png"
        )

        temporary_file = (
            MAP_DIR /
            "India_TEC_Temporary.png"
        )

        try:

            fig.savefig(
                temporary_file,
                dpi=300,
                bbox_inches="tight",
                facecolor="white"
            )

            temporary_file.replace(
                output_file
            )

        finally:

            temporary_file.unlink(
                missing_ok=True
            )

        logger.info(
            "India TEC map saved: %s",
            output_file
        )

        return output_file

    finally:

        plt.close(fig)


# ============================================================
# CLEANUP DOWNLOADED FILES
# ============================================================

def cleanup_temp_download(filepath):

    filepath = Path(filepath)

    gz_file = filepath.with_suffix(
        filepath.suffix + ".gz"
    )

    for temp_file in (
        filepath,
        gz_file
    ):

        try:

            temp_file.unlink(
                missing_ok=True
            )

        except OSError as error:

            logger.warning(
                "Could not remove %s: %s",
                temp_file,
                error
            )


# ============================================================
# CLEANUP OLD OUTPUTS
# ============================================================

def cleanup_after_success(current_map):

    current_map = Path(
        current_map
    ).resolve()

    if not current_map.is_file():

        raise FileNotFoundError(
            f"Generated map not found: {current_map}"
        )

    # Prevent accidental deletion of project directories
    protected_directories = {
        BASE_DIR.resolve(),
        BASE_DIR.parent.resolve(),
        MAP_DIR.resolve(),
        (BASE_DIR / "boundaries").resolve(),
        (BASE_DIR / "CORS Stations").resolve()
    }

    if DATA_DIR in protected_directories:

        raise ValueError(
            f"Unsafe DATA_DIR configuration: {DATA_DIR}"
        )

    # Remove temporary data directory
    if DATA_DIR.is_dir():

        shutil.rmtree(
            DATA_DIR
        )

        logger.info(
            "Temporary data directory removed."
        )

    # Remove previous PNG maps
    for old_map in MAP_DIR.glob("*.png"):

        if old_map.resolve() == current_map:
            continue

        try:

            old_map.unlink()

            logger.info(
                "Removed old map: %s",
                old_map.name
            )

        except OSError as error:

            logger.warning(
                "Could not remove %s: %s",
                old_map,
                error
            )


# ============================================================
# MAIN PROGRAM
# ============================================================

def main():

    print("\nStarting Nationwide India TEC Mapping...")

    # Use existing NASA downloader
    downloader = TECDownloader()

    tec_file = downloader.download_latest()

    if not tec_file:

        print(
            "No TEC data available. "
            "Existing maps have been preserved."
        )

        return

    tec_file = Path(tec_file)

    try:

        # Use existing IONEX parser
        parser = IONEXParser()

        tec_df = parser.parse(
            tec_file
        )

        if tec_df.empty:

            print(
                "No TEC measurements found."
            )

            return

        # Generate nationwide India TEC map
        output_file = generate_india_tec_map(
            tec_df
        )

        # Remove temporary data and older maps
        cleanup_after_success(
            output_file
        )

        print("\nProcessing completed successfully!")

        print(f"Final map: {output_file}")

        print(
            "India boundaries and CORS metadata preserved."
        )

    finally:

        cleanup_temp_download(
            tec_file
        )


# ============================================================
# PROGRAM ENTRY POINT
# ============================================================

if __name__ == "__main__":
    main()