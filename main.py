from pathlib import Path

from downloader import TECDownloader
from parser import IONEXParser


def cleanup_temp_files(filepath: Path):
    """
    Remove temporary IONEX and GZIP files.
    """

    filepath = Path(filepath)

    gz_file = filepath.with_suffix(filepath.suffix + ".gz")

    for temp_file in (filepath, gz_file):
        try:
            if temp_file.exists():
                temp_file.unlink()
                print(f"Removed temporary file: {temp_file.name}")

        except OSError as error:
            print(f"Cleanup warning: {error}")


def build_csv_filename(df):
    """
    Build CSV filename from first TEC timestamp.
    """

    timestamp = str(df["timestamp"].iloc[0])

    safe_timestamp = (
        timestamp
        .replace(":", "-")
        .replace(" ", "_")
    )

    return f"{safe_timestamp}.csv"


def main():

    downloader = TECDownloader()

    tec_file = downloader.download_latest()

    if not tec_file:
        print("No TEC data available.")
        return

    tec_file = Path(tec_file)

    try:
        parser = IONEXParser()

        tec_df = parser.parse(tec_file)

        if tec_df.empty:
            print("Parsed dataframe is empty.")
            return

        csv_filename = build_csv_filename(tec_df)

        csv_path = tec_file.parent / csv_filename

        # Save final CSV
        tec_df.to_csv(csv_path, index=False)

        print("\nCSV saved successfully:")
        print(csv_path)

        print("\nTotal TEC records:", len(tec_df))

        print("\nSample data:")
        print(tec_df.head())

    finally:
        # Remove temporary files even if parsing fails
        cleanup_temp_files(tec_file)

        print("\nTemporary file cleanup completed.")


if __name__ == "__main__":
    main()