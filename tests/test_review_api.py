from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from src.api.routes.jobs import router as jobs_router
from src.api.routes.projects import router as projects_router
from src.core.db import Base, get_db
from src.core.models import JobRun, Project


class _FakeTaskResult:
    def __init__(self, task_id: str = "fake-task-id") -> None:
        self.id = task_id


def _build_client(tmp_path, monkeypatch):
    database_path = tmp_path / "review-api.db"
    engine = create_engine(
        f"sqlite:///{database_path}",
        future=True,
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(bind=engine)

    app = FastAPI()
    app.include_router(projects_router)
    app.include_router(jobs_router)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    monkeypatch.setattr(
        "src.api.routes.projects.analyze_project_task.delay",
        lambda **_kwargs: _FakeTaskResult(),
    )

    return TestClient(app), TestingSessionLocal


def test_submit_discovery_review_queues_resume_job(tmp_path, monkeypatch):
    client, SessionLocal = _build_client(tmp_path, monkeypatch)

    with SessionLocal() as db:
        project = Project(
            name="Discovery Project",
            status="awaiting_review",
            workflow_status="awaiting_discovery_answers",
            pending_review_type="discovery",
            pending_review_payload_json=json.dumps(
                {
                    "questions": [
                        {
                            "id": "q1",
                            "question": "What authentication mode is required?",
                            "options": ["Email/password", "SSO"],
                        }
                    ]
                }
            ),
            llm_provider="openai",
            llm_model="test-model",
        )
        db.add(project)
        db.commit()
        db.refresh(project)
        project_id = project.id

    response = client.post(
        f"/api/projects/{project_id}/review/discovery",
        json={
            "answers": [
                {
                    "id": "q1",
                    "question": "What authentication mode is required?",
                    "answer": "Email/password",
                }
            ]
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["project_id"] == project_id
    assert payload["status"] == "queued"
    assert payload["task_id"] == "fake-task-id"

    with SessionLocal() as db:
        project = db.get(Project, project_id)
        assert project is not None
        assert project.status == "queued"
        assert project.workflow_status == "queued"
        job = db.query(JobRun).filter(JobRun.project_id == project_id).order_by(JobRun.id.desc()).first()
        assert job is not None
        assert job.workflow_stage == "awaiting_discovery_resume"
        assert job.progress_percent == 5


def test_submit_requirements_review_queues_resume_job(tmp_path, monkeypatch):
    client, SessionLocal = _build_client(tmp_path, monkeypatch)

    with SessionLocal() as db:
        project = Project(
            name="Requirements Project",
            status="awaiting_review",
            workflow_status="awaiting_requirements_approval",
            pending_review_type="requirements",
            pending_review_payload_json=json.dumps(
                {
                    "requirements": [
                        {
                            "id": "REQ-001",
                            "statement": "The platform must support email/password login.",
                            "type": "functional",
                            "category": "core-platform",
                            "module": "Core Platform",
                        }
                    ],
                    "userStories": [
                        {
                            "id": "US-001",
                            "requirementId": "REQ-001",
                            "title": "The platform must support email/password login.",
                            "story": "As a user, I want login so that I can access the platform.",
                            "acceptanceCriteria": ["Login works"],
                        }
                    ],
                }
            ),
            llm_provider="openai",
            llm_model="test-model",
        )
        db.add(project)
        db.commit()
        db.refresh(project)
        project_id = project.id

    response = client.post(
        f"/api/projects/{project_id}/review/requirements",
        json={
            "requirements": [
                {
                    "id": "REQ-001",
                    "statement": "The platform must support email/password login and password reset.",
                    "type": "functional",
                    "category": "core-platform",
                    "module": "Core Platform",
                }
            ],
            "user_stories": [
                {
                    "id": "US-001",
                    "requirementId": "REQ-001",
                    "title": "The platform must support email/password login and password reset.",
                    "story": "As a user, I want login so that I can access the platform.",
                    "acceptanceCriteria": ["Login works"],
                }
            ],
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["project_id"] == project_id
    assert payload["status"] == "queued"
    assert payload["task_id"] == "fake-task-id"

    with SessionLocal() as db:
        job = db.query(JobRun).filter(JobRun.project_id == project_id).order_by(JobRun.id.desc()).first()
        assert job is not None
        assert job.workflow_stage == "awaiting_requirements_resume"
        assert job.progress_percent == 5


def test_results_endpoint_returns_pending_review_payload(tmp_path, monkeypatch):
    client, SessionLocal = _build_client(tmp_path, monkeypatch)

    with SessionLocal() as db:
        project = Project(
            name="Paused Project",
            status="awaiting_review",
            workflow_status="awaiting_discovery_answers",
            pending_review_type="discovery",
            pending_review_payload_json=json.dumps(
                {
                    "questions": [
                        {
                            "id": "q1",
                            "question": "What authentication mode is required?",
                            "options": ["Email/password", "SSO"],
                        }
                    ]
                }
            ),
            graph_state_json=json.dumps({"workflow_status": "awaiting_discovery_answers"}),
        )
        db.add(project)
        db.commit()
        db.refresh(project)
        project_id = project.id

    response = client.get(f"/api/projects/{project_id}/results")

    assert response.status_code == 200
    payload = response.json()
    assert payload["pendingReviewType"] == "discovery"
    assert payload["pendingReview"]["questions"][0]["id"] == "q1"
    assert payload["workflowStatus"] == "awaiting_discovery_answers"


def test_job_endpoint_returns_workflow_stage(tmp_path, monkeypatch):
    client, SessionLocal = _build_client(tmp_path, monkeypatch)

    with SessionLocal() as db:
        project = Project(
            name="Job Project",
            status="processing",
            workflow_status="triage_pending",
        )
        db.add(project)
        db.commit()
        db.refresh(project)

        job = JobRun(
            project_id=project.id,
            task_id="job-task-1",
            job_type="analysis",
            status="running",
            workflow_stage="triage_pending",
            progress_percent=25,
            message="Scoring ambiguity and scope completeness",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        job_id = job.id

    response = client.get(f"/api/jobs/{job_id}")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "running"
    assert payload["workflow_stage"] == "triage_pending"
    assert payload["progress_percent"] == 25
