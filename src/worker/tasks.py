from __future__ import annotations

import urllib.error

from ..core.db import session_scope
from ..core.services.project_service import (
    clear_project_review_state,
    get_project,
    list_project_files,
    project_graph_state,
    persist_analysis_result,
    set_project_graph_state,
    update_job,
)
from .celery_app import celery_app
from .graph import run_graph


STAGE_PROGRESS = {
    "queued": (5, "queued", "Queued in Celery"),
    "parse_document": (12, "parse_document", "Reading uploaded document"),
    "triage_pending": (25, "triage_pending", "Scoring ambiguity and scope completeness"),
    "awaiting_discovery_answers": (45, "awaiting_discovery_answers", "Awaiting discovery answers"),
    "discovery_answered": (52, "discovery_answered", "Discovery answers received"),
    "awaiting_requirements_approval": (68, "awaiting_requirements_approval", "Awaiting requirements approval"),
    "requirements_approved": (78, "requirements_approved", "Requirements approved"),
    "awaiting_tech_stack": (82, "awaiting_tech_stack", "Awaiting tech stack selection"),
    "tech_stack_selected": (84, "tech_stack_selected", "Tech stack selected"),
    "architecture_defined": (88, "architecture_defined", "Selecting architecture"),
    "completed": (100, "completed", "Analysis complete"),
    "failed": (100, "failed", "Analysis failed"),
    "retry_scheduled": (95, "retry_scheduled", "Retry scheduled after transient failure"),
}


def _job_update_for_stage(stage: str) -> tuple[int, str, str]:
    return STAGE_PROGRESS.get(stage, (40, stage, stage.replace("_", " ").title()))


def _resume_stage_for_review(review_type: str | None) -> str:
    return {
        "discovery": "discovery_answered",
        "requirements": "requirements_approved",
        "tech_stack": "tech_stack_selected",
    }.get(review_type or "", "triage_pending")


def _is_transient_failure(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, ConnectionError, urllib.error.URLError)):
        return True

    message = str(exc).lower()
    transient_signals = [
        "connection error",
        "timeout",
        "timed out",
        "temporarily unavailable",
        "connection reset",
        "connection aborted",
        "connection refused",
        "network error",
        "http 429",
        "http 500",
        "http 502",
        "http 503",
        "http 504",
    ]
    return any(signal in message for signal in transient_signals)


@celery_app.task(bind=True, name="projects.analyze", max_retries=2, default_retry_delay=15)
def analyze_project_task(
    self,
    project_id: int,
    job_id: int,
    llm_provider: str | None = None,
    llm_model: str | None = None,
    debug_trace: bool = False,
    review_type: str | None = None,
    review_payload: dict | None = None,
    project_context: dict | None = None,
) -> dict:
    return execute_analysis_task(
        request_id=self.request.id,
        retries=self.request.retries,
        max_retries=self.max_retries,
        retry_callback=self.retry,
        project_id=project_id,
        job_id=job_id,
        llm_provider=llm_provider,
        llm_model=llm_model,
        debug_trace=debug_trace,
        review_type=review_type,
        review_payload=review_payload,
        project_context=project_context,
    )


def execute_analysis_task(
    *,
    request_id: str,
    retries: int,
    max_retries: int,
    retry_callback,
    project_id: int,
    job_id: int,
    llm_provider: str | None = None,
    llm_model: str | None = None,
    debug_trace: bool = False,
    review_type: str | None = None,
    review_payload: dict | None = None,
    project_context: dict | None = None,
) -> dict:
    state: dict = {}
    try:
        with session_scope() as db:
            initial_stage = "parse_document" if not review_type else _resume_stage_for_review(review_type)
            progress, workflow_stage, message = _job_update_for_stage(initial_stage)
            update_job(
                db,
                job_id,
                task_id=request_id,
                status="running",
                workflow_stage=workflow_stage,
                progress_percent=progress,
                message=message,
            )
            project = get_project(db, project_id)
            project_files = list_project_files(db, project_id) if project else []
            project_file = project_files[-1] if project_files else None
            if not project or not project_files:
                update_job(
                    db,
                    job_id,
                    status="failed",
                    workflow_stage="failed",
                    progress_percent=100,
                    message="Project or file missing",
                )
                raise ValueError("Project or file missing")

            state = project_graph_state(project)
            state.update(
                {
                    "project_id": project_id,
                    "job_id": job_id,
                    "storage_path": project_file.storage_path if project_file else "",
                    "storage_paths": [item.storage_path for item in project_files],
                    "source_files": [
                        {
                            "filename": item.filename,
                            "storage_path": item.storage_path,
                            "mime_type": item.mime_type,
                            "size_bytes": item.size_bytes,
                        }
                        for item in project_files
                    ],
                    "llm_provider": llm_provider or project.llm_provider,
                    "llm_model": llm_model or project.llm_model,
                    "debug_trace": bool(debug_trace),
                    "project_context": project_context or state.get("project_context", {}) or {},
                    "project_type": (project_context or {}).get("project_type") or state.get("project_type"),
                    "project_current_status": (project_context or {}).get("project_current_status") or state.get("project_current_status"),
                    "review_type": review_type,
                    "review_payload": review_payload or {},
                }
            )

            if review_type == "discovery":
                state["question_answers"] = (review_payload or {}).get("answers", [])
            elif review_type == "requirements":
                clear_project_review_state(db, project_id)
            elif review_type == "tech_stack":
                clear_project_review_state(db, project_id)

            running_stage = _resume_stage_for_review(review_type)
            progress, workflow_stage, message = _job_update_for_stage(running_stage)
            update_job(
                db,
                job_id,
                status="running",
                workflow_stage=workflow_stage,
                progress_percent=progress,
                message=message,
            )
            set_project_graph_state(db, project_id, workflow_status="running", graph_state=state)

        result = run_graph(state)

        with session_scope() as db:
            result_stage = result.get("workflow_status", "running")
            progress, workflow_stage, message = _job_update_for_stage(result_stage)
            set_project_graph_state(
                db,
                project_id,
                workflow_status=result_stage,
                graph_state=result,
                pending_review_type=result.get("review_type"),
                pending_review_payload=result.get("review_payload"),
                tech_stack=result.get("recommended_tech_stack"),
            )

            if result.get("next_action") == "awaiting_review":
                update_job(
                    db,
                    job_id,
                    status="awaiting_review",
                    workflow_stage=workflow_stage,
                    progress_percent=progress,
                    message=message,
                )
            else:
                persist_analysis_result(db, project_id, result["analysis"])
                update_job(
                    db,
                    job_id,
                    status="completed",
                    workflow_stage=workflow_stage,
                    progress_percent=progress,
                    message=message,
                )

        return {"project_id": project_id, "job_id": job_id}
    except Exception as exc:
        if _is_transient_failure(exc) and retries < max_retries:
            retry_message = f"Transient failure detected, retrying: {exc}"
            with session_scope() as db:
                update_job(
                    db,
                    job_id,
                    status="queued",
                    workflow_stage="retry_scheduled",
                    progress_percent=95,
                    message=retry_message,
                )
                set_project_graph_state(
                    db,
                    project_id,
                    workflow_status="queued",
                    graph_state={
                        **state,
                        "project_id": project_id,
                        "job_id": job_id,
                        "workflow_status": "queued",
                        "next_action": "retry_scheduled",
                        "error": retry_message,
                    },
                    pending_review_type=None,
                    pending_review_payload={},
                )
            raise retry_callback(exc=exc, countdown=15)

        error_message = f"Analysis failed: {exc}"
        failure_state = {
            **state,
            "project_id": project_id,
            "job_id": job_id,
            "workflow_status": "failed",
            "next_action": "failed",
            "error": error_message,
            "review_type": None,
            "review_payload": {},
        }
        with session_scope() as db:
            set_project_graph_state(
                db,
                project_id,
                workflow_status="failed",
                graph_state=failure_state,
                pending_review_type=None,
                pending_review_payload={},
            )
            update_job(
                db,
                job_id,
                status="failed",
                workflow_stage="failed",
                progress_percent=100,
                message=error_message,
            )
        raise
