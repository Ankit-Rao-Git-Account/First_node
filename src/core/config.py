from __future__ import annotations

import os
from pathlib import Path


def load_dotenv(dotenv_path: str | Path = ".env") -> None:
    env_file = Path(dotenv_path)
    if not env_file.exists():
        return

    for raw_line in env_file.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_dotenv()

DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "sqlite:///data/requirement_studio.db",
)
REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
BROKER_URL = os.environ.get("CELERY_BROKER_URL", REDIS_URL)
RESULT_BACKEND = os.environ.get("CELERY_RESULT_BACKEND", REDIS_URL)
LOCAL_STORAGE_ROOT = Path(os.environ.get("LOCAL_STORAGE_ROOT", "storage"))
QDRANT_URL = os.environ.get("QDRANT_URL", "http://localhost:6333")
QDRANT_COLLECTION_BENCHMARKS = os.environ.get("QDRANT_COLLECTION_BENCHMARKS", "sales_benchmarks")

DEFAULT_MODEL_NAME = os.environ.get("MODEL_NAME", "gpt-5-mini")
MODEL_BY_TASK = {
    "triage": os.environ.get("TRIAGE_MODEL", "gpt-5-nano"),
    "discovery": os.environ.get("DISCOVERY_MODEL", "gpt-5-mini"),
    "extraction": os.environ.get("EXTRACTION_MODEL", "gpt-5-mini"),
    "architect": os.environ.get("ARCHITECT_MODEL", "gpt-5-mini"),
    "estimation": os.environ.get("ESTIMATION_MODEL", "gpt-5-mini"),
}


def resolve_model_name(task: str, explicit_model: str | None = None) -> str:
    if explicit_model and str(explicit_model).strip():
        return str(explicit_model).strip()
    return (MODEL_BY_TASK.get(task) or DEFAULT_MODEL_NAME or "gpt-5-mini").strip()
