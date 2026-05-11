from __future__ import annotations

import os


SUPPORTED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx", ".eml"}
DOC_PARSER_ENV = "DOC_PARSER"


def validate_extension(suffix: str) -> str:
    if suffix not in SUPPORTED_EXTENSIONS:
        raise ValueError(f"Unsupported file type: {suffix or 'unknown'}")
    return suffix


def doc_parser_mode() -> str:
    return (os.environ.get(DOC_PARSER_ENV, "basic") or "basic").strip().lower()
