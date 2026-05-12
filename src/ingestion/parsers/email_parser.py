from __future__ import annotations

from email import policy
from email.parser import BytesParser
from pathlib import Path


def _message_to_text(message) -> str:
    parts = []
    subject = message.get("subject", "")
    from_value = message.get("from", "")
    to_value = message.get("to", "")
    if subject:
        parts.append(f"Subject: {subject}")
    if from_value:
        parts.append(f"From: {from_value}")
    if to_value:
        parts.append(f"To: {to_value}")

    if message.is_multipart():
        for part in message.walk():
            if part.get_content_type() == "text/plain":
                try:
                    content = part.get_content()
                except Exception:
                    content = ""
                if content:
                    parts.append(str(content).strip())
    else:
        try:
            content = message.get_content()
        except Exception:
            content = ""
        if content:
            parts.append(str(content).strip())

    return "\n\n".join(part for part in parts if part).strip()


def extract_text_from_eml(file_path: Path) -> str:
    with file_path.open("rb") as handle:
        message = BytesParser(policy=policy.default).parse(handle)
    return _message_to_text(message)


def extract_eml_from_bytes(content: bytes) -> str:
    message = BytesParser(policy=policy.default).parsebytes(content)
    return _message_to_text(message)
