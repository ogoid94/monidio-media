"""Reading CSV files people upload."""

from __future__ import annotations

import csv
from typing import TextIO


def open_csv_reader(file: TextIO) -> csv.DictReader[str]:
    """Return a reader for commas, semicolons or tabs.

    Excel writes semicolons in countries with a decimal comma.
    """
    header = file.readline()
    file.seek(0)
    return csv.DictReader(file, delimiter=max(",;\t", key=header.count))
