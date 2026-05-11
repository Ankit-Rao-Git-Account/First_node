from __future__ import annotations

import io
import re
from pathlib import Path

from docx import Document
from docx.document import Document as DocxDocument
from docx.table import Table
from docx.text.paragraph import Paragraph
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P

from ..validators.input_validator import doc_parser_mode


def extract_text_from_docx(file_path: Path) -> str:
    document = Document(str(file_path))
    parts: list[str] = []
    for block in _iter_block_items(document):
        if isinstance(block, Paragraph):
            text = block.text.strip()
            if text:
                parts.append(text)
        elif isinstance(block, Table):
            for row in block.rows:
                cells = [_normalize_table_cell(cell.text) for cell in row.cells]
                cells = [cell for cell in cells if cell]
                if cells:
                    parts.append(" | ".join(cells))
    return "\n".join(parts)


def _iter_block_items(document: DocxDocument):
    parent = document.element.body
    for child in parent.iterchildren():
        if isinstance(child, CT_P):
            yield Paragraph(child, document)
        elif isinstance(child, CT_Tbl):
            yield Table(child, document)


def _paragraph_list_prefix(paragraph: Paragraph) -> str:
    style_name = (paragraph.style.name or "").lower()
    if "list number" in style_name:
        return "1. "
    if "list bullet" in style_name:
        depth_match = re.search(r"list bullet\s*(\d+)", style_name)
        depth = int(depth_match.group(1)) if depth_match else 1
        return f"{'  ' * max(0, depth - 1)}- "
    return ""


def _normalize_table_cell(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip())


def _table_to_markdown(table: Table) -> list[str]:
    rows: list[list[str]] = []
    for row in table.rows:
        cells = [_normalize_table_cell(cell.text) for cell in row.cells]
        if any(cells):
            rows.append(cells)

    if not rows:
        return []

    column_count = max(len(row) for row in rows)
    normalized_rows = [row + [""] * (column_count - len(row)) for row in rows]
    header = normalized_rows[0]
    separator = ["---"] * column_count
    markdown_lines = [
        f"| {' | '.join(header)} |",
        f"| {' | '.join(separator)} |",
    ]
    for row in normalized_rows[1:]:
        markdown_lines.append(f"| {' | '.join(row)} |")
    return markdown_lines


def docx_to_markdown(document: Document) -> str:
    lines: list[str] = []
    for block in _iter_block_items(document):
        if isinstance(block, Paragraph):
            text = block.text.strip()
            if not text:
                continue
            style_name = (block.style.name or "").lower()
            if style_name.startswith("heading"):
                level = 1
                match = re.search(r"heading\s*(\d+)", style_name)
                if match:
                    level = min(6, max(1, int(match.group(1))))
                lines.append(f"{'#' * level} {text}")
            else:
                prefix = _paragraph_list_prefix(block)
                lines.append(f"{prefix}{text}" if prefix else text)
            continue

        if isinstance(block, Table):
            table_lines = _table_to_markdown(block)
            if table_lines:
                if lines and lines[-1] != "":
                    lines.append("")
                lines.extend(table_lines)
                lines.append("")
    return "\n".join(lines).strip()


def extract_markdown_from_docx(file_path: Path) -> str:
    if doc_parser_mode() == "structured":
        document = Document(str(file_path))
        return docx_to_markdown(document)
    return extract_text_from_docx(file_path)


def extract_docx_from_bytes(content: bytes) -> str:
    document = Document(io.BytesIO(content))
    if doc_parser_mode() == "structured":
        return docx_to_markdown(document)
    return extract_text_from_docx_bytes(document)


def extract_text_from_docx_bytes(document: Document) -> str:
    parts: list[str] = []
    for block in _iter_block_items(document):
        if isinstance(block, Paragraph):
            text = block.text.strip()
            if text:
                parts.append(text)
        elif isinstance(block, Table):
            for row in block.rows:
                cells = [_normalize_table_cell(cell.text) for cell in row.cells]
                cells = [cell for cell in cells if cell]
                if cells:
                    parts.append(" | ".join(cells))
    return "\n".join(parts)
