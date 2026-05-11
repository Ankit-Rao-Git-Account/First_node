from __future__ import annotations

from pathlib import Path


def round_value(value: float, precision: int = 0) -> float:
    return round(value, precision)


def strip_extension(file_name: str) -> str:
    return Path(file_name).stem
