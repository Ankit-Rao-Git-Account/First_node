from __future__ import annotations


def extract_text_from_bytes(content: bytes) -> str:
    return content.decode("utf-8")
