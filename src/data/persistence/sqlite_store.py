from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


DB_PATH = Path("data") / "analyses.db"


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(DB_PATH)
    connection.row_factory = sqlite3.Row
    return connection


def init_db() -> None:
    with _connect() as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS analyses (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                title TEXT NOT NULL,
                source TEXT NOT NULL,
                source_type TEXT NOT NULL,
                provider TEXT NOT NULL,
                model TEXT,
                confidence_score INTEGER,
                total_requirements INTEGER NOT NULL,
                total_estimated_hours REAL NOT NULL,
                created_at TEXT NOT NULL,
                payload_json TEXT NOT NULL
            )
            """
        )
        connection.commit()


def save_analysis(analysis: dict[str, Any]) -> int:
    summary = analysis.get("scopeSummary", {})
    llm_notes = analysis.get("llmNotes", {})
    input_doc = analysis.get("input", {})
    created_at = datetime.now(timezone.utc).isoformat()

    with _connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO analyses (
                title,
                source,
                source_type,
                provider,
                model,
                confidence_score,
                total_requirements,
                total_estimated_hours,
                created_at,
                payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                input_doc.get("title", "untitled"),
                input_doc.get("source", "unknown"),
                input_doc.get("sourceType", ".txt"),
                analysis.get("analysisProvider", "heuristic"),
                llm_notes.get("model", ""),
                summary.get("confidenceScore"),
                summary.get("totalRequirements", 0),
                summary.get("totalEstimatedHours", 0),
                created_at,
                json.dumps(analysis),
            ),
        )
        connection.commit()
        return int(cursor.lastrowid)


def list_analyses(limit: int = 25) -> list[dict[str, Any]]:
    with _connect() as connection:
        rows = connection.execute(
            """
            SELECT id, title, source, source_type, provider, model, confidence_score,
                   total_requirements, total_estimated_hours, created_at
            FROM analyses
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_analysis(analysis_id: int) -> dict[str, Any] | None:
    with _connect() as connection:
        row = connection.execute("SELECT payload_json FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
    if not row:
        return None
    return json.loads(row["payload_json"])
