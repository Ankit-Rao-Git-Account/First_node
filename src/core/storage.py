from __future__ import annotations

from pathlib import Path

from .config import LOCAL_STORAGE_ROOT


def ensure_project_dir(project_id: int) -> Path:
    path = LOCAL_STORAGE_ROOT / "projects" / str(project_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_project_file(project_id: int, filename: str, content: bytes) -> Path:
    project_dir = ensure_project_dir(project_id)
    destination = project_dir / filename
    destination.write_bytes(content)
    return destination
