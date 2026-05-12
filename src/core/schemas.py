from __future__ import annotations

from pydantic import BaseModel, Field


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1)
    llm_provider: str | None = None
    llm_model: str | None = None


class ProjectResponse(BaseModel):
    id: int
    name: str
    status: str
    source_type: str
    llm_provider: str | None = None
    llm_model: str | None = None


class ProcessProjectRequest(BaseModel):
    llm_provider: str | None = None
    llm_model: str | None = None
    project_type: str | None = None
    project_current_status: str | None = None
    # When true, the worker logs per-node outputs (sanitized + truncated) to help debug failures.
    debug_trace: bool = False


class ReviewSubmissionRequest(BaseModel):
    answers: list[dict] | None = None
    requirements: list[dict] | None = None
    user_stories: list[dict] | None = None
    notes: str | None = None


class EstimationSaveRequest(BaseModel):
    projectName: str | None = None
    modules: list[dict] = Field(default_factory=list)
    phases: list[dict] = Field(default_factory=list)


class TechStackSelectionRequest(BaseModel):
    selections: dict[str, list[dict]] = Field(default_factory=dict)
    notes: str | None = None


class JobResponse(BaseModel):
    id: int
    project_id: int
    task_id: str | None = None
    job_type: str
    status: str
    progress_percent: int
    message: str | None = None
