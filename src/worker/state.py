from __future__ import annotations

from typing import Any, Literal, TypedDict


class RequirementStudioState(TypedDict, total=False):
    project_id: int
    job_id: int
    storage_path: str
    storage_paths: list[str]
    source_files: list[dict[str, Any]]
    title: str
    llm_provider: str | None
    llm_model: str | None
    debug_trace: bool
    project_type: str | None
    project_current_status: str | None
    project_context: dict[str, Any]
    workflow_status: str
    next_action: Literal["continue", "awaiting_review", "completed", "failed"]
    raw_document: dict[str, Any]
    input_collection: dict[str, Any]
    combined_text: str
    triage: dict[str, Any]
    triage_score: int
    triage_track: str
    triage_date: str
    triage_llm_clarity_score: int
    triage_complexity_score: dict[str, int]
    triage_dimensions: dict[str, dict[str, int]]
    triage_assigned_estimator: str
    triage_notes: str
    triage_llm_missing_categories: list[str]
    triage_nlp_missing_categories: list[str]
    discovery_hours_allocated: int
    estimation_confidence_target: str
    risk_flags: dict[str, list[str]]
    missing_categories: list[str]
    contradictions: list[dict[str, str]]
    routing_reason: str
    discovery_questions: list[dict[str, Any]]
    discovery_plan: dict[str, Any]
    discovery_summary: dict[str, Any]
    question_answers: list[dict[str, Any]]
    domain_context: dict[str, Any]
    extracted_user_roles: list[dict[str, Any]]
    feature_catalog: list[dict[str, Any]]
    assumptions_log: list[dict[str, Any]]
    requirements: list[dict[str, Any]]
    user_stories: list[dict[str, Any]]
    approved_requirements: list[dict[str, Any]]
    approved_user_stories: list[dict[str, Any]]
    approved_feature_catalog: list[dict[str, Any]]
    review_payload: dict[str, Any]
    review_type: str | None
    tech_stack_selection: dict[str, Any]
    recommended_tech_stack: dict[str, Any]
    architecture_plan: dict[str, Any]
    estimation_json: dict[str, Any]
    assumptions: list[str]
    historical_estimate_guidance: dict[str, Any]
    analysis: dict[str, Any]
    llm_notes: dict[str, Any]
