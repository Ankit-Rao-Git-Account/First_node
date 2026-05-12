from __future__ import annotations

import json
from datetime import date, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Estimation, JobRun, Project, ProjectFile, Requirement, UserStory


def _json_default(value: Any) -> Any:
    """
    Make graph/workflow state resilient to non-JSON-native types.

    We persist graph state between Celery runs and for UI inspection. A few parts of the
    pipeline use Pydantic models; those must be stored as plain dicts to avoid crashing
    the analysis worker.
    """

    # Pydantic v2
    model_dump = getattr(value, "model_dump", None)
    if callable(model_dump):
        return model_dump()

    # Pydantic v1 (fallback)
    to_dict = getattr(value, "dict", None)
    if callable(to_dict):
        return to_dict()

    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, set):
        return list(value)
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")

    # As a last resort, store a string representation rather than failing the job.
    return str(value)


def _json_dumps(payload: Any) -> str:
    return json.dumps(payload, default=_json_default, ensure_ascii=False)


def create_project(db: Session, name: str, llm_provider: str | None = None, llm_model: str | None = None) -> Project:
    project = Project(
        name=name,
        llm_provider=llm_provider,
        llm_model=llm_model,
        status="pending",
        workflow_status="draft",
    )
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


def get_project(db: Session, project_id: int) -> Project | None:
    return db.get(Project, project_id)


def add_project_file(
    db: Session,
    project_id: int,
    filename: str,
    storage_path: str,
    mime_type: str | None,
    size_bytes: int | None,
) -> ProjectFile:
    file = ProjectFile(
        project_id=project_id,
        filename=filename,
        storage_path=storage_path,
        mime_type=mime_type,
        size_bytes=size_bytes,
    )
    db.add(file)
    db.commit()
    db.refresh(file)
    return file


def latest_project_file(db: Session, project_id: int) -> ProjectFile | None:
    stmt = (
        select(ProjectFile)
        .where(ProjectFile.project_id == project_id)
        .order_by(ProjectFile.id.desc())
        .limit(1)
    )
    return db.execute(stmt).scalar_one_or_none()


def list_project_files(db: Session, project_id: int) -> list[ProjectFile]:
    stmt = (
        select(ProjectFile)
        .where(ProjectFile.project_id == project_id)
        .order_by(ProjectFile.id.asc())
    )
    return list(db.execute(stmt).scalars().all())


def create_job(db: Session, project_id: int, job_type: str = "analysis", message: str | None = None) -> JobRun:
    project = db.get(Project, project_id)
    if project:
        project.status = "queued"
        project.workflow_status = "queued"
        db.add(project)
    job = JobRun(
        project_id=project_id,
        job_type=job_type,
        status="queued",
        workflow_stage="queued",
        progress_percent=0,
        message=message,
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def update_job(
    db: Session,
    job_id: int,
    *,
    task_id: str | None = None,
    status: str | None = None,
    workflow_stage: str | None = None,
    progress_percent: int | None = None,
    message: str | None = None,
) -> JobRun | None:
    job = db.get(JobRun, job_id)
    if not job:
        return None
    if task_id is not None:
        job.task_id = task_id
    if status is not None:
        job.status = status
    if workflow_stage is not None:
        job.workflow_stage = workflow_stage
    if progress_percent is not None:
        job.progress_percent = progress_percent
    if message is not None:
        job.message = message
    project = db.get(Project, job.project_id)
    if project and status is not None:
        if status == "queued":
            project.status = "queued"
            project.workflow_status = "queued"
        elif status == "running":
            project.status = "processing"
            project.workflow_status = "running"
        elif status == "awaiting_review":
            project.status = "awaiting_review"
            project.workflow_status = "awaiting_review"
        elif status == "completed":
            project.status = "completed"
            project.workflow_status = "completed"
        elif status == "failed":
            project.status = "failed"
            project.workflow_status = "failed"
        db.add(project)
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


def get_job(db: Session, job_id: int) -> JobRun | None:
    return db.get(JobRun, job_id)


def set_project_graph_state(
    db: Session,
    project_id: int,
    *,
    workflow_status: str | None = None,
    graph_state: dict[str, Any] | None = None,
    pending_review_type: str | None = None,
    pending_review_payload: dict[str, Any] | None = None,
    tech_stack: dict[str, Any] | None = None,
) -> Project | None:
    project = db.get(Project, project_id)
    if not project:
        return None

    if workflow_status is not None:
        project.workflow_status = workflow_status
    if graph_state is not None:
        project.graph_state_json = _json_dumps(graph_state)
    if pending_review_type is not None:
        project.pending_review_type = pending_review_type
    if pending_review_payload is not None:
        project.pending_review_payload_json = _json_dumps(pending_review_payload)
    if tech_stack is not None:
        project.tech_stack_json = _json_dumps(tech_stack)

    db.add(project)
    db.commit()
    db.refresh(project)
    return project


def clear_project_review_state(db: Session, project_id: int) -> Project | None:
    project = db.get(Project, project_id)
    if not project:
        return None
    project.pending_review_type = None
    project.pending_review_payload_json = None
    db.add(project)
    db.commit()
    db.refresh(project)
    return project


def project_graph_state(project: Project) -> dict[str, Any]:
    if not project.graph_state_json:
        return {}
    try:
        return json.loads(project.graph_state_json)
    except json.JSONDecodeError:
        return {}


def persist_analysis_result(db: Session, project_id: int, analysis: dict[str, Any]) -> Project | None:
    project = db.get(Project, project_id)
    if not project:
        return None

    project.status = "completed"
    project.workflow_status = "completed"
    project.source_type = analysis.get("input", {}).get("sourceType", project.source_type)
    project.latest_payload_json = _json_dumps(analysis)
    project.graph_state_json = _json_dumps(analysis.get("graphState", {}))
    project.pending_review_type = None
    project.pending_review_payload_json = None
    if analysis.get("recommendedTechStack"):
        project.tech_stack_json = _json_dumps(analysis["recommendedTechStack"])
    db.add(project)

    db.query(Requirement).filter(Requirement.project_id == project_id).delete()
    db.query(UserStory).filter(UserStory.project_id == project_id).delete()
    db.query(Estimation).filter(Estimation.project_id == project_id).delete()

    for item in analysis.get("requirements", []):
        db.add(
            Requirement(
                project_id=project_id,
                external_id=item.get("id", ""),
                statement=item.get("statement", ""),
                requirement_type=item.get("type", ""),
                category=item.get("category", ""),
                module=item.get("module", ""),
            )
        )

    for item in analysis.get("userStories", []):
        db.add(
            UserStory(
                project_id=project_id,
                external_id=item.get("id", ""),
                requirement_external_id=item.get("requirementId", ""),
                title=item.get("title", ""),
                story=item.get("story", ""),
                acceptance_criteria_json=_json_dumps(item.get("acceptanceCriteria", [])),
            )
        )

    for item in analysis.get("moduleEstimates", []):
        db.add(
            Estimation(
                project_id=project_id,
                module=item.get("module", ""),
                story_points=item.get("storyPoints", 0),
                hours=item.get("hours", 0),
                person_weeks=item.get("personWeeks", 0),
            )
        )

    db.commit()
    db.refresh(project)
    return project
