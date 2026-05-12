from __future__ import annotations

import io
from datetime import date, datetime, time
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.workbook.workbook import Workbook


def _cell_to_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.strftime("%H:%M")
    text = str(value).replace("\r", "\n").strip()
    return " ".join(text.split())


def _escape_markdown_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", "<br>")


def _sheet_to_markdown(workbook: Workbook) -> str:
    sections: list[str] = []

    for sheet in workbook.worksheets:
        rows: list[list[str]] = []
        max_cols = 0
        for raw_row in sheet.iter_rows(values_only=True):
            row = [_cell_to_text(value) for value in raw_row]
            while row and not row[-1]:
                row.pop()
            if not any(row):
                continue
            max_cols = max(max_cols, len(row))
            rows.append(row)

        sections.append(f"# Sheet: {sheet.title}")
        if not rows:
            sections.append("_No readable cell values found._")
            continue

        normalized_rows = [row + [""] * (max_cols - len(row)) for row in rows]
        header = normalized_rows[0]
        sections.append("| " + " | ".join(_escape_markdown_cell(cell) or f"Column {idx + 1}" for idx, cell in enumerate(header)) + " |")
        sections.append("| " + " | ".join("---" for _ in range(max_cols)) + " |")

        for row in normalized_rows[1:]:
            sections.append("| " + " | ".join(_escape_markdown_cell(cell) for cell in row) + " |")

    return "\n".join(sections).strip()


def extract_markdown_from_xlsx(file_path: Path) -> str:
    workbook = load_workbook(filename=str(file_path), read_only=True, data_only=False)
    try:
        return _sheet_to_markdown(workbook)
    finally:
        workbook.close()


def extract_xlsx_from_bytes(content: bytes) -> str:
    workbook = load_workbook(filename=io.BytesIO(content), read_only=True, data_only=False)
    try:
        return _sheet_to_markdown(workbook)
    finally:
        workbook.close()
