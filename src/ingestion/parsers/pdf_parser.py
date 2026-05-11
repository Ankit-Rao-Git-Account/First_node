from __future__ import annotations

import io
import logging
import os
import re
from pathlib import Path

from pypdf import PdfReader

from ..validators.input_validator import doc_parser_mode

logger = logging.getLogger(__name__)


def _clean_pdf_lines(reader: PdfReader) -> list[str]:
    parts: list[str] = []
    for page in reader.pages:
        text = (page.extract_text() or "").replace("\x00", "")
        parts.extend(line.strip() for line in text.splitlines() if line.strip())
    return parts


def _line_to_markdown(line: str) -> str:
    normalized = re.sub(r"\s+", " ", line).strip()
    if not normalized:
        return ""
    if re.match(r"^(section|chapter)\s+[a-z0-9ivx]+[:.-]?\s+", normalized, flags=re.IGNORECASE):
        return f"## {normalized}"
    if len(normalized) < 90 and normalized.isupper():
        return f"## {normalized.title()}"
    if re.match(r"^\d+[\.\)]\s+", normalized):
        return normalized
    if normalized.startswith(("-", "*", "\u2022")):
        return f"- {normalized.lstrip('-*\u2022 ').strip()}"
    if ":" in normalized and len(normalized) < 100 and normalized.count(":") == 1:
        return f"### {normalized}"
    return normalized


def extract_text_from_pdf(file_path: Path) -> str:
    reader = PdfReader(str(file_path))
    return "\n".join(_clean_pdf_lines(reader)).strip()


def _extract_markdown_from_pdf_unstructured(file_path: Path) -> str | None:
    try:
        from unstructured.partition.pdf import partition_pdf
    except Exception:
        return None

    elements = partition_pdf(filename=str(file_path))
    markdown_lines: list[str] = []
    for element in elements:
        text = str(getattr(element, "text", "") or "").strip()
        if not text:
            continue
        element_type = element.category if hasattr(element, "category") else ""
        lowered = str(element_type).lower()
        if "title" in lowered or "header" in lowered:
            markdown_lines.append(f"## {text}")
        elif "list" in lowered:
            markdown_lines.append(f"- {text}")
        else:
            markdown_lines.append(text)
    return "\n".join(markdown_lines).strip()


def _extract_markdown_from_pdf_llamaparse(file_path: Path) -> str | None:
    """
    Semantic PDF parsing via LlamaParse (LlamaIndex).

    Requirements:
    - env: LLAMAPARSE_API_KEY
    - pip: llama-parse (import: llama_parse)

    Returns markdown text when available, otherwise None (so we can fall back).
    """

    api_key = (os.environ.get("LLAMAPARSE_API_KEY") or "").strip()
    if not api_key:
        return None

    try:
        from llama_parse import LlamaParse  # type: ignore
    except Exception:
        logger.warning("LLAMAPARSE_API_KEY is set but llama_parse is not installed; falling back to local PDF parser.")
        return None

    try:
        parser = LlamaParse(api_key=api_key, result_type="markdown")
        docs = parser.load_data(str(file_path))
        chunks: list[str] = []
        for doc in docs or []:
            text = str(getattr(doc, "text", "") or "").strip()
            if text:
                chunks.append(text)
        rendered = "\n\n".join(chunks).strip()
        return rendered or None
    except Exception:
        logger.exception("LlamaParse failed for %s; falling back to local PDF parser.", file_path)
        return None


def extract_semantic_markdown_from_pdf(file_path: Path) -> str:
    """
    Strict semantic PDF parsing (Markdown output).

    This is used when we want to preserve tables and layout as much as possible.
    Raises if semantic parsing cannot run or returns empty output.
    """
    parsed = _extract_markdown_from_pdf_llamaparse(file_path)
    if parsed and parsed.strip():
        return parsed
    api_key = (os.environ.get("LLAMAPARSE_API_KEY") or "").strip()
    if not api_key:
        raise RuntimeError("LLAMAPARSE_API_KEY is not set (required for semantic PDF parsing).")
    raise RuntimeError("Semantic PDF parsing failed (LlamaParse returned empty output).")


def extract_markdown_from_pdf(file_path: Path) -> str:
    mode = doc_parser_mode()

    # Prefer semantic parsing when explicitly requested.
    if mode in {"llamaparse", "semantic"}:
        parsed = _extract_markdown_from_pdf_llamaparse(file_path)
        if parsed:
            return parsed

    if mode == "unstructured":
        parsed = _extract_markdown_from_pdf_unstructured(file_path)
        if parsed:
            return parsed
    reader = PdfReader(str(file_path))
    lines = [_line_to_markdown(line) for line in _clean_pdf_lines(reader)]
    return "\n".join(line for line in lines if line).strip()


def extract_pdf_from_bytes(content: bytes) -> str:
    reader = PdfReader(io.BytesIO(content))
    if doc_parser_mode() in {"structured", "unstructured"}:
        lines = [_line_to_markdown(line) for line in _clean_pdf_lines(reader)]
        return "\n".join(line for line in lines if line).strip()
    return "\n".join(_clean_pdf_lines(reader)).strip()
