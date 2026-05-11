from __future__ import annotations

from sqlalchemy import text

from .config import DATABASE_URL
from .db import Base, engine
from . import models  # noqa: F401


def init_database() -> None:
    Base.metadata.create_all(bind=engine)
    if DATABASE_URL.startswith("sqlite"):
        _ensure_sqlite_columns()


def _ensure_sqlite_columns() -> None:
    required_columns = {
        "projects": {
            "workflow_status": "ALTER TABLE projects ADD COLUMN workflow_status VARCHAR(64) NOT NULL DEFAULT 'draft'",
            "graph_state_json": "ALTER TABLE projects ADD COLUMN graph_state_json TEXT",
            "pending_review_type": "ALTER TABLE projects ADD COLUMN pending_review_type VARCHAR(64)",
            "pending_review_payload_json": "ALTER TABLE projects ADD COLUMN pending_review_payload_json TEXT",
            "tech_stack_json": "ALTER TABLE projects ADD COLUMN tech_stack_json TEXT",
        },
        "job_runs": {
            "workflow_stage": "ALTER TABLE job_runs ADD COLUMN workflow_stage VARCHAR(64)",
        }
    }

    with engine.begin() as connection:
        for table_name, column_map in required_columns.items():
            existing_rows = connection.execute(text(f"PRAGMA table_info({table_name})")).mappings().all()
            existing_columns = {row["name"] for row in existing_rows}
            for column_name, ddl in column_map.items():
                if column_name not in existing_columns:
                    connection.execute(text(ddl))
