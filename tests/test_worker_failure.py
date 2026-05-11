from __future__ import annotations

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.core.db import Base
from src.core.models import JobRun, Project, ProjectFile
from src.worker.tasks import execute_analysis_task


@pytest.fixture()
def worker_db(tmp_path, monkeypatch):
    database_path = tmp_path / "worker-failure.db"
    engine = create_engine(
        f"sqlite:///{database_path}",
        future=True,
        connect_args={"check_same_thread": False},
    )
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(bind=engine)

    monkeypatch.setattr("src.core.db.SessionLocal", SessionLocal)
    monkeypatch.setattr("src.worker.tasks.session_scope", lambda: _session_scope(SessionLocal))

    return SessionLocal


class _session_scope:
    def __init__(self, session_factory):
        self.session_factory = session_factory
        self.db = None

    def __enter__(self):
        self.db = self.session_factory()
        return self.db

    def __exit__(self, exc_type, exc, tb):
        if exc:
            self.db.rollback()
        else:
            self.db.commit()
        self.db.close()
        return False


def test_worker_failure_persists_failed_state(worker_db, monkeypatch):
    with worker_db() as db:
        project = Project(
            name="Failure Project",
            status="queued",
            workflow_status="queued",
            llm_provider="openai",
            llm_model="test-model",
        )
        db.add(project)
        db.commit()
        db.refresh(project)

        project_file = ProjectFile(
            project_id=project.id,
            filename="failure.txt",
            storage_path="failure.txt",
            mime_type="text/plain",
            size_bytes=12,
        )
        db.add(project_file)
        db.commit()

        job = JobRun(
            project_id=project.id,
            task_id=None,
            job_type="analysis",
            status="queued",
            workflow_stage="queued",
            progress_percent=0,
            message="Queued for analysis",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        project_id = project.id
        job_id = job.id

    monkeypatch.setattr(
        "src.worker.tasks.run_graph",
        lambda _state: (_ for _ in ()).throw(RuntimeError("Invalid LLM payload shape")),
    )

    with pytest.raises(RuntimeError, match="Invalid LLM payload shape"):
        execute_analysis_task(
            request_id="worker-failure-task",
            retries=0,
            max_retries=2,
            retry_callback=lambda **_kwargs: RuntimeError("retry should not happen"),
            project_id=project_id,
            job_id=job_id,
            llm_provider="openai",
            llm_model="test-model",
        )

    with worker_db() as db:
        project = db.get(Project, project_id)
        job = db.get(JobRun, job_id)
        assert project is not None
        assert job is not None
        assert project.status == "failed"
        assert project.workflow_status == "failed"
        assert job.status == "failed"
        assert job.workflow_stage == "failed"
        assert job.progress_percent == 100
        assert "Invalid LLM payload shape" in (job.message or "")
        assert project.graph_state_json is not None
        graph_state = json.loads(project.graph_state_json)
        assert graph_state["workflow_status"] == "failed"
        assert "Invalid LLM payload shape" in graph_state["error"]


def test_worker_transient_failure_schedules_retry(worker_db, monkeypatch):
    with worker_db() as db:
        project = Project(
            name="Retry Project",
            status="queued",
            workflow_status="queued",
            llm_provider="openai",
            llm_model="test-model",
        )
        db.add(project)
        db.commit()
        db.refresh(project)

        project_file = ProjectFile(
            project_id=project.id,
            filename="retry.txt",
            storage_path="retry.txt",
            mime_type="text/plain",
            size_bytes=12,
        )
        db.add(project_file)
        db.commit()

        job = JobRun(
            project_id=project.id,
            task_id=None,
            job_type="analysis",
            status="queued",
            workflow_stage="queued",
            progress_percent=0,
            message="Queued for analysis",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        project_id = project.id
        job_id = job.id

    monkeypatch.setattr(
        "src.worker.tasks.run_graph",
        lambda _state: (_ for _ in ()).throw(TimeoutError("Timed out calling OpenAI")),
    )

    with pytest.raises(RuntimeError, match="retry requested"):
        execute_analysis_task(
            request_id="worker-failure-task",
            retries=0,
            max_retries=2,
            retry_callback=lambda *, exc, countdown: (_ for _ in ()).throw(
                RuntimeError(f"retry requested: {exc} in {countdown}s")
            ),
            project_id=project_id,
            job_id=job_id,
            llm_provider="openai",
            llm_model="test-model",
        )

    with worker_db() as db:
        project = db.get(Project, project_id)
        job = db.get(JobRun, job_id)
        assert project is not None
        assert job is not None
        assert project.status == "queued"
        assert project.workflow_status == "queued"
        assert job.status == "queued"
        assert job.workflow_stage == "retry_scheduled"
        assert job.progress_percent == 95
        assert "retrying" in (job.message or "").lower()
