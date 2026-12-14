from __future__ import annotations

import gzip
import logging
import time

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import requests

from config import DATA_DIR, TEC_PROVIDER


# Logging configuration
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
)

logger = logging.getLogger(__name__)


class TECDownloadError(Exception):
    """Custom exception for TEC download failures."""
    pass


class TECDownloader:

    def __init__(self):
        self.base_url = TEC_PROVIDER["base_url"].rstrip("/")
        self.timeout = TEC_PROVIDER["timeout_seconds"]
        self.max_retries = TEC_PROVIDER["max_retries"]

        # Ensure data directory exists
        DATA_DIR.mkdir(parents=True, exist_ok=True)

    def download_latest(self) -> Optional[Path]:
        """
        Download the latest available TEC map.

        Checks today and the previous two days.
        """

        for day_offset in range(10):

            candidate_date = (
                datetime.now(timezone.utc)
                - timedelta(days=day_offset)
            )

            result = self._download_for_date(candidate_date)

            if result is not None:
                return result

        logger.error("No TEC file found.")
        return None

    def _download_for_date(self, dt: datetime) -> Optional[Path]:
        """
        Download TEC data for a specific date.
        """

        year = dt.strftime("%Y")
        doy = dt.strftime("%j")

        filename = (
            f"COD0OPSFIN_{year}{doy}0000_01D_01H_GIM.INX.gz"
        )

        url = f"{self.base_url}/{year}/{doy}/{filename}"

        gz_path = DATA_DIR / filename

        logger.info("Downloading: %s", url)

        success = self._download_file(url, gz_path)

        if not success:
            return None

        return self._decompress(gz_path)

    def _download_file(self, url: str, output: Path) -> bool:
        """
        Download a file with retry handling.
        """

        for attempt in range(1, self.max_retries + 1):

            try:
                with requests.get(
                    url,
                    stream=True,
                    timeout=self.timeout,
                ) as response:

                    if response.status_code == 404:
                        logger.warning(
                            "File not found: %s",
                            url
                        )
                        return False

                    response.raise_for_status()

                    with open(output, "wb") as file:

                        for chunk in response.iter_content(
                            chunk_size=8192
                        ):
                            if chunk:
                                file.write(chunk)

                logger.info("Downloaded: %s", output)
                return True

            except requests.RequestException as error:

                logger.warning(
                    "Attempt %s/%s failed: %s",
                    attempt,
                    self.max_retries,
                    error,
                )

                # Remove incomplete download
                if output.exists():
                    output.unlink()

                if attempt < self.max_retries:
                    time.sleep(attempt * 2)

            except OSError as error:

                raise TECDownloadError(
                    f"Unable to write file: {output}"
                ) from error

        logger.error("Failed downloading: %s", url)
        return False

    def _decompress(self, filepath: Path) -> Path:
        """
        Decompress downloaded GZIP file.
        """

        output_path = filepath.with_suffix("")

        logger.info("Decompressing: %s", filepath)

        try:
            with gzip.open(filepath, "rb") as gz_file:
                with open(output_path, "wb") as output_file:
                    while True:
                        chunk = gz_file.read(8192)

                        if not chunk:
                            break

                        output_file.write(chunk)

            logger.info("Decompressed: %s", output_path)

            return output_path

        except (OSError, EOFError) as error:
            logger.error("Decompression failed: %s", error)

            if output_path.exists():
                output_path.unlink()

            raise TECDownloadError(
                f"Unable to decompress: {filepath}"
            ) from error