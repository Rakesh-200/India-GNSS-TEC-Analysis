from __future__ import annotations

import re
from pathlib import Path
from typing import List

import numpy as np
import pandas as pd


class IONEXParser:
    """
    Parse IONEX TEC maps into a pandas DataFrame.
    """

    def parse(self, filepath: Path) -> pd.DataFrame:

        filepath = Path(filepath)

        rows: List[dict] = []

        # Read IONEX file
        with open(
            filepath,
            "r",
            encoding="utf-8",
            errors="ignore"
        ) as file:
            lines = file.readlines()

        current_lat = None
        current_timestamp = None

        lon_start = None
        lon_step = None
        lon_end = None

        exponent = -1
        in_map = False
        remaining_values = 0
        longitude_index = 0

        # Read exponent from IONEX header
        for line in lines:
            if "END OF HEADER" in line:
                break

            if "EXPONENT" in line:
                values = self._extract_int_values(line[:60])

                if values:
                    exponent = values[0]

        scale_factor = 10 ** exponent

        # Parse TEC maps
        for line in lines:

            if "START OF TEC MAP" in line:
                in_map = True
                current_lat = None
                remaining_values = 0
                continue

            if "END OF TEC MAP" in line:
                in_map = False
                current_lat = None
                remaining_values = 0
                continue

            if not in_map:
                continue

            # Extract timestamp
            if "EPOCH OF CURRENT MAP" in line:

                current_timestamp = self._extract_epoch(line)
                continue

            # Extract latitude and longitude information
            if "LAT/LON1/LON2/DLON/H" in line:

                values = self._extract_float_values(line[:60])

                if len(values) < 4:
                    continue

                current_lat = values[0]
                lon_start = values[1]
                lon_end = values[2]
                lon_step = values[3]

                longitude_index = 0

                if lon_step == 0:
                    remaining_values = 0
                    continue

                remaining_values = (
                    int(round((lon_end - lon_start) / lon_step)) + 1
                )

                if remaining_values <= 0:
                    remaining_values = 0

                continue

            # Extract TEC values
            if (
                current_lat is not None
                and current_timestamp is not None
                and remaining_values > 0
            ):

                tec_values = self._extract_int_values(line[:60])

                for tec in tec_values:

                    if remaining_values <= 0:
                        break

                    longitude = (
                        lon_start + longitude_index * lon_step
                    )

                    longitude_index += 1
                    remaining_values -= 1

                    # 9999 represents missing data in IONEX
                    if tec == 9999:
                        continue

                    rows.append(
                        {
                            "timestamp": current_timestamp,
                            "latitude": round(float(current_lat), 2),
                            "longitude": round(float(longitude), 2),
                            "tec": round(
                                float(tec * scale_factor), 2
                            ),
                        }
                    )

        return pd.DataFrame(
            rows,
            columns=[
                "timestamp",
                "latitude",
                "longitude",
                "tec",
            ],
        )

    @staticmethod
    def _extract_float_values(line: str):
        """
        Extract floating-point values from a line.
        """

        matches = re.findall(
            r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[Ee][-+]?\d+)?",
            line,
        )

        return [float(value) for value in matches]

    @staticmethod
    def _extract_int_values(line: str):
        """
        Extract integer values from a line.
        """

        matches = re.findall(r"[-+]?\d+", line)

        return [int(value) for value in matches]

    @staticmethod
    def _extract_epoch(line: str):
        """
        Extract timestamp from IONEX epoch.
        """

        numbers = re.findall(r"\d+", line[:60])

        if len(numbers) < 6:
            return None

        year, month, day, hour, minute, second = map(
            int, numbers[:6]
        )

        try:
            timestamp = pd.Timestamp(
                year=year,
                month=month,
                day=day,
                hour=hour,
                minute=minute,
                second=second,
            )

            return timestamp.strftime("%Y-%m-%d %H:%M:%S")

        except ValueError:
            return None