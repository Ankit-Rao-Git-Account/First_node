from __future__ import annotations

import copy
import json
import logging
import os
import re
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field, ValidationError

from ..core.config import resolve_model_name
from ..data import build_historical_estimate_guidance
from ..estimation import (
    attach_feature_estimates,
    build_resource_plan,
    build_dependency_graph,
    build_detailed_estimation,
    build_quality_review,
    apply_tech_stack_factors_to_module_estimates,
    build_tech_stack_impact,
    compute_role_multipliers,
    build_risk_assessment,
    build_scope_summary,
    calibrate_feature_estimates as calibrate_feature_breakdown,
    calibrate_module_estimates,
    confidence_score,
    estimate_by_module,
    estimate_requirements,
    identify_risks,
    merge_llm_risks,
    simulate_timeline,
)
from ..extraction import (
    build_user_stories,
    call_openai_json,
    clean_requirement_candidate,
    classify_requirement,
    extract_requirements,
    extract_requirements_with_openai,
    infer_dependency_hints,
    is_actionable_requirement_line,
    requirement_type,
    to_module_name,
)
from ..ingestion import build_project_intake, read_supported_file
from ..ingestion.parsers.pdf_parser import extract_semantic_markdown_from_pdf
from .prompts import (
    build_architect_prompts,
    build_discovery_prompts,
    build_extraction_prompt,
    build_raw_estimation_prompt,
    build_triage_prompts,
)
from .state import RequirementStudioState

logger = logging.getLogger(__name__)

PROJECT_TYPE_OPTIONS = {
    "enterprise": "Enterprise",
    "mvp": "MVP",
    "mid_scale": "Mid-scale",
    "startup": "Startup / pilot",
    "internal_tool": "Internal tool",
    "other": "Other / unsure",
}

PROJECT_STATUS_OPTIONS = {
    "not_developed": "Not developed / greenfield",
    "partial_fe": "Partially developed - frontend exists",
    "partial_be": "Partially developed - backend exists",
    "partial_full_stack": "Partially developed - frontend and backend exist",
    "code_improvement": "Code improvement / refactor of existing system",
    "other": "Other / unsure",
}


def _project_context_from_state(state: dict[str, Any]) -> dict[str, str]:
    context = state.get("project_context") or {}
    project_type = str(state.get("project_type") or context.get("project_type") or "").strip()
    project_current_status = str(
        state.get("project_current_status") or context.get("project_current_status") or ""
    ).strip()
    return {
        "project_type": project_type,
        "project_type_label": PROJECT_TYPE_OPTIONS.get(project_type, project_type),
        "project_current_status": project_current_status,
        "project_current_status_label": PROJECT_STATUS_OPTIONS.get(project_current_status, project_current_status),
    }


def _project_context_text(project_context: dict[str, str]) -> str:
    parts: list[str] = []
    if project_context.get("project_type_label"):
        parts.append(f"Project type: {project_context['project_type_label']}")
    if project_context.get("project_current_status_label"):
        parts.append(f"Project current status: {project_context['project_current_status_label']}")
    if not parts:
        return ""
    return "Submission context:\n" + "\n".join(f"- {part}" for part in parts)


def _json_preview(value: Any, *, max_chars: int = 20000) -> str:
    """
    Best-effort JSON preview for logging. Keeps logs bounded.
    """
    try:
        text = json.dumps(value, ensure_ascii=True, indent=2, default=str)
    except Exception:
        text = str(value)
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."


class FeatureItem(BaseModel):
    feature: str = Field(...)


class FeatureCategory(BaseModel):
    category_name: str = Field(...)
    features: list[FeatureItem] = Field(default_factory=list)


class UserRole(BaseModel):
    role_name: str = Field(...)
    permissions: str = Field(...)


class BusinessGoal(BaseModel):
    goal: str = Field(...)


class ConstraintItem(BaseModel):
    constraint: str = Field(...)
    impact: str = Field(default="")


class IntegrationSurface(BaseModel):
    name: str = Field(...)
    kind: str = Field(default="external_system")
    notes: str = Field(default="")


class ComplianceRequirement(BaseModel):
    name: str = Field(...)
    notes: str = Field(default="")


class DomainContext(BaseModel):
    domain: str = Field(...)
    summary: str = Field(...)
    business_goals: list[BusinessGoal] = Field(default_factory=list)
    constraints: list[ConstraintItem] = Field(default_factory=list)
    integrations: list[IntegrationSurface] = Field(default_factory=list)
    compliance_requirements: list[ComplianceRequirement] = Field(default_factory=list)
    success_metrics: list[str] = Field(default_factory=list)


class ExtractionOutput(BaseModel):
    project_name: str = Field(...)
    executive_summary: str = Field(...)
    user_roles: list[UserRole] = Field(default_factory=list)
    feature_categories: list[FeatureCategory] = Field(default_factory=list)
    # Structured feature catalog used for feature listing + WBS exports.
    features: list["ExtractedFeature"] = Field(default_factory=list)
    domain_context: DomainContext
    tech_stack_summary: str = Field(...)


class BddUserStory(BaseModel):
    # Keep IDs and structure, but avoid tight length constraints so the LLM doesn't fail validation
    # for short/long wording.
    story_id: str = Field(..., description="Stable ID like US-001")
    given: str = Field(...)
    when: str = Field(...)
    then: str = Field(...)
    acceptance_criteria: list[str] = Field(default_factory=list)


class TechnicalSubTask(BaseModel):
    task_id: str = Field(..., description="Stable ID like T-001")
    description: str = Field(...)
    layer: Literal["Frontend", "Backend", "Database", "DevOps", "AI", "QA", "PM"] = Field(...)
    complexity: Literal["Low", "Medium", "Hard"] = Field(...)
    # NOTE: We intentionally do NOT include hours in extraction output.
    # Hours are computed in downstream estimation; keeping this out of the schema prevents
    # extraction from failing when the model omits/mis-types it.


class ExtractedFeature(BaseModel):
    feature_id: str = Field(..., description="Stable ID like F-001")
    module: str = Field(..., description="Epic/module like 'ERP/CRM - Domestic Sales'")
    feature_name: str = Field(...)
    user_stories: list[BddUserStory] = Field(default_factory=list)
    technical_sub_tasks: list[TechnicalSubTask] = Field(default_factory=list)


# Resolve forward refs in ExtractionOutput.features.
ExtractionOutput.model_rebuild()


class DiscoveryQuestion(BaseModel):
    id: str = Field(...)
    question: str = Field(...)
    type: Literal["multiple_choice", "short_text"] = "short_text"
    options: list[str] = Field(default_factory=list)
    recommended_option: str = Field(default="")
    recommended_answer: str = Field(default="")
    rationale: str = Field(default="")


class DiscoveryQuestionnaire(BaseModel):
    questions: list[DiscoveryQuestion] = Field(default_factory=list)


class RawFeatureEstimate(BaseModel):
    feature: str = Field(...)
    raw_hours: int = Field(..., ge=1)
    notes: str = Field(default="")


class RawModuleEstimate(BaseModel):
    module: str = Field(...)
    feature_estimates: list[RawFeatureEstimate] = Field(default_factory=list)
    raw_hours: int = Field(..., ge=1)
    rationale: str = Field(default="")


class RawEstimationOutput(BaseModel):
    module_estimates: list[RawModuleEstimate] = Field(default_factory=list)


class ArchitectureSummary(BaseModel):
    style: str = Field(...)
    deployment: str = Field(...)
    database: str = Field(...)
    frontend: str = Field(...)
    integrations: int = Field(default=0, ge=0)
    adrs_created: int = Field(default=5, ge=0)


class ArchitectureComponents(BaseModel):
    services: int = Field(default=1, ge=0)
    databases: int = Field(default=1, ge=0)
    message_queues: int = Field(default=0, ge=0)
    external_apis: int = Field(default=0, ge=0)


class ArchitectureTechnologyStack(BaseModel):
    frontend: list[str] = Field(default_factory=list)
    backend: list[str] = Field(default_factory=list)
    database: list[str] = Field(default_factory=list)
    infrastructure: list[str] = Field(default_factory=list)


class ArchitectureScalabilityTargets(BaseModel):
    max_concurrent_users: int = Field(default=1000, ge=1)
    max_requests_per_second: int = Field(default=100, ge=1)
    auto_scaling_configured: bool = True


class ArchitectureSecurityControls(BaseModel):
    authentication: str = Field(...)
    authorization: str = Field(...)
    encryption: str = Field(...)
    compliance: list[str] = Field(default_factory=list)


class ArchitecturePerformanceTargets(BaseModel):
    api_response_p95: str = Field(default="200ms")
    page_load_p95: str = Field(default="2s")
    database_query_p95: str = Field(default="50ms")


class ArchitectureADR(BaseModel):
    id: str = Field(...)
    title: str = Field(...)
    status: str = Field(default="Accepted")
    decision: str = Field(...)
    rationale: list[str] = Field(default_factory=list)
    consequences_positive: list[str] = Field(default_factory=list)
    consequences_negative: list[str] = Field(default_factory=list)


class ArchitecturePlan(BaseModel):
    architecture_summary: ArchitectureSummary
    components: ArchitectureComponents
    technology_stack: ArchitectureTechnologyStack
    scalability_targets: ArchitectureScalabilityTargets
    security_controls: ArchitectureSecurityControls
    performance_targets: ArchitecturePerformanceTargets
    adrs: list[ArchitectureADR] = Field(default_factory=list)
    ready_for_estimation: bool = True


def _tech_stack_from_selection(selection: dict[str, Any]) -> dict[str, Any]:
    """
    Build a stable tech stack summary from user-selected technologies.
    We keep this deterministic (no LLM) so the selected stack is always reflected.
    """

    if not isinstance(selection, dict):
        selection = {}

    def _names(category: str) -> list[str]:
        items = selection.get(category) or []
        names: list[str] = []
        if not isinstance(items, list):
            return names
        for item in items:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            if name:
                names.append(name)
        return names

    def _join(category: str) -> str:
        items = _names(category)
        return ", ".join(items)

    tech_stack: dict[str, Any] = {}
    if _names("frontend"):
        tech_stack["frontend"] = _join("frontend")
    if _names("backend"):
        tech_stack["backend"] = _join("backend")
    if _names("database"):
        tech_stack["database"] = _join("database")
    if _names("infrastructure"):
        tech_stack["infrastructure"] = _join("infrastructure")

    tech_stack.setdefault("security", "JWT + RBAC + MFA")
    tech_stack.setdefault("integrations", "APIs and webhooks as needed")

    core: list[str] = []
    for category in ("frontend", "backend", "database", "infrastructure", "mobile", "testing", "devops"):
        core.extend(_names(category))
    seen: set[str] = set()
    unique: list[str] = []
    for item in core:
        key = item.lower()
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    tech_stack["core_technologies"] = unique[:8]
    tech_stack.setdefault(
        "justification",
        "Technology preferences were selected during review; estimates incorporate team proficiency factors.",
    )
    return tech_stack


def _clamp_dimension_score(value: Any, default: int = 3) -> int:
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if not isinstance(value, int):
        return default
    return max(1, min(5, value))


def _infer_missing_categories_from_nlp(nlp_summary: dict[str, Any]) -> list[str]:
    domain_signals = set(nlp_summary.get("domainSignals", []))
    functional_signals = set(nlp_summary.get("functionalSignals", []))
    non_functional_signals = set(nlp_summary.get("nonFunctionalSignals", []))
    ambiguity_signals = set(nlp_summary.get("ambiguitySignals", []))

    missing: list[str] = []
    if "authentication" not in domain_signals and "login" not in functional_signals:
        missing.append("authentication")
    if "api" not in domain_signals and "integration" not in domain_signals:
        missing.append("integrations")
    if not non_functional_signals:
        missing.append("non-functional requirements")
    if ambiguity_signals:
        missing.append("scope clarification")
    return missing


def _nlp_triage_baseline(nlp_summary: dict[str, Any]) -> int:
    candidate_count = int(nlp_summary.get("candidateRequirementCount", 0))
    domain_count = len(nlp_summary.get("domainSignals", []))
    non_functional_count = len(nlp_summary.get("nonFunctionalSignals", []))
    ambiguity_count = len(nlp_summary.get("ambiguitySignals", []))

    score = 3
    score += min(candidate_count, 4)
    score += min(domain_count, 2)
    if non_functional_count:
        score += 1
    score -= min(ambiguity_count, 2)
    return max(1, min(10, score))


def _derive_triage_dimensions(
    input_collection: dict[str, Any],
    nlp_summary: dict[str, Any],
    contradictions: list[dict[str, str]],
    missing_categories: list[str],
) -> dict[str, dict[str, int]]:
    technical_context = input_collection.get("technicalContext", {}) or {}
    project_information = input_collection.get("projectInformation", {}) or {}
    business_context = input_collection.get("businessContext", {}) or {}

    technology_preferences = technical_context.get("technology_preferences_or_constraints", []) or []
    integrations = technical_context.get("integration_requirements", []) or []
    compliance = technical_context.get("compliance_requirements", []) or []
    performance_requirements = technical_context.get("performance_requirements", []) or []
    security_requirements = technical_context.get("security_requirements", []) or []
    target_users = business_context.get("target_users_or_audience", []) or []
    success_criteria = project_information.get("success_criteria", []) or []
    stakeholder_contacts = project_information.get("stakeholder_contacts", []) or []

    candidate_count = int(nlp_summary.get("candidateRequirementCount", 0) or 0)
    ambiguity_count = len(nlp_summary.get("ambiguitySignals", []) or [])
    functional_count = len(nlp_summary.get("functionalSignals", []) or [])
    non_functional_count = len(nlp_summary.get("nonFunctionalSignals", []) or [])
    domain_signal_count = len(nlp_summary.get("domainSignals", []) or [])
    timeline_text = str(project_information.get("timeline_constraints", "") or "").lower()
    budget_text = str(project_information.get("budget_range", "") or "").lower()

    technical = {
        "technology_stack_maturity": 4 if len(technology_preferences) >= 6 else 3 if len(technology_preferences) >= 3 else 2,
        "integration_points": min(5, max(1, len(integrations) or domain_signal_count // 2 or 1)),
        "data_complexity": 5 if candidate_count >= 18 else 4 if candidate_count >= 10 else 3 if candidate_count >= 5 else 2,
        "performance_requirements": 5 if len(performance_requirements) >= 3 else 4 if performance_requirements else 2,
        "security_requirements": 5 if compliance else 4 if len(security_requirements) >= 3 else 3 if security_requirements else 2,
    }

    business = {
        "number_of_user_roles": 5 if len(target_users) >= 6 else 4 if len(target_users) >= 4 else 3 if len(target_users) >= 2 else 2,
        "business_rules_complexity": 5 if candidate_count >= 20 else 4 if candidate_count >= 12 else 3 if candidate_count >= 6 else 2,
        "workflow_complexity": 5 if contradictions else 4 if functional_count >= 12 else 3 if functional_count >= 6 else 2,
        "reporting_requirements": 4 if any("report" in str(item).lower() or "analytics" in str(item).lower() for item in success_criteria) else 3 if non_functional_count else 2,
        "third_party_dependencies": 5 if len(integrations) >= 6 else 4 if len(integrations) >= 3 else 2 if integrations else 1,
    }

    project = {
        "team_size_required": 5 if candidate_count >= 20 else 4 if candidate_count >= 12 else 3 if candidate_count >= 6 else 2,
        "timeline_pressure": 5 if any(token in timeline_text for token in ("urgent", "2 week", "2-week", "1 month", "hard deadline")) else 4 if timeline_text else 2,
        "stakeholder_count": 5 if len(stakeholder_contacts) >= 6 else 4 if len(stakeholder_contacts) >= 4 else 3 if len(stakeholder_contacts) >= 2 else 2,
        "requirement_clarity": 5 if ambiguity_count >= 4 or len(missing_categories) >= 4 else 4 if ambiguity_count >= 2 or len(missing_categories) >= 2 else 2,
        "change_likelihood": 5 if contradictions else 4 if any(token in budget_text for token in ("tbd", "flexible")) or ambiguity_count >= 3 else 3,
    }

    return {"technical": technical, "business": business, "project": project}


def _compute_triage_complexity(
    input_collection: dict[str, Any],
    nlp_summary: dict[str, Any],
    contradictions: list[dict[str, str]],
    missing_categories: list[str],
) -> dict[str, Any]:
    dimensions = _derive_triage_dimensions(input_collection, nlp_summary, contradictions, missing_categories)
    technical_total = sum(dimensions["technical"].values())
    business_total = sum(dimensions["business"].values())
    project_total = sum(dimensions["project"].values())
    total = technical_total + business_total + project_total

    if total <= 25:
        recommended_track = "QUICK TRACK"
        discovery_hours = 4
        confidence_target = "70-80%"
    elif total <= 50:
        recommended_track = "STANDARD TRACK"
        discovery_hours = 16
        confidence_target = "60-70%"
    elif total <= 75:
        recommended_track = "DETAILED TRACK"
        discovery_hours = 32
        confidence_target = "50-60%"
    else:
        recommended_track = "DEEP DISCOVERY TRACK"
        discovery_hours = 60
        confidence_target = "40-50%"

    return {
        "dimensions": dimensions,
        "complexity_score": {
            "technical": technical_total,
            "business": business_total,
            "project": project_total,
            "total": total,
        },
        "recommended_track": recommended_track,
        "discovery_hours_allocated": discovery_hours,
        "estimation_confidence_target": confidence_target,
    }


def _normalize_triage_complexity_scores(payload: dict[str, Any], derived_scores: dict[str, Any]) -> dict[str, int]:
    candidate = payload.get("complexity_score", {}) or payload.get("complexityScore", {}) or {}
    technical = candidate.get("technical")
    business = candidate.get("business")
    project = candidate.get("project")
    total = candidate.get("total")

    if any(value is None for value in (technical, business, project, total)):
        return dict(derived_scores)

    normalized = {
        "technical": max(5, min(25, int(technical))),
        "business": max(5, min(25, int(business))),
        "project": max(5, min(25, int(project))),
        "total": max(15, min(100, int(total))),
    }
    normalized["total"] = normalized["technical"] + normalized["business"] + normalized["project"]
    return normalized


def _derive_risk_flags(
    input_collection: dict[str, Any],
    nlp_summary: dict[str, Any],
    contradictions: list[dict[str, str]],
    missing_categories: list[str],
    complexity_score: dict[str, int],
) -> dict[str, list[str]]:
    red: list[str] = []
    yellow: list[str] = []
    technical_context = input_collection.get("technicalContext", {}) or {}
    project_information = input_collection.get("projectInformation", {}) or {}

    if contradictions:
        red.append("Stakeholder conflicts evident")
    if len(technical_context.get("integration_requirements", []) or []) > 5:
        red.append("More than 5 critical third-party dependencies")
    if len(technical_context.get("compliance_requirements", []) or []) >= 2:
        red.append("Compliance requirements not previously handled")

    if len(missing_categories) >= 3 or len(nlp_summary.get("ambiguitySignals", []) or []) >= 3:
        yellow.append("Incomplete requirements")
    if technical_context.get("existing_systems_or_platforms"):
        yellow.append("Legacy system integration required")
    if technical_context.get("performance_requirements"):
        yellow.append("Performance requirements aggressive")
    timeline_text = str(project_information.get("timeline_constraints", "") or "").lower()
    if any(token in timeline_text for token in ("urgent", "hard deadline", "2 week", "2-week", "1 month")):
        yellow.append("Timeline pressure is high")
    if complexity_score.get("project", 0) >= 18:
        yellow.append("High project coordination complexity")

    return {"red": red[:5], "yellow": yellow[:5]}


def _normalize_risk_flags(
    payload: dict[str, Any],
    derived_risk_flags: dict[str, list[str]],
) -> dict[str, list[str]]:
    candidate = payload.get("risk_flags", {}) or payload.get("riskFlags", {}) or {}
    red = [str(item).strip() for item in candidate.get("red", []) if str(item).strip()]
    yellow = [str(item).strip() for item in candidate.get("yellow", []) if str(item).strip()]
    if not red and not yellow:
        return derived_risk_flags
    return {"red": red[:5], "yellow": yellow[:5]}


def _recommended_track_from_total(total: int) -> str:
    if total <= 25:
        return "QUICK TRACK"
    if total <= 50:
        return "STANDARD TRACK"
    if total <= 75:
        return "DETAILED TRACK"
    return "DEEP DISCOVERY TRACK"


def _assign_estimator(complexity_score: dict[str, int], risk_flags: dict[str, list[str]]) -> str:
    total = complexity_score.get("total", 0)
    if risk_flags.get("red") or total > 75:
        return "Principal_Architect_1"
    if total > 50:
        return "Senior_Architect_1"
    if total > 25:
        return "Solution_Architect_1"
    return "Estimator_Analyst_1"


def _build_discovery_plan(
    *,
    input_collection: dict[str, Any],
    triage_track: str,
    discovery_hours_allocated: int,
    missing_categories: list[str],
    contradictions: list[dict[str, str]],
    questions: list[dict[str, Any]],
) -> dict[str, Any]:
    project_id = input_collection.get("projectId") or ""
    technical_context = input_collection.get("technicalContext", {}) or {}
    project_information = input_collection.get("projectInformation", {}) or {}
    project_context = {
        "project_type": project_information.get("project_type", ""),
        "project_type_label": project_information.get("project_type_label", ""),
        "project_current_status": project_information.get("project_current_status", ""),
        "project_current_status_label": project_information.get("project_current_status_label", ""),
    }

    stakeholders = project_information.get("stakeholder_contacts", []) or []
    if not stakeholders and project_information.get("client_or_stakeholder_name"):
        stakeholders = [project_information.get("client_or_stakeholder_name")]

    unknowns = []
    unknowns.extend([item for item in missing_categories if item])
    unknowns.extend(
        [
            f"Resolve contradiction: {c.get('statementA', '').strip()} vs {c.get('statementB', '').strip()}"
            for c in contradictions
            if c.get("statementA") and c.get("statementB")
        ]
    )
    unknowns = unknowns[:10]

    documents = [
        "Client brief/RFP document",
        "Stakeholder emails (if available)",
        "Initial meeting notes (if available)",
        "Existing documentation (if available)",
        "Reference materials (if provided)",
        "API documentation for integrations",
        "Data dictionary/schema (if available)",
        "Compliance documents (if applicable)",
    ]

    pocs: list[str] = []
    if technical_context.get("integration_requirements"):
        pocs.append("Integration feasibility spike for critical third-party systems")
    if technical_context.get("performance_requirements"):
        pocs.append("Performance spike to validate latency/SLA assumptions")
    if technical_context.get("compliance_requirements"):
        pocs.append("Security/compliance spike to confirm data handling requirements")
    pocs = pocs[:4]

    decisions: list[str] = []
    category_map = {
        "authentication": "Authentication approach (SSO, MFA, roles)",
        "integrations": "Integration inventory and criticality",
        "non-functional requirements": "Non-functional targets (SLA, uptime, performance)",
        "scope clarification": "Scope boundary and launch criteria",
        "contradiction clarification": "Platform/channel decision (web, mobile, both)",
    }
    for item in missing_categories:
        if item in category_map and category_map[item] not in decisions:
            decisions.append(category_map[item])
    if not decisions:
        decisions = ["Confirm scope boundary and must-haves for phase 1"]
    if project_context.get("project_type_label"):
        decisions.append(f"Confirm delivery approach for {project_context['project_type_label']} scope")
    if project_context.get("project_current_status_label"):
        decisions.append(f"Confirm workstream impact of current status: {project_context['project_current_status_label']}")

    hours = max(2, int(discovery_hours_allocated or 0))
    interviews_hours = max(1, int(round(hours * 0.35)))
    workshops_hours = max(1, int(round(hours * 0.30)))
    doc_review_hours = max(1, int(round(hours * 0.20)))
    tech_hours = max(1, hours - (interviews_hours + workshops_hours + doc_review_hours))

    activity_schedule = [
        {
            "activity": "Stakeholder interviews",
            "who": stakeholders[:3] or ["Client stakeholder"],
            "duration_hours": interviews_hours,
            "notes": "Clarify current state, priorities, constraints, and decision makers.",
        },
        {
            "activity": "Requirements workshop",
            "who": stakeholders[:5] or ["Client stakeholder"],
            "duration_hours": workshops_hours,
            "notes": "MoSCoW prioritization, user journeys, integrations, and non-functional targets.",
        },
        {
            "activity": "Document review",
            "who": ["Estimator / BA"],
            "duration_hours": doc_review_hours,
            "notes": "Extract requirements, identify gaps, cross-reference conflicts.",
        },
        {
            "activity": "Technical investigation",
            "who": ["Architect / Engineer"],
            "duration_hours": tech_hours,
            "notes": "Feasibility checks, integration constraints, and early risk validation.",
        },
    ]

    open_questions = [
        {
            "question": str(q.get("question", "")).strip(),
            "priority": "High",
            "impact_on_estimate": str(q.get("rationale", "")).strip() or "Blocks accurate scoping and estimation.",
            "status": "Open",
        }
        for q in questions
        if str(q.get("question", "")).strip()
    ][:10]

    return {
        "project_id": project_id,
        "project_context": project_context,
        "discovery_track": triage_track,
        "discovery_objectives": {
            "unknowns_to_clarify": unknowns,
            "stakeholders_to_involve": stakeholders,
            "documents_to_review": documents,
            "technical_pocs_or_spikes": pocs,
            "decisions_to_make": decisions,
        },
        "discovery_activities_schedule": activity_schedule,
        "templates": {
            "stakeholder_interview_template": {
                "current_state_questions": [
                    "What problem are you solving?",
                    "How do you currently handle this?",
                    "What are the pain points?",
                    "Who are the users?",
                ],
                "future_state_questions": [
                    "What does success look like?",
                    "What are must-have vs nice-to-have features?",
                    "What are the constraints?",
                    "What are the priorities?",
                ],
                "technical_questions": [
                    "What systems must we integrate with?",
                    "What data needs to be migrated?",
                    "What are the performance expectations?",
                    "What are the security requirements?",
                ],
                "logistics_questions": [
                    "Who makes final decisions?",
                    "What is the approval process?",
                    "What is the budget range?",
                    "What is the timeline driver?",
                ],
            },
            "requirements_workshop_template": {
                "agenda": [
                    "00:00-00:15 Intro & Objectives",
                    "00:15-00:45 User Personas & Journey Mapping",
                    "00:45-01:30 Feature Prioritization (MoSCoW)",
                    "01:30-02:00 Integration Points & Data Flow",
                    "02:00-02:30 Non-functional Requirements",
                    "02:30-02:45 Constraints & Assumptions",
                    "02:45-03:00 Next Steps & Action Items",
                ],
                "outputs": [
                    "Prioritized feature list",
                    "User journey notes",
                    "Integration sketch notes",
                    "Assumptions log",
                    "Open questions list",
                ],
            },
        },
        "artifacts": {
            "stakeholder_map": {
                "decision_makers": [],
                "domain_experts": [],
                "end_users": [],
                "technical_contacts": [],
            },
            "assumptions_log": [],
            "constraints_document": [],
            "open_questions_list": open_questions,
            "integration_inventory": [],
        },
    }


def _build_discovery_summary(
    *,
    input_collection: dict[str, Any],
    discovery_hours_allocated: int,
    questions: list[dict[str, Any]],
    answers: list[dict[str, Any]],
    missing_categories: list[str],
    contradictions: list[dict[str, str]],
) -> dict[str, Any]:
    project_id = input_collection.get("projectId") or ""
    stakeholder_contacts = (input_collection.get("projectInformation", {}) or {}).get("stakeholder_contacts", []) or []
    documents_reviewed = 0
    for item in (input_collection.get("inputSources", []) or []):
        if str(item).strip():
            documents_reviewed += 1
    documents_reviewed = max(1, min(8, documents_reviewed))

    answered = [
        item for item in answers
        if str(item.get("question", "")).strip() and str(item.get("answer", "")).strip()
    ]
    open_questions_count = max(0, len(questions) - len(answered))
    assumptions_count = max(0, len(missing_categories))
    constraints_identified = 0
    integration_points = len((input_collection.get("technicalContext", {}) or {}).get("integration_requirements", []) or [])

    ready_for_extraction = open_questions_count < 5 and (not contradictions)
    confidence = "Medium"
    if ready_for_extraction and assumptions_count <= 4:
        confidence = "Medium-High"
    elif open_questions_count >= 5:
        confidence = "Low-Medium"

    return {
        "project_id": project_id,
        "discovery_complete_date": "",
        "discovery_hours_spent": int(discovery_hours_allocated or 0),
        "stakeholders_interviewed": min(len(stakeholder_contacts) or 0, 10),
        "documents_reviewed": documents_reviewed,
        "assumptions_count": assumptions_count,
        "open_questions_count": open_questions_count,
        "constraints_identified": constraints_identified,
        "integration_points": integration_points,
        "discovery_confidence": confidence,
        "ready_for_extraction": bool(ready_for_extraction),
    }


def _normalize_triage_contradictions(payload: dict[str, Any]) -> list[dict[str, str]]:
    normalized: list[dict[str, str]] = []
    for item in payload.get("contradictions", []):
        if isinstance(item, dict):
            statement_a = str(item.get("statementA", "")).strip()
            statement_b = str(item.get("statementB", "")).strip()
            reason = str(item.get("reason", "")).strip()
            if statement_a and statement_b:
                normalized.append(
                    {
                        "statementA": statement_a,
                        "statementB": statement_b,
                        "reason": reason or "Potential contradiction detected in the client input.",
                    }
                )
        elif isinstance(item, str) and item.strip():
            normalized.append(
                {
                    "statementA": item.strip(),
                    "statementB": "",
                    "reason": "Potential contradiction detected in the client input.",
                }
            )
    return normalized


def _apply_contradiction_penalty(score: int, contradictions: list[dict[str, str]]) -> int:
    if not contradictions:
        return score
    penalty = min(4, max(2, len(contradictions) * 2))
    return max(1, score - penalty)


def _truncate_text(value: Any, max_length: int) -> str:
    text = str(value or "").strip()
    if len(text) <= max_length:
        return text
    clipped = text[: max_length - 3].rstrip(" ,.;:-")
    return f"{clipped}..."


def _default_discovery_options(question: str, category: str = "") -> tuple[list[str], str]:
    text = f"{question} {category}".lower()
    if any(token in text for token in ("hosting", "deployment", "cloud", "infrastructure", "environment")):
        options = [
            "Managed cloud deployment in the client's tenant",
            "Vendor-managed cloud deployment",
            "Hybrid or on-premises deployment",
            "Other / unsure",
        ]
    elif any(token in text for token in ("mobile", "web", "platform", "app")):
        options = [
            "Web-first responsive application",
            "Web plus cross-platform mobile app",
            "Native mobile apps with companion web portal",
            "Other / unsure",
        ]
    elif any(token in text for token in ("integration", "api", "third-party", "system", "connector")):
        options = [
            "Standard REST/API integrations for MVP",
            "File import/export or batch sync for MVP",
            "Real-time bi-directional integrations",
            "Other / unsure",
        ]
    elif any(token in text for token in ("data", "migration", "legacy", "records", "volume")):
        options = [
            "No migration; start with clean MVP data",
            "Import spreadsheets/files with validation",
            "Migrate from existing systems with cleanup",
            "Other / unsure",
        ]
    elif any(token in text for token in ("security", "compliance", "audit", "privacy", "gdpr", "role", "permission")):
        options = [
            "Standard RBAC, audit logs, and secure APIs",
            "Advanced compliance controls and data residency",
            "Enterprise SSO, approvals, and detailed auditability",
            "Other / unsure",
        ]
    elif any(token in text for token in ("budget", "timeline", "team", "deadline", "delivery", "constraint")):
        options = [
            "MVP-first delivery with phased scope",
            "Mid-scale delivery with balanced scope and timeline",
            "Enterprise delivery with full governance",
            "Other / unsure",
        ]
    elif any(token in text for token in ("performance", "scale", "concurrent", "latency", "load")):
        options = [
            "Moderate scale with standard web performance targets",
            "High scale with optimized queries and caching",
            "Strict low-latency / near-real-time performance",
            "Other / unsure",
        ]
    elif any(token in text for token in ("workflow", "approval", "business rule", "module", "department")):
        options = [
            "Use standard MVP workflows and confirm details in kickoff",
            "Model detailed custom workflows before development",
            "Keep complex workflows out of MVP / phase 2",
            "Other / unsure",
        ]
    else:
        options = [
            "Assume standard common-case requirements for MVP",
            "Client will provide exact details during delivery kickoff",
            "Treat as out of scope for MVP / phase 2",
            "Other / unsure",
        ]
    return options, options[0]


def _coerce_discovery_choice_fields(
    *,
    question: str,
    options: list[str] | None = None,
    recommended_option: str = "",
    recommended_answer: str = "",
    category: str = "",
) -> tuple[list[str], str, str]:
    clean_options = [str(option).strip() for option in (options or []) if str(option).strip()]
    clean_options = clean_options[:4]
    default_options, default_recommendation = _default_discovery_options(question, category)

    if recommended_option and recommended_option not in clean_options:
        if len(clean_options) >= 4:
            clean_options[-1] = recommended_option
        else:
            clean_options.insert(0, recommended_option)

    for fallback_option in default_options:
        if len(clean_options) >= 4:
            break
        if fallback_option.lower() not in {option.lower() for option in clean_options}:
            clean_options.append(fallback_option)

    clean_options = clean_options[:4]
    if len(clean_options) < 4:
        for fallback_option in ("Other / unsure", "Not applicable", "Confirm during kickoff", "Out of scope for MVP"):
            if len(clean_options) >= 4:
                break
            if fallback_option.lower() not in {option.lower() for option in clean_options}:
                clean_options.append(fallback_option)

    if not recommended_option or recommended_option not in clean_options:
        recommended_option = default_recommendation if default_recommendation in clean_options else clean_options[0]
    if not recommended_answer:
        recommended_answer = recommended_option
    return clean_options[:4], recommended_option, recommended_answer


def _normalize_discovery_questionnaire(payload: dict[str, Any]) -> DiscoveryQuestionnaire:
    normalized_questions: list[DiscoveryQuestion] = []
    for item in payload.get("questions", []):
        if not isinstance(item, dict):
            continue
        question = str(item.get("question", "")).strip()
        if not question:
            continue

        options = [str(option).strip() for option in item.get("options", []) if str(option).strip()]
        recommended_option = str(
            item.get("recommended_option") or item.get("recommendedOption") or item.get("recommended") or ""
        ).strip()
        recommended_answer = str(item.get("recommended_answer") or item.get("recommendedAnswer") or "").strip()
        options, recommended_option, recommended_answer = _coerce_discovery_choice_fields(
            question=question,
            options=options,
            recommended_option=recommended_option,
            recommended_answer=recommended_answer,
        )

        normalized_questions.append(
            DiscoveryQuestion(
                id=str(item.get("id", f"q{len(normalized_questions) + 1}")).strip() or f"q{len(normalized_questions) + 1}",
                question=question,
                type="multiple_choice",
                options=options,
                recommended_option=recommended_option,
                recommended_answer=recommended_answer,
                rationale=_truncate_text(item.get("rationale", ""), 280),
            )
        )

    return DiscoveryQuestionnaire(questions=normalized_questions)


def _ensure_discovery_questions(
    questions: list[DiscoveryQuestion],
    *,
    missing_categories: list[str] | None = None,
    contradictions: list[dict[str, str]] | None = None,
) -> list[DiscoveryQuestion]:
    """
    Normalize LLM-generated discovery questions without enforcing a fixed count.
    If the LLM returns nothing usable, produce a small contextual fallback set.
    """

    missing_categories = [str(item or "").strip() for item in (missing_categories or []) if str(item or "").strip()]
    contradictions = contradictions or []

    def _norm(text: str) -> str:
        return " ".join(str(text or "").strip().lower().split())

    seen: set[str] = set()
    cleaned: list[DiscoveryQuestion] = []
    for item in questions:
        key = _norm(item.question)
        if not key or key in seen:
            continue
        seen.add(key)
        cleaned.append(item)

    if cleaned:
        out: list[DiscoveryQuestion] = []
        for idx, item in enumerate(cleaned, start=1):
            options, recommended_option, recommended_answer = _coerce_discovery_choice_fields(
                question=item.question,
                options=item.options,
                recommended_option=item.recommended_option,
                recommended_answer=item.recommended_answer,
            )
            out.append(
                DiscoveryQuestion(
                    id=f"q{idx}",
                    question=item.question,
                    type="multiple_choice",
                    options=options,
                    recommended_option=recommended_option,
                    recommended_answer=recommended_answer,
                    rationale=item.rationale,
                )
            )
        return out

    # Contextual fallback only when the LLM generated no usable questions.
    # Keep options <=5 to satisfy schema.
    fallback: list[DiscoveryQuestion] = []
    for idx, item in enumerate(contradictions, start=1):
        statement_a = str(item.get("statementA") or "").strip()
        statement_b = str(item.get("statementB") or "").strip()
        if not statement_a and not statement_b:
            continue
        fallback.append(
            DiscoveryQuestion(
                id=f"q_contradiction_{idx}",
                question=f"Please clarify the apparent conflict between '{statement_a}' and '{statement_b}'.",
                type="multiple_choice",
                rationale="Resolving contradictions improves extraction accuracy and estimate confidence.",
            )
        )

    for idx, category in enumerate(missing_categories, start=1):
        question = f"Please provide the missing details for {category}."
        options, recommended_option, recommended_answer = _coerce_discovery_choice_fields(
            question=question,
            category=category,
        )
        fallback.append(
            DiscoveryQuestion(
                id=f"q_missing_{idx}",
                question=question,
                type="multiple_choice",
                options=options,
                recommended_option=recommended_option,
                recommended_answer=recommended_answer,
                rationale=f"{category} is currently unclear and may affect scope, architecture, or estimation.",
            )
        )

    if not fallback:
        fallback = [
            DiscoveryQuestion(
                id="q_scope_boundaries",
                question="What are the MVP scope boundaries, must-have workflows, and known exclusions for launch?",
                type="multiple_choice",
                rationale="Clear scope boundaries help downstream extraction avoid assumptions and over-scoping.",
            )
        ]

    # A few reusable discovery prompts are appended only when no contextual fallback exists.
    baseline: list[DiscoveryQuestion] = [
        DiscoveryQuestion(
            id="q_platform",
            question="Which user-facing platform(s) are in scope for the MVP?",
            type="multiple_choice",
            options=["Web app", "Mobile app", "Web + Mobile", "Unsure"],
            recommended_option="Web app",
            recommended_answer="Web app",
            rationale="Platform scope changes UI effort, authentication flows, and release approach.",
        ),
        DiscoveryQuestion(
            id="q_users_roles",
            question="Who are the actual end-user roles and what are the key permissions for each role?",
            type="multiple_choice",
            rationale="Roles and permissions drive RBAC, workflows, and module boundaries.",
        ),
        DiscoveryQuestion(
            id="q_integrations",
            question="Which third-party systems must we integrate with in phase 1 (and how: API, webhook, file import)?",
            type="multiple_choice",
            rationale="Integrations add scope for auth, data mapping, retries, and failure handling.",
        ),
        DiscoveryQuestion(
            id="q_data_migration",
            question="Is there any legacy data migration needed for go-live (and roughly how much data)?",
            type="multiple_choice",
            options=["No migration", "Import spreadsheets/files", "Migrate from existing system", "Unsure"],
            recommended_option="No migration",
            recommended_answer="No migration",
            rationale="Migration impacts data model, import tooling, validation, and cutover planning.",
        ),
        DiscoveryQuestion(
            id="q_volume",
            question="What are the expected usage volumes (records/day, concurrent users, peak load) for the first 6–12 months?",
            type="multiple_choice",
            rationale="Volume and concurrency affect architecture, indexing, and performance requirements.",
        ),
        DiscoveryQuestion(
            id="q_workflows",
            question="Which workflows are must-have for MVP vs phase 2 (approval steps, statuses, exceptions)?",
            type="multiple_choice",
            rationale="Workflow branching and edge cases are a major estimator for complexity.",
        ),
        DiscoveryQuestion(
            id="q_reporting",
            question="What reporting outputs are required (dashboards, exports, scheduled reports), and who consumes them?",
            type="multiple_choice",
            rationale="Reporting affects data model, queries, permissions, and export tooling.",
        ),
        DiscoveryQuestion(
            id="q_compliance",
            question="Are there compliance or audit requirements (e.g., GDPR, SOC2, HIPAA, audit logs, retention)?",
            type="multiple_choice",
            options=["No", "Yes (privacy)", "Yes (audit)", "Unsure"],
            recommended_option="No",
            recommended_answer="No",
            rationale="Compliance changes security, logging, data retention, and access controls.",
        ),
        DiscoveryQuestion(
            id="q_timeline_deadline",
            question="Is there a fixed timeline/deadline or external event driving the delivery date?",
            type="multiple_choice",
            rationale="Deadlines affect sequencing and the minimum viable scope needed for launch.",
        ),
        DiscoveryQuestion(
            id="q_success_criteria",
            question="What does success look like for launch (top 3 measurable outcomes or acceptance criteria)?",
            type="multiple_choice",
            rationale="Success criteria helps define MVP boundaries and prevents scope drift.",
        ),
    ]

    if not contradictions and not missing_categories:
        fallback.extend(baseline)

    out: list[DiscoveryQuestion] = []
    fallback_seen: set[str] = set()
    for idx, item in enumerate(fallback, start=1):
        key = _norm(item.question)
        if not key or key in fallback_seen:
            continue
        fallback_seen.add(key)
        options, recommended_option, recommended_answer = _coerce_discovery_choice_fields(
            question=item.question,
            options=item.options,
            recommended_option=item.recommended_option,
            recommended_answer=item.recommended_answer,
        )
        out.append(
            DiscoveryQuestion(
                id=f"q{idx}",
                question=item.question,
                type="multiple_choice",
                options=options,
                recommended_option=recommended_option,
                recommended_answer=recommended_answer,
                rationale=item.rationale,
            )
        )
    return out


def _normalize_core_technologies(tech_stack: dict[str, Any]) -> list[str]:
    seen: set[str] = set()
    normalized: list[str] = []
    raw_items = tech_stack.get("core_technologies", []) or []
    if not isinstance(raw_items, list):
        raw_items = []

    for item in raw_items:
        value = str(item).strip()
        if value and value.lower() not in seen:
            normalized.append(value)
            seen.add(value.lower())

    for key in ("frontend", "backend", "database", "infrastructure", "mobile"):
        value = str(tech_stack.get(key, "")).strip()
        if not value:
            continue
        candidates = [part.strip() for part in re.split(r"[/,]| and ", value) if part.strip()]
        for candidate in candidates:
            lowered = candidate.lower()
            if lowered not in seen:
                normalized.append(candidate)
                seen.add(lowered)

    return normalized[:8]


def _infer_integration_count(requirements: list[dict[str, Any]]) -> int:
    count = 0
    for item in requirements:
        text = f"{item.get('statement', '')} {item.get('category', '')} {item.get('module', '')}".lower()
        if any(keyword in text for keyword in ("integrat", "webhook", "erp", "crm", "payment", "sms", "email")):
            count += 1
    return min(12, max(0, count))


def _fallback_architecture_plan(tech_stack: dict[str, Any], requirements: list[dict[str, Any]]) -> dict[str, Any]:
    integrations = _infer_integration_count(requirements)
    req_count = len(requirements or [])

    style = "modular monolith"
    if integrations >= 6 or req_count >= 35:
        style = "microservices with api gateway"

    frontend = str(tech_stack.get("frontend") or "Web app (SPA)").strip() or "Web app (SPA)"
    backend = str(tech_stack.get("backend") or "API service").strip() or "API service"
    database = str(tech_stack.get("database") or "PostgreSQL").strip() or "PostgreSQL"
    infra = str(tech_stack.get("infrastructure") or "Docker + managed cloud").strip() or "Docker + managed cloud"
    security = str(tech_stack.get("security") or "JWT + RBAC").strip() or "JWT + RBAC"

    adrs: list[dict[str, Any]] = [
        {
            "id": "ADR-001",
            "title": "Choose primary application style",
            "status": "Accepted",
            "decision": f"Use a {style} approach to balance delivery speed and long-term maintainability.",
            "rationale": [
                "Keeps the first release simpler to build and operate.",
                "Supports growth by allowing later separation of high-change areas if needed.",
            ],
            "consequences_positive": ["Faster initial delivery", "Lower operational overhead early"],
            "consequences_negative": ["May require refactoring if scaling demands rapid service separation"],
        },
        {
            "id": "ADR-002",
            "title": "Select primary database",
            "status": "Accepted",
            "decision": f"Use {database} as the primary system of record for core data.",
            "rationale": ["Reliable transactions for business-critical records", "Strong ecosystem and tooling"],
            "consequences_positive": ["Stable data integrity", "Straightforward backups and reporting"],
            "consequences_negative": ["Requires disciplined schema and query practices as features expand"],
        },
        {
            "id": "ADR-003",
            "title": "Define authentication and authorization",
            "status": "Accepted",
            "decision": f"Use {security} as the baseline access pattern across the platform.",
            "rationale": ["Clear access control model for roles", "Supports incremental hardening (MFA/SSO) when required"],
            "consequences_positive": ["Consistent permission checks", "Reduced security regressions"],
            "consequences_negative": ["Requires upfront role/permission definitions from stakeholders"],
        },
        {
            "id": "ADR-004",
            "title": "Standardize API approach",
            "status": "Accepted",
            "decision": "Use REST APIs with consistent error handling and pagination for all clients.",
            "rationale": ["Predictable patterns for frontend and integrations", "Simpler onboarding for new developers"],
            "consequences_positive": ["Cleaner contracts", "Easier testing and observability"],
            "consequences_negative": ["Some complex queries may need specialized endpoints"],
        },
        {
            "id": "ADR-005",
            "title": "Deployment and operations baseline",
            "status": "Accepted",
            "decision": f"Deploy using {infra}, with logging/metrics and automated rollbacks for safe releases.",
            "rationale": ["Repeatable deployments", "Reduces downtime risk during releases"],
            "consequences_positive": ["More predictable releases", "Faster incident response"],
            "consequences_negative": ["Requires initial CI/CD and monitoring setup effort"],
        },
    ]

    plan = {
        "architecture_summary": {
            "style": style,
            "deployment": infra,
            "database": f"{database} + Redis (cache)",
            "frontend": frontend,
            "integrations": integrations,
            "adrs_created": len(adrs),
        },
        "components": {
            "services": 6 if "microservices" in style else 3,
            "databases": 1,
            "message_queues": 1 if integrations >= 4 else 0,
            "external_apis": integrations,
        },
        "technology_stack": {
            "frontend": [frontend] if frontend else [],
            "backend": [backend] if backend else [],
            "database": [database, "Redis"] if database else ["Redis"],
            "infrastructure": [infra] if infra else [],
        },
        "scalability_targets": {
            "max_concurrent_users": 10000 if req_count >= 35 else 3000,
            "max_requests_per_second": 1000 if req_count >= 35 else 300,
            "auto_scaling_configured": True,
        },
        "security_controls": {
            "authentication": security,
            "authorization": "RBAC with least-privilege permission mapping",
            "encryption": "TLS in transit + encryption at rest for sensitive fields",
            "compliance": [],
        },
        "performance_targets": {
            "api_response_p95": "200ms",
            "page_load_p95": "2s",
            "database_query_p95": "50ms",
        },
        "adrs": adrs,
        "ready_for_estimation": True,
    }
    return ArchitecturePlan.model_validate(plan).model_dump()


def _invoke_raw_estimation_llm(
    requirements: list[dict[str, Any]],
    tech_stack: dict[str, Any],
    model_name: str,
) -> RawEstimationOutput:
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set.")

    requirement_lines = "\n".join(
        f"- {item.get('module', 'Core Platform')}: {item.get('statement', '')}"
        for item in requirements
        if item.get("statement")
    )
    technology_context = ", ".join(_normalize_core_technologies(tech_stack)) or "No preferred technology stack supplied."

    llm = ChatOpenAI(
        model=model_name,
        temperature=0.1,
        api_key=api_key,
    ).with_structured_output(RawEstimationOutput, method="json_schema")

    chain = build_raw_estimation_prompt() | llm
    result = chain.invoke(
        {
            "requirement_lines": requirement_lines,
            "technology_context": technology_context,
        }
    )
    if isinstance(result, RawEstimationOutput):
        return result
    if isinstance(result, dict):
        return RawEstimationOutput.model_validate(result)
    raise RuntimeError("Estimation node received an unexpected raw estimation response shape.")


def _merge_raw_estimation_into_modules(
    raw_output: RawEstimationOutput,
    fallback_module_estimates: list[dict[str, Any]],
    requirements: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    fallback_map = {item["module"]: dict(item) for item in fallback_module_estimates}
    requirements_by_module: dict[str, list[dict[str, Any]]] = {}
    for requirement in requirements:
        requirements_by_module.setdefault(requirement.get("module", "Core Platform"), []).append(requirement)
    merged: list[dict[str, Any]] = []

    for item in raw_output.module_estimates:
        fallback = fallback_map.get(item.module)
        if not fallback:
            continue
        raw_hours = int(item.raw_hours)
        raw_feature_estimates = [
            {
                "feature": feature.feature.strip(),
                "rawHours": int(feature.raw_hours),
                "hours": int(feature.raw_hours),
                "personWeeks": round(int(feature.raw_hours) / 40, 2),
                "notes": feature.notes.strip(),
            }
            for feature in item.feature_estimates
            if feature.feature.strip()
        ]
        if not raw_feature_estimates:
            fallback_requirements = requirements_by_module.get(item.module, [])
            raw_feature_estimates = [
                {
                    "feature": str(requirement.get("statement", "")).strip(),
                    "rawHours": int(requirement.get("estimatedHours") or 0),
                    "hours": int(requirement.get("estimatedHours") or 0),
                    "personWeeks": round(int(requirement.get("estimatedHours") or 0) / 40, 2),
                    "notes": str(requirement.get("category", "")).strip(),
                }
                for requirement in fallback_requirements
                if str(requirement.get("statement", "")).strip()
            ]
        merged.append(
            {
                **fallback,
                "hours": raw_hours,
                "storyPoints": max(1, round(raw_hours / 6)),
                "personWeeks": round(raw_hours / 40, 1),
                "rawEstimateRationale": item.rationale.strip(),
                "featureEstimates": raw_feature_estimates,
            }
        )

    if not merged:
        merged = []
        for item in fallback_module_estimates:
            fallback_requirements = requirements_by_module.get(item["module"], [])
            merged.append(
                {
                    **dict(item),
                    "featureEstimates": [
                        {
                            "feature": str(requirement.get("statement", "")).strip(),
                            "rawHours": int(requirement.get("estimatedHours") or 0),
                            "hours": int(requirement.get("estimatedHours") or 0),
                            "personWeeks": round(int(requirement.get("estimatedHours") or 0) / 40, 2),
                            "notes": str(requirement.get("category", "")).strip(),
                        }
                        for requirement in fallback_requirements
                        if str(requirement.get("statement", "")).strip()
                    ],
                }
            )
        return merged

    merged_modules = {item["module"] for item in merged}
    for item in fallback_module_estimates:
        if item["module"] not in merged_modules:
            fallback_requirements = requirements_by_module.get(item["module"], [])
            merged.append(
                {
                    **dict(item),
                    "featureEstimates": [
                        {
                            "feature": str(requirement.get("statement", "")).strip(),
                            "rawHours": int(requirement.get("estimatedHours") or 0),
                            "hours": int(requirement.get("estimatedHours") or 0),
                            "personWeeks": round(int(requirement.get("estimatedHours") or 0) / 40, 2),
                            "notes": str(requirement.get("category", "")).strip(),
                        }
                        for requirement in fallback_requirements
                        if str(requirement.get("statement", "")).strip()
                    ],
                }
            )
    return merged


def _calibrate_feature_estimates(
    raw_module_estimates: list[dict[str, Any]],
    calibrated_module_estimates: list[dict[str, Any]],
    historical_guidance: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    return calibrate_feature_breakdown(raw_module_estimates, calibrated_module_estimates, historical_guidance)


def _build_cost_summary(
    raw_module_estimates: list[dict[str, Any]],
    calibrated_module_estimates: list[dict[str, Any]],
    calibration: dict[str, Any],
    hourly_rate_usd: int = 15,
) -> dict[str, Any]:
    raw_hours = round(sum(float(item.get("hours", 0)) for item in raw_module_estimates))
    adjusted_hours = round(sum(float(item.get("hours", 0)) for item in calibrated_module_estimates))
    return {
        "mathFirewallApplied": True,
        "hourlyRateUSD": hourly_rate_usd,
        "rawHours": raw_hours,
        "adjustedHours": adjusted_hours,
        "rawCostUSD": raw_hours * hourly_rate_usd,
        "finalCostUSD": adjusted_hours * hourly_rate_usd,
        "calibrationInputs": {
            "nonFunctionalFactor": calibration.get("nonFunctionalFactor"),
            "ambiguityFactor": calibration.get("ambiguityFactor"),
            "benchmarkScale": calibration.get("benchmarkScale"),
        },
    }


FORBIDDEN_DELIVERY_ROLE_TERMS = {
    "project manager",
    "product manager",
    "delivery manager",
    "business analyst",
    "scrum master",
    "developer",
    "engineer",
    "architect",
    "qa",
    "devops",
    "technical lead",
    "tester",
}


def _normalize_project_name(raw_name: str, fallback: str) -> str:
    cleaned = raw_name.strip()
    if cleaned:
        return Path(cleaned).stem
    return Path(fallback).stem


def _ensure_three_paragraphs(text: str) -> str:
    paragraphs = [item.strip() for item in text.split("\n\n") if item.strip()]
    if len(paragraphs) >= 3:
        return "\n\n".join(paragraphs[:3])
    if len(paragraphs) == 2:
        paragraphs.append("The delivery is aligned to stakeholder priorities and operational continuity.")
    elif len(paragraphs) == 1:
        paragraphs.append("The proposed platform addresses the scope through structured workflows and clarity.")
        paragraphs.append("The solution is designed to scale while meeting governance, security, and usability needs.")
    return "\n\n".join(paragraphs)


def _infer_domain_context(document: dict[str, Any]) -> DomainContext:
    raw_text = str(document.get("raw", "") or "")
    lowered = raw_text.lower()

    # With NLP disabled, infer domain and constraints from the raw text only (lightweight heuristics).
    domain = "Digital Platform"
    if any(token in lowered for token in ("pharmacy", "patient", "clinic", "hospital", "healthcare")):
        domain = "Healthcare Platform"
    elif any(token in lowered for token in ("payment", "wallet", "fintech", "invoice", "billing")):
        domain = "Fintech Platform"
    elif any(token in lowered for token in ("government", "agency", "citizen", "public sector")):
        domain = "Government Digital Service"

    normalized_constraints: list[str] = []
    for token in ("tbd", "to be decided", "to be confirmed", "as applicable", "later"):
        if token in lowered:
            normalized_constraints.append(f"Clarify scope for: {token}")
        if len(normalized_constraints) >= 4:
            break

    normalized_integrations: list[str] = []
    for token in ("erp", "crm", "accounting", "payment", "sms", "email", "whatsapp"):
        if token in lowered:
            normalized_integrations.append(token.upper() if token in {"erp", "crm"} else token.title())
        if len(normalized_integrations) >= 4:
            break

    return DomainContext(
        domain=domain,
        summary="The project requires a structured digital solution aligned to the submitted requirements.",
        business_goals=[BusinessGoal(goal="Translate the submitted requirements into an implementation-ready scope.")],
        constraints=[
            ConstraintItem(constraint=item, impact="Needs clarification before final scoping.")
            for item in normalized_constraints
        ],
        integrations=[IntegrationSurface(name=item, kind="external_system") for item in normalized_integrations],
        compliance_requirements=[],
        success_metrics=["Approved scope", "Estimate confidence", "Implementation readiness"],
    )


def _ensure_raw_document_in_state(state: RequirementStudioState) -> dict[str, Any]:
    document = state.get("raw_document")
    if isinstance(document, dict) and str(document.get("raw", "")).strip():
        return copy.deepcopy(document)

    storage_path = str(state.get("storage_path", "")).strip()
    if not storage_path:
        raise RuntimeError("Workflow state is missing both raw_document and storage_path.")

    document = read_supported_file(storage_path)
    combined_text = str(state.get("combined_text", "")).strip()
    if combined_text:
        document["raw"] = combined_text
        document["lines"] = [line.strip() for line in combined_text.splitlines() if line.strip()]
    return document


def _sanitize_user_roles(roles: list[UserRole]) -> list[UserRole]:
    cleaned: list[UserRole] = []
    for role in roles:
        role_name = re.sub(r"\s+", " ", role.role_name.strip().lower())
        permissions = role.permissions.strip()
        if not role_name:
            continue
        if any(term in role_name for term in FORBIDDEN_DELIVERY_ROLE_TERMS):
            continue
        cleaned.append(UserRole(role_name=role.role_name.strip(), permissions=permissions))
    if not cleaned:
        cleaned.append(UserRole(role_name="Business User", permissions="Uses the platform to complete scoped workflows."))
    return cleaned[:6]


def _build_requirements_from_features(
    feature_categories: list[FeatureCategory],
    source_title: str,
) -> list[dict[str, Any]]:
    requirements: list[dict[str, Any]] = []
    index = 1
    for category in feature_categories:
        for feature in category.features:
            raw_statement = clean_requirement_candidate(feature.feature)
            if not is_actionable_requirement_line(raw_statement):
                continue
            # Guardrail: never treat discovery Q&A / clarifications as a "feature".
            # Those lines often contain "?:", and they should feed assumptions/constraints, not WBS rows.
            if "?: " in raw_statement or raw_statement.strip().endswith("?"):
                continue
            if re.match(r"^(which|what|who|when|where|why|how)\b", raw_statement.strip(), flags=re.I):
                continue
            category_key = classify_requirement(raw_statement or category.category_name)
            statement = _analyst_requirement_statement(raw_statement, category_key, category.category_name)
            if not statement or not is_actionable_requirement_line(statement):
                continue
            if "?: " in statement or statement.strip().endswith("?"):
                continue
            category_key = classify_requirement(statement)
            requirement_kind = requirement_type(statement)
            category_module = str(category.category_name or "").strip()
            # Prefer the category name as the module when it looks like a real business module/department.
            # This yields richer module-level estimates than collapsing into a few generic buckets.
            generic_modules = {
                "core platform",
                "integration",
                "integrations",
                "security",
                "ui",
                "ai",
                "performance",
                "workspace ui",
            }
            if category_module and category_module.lower() not in generic_modules and len(category_module) <= 80:
                module = category_module
            else:
                module = to_module_name(category_key)
            dependency_hints = infer_dependency_hints(statement, module)
            requirements.append(
                {
                    "id": f"REQ-{index:03d}",
                    "statement": statement,
                    "sourceFeature": raw_statement,
                    "type": requirement_kind,
                    "category": category_key,
                    "module": module,
                    "source": source_title,
                    "dependencyHints": dependency_hints,
                }
            )
            index += 1
    return requirements


def _clean_requirement_fragment(text: str) -> str:
    raw = str(text or "").strip()
    # Strip markdown table row formatting like: "| Dept | Requirements |"
    if raw.startswith("|") and raw.endswith("|") and raw.count("|") >= 4:
        parts = [p.strip() for p in raw.strip("|").split("|")]
        # Drop divider-only segments.
        parts = [p for p in parts if p and not re.fullmatch(r"[-:\s]+", p)]
        if len(parts) >= 2:
            raw = parts[1]
        else:
            raw = " ".join(parts)

    cleaned = re.sub(r"\s+", " ", raw)
    cleaned = cleaned.strip(" -:*")
    cleaned = re.sub(r"^(?:\d+[\.\)]\s*)", "", cleaned)
    return cleaned.strip(" .")


def _extract_department_table_feature_categories(markdown_text: str) -> list[FeatureCategory]:
    """
    Parse a Markdown table with headers "Department" and "Requirements" (from LlamaParse)
    and convert it into feature categories that preserve the original scope.
    """
    text = str(markdown_text or "")
    if not text:
        return []

    lines = [line.rstrip() for line in text.splitlines()]
    header_idx = -1
    for i, line in enumerate(lines):
        if "| Department" in line and "| Requirements" in line:
            header_idx = i
            break
    if header_idx < 0:
        return []

    out: list[FeatureCategory] = []
    # Table rows start after the header + separator line.
    for row in lines[header_idx + 2 :]:
        if not row.strip().startswith("|"):
            break
        # Skip separator rows.
        if set(row.strip()) <= {"|", "-", ":", " "}:
            continue

        parts = [p.strip() for p in row.strip().strip("|").split("|")]
        parts = [p for p in parts if p]
        if len(parts) < 2:
            continue
        dept = parts[0]
        reqs = parts[1]
        if not dept or not reqs:
            continue

        # Split requirements cell into atomic features.
        items = [x.strip() for x in re.split(r",|;|\u2022", reqs) if x and x.strip()]
        features: list[FeatureItem] = []
        for item in items:
            # Make it pass actionable checks without losing the original meaning.
            # We keep this as "Support <capability> for <dept>" and later normalize in analyst step.
            features.append(FeatureItem(feature=f"Support {item} for {dept}"))

        if not features:
            continue
        out.append(FeatureCategory(category_name=f"ERP/CRM - {dept}", features=features[:40]))

    return out


def _is_vague_requirement_statement(text: str) -> bool:
    cleaned = _clean_requirement_fragment(text).lower()
    if not cleaned:
        return True

    generic_terms = {
        "dashboard",
        "reporting",
        "reports",
        "analytics",
        "user management",
        "management",
        "security",
        "integration",
        "integrations",
        "workflow",
        "approval",
        "notifications",
        "settings",
        "admin panel",
        "portal",
    }
    if cleaned in generic_terms:
        return True

    token_count = len(re.findall(r"[a-z0-9]+", cleaned))
    if token_count <= 2:
        return True

    if not re.search(
        r"\b(login|register|create|update|approve|submit|upload|download|export|sync|notify|view|track|manage|assign|configure|search|filter|reset|verify|process|generate|schedule|monitor|capture|store|route)\b",
        cleaned,
    ):
        if token_count <= 5:
            return True
    return False


def _analyst_requirement_statement(statement: str, category_key: str, module_name: str) -> str:
    cleaned = _clean_requirement_fragment(statement)
    lower = cleaned.lower()
    if not cleaned:
        return f"The system must support the core {module_name.lower()} workflow with validation, status tracking, and exception handling."

    if lower.startswith(("the system must", "the platform must", "the solution must", "users must be able to", "admins must be able to")):
        normalized = cleaned[:1].upper() + cleaned[1:]
        return normalized if normalized.endswith(".") else f"{normalized}."

    # If the statement is already specific/actionable, keep it specific.
    # Over-templating destroys scope detail and produces weak estimates.
    if not _is_vague_requirement_statement(cleaned):
        normalized = cleaned[:1].upper() + cleaned[1:]
        module_clean = _clean_requirement_fragment(module_name)
        if module_clean and module_clean.lower() not in {"core platform", "integrations", "security", "ui", "ai"}:
            return f"The system must support {module_clean}: {normalized}."
        return normalized if normalized.endswith(".") else f"The system must support {normalized}."

    if any(term in lower for term in ("login", "sign in", "signup", "register", "password", "otp", "mfa", "sso", "authentication", "auth")):
        return "The system must authenticate users securely, enforce role-based access, and support account recovery or verification flows."
    if any(term in lower for term in ("dashboard", "analytics", "kpi", "report", "reporting", "export")):
        return "The system must provide role-based dashboards and reports with filters, drill-down views, and exportable results for operational decision-making."
    if any(term in lower for term in ("integration", "api", "webhook", "sync", "connector")):
        return "The system must exchange data with required external systems through validated integrations, track sync status, and surface retryable failures."
    if any(term in lower for term in ("upload", "import", "file", "csv", "excel", "document")):
        return "The system must validate uploaded files, map incoming data into internal records, and show row-level errors or processing status to users."
    if any(term in lower for term in ("approval", "workflow", "queue", "status")):
        return "The system must route records through defined workflow stages, capture approvals or rejections, and maintain an auditable status history."
    if any(term in lower for term in ("notification", "email", "sms", "alert", "reminder")):
        return "The system must send contextual notifications for key events, include the relevant record status, and prevent duplicate or silent failures."
    if any(term in lower for term in ("profile", "account", "user", "role", "permission")):
        return "The system must let administrators manage user accounts, role-based permissions, and profile details with clear validation and auditability."
    if any(term in lower for term in ("payment", "invoice", "billing", "transaction")):
        return "The system must process financial transactions securely, persist payment status, and handle failed or pending transaction states clearly."
    if any(term in lower for term in ("search", "filter", "sort", "list")):
        return "The system must let users search, filter, and review records efficiently with accurate result counts and relevant sorting options."
    if any(term in lower for term in ("security", "audit", "encryption", "compliance")):
        return "The system must protect sensitive actions and data through audit logging, access controls, and compliance-aligned security safeguards."

    if _is_vague_requirement_statement(cleaned):
        return f"The system must support {cleaned.lower()} with clear business rules, user-visible status, validation, and exception handling."

    return f"The system must support {cleaned[:1].lower() + cleaned[1:]}."


MOSCOW_LEVELS = ("Must Have", "Should Have", "Could Have", "Won't Have")
COMPLEXITY_LEVELS = ("Low", "Medium", "High", "Very High")


def _requirement_title(statement: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(statement or "").strip())
    if not cleaned:
        return "Requirement"
    cleaned = re.sub(r"^(the system|platform|app)\s+(must|should|shall)\s+", "", cleaned, flags=re.I)
    cleaned = cleaned.strip(" .:-")
    if len(cleaned) > 72:
        cleaned = cleaned[:69].rstrip(" ,.;:-") + "..."
    return cleaned[:1].upper() + cleaned[1:]


def _derive_priority(statement: str, requirement_kind: str, category_key: str, risk_flags: dict[str, list[str]]) -> str:
    lower = str(statement or "").lower()
    if any(term in lower for term in ("must", "required", "mandatory", "shall")):
        return "Must Have"
    if requirement_kind == "non-functional":
        if any(term in lower for term in ("security", "compliance", "gdpr", "hipaa", "pci", "soc2", "audit")):
            return "Must Have"
        return "Should Have"
    if category_key in {"security", "integrations"}:
        return "Must Have"
    if risk_flags.get("red"):
        return "Must Have"
    if any(term in lower for term in ("report", "export", "analytics", "dashboard")):
        return "Should Have"
    if any(term in lower for term in ("nice to have", "optional", "future")):
        return "Could Have"
    return "Should Have"


def _derive_complexity(statement: str, dependency_hints: dict[str, Any], requirement_kind: str) -> str:
    lower = str(statement or "").lower()
    hinted_modules = dependency_hints.get("modules", []) or []
    hinted_phrases = dependency_hints.get("phrases", []) or []

    high_terms = ("real-time", "websocket", "sse", "payment", "ocr", "ml", "ai", "migration", "sync", "multi-tenant")
    medium_terms = ("integration", "api", "export", "import", "report", "audit", "role-based", "rbac", "mfa", "sso")

    score = 1
    if requirement_kind == "non-functional":
        score += 1
    if hinted_modules:
        score += 1
    if any(term in lower for term in high_terms):
        score += 2
    elif any(term in lower for term in medium_terms):
        score += 1
    if any(term in lower for term in ("complex", "advanced", "custom", "high volume", "at scale")):
        score += 1
    if hinted_phrases:
        score += 1

    if score >= 5:
        return "Very High"
    if score >= 4:
        return "High"
    if score >= 2:
        return "Medium"
    return "Low"


def _default_role_for_requirement(statement: str, category_key: str, extracted_roles: list[dict[str, Any]]) -> str:
    lower = str(statement or "").lower()
    if category_key == "security" or any(term in lower for term in ("admin", "role", "permission", "mfa", "sso", "audit")):
        return "system administrator"
    if any(term in lower for term in ("report", "analytics", "dashboard", "kpi", "export")):
        return "manager"
    if extracted_roles:
        candidate = extracted_roles[0].get("role_name") or extracted_roles[0].get("role") or "user"
        return str(candidate).strip().lower() or "user"
    return "user"


def _requirement_user_story(statement: str, role: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(statement or "").strip()).rstrip(".")
    lower = cleaned.lower()
    benefit = "we can complete the workflow reliably"
    if any(term in lower for term in ("security", "audit", "compliance", "mfa", "encryption")):
        benefit = "we meet security and compliance expectations"
    elif any(term in lower for term in ("report", "analytics", "dashboard", "export")):
        benefit = "we can make decisions with timely and accurate visibility"
    elif any(term in lower for term in ("integration", "api", "webhook", "sync")):
        benefit = "data moves reliably between systems without manual reconciliation"
    elif any(term in lower for term in ("workflow", "approval", "queue", "status")):
        benefit = "work moves through the right approval path without losing traceability"
    elif any(term in lower for term in ("upload", "import", "file")):
        benefit = "we can capture source data quickly and resolve invalid records early"
    action = re.sub(r"^(the system|platform|solution)\s+must\s+", "", lower, flags=re.I)
    return f"As a {role}, I want to {action}, so that {benefit}."


def _acceptance_criteria(statement: str, role: str, requirement_kind: str) -> list[str]:
    cleaned = re.sub(r"\s+", " ", str(statement or "").strip()).rstrip(".")
    if not cleaned:
        return ["Given the system is available", "When a user performs an action", "Then the system responds as expected"]

    given = f"Given a {role} is using the system"
    lower = cleaned.lower()
    when = f"When they try to {re.sub(r'^(the system|platform|solution)\\s+must\\s+', '', lower, flags=re.I)}"
    then = "Then the system completes the action, validates the input, and shows a clear success or error state"
    if requirement_kind == "non-functional":
        given = "Given the system is under normal load"
        when = f"When the system performs {cleaned.lower()}"
        then = "Then it meets the stated non-functional target consistently"
    elif any(term in lower for term in ("report", "dashboard", "analytics", "export")):
        then = "Then the user can view the correct filtered data and export or inspect the result without missing records"
    elif any(term in lower for term in ("integration", "api", "webhook", "sync")):
        then = "Then the integration exchange is validated, the status is recorded, and failures are surfaced for retry or review"
    elif any(term in lower for term in ("upload", "import", "file")):
        then = "Then valid records are processed, invalid rows are explained clearly, and the user can track processing status"
    elif any(term in lower for term in ("workflow", "approval", "queue", "status")):
        then = "Then the record moves to the correct next state, approvers can see the decision trail, and exceptions are traceable"
    elif any(term in lower for term in ("security", "mfa", "sso", "audit", "permission")):
        then = "Then access is enforced correctly, unauthorized actions are blocked, and security-relevant events are logged"
    return [given, when, then]


def _non_functional_category(statement: str) -> str:
    lower = str(statement or "").lower()
    if any(term in lower for term in ("latency", "response time", "throughput", "concurrent", "performance", "real-time", "sla")):
        return "Performance"
    if any(term in lower for term in ("security", "mfa", "sso", "rbac", "audit", "encryption", "gdpr", "hipaa", "pci", "soc2")):
        return "Security"
    if any(term in lower for term in ("scale", "scalability", "growth", "peak", "load")):
        return "Scalability"
    if any(term in lower for term in ("uptime", "availability", "backup", "disaster recovery", "dr")):
        return "Availability"
    if any(term in lower for term in ("accessibility", "wcag", "browser", "mobile", "usability", "localization", "i18n")):
        return "Usability"
    if any(term in lower for term in ("maintain", "documentation", "testing", "deploy", "release")):
        return "Maintainability"
    if any(term in lower for term in ("api", "integration", "rate limit", "webhook", "sync")):
        return "Integration"
    return "Security"


def _build_assumptions_log(
    input_collection: dict[str, Any],
    missing_categories: list[str],
    risk_flags: dict[str, list[str]],
) -> list[dict[str, Any]]:
    assumptions: list[dict[str, Any]] = []
    seed_items: list[str] = []
    seed_items.extend([str(item).strip() for item in missing_categories if str(item).strip()])
    seed_items.extend([str(item).strip() for item in (risk_flags.get("yellow") or []) if str(item).strip()])
    seen: set[str] = set()
    for item in seed_items:
        lowered = item.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        assumptions.append(
            {
                "assumptionId": f"ASM-{len(assumptions) + 1:03d}",
                "description": item[:160],
                "impactIfWrong": "May change scope, timeline, or estimation confidence.",
                "howToValidate": "Confirm with stakeholders during discovery or requirements review.",
                "owner": "Client stakeholder",
            }
        )
        if len(assumptions) == 12:
            break

    if not assumptions:
        assumptions.append(
            {
                "assumptionId": "ASM-001",
                "description": "Stakeholders will confirm scope priorities before estimation is finalized.",
                "impactIfWrong": "May introduce scope changes after estimation.",
                "howToValidate": "Confirm priorities in a review meeting.",
                "owner": "Client stakeholder",
            }
        )
    return assumptions


def _infer_requirement_dependencies(enriched: list[dict[str, Any]]) -> None:
    keyword_index: list[tuple[str, str]] = []
    for item in enriched:
        statement = str(item.get("statement", "")).lower()
        if "login" in statement or "register" in statement or "sign" in statement:
            keyword_index.append(("auth", str(item.get("id", ""))))
        if "profile" in statement:
            keyword_index.append(("profile", str(item.get("id", ""))))
        if "integration" in statement or "api" in statement or "webhook" in statement:
            keyword_index.append(("integration", str(item.get("id", ""))))

    def first_id(token: str) -> str | None:
        for key, req_id in keyword_index:
            if key == token and req_id:
                return req_id
        return None

    for item in enriched:
        statement = str(item.get("statement", "")).lower()
        deps: list[str] = []
        if any(term in statement for term in ("mfa", "otp", "sso")):
            auth_id = first_id("auth")
            if auth_id:
                deps.append(auth_id)
            profile_id = first_id("profile")
            if profile_id and profile_id not in deps:
                deps.append(profile_id)
        if "payment" in statement or "stripe" in statement:
            auth_id = first_id("auth")
            if auth_id and auth_id not in deps:
                deps.append(auth_id)
            integration_id = first_id("integration")
            if integration_id and integration_id not in deps:
                deps.append(integration_id)
        item["dependencies"] = deps


def _parse_transaction_volume(text: str) -> tuple[str, str]:
    cleaned = re.sub(r"\s+", " ", str(text or "").strip())
    if not cleaned:
        return ("TBD", "TBD")
    lower = cleaned.lower()
    frequency = "TBD"
    if "per day" in lower or "/day" in lower or "daily" in lower:
        frequency = "Daily"
    elif "per month" in lower or "/month" in lower or "monthly" in lower:
        frequency = "Monthly"
    elif "per hour" in lower or "/hour" in lower or "hourly" in lower:
        frequency = "Hourly"
    return (cleaned, frequency)


def _derive_data_flows(enriched: list[dict[str, Any]], input_collection: dict[str, Any]) -> list[dict[str, Any]]:
    flows: list[dict[str, Any]] = []
    trigger_terms = ("submit", "upload", "import", "export", "sync", "approve", "process", "payment", "notify")
    volume_hint, frequency_hint = _parse_transaction_volume(
        (input_collection.get("businessContext", {}) or {}).get("expected_transaction_volume", "")
    )
    for item in enriched:
        statement = str(item.get("statement", "")).strip()
        if not statement:
            continue
        lower = statement.lower()
        if not any(term in lower for term in trigger_terms):
            continue
        if item.get("complexity") not in {"High", "Very High"} and len(flows) >= 6:
            continue
        flow_id = f"DF-{len(flows) + 1:03d}"
        flows.append(
            {
                "flowId": flow_id,
                "trigger": statement[:120],
                "source": "User interface or upstream system",
                "transformations": {
                    "validation_rules": ["Required fields", "Basic format checks", "Permission checks"],
                    "business_logic": ["Apply workflow rules", "Route to the next step based on policy"],
                    "calculations": ["Totals and derived fields (if applicable)"],
                    "formatting": ["Normalize values for storage and reporting"],
                },
                "destinations": ["Primary database", "Notifications service (if configured)", "Integrated systems (if required)"],
                "volume": volume_hint,
                "frequency": frequency_hint,
                "errorHandling": "Validation failures return clear messages; external API failures are queued for retry and escalated after repeated failures.",
                "security": "HTTPS transport, access control by role, and encryption at rest for sensitive fields where required.",
                "requirementId": item.get("id", ""),
            }
        )
        if len(flows) == 15:
            break
    return flows


def _summarize_phase4(enriched: list[dict[str, Any]]) -> dict[str, Any]:
    functional = [item for item in enriched if item.get("type") == "functional"]
    non_functional = [item for item in enriched if item.get("type") == "non-functional"]

    def count_priority(items: list[dict[str, Any]], name: str) -> int:
        return sum(1 for item in items if item.get("priority") == name)

    def count_complexity(items: list[dict[str, Any]], level: str) -> int:
        return sum(1 for item in items if item.get("complexity") == level)

    nfr_categories: dict[str, int] = defaultdict(int)
    for item in non_functional:
        nfr_categories[str(item.get("nonFunctionalCategory", "Security"))] += 1

    return {
        "requirements_summary": {
            "functional": {
                "total": len(functional),
                "must_have": count_priority(functional, "Must Have"),
                "should_have": count_priority(functional, "Should Have"),
                "could_have": count_priority(functional, "Could Have"),
                "complexity": {
                    "low": count_complexity(functional, "Low"),
                    "medium": count_complexity(functional, "Medium"),
                    "high": count_complexity(functional, "High"),
                    "very_high": count_complexity(functional, "Very High"),
                },
            },
            "non_functional": {
                "performance": nfr_categories.get("Performance", 0),
                "security": nfr_categories.get("Security", 0),
                "scalability": nfr_categories.get("Scalability", 0),
                "availability": nfr_categories.get("Availability", 0),
                "usability": nfr_categories.get("Usability", 0),
                "maintainability": nfr_categories.get("Maintainability", 0),
                "integration": nfr_categories.get("Integration", 0),
            },
        },
        "critical_path_identified": True,
        "ready_for_review": True,
    }


def _phase4_enrich_requirements(
    requirements: list[dict[str, Any]],
    extracted_user_roles: list[dict[str, Any]],
    input_collection: dict[str, Any],
    triage_payload: dict[str, Any],
    missing_categories: list[str],
    contradictions: list[dict[str, str]],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    risk_flags = triage_payload.get("risk_flags") or {}
    enriched_raw: list[dict[str, Any]] = []

    assumptions_log = _build_assumptions_log(input_collection, missing_categories, risk_flags)
    default_assumption_id = assumptions_log[0]["assumptionId"] if assumptions_log else ""

    functional_index = 0
    nfr_index = 0
    for item in requirements:
        statement = str(item.get("statement", "")).strip()
        if not statement:
            continue
        requirement_kind = str(item.get("type", "functional")).strip() or "functional"
        category_key = str(item.get("category", "")).strip() or "core-platform"
        dependency_hints = item.get("dependencyHints", {}) or {}
        role = _default_role_for_requirement(statement, category_key, extracted_user_roles)
        priority = _derive_priority(statement, requirement_kind, category_key, risk_flags)
        complexity = _derive_complexity(statement, dependency_hints, requirement_kind)

        if requirement_kind == "non-functional":
            nfr_index += 1
            req_code = f"NFR-{nfr_index:03d}"
        else:
            functional_index += 1
            req_code = f"FR-{functional_index:03d}"

        assumption_ids: list[str] = []
        lower = statement.lower()
        if default_assumption_id and any(term in lower for term in ("integration", "api", "webhook", "security", "audit", "mfa", "sso", "performance", "latency", "sla")):
            assumption_ids.append(default_assumption_id)

        enriched_raw.append(
            {
                **item,
                "reqId": req_code,
                "title": _requirement_title(statement),
                "userStory": _requirement_user_story(statement, role),
                "acceptanceCriteria": _acceptance_criteria(statement, role, requirement_kind),
                "priority": priority,
                "complexity": complexity,
                "dependencies": [],
                "assumptions": assumption_ids,
                "sourceFeature": item.get("sourceFeature", statement),
                "source": item.get("source", ""),
                "estimationStatus": "Not Started",
                "nonFunctionalCategory": _non_functional_category(statement) if requirement_kind == "non-functional" else None,
                "analysisNotes": [],
                "ambiguityFlags": [],
                "businessRules": [],
            }
        )

    _infer_requirement_dependencies(enriched_raw)

    # Dedupe: keep first occurrence, mark duplicates for visibility, and remove duplicates from the final set.
    deduped: list[dict[str, Any]] = []
    duplicates: list[dict[str, Any]] = []
    seen_keys: dict[str, str] = {}

    def key_for(statement: str) -> str:
        normalized = re.sub(r"[^a-z0-9]+", " ", str(statement or "").lower()).strip()
        normalized = re.sub(r"\s+", " ", normalized)
        return normalized

    for req in enriched_raw:
        k = key_for(req.get("statement", ""))
        if not k:
            continue
        if k in seen_keys:
            duplicates.append(
                {
                    "reqId": req.get("reqId", ""),
                    "id": req.get("id", ""),
                    "duplicateOf": seen_keys[k],
                    "statement": req.get("statement", ""),
                }
            )
            continue
        seen_keys[k] = str(req.get("reqId", "") or req.get("id", ""))
        deduped.append(req)

    # Typed dependency matrix and visualization helpers
    technical_context = input_collection.get("technicalContext", {}) or {}
    business_context = input_collection.get("businessContext", {}) or {}
    existing_systems = technical_context.get("existing_systems_or_platforms", []) or []
    integration_requirements = technical_context.get("integration_requirements", []) or []
    compliance = technical_context.get("compliance_requirements", []) or []
    stakeholders = (input_collection.get("projectInformation", {}) or {}).get("stakeholder_contacts", []) or []
    timeline_constraints = (input_collection.get("projectInformation", {}) or {}).get("timeline_constraints", "") or ""
    budget_range = (input_collection.get("projectInformation", {}) or {}).get("budget_range", "") or ""

    for req in deduped:
        statement_lower = str(req.get("statement", "")).lower()
        dep_matrix = {"technical": [], "feature": [], "resource": [], "business": []}

        # Feature dependencies: the inferred REQ ids.
        dep_matrix["feature"] = list(req.get("dependencies", []) or [])

        # Technical dependencies
        if any(term in statement_lower for term in ("integration", "api", "webhook", "sync", "third-party")):
            dep_matrix["technical"].extend([str(item).strip() for item in existing_systems if str(item).strip()][:4])
            dep_matrix["technical"].extend([str(item).strip() for item in integration_requirements if str(item).strip()][:4])
        if any(term in statement_lower for term in ("database", "schema", "migration", "import", "export")):
            dep_matrix["technical"].append("Database access and schema alignment")
        if compliance and any(term in statement_lower for term in ("security", "audit", "compliance", "mfa", "encryption")):
            dep_matrix["technical"].append("Compliance controls and security review")

        # Resource dependencies
        if any(term in statement_lower for term in ("ocr", "image", "ml", "ai", "model")):
            dep_matrix["resource"].append("ML/AI specialist")
        if any(term in statement_lower for term in ("mobile", "ios", "android", "react native", "flutter")):
            dep_matrix["resource"].append("Mobile engineer")
        if any(term in statement_lower for term in ("report", "analytics", "dashboard", "kpi")):
            dep_matrix["resource"].append("Reporting/BI specialist")

        # Business dependencies
        if timeline_constraints:
            dep_matrix["business"].append("Timeline constraint confirmation")
        if budget_range:
            dep_matrix["business"].append("Budget approval/confirmation")
        if stakeholders:
            dep_matrix["business"].append("Stakeholder sign-off")
        if any(term in statement_lower for term in ("content", "copy", "assets", "data provision", "sample data")):
            dep_matrix["business"].append("Client-provided content/data")

        # Ensure uniqueness and cap size
        for key in dep_matrix:
            unique: list[str] = []
            seen: set[str] = set()
            for item in dep_matrix[key]:
                value = str(item).strip()
                lowered = value.lower()
                if value and lowered not in seen:
                    unique.append(value)
                    seen.add(lowered)
            dep_matrix[key] = unique[:10]

        req["dependencyMatrix"] = dep_matrix
        notes: list[str] = []
        ambiguity_flags: list[str] = []
        business_rules: list[str] = []
        if str(req.get("sourceFeature", "")).strip() and _is_vague_requirement_statement(str(req.get("sourceFeature", ""))):
            notes.append("Expanded from a vague source feature into a more estimation-ready requirement statement.")
        if dep_matrix.get("business"):
            ambiguity_flags.append("Business confirmation required before final estimate sign-off.")
        if any(term in statement_lower for term in ("integration", "api", "webhook", "sync")):
            business_rules.append("Only confirmed systems and data exchange directions should be included in phase-one scope.")
        if any(term in statement_lower for term in ("report", "dashboard", "analytics", "export")):
            business_rules.append("Reporting scope should identify required metrics, filters, and export formats explicitly.")
        if any(term in statement_lower for term in ("workflow", "approval", "status")):
            business_rules.append("Workflow states, approvers, and exception paths must be confirmed with stakeholders.")
        if any(term in statement_lower for term in ("security", "mfa", "sso", "permission")):
            business_rules.append("Authentication, authorization, and audit expectations must align with stakeholder policy.")
        req["analysisNotes"] = notes
        req["ambiguityFlags"] = ambiguity_flags
        req["businessRules"] = business_rules[:3]

    # Conflict detection: use explicit contradictions and simple keyword oppositions
    conflicts: list[dict[str, Any]] = []
    for c in contradictions:
        conflicts.append({"type": "contradiction", **c})
    text_blob = " ".join(str(item.get("statement", "")).lower() for item in deduped)
    if "web only" in text_blob and any(token in text_blob for token in ("ios app", "android", "mobile app")):
        conflicts.append(
            {
                "type": "scope_conflict",
                "statementA": "Web only delivery",
                "statementB": "Mobile app requirement present",
                "reason": "Delivery channels conflict; clarify whether mobile is in scope.",
            }
        )

    data_flows = _derive_data_flows(deduped, input_collection)
    summary = _summarize_phase4(deduped)

    dependency_hints_count = sum(
        len((item.get("dependencyHints", {}) or {}).get("modules", []) or []) for item in deduped
    )
    dependency_matrix_counts = {"technical": 0, "feature": 0, "resource": 0, "business": 0}
    for req in deduped:
        matrix = req.get("dependencyMatrix", {}) or {}
        dependency_matrix_counts["technical"] += len(matrix.get("technical", []) or [])
        dependency_matrix_counts["feature"] += len(matrix.get("feature", []) or [])
        dependency_matrix_counts["resource"] += len(matrix.get("resource", []) or [])
        dependency_matrix_counts["business"] += len(matrix.get("business", []) or [])

    summary["dependencies"] = {
        "technical": dependency_matrix_counts["technical"] + dependency_hints_count,
        "feature": dependency_matrix_counts["feature"],
        "resource": dependency_matrix_counts["resource"],
        "business": dependency_matrix_counts["business"],
    }
    summary["data_flows"] = data_flows
    summary["data_flows_mapped"] = len(data_flows)
    summary["assumptions_log"] = assumptions_log
    summary["open_questions_count"] = len(contradictions) + max(0, len(missing_categories) - 2)
    summary["duplicates"] = duplicates
    summary["conflicts"] = conflicts

    dependency_visualization = {
        "critical_path_features": [
            {"reqId": item.get("reqId", ""), "title": item.get("title", "")}
            for item in sorted(deduped, key=lambda r: len(r.get("dependencies", []) or []), reverse=True)[:6]
        ],
        "parallel_workstreams": [
            {"module": module, "reqIds": [r.get("reqId") for r in deduped if r.get("module") == module][:10]}
            for module in sorted({str(r.get("module", "")).strip() for r in deduped if str(r.get("module", "")).strip()})
        ][:8],
        "external_blockers": [
            {"reqId": r.get("reqId", ""), "title": r.get("title", ""), "blockers": (r.get("dependencyMatrix", {}) or {}).get("business", [])}
            for r in deduped
            if (r.get("dependencyMatrix", {}) or {}).get("business")
        ][:8],
        "quick_wins": [
            {"reqId": r.get("reqId", ""), "title": r.get("title", "")}
            for r in deduped
            if not (r.get("dependencies") or []) and r.get("priority") in {"Must Have", "Should Have"}
        ][:8],
    }
    summary["dependency_visualization"] = dependency_visualization

    # Validation gates (exactness)
    ac_ok = all(
        isinstance(r.get("acceptanceCriteria"), list)
        and len(r.get("acceptanceCriteria")) >= 3
        and str(r.get("acceptanceCriteria")[0]).lower().startswith("given")
        and str(r.get("acceptanceCriteria")[1]).lower().startswith("when")
        and str(r.get("acceptanceCriteria")[2]).lower().startswith("then")
        for r in deduped
        if r.get("type") == "functional"
    )
    no_duplicates = not duplicates
    no_conflicts = not conflicts
    summary["ready_for_review"] = bool(ac_ok and no_duplicates and no_conflicts)

    summary["extraction_summary"] = {
        "project_id": input_collection.get("projectId") or "",
        "extraction_date": datetime.now(timezone.utc).date().isoformat(),
        "requirements_summary": summary.get("requirements_summary", {}),
        "dependencies": summary.get("dependencies", {}),
        "data_flows_mapped": summary.get("data_flows_mapped", 0),
        "critical_path_identified": True,
        "ready_for_review": bool(summary["ready_for_review"]),
    }

    return deduped, summary


def _fallback_extraction_output(document: dict[str, Any]) -> ExtractionOutput:
    requirements = extract_requirements(document)
    features_by_category: dict[str, list[FeatureItem]] = {}
    for requirement in requirements:
        category_name = requirement.get("category", "core-platform")
        features_by_category.setdefault(category_name, []).append(
            FeatureItem(feature=requirement.get("statement", ""))
        )
    feature_categories = [
        FeatureCategory(category_name=key.replace("-", " ").title(), features=value)
        for key, value in features_by_category.items()
        if value
    ]

    # Minimal structured catalog so downstream feature listing exports have real rows.
    derived_features: list[ExtractedFeature] = []
    story_idx = 1
    task_idx = 1
    for i, req in enumerate(requirements[:40], start=1):
        statement = str(req.get("statement") or "").strip()
        if not statement:
            continue
        module = str(req.get("module") or req.get("category") or "Core Platform").strip() or "Core Platform"
        feature_name = statement[:110] + ("..." if len(statement) > 110 else "")
        derived_features.append(
            ExtractedFeature(
                feature_id=f"F-{i:03d}",
                module=module,
                feature_name=feature_name,
                user_stories=[
                    BddUserStory(
                        story_id=f"US-{story_idx:03d}",
                        given="a valid user is signed in",
                        when=f"they use the system to: {feature_name}",
                        then="the system completes the requested action and shows a clear result",
                        acceptance_criteria=[
                            "Valid inputs are accepted and persisted correctly.",
                            "Invalid inputs return a clear, actionable error message.",
                        ],
                    )
                ],
                technical_sub_tasks=[
                    TechnicalSubTask(
                        task_id=f"T-{task_idx:03d}",
                        description=f"Implement backend APIs and business rules for: {feature_name}",
                        layer="Backend",
                        complexity="Medium",
                    ),
                    TechnicalSubTask(
                        task_id=f"T-{task_idx + 1:03d}",
                        description=f"Build UI screens/flows for: {feature_name}",
                        layer="Frontend",
                        complexity="Medium",
                    ),
                ],
            )
        )
        story_idx += 1
        task_idx += 2
    return ExtractionOutput(
        project_name=Path(document.get("title", "Project")).stem,
        executive_summary=_ensure_three_paragraphs(
            "The client needs a consolidated solution to address current operational gaps."
        ),
        user_roles=[UserRole(role_name="Business User", permissions="Uses the platform to complete scoped workflows.")],
        feature_categories=feature_categories or [
            FeatureCategory(category_name="Core Platform", features=[FeatureItem(feature="Core scoped workflows")])
        ],
        features=derived_features,
        domain_context=_infer_domain_context(document),
        tech_stack_summary="A modern web platform with secure backend services and scalable data storage.",
    )

def _invoke_extraction_llm(document: dict[str, Any], model_name: str) -> ExtractionOutput:
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set.")

    llm = ChatOpenAI(
        model=model_name,
        temperature=0.2,
        api_key=api_key,
    ).with_structured_output(ExtractionOutput, method="json_schema")

    chain = build_extraction_prompt() | llm
    result = chain.invoke(
        {
            # NLP sentencizer is intentionally disabled; pass empty context.
            "nlp_context": "",
            "raw_text": document.get("raw", ""),
        }
    )
    if isinstance(result, ExtractionOutput):
        # Log the raw structured payload (bounded) so we can validate whether the live call is producing
        # real WBS tasks vs falling back to deterministic templates later.
        try:
            logger.info(
                "Extraction LLM returned ExtractionOutput (model=%s). payload_preview=%s",
                model_name,
                _json_preview(result.model_dump()),
            )
        except Exception:
            logger.info("Extraction LLM returned ExtractionOutput (model=%s).", model_name)
        return result
    if isinstance(result, dict):
        logger.info(
            "Extraction LLM returned dict payload (model=%s). payload_preview=%s",
            model_name,
            _json_preview(result),
        )
        try:
            return ExtractionOutput.model_validate(result)
        except ValidationError as exc:
            # This is the most common reason we fall back: the model output is close, but does not
            # satisfy the strict schema. Log a compact error + a small preview for fast debugging.
            preview = ""
            try:
                preview = str(result)[:2000]
            except Exception:
                preview = "<unprintable result>"
            logger.error(
                "Extraction LLM output failed Pydantic validation (model=%s). errors=%s preview=%s",
                model_name,
                exc.errors(),
                preview,
            )
            raise
    raise RuntimeError("Extraction node received an unexpected response shape.")


def _serialize_user_roles(roles: list[UserRole | dict[str, Any]]) -> list[dict[str, str]]:
    serialized: list[dict[str, str]] = []
    for role in roles:
        if isinstance(role, UserRole):
            serialized.append(role.model_dump())
            continue
        if isinstance(role, dict):
            role_name = str(role.get("role_name", "")).strip()
            permissions = str(role.get("permissions", "")).strip()
            if role_name and permissions:
                serialized.append({"role_name": role_name, "permissions": permissions})
    return serialized


def _derive_client_pain_points(requirements: list[dict[str, Any]], risks: list[dict[str, Any]]) -> list[str]:
    pain_points = []
    for risk in risks[:5]:
        risk_text = str(risk.get("risk", "")).strip()
        if risk_text:
            pain_points.append(risk_text)
    if not pain_points:
        for requirement in requirements[:4]:
            statement = str(requirement.get("statement", "")).strip()
            if statement:
                pain_points.append(f"Current operations depend on manual handling of: {statement}")
    return pain_points[:6]


def _build_estimation_json(
    *,
    requirements: list[dict[str, Any]],
    user_stories: list[dict[str, Any]],
    module_estimates: list[dict[str, Any]],
    timeline: dict[str, Any],
    resource_plan: list[dict[str, Any]],
    risks: list[dict[str, Any]],
    recommended_tech_stack: dict[str, Any],
    architecture_plan: dict[str, Any] | None = None,
    scope_summary: dict[str, Any],
    assumptions: list[str],
    domain_context: dict[str, Any] | None = None,
    extracted_user_roles: list[dict[str, Any]] | None = None,
    dependency_graph: dict[str, Any] | None = None,
    historical_guidance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    dependency_graph = dependency_graph or {}
    dependency_sequence = [
        f"Delivery layer {index + 1}: {', '.join(str(module) for module in layer if module)}"
        for index, layer in enumerate(dependency_graph.get("moduleExecutionLayers", []) or [])
        if layer
    ]
    critical_path_modules = dependency_graph.get("criticalPathModules", []) or []
    if critical_path_modules:
        dependency_sequence.append(
            f"Critical path modules: {', '.join(str(item) for item in critical_path_modules if item)}"
        )

    return {
        "features": [item.get("statement", "") for item in requirements if item.get("statement")][:12],
        "client_pain_points": _derive_client_pain_points(requirements, risks),
        "tech_stack": recommended_tech_stack,
        "architecture": architecture_plan or {},
        "project_objective": (
            f"Deliver a scoped software platform covering {scope_summary.get('totalRequirements', 0)} primary requirements "
            f"over {scope_summary.get('projectedDurationWeeks', 'TBD')} weeks."
        ),
        "dependency_sequence": dependency_sequence,
        "benchmark_feature_references": [
            {
                "module": str(item.get("module", "")).strip(),
                "feature": str(item.get("feature", "")).strip(),
                "reference_hours": item.get("referenceHours"),
                "source_project": str(item.get("sourceProject", "")).strip(),
            }
            for item in ((historical_guidance or {}).get("featureBenchmarkReferences", []) or [])[:8]
            if str(item.get("feature", "")).strip()
        ],
        "deliverables": [item.get("module", "") for item in module_estimates if item.get("module")],
        "deliverable_estimates": [
            {
                "name": feature.get("feature", ""),
                "hours": feature.get("hours"),
                "person_weeks": feature.get("personWeeks"),
                "story_points": max(1, round((feature.get("hours") or 0) / 6)) if feature.get("hours") else None,
                "categories": [feature.get("notes", "")] if feature.get("notes") else item.get("categories", []),
                "module": item.get("module", ""),
            }
            for item in module_estimates
            for feature in (item.get("featureEstimates", []) or [])
            if feature.get("feature")
        ] or [
            {
                "name": item.get("module", ""),
                "hours": item.get("hours"),
                "person_weeks": item.get("personWeeks"),
                "story_points": item.get("storyPoints"),
                "categories": item.get("categories", []),
                "module": item.get("module", ""),
            }
            for item in module_estimates
            if item.get("module")
        ],
        "user_roles": extracted_user_roles or [item.get("story", "") for item in user_stories[:6] if item.get("story")],
        "timeline": timeline,
        "assumptions": assumptions,
        "domain_context": domain_context or {},
        "business_context": {
            "project_name": scope_summary.get("projectName", "Project"),
            "total_estimated_hours": scope_summary.get("totalEstimatedHours"),
            "confidence_score": scope_summary.get("confidenceScore"),
        },
        "scope_summary": scope_summary,
        # Intentionally internal-only and excluded by the safe payload builder:
        "confidence_score": scope_summary.get("confidenceScore"),
        "similarity_metric": (module_estimates[0].get("storyPoints") if module_estimates else 0),
    }


def parse_document_node(state: RequirementStudioState) -> RequirementStudioState:
    storage_paths_raw = state.get("storage_paths") or [state.get("storage_path")]
    storage_paths = [str(path).strip() for path in storage_paths_raw if str(path or "").strip()]
    if not storage_paths:
        raise RuntimeError("Workflow state is missing uploaded file paths.")

    parsed_documents: list[dict[str, Any]] = []
    for storage_path in storage_paths:
        suffix = Path(storage_path).suffix.lower()
        if suffix == ".pdf":
            # Semantic-first parsing preserves layout when available, with local fallback.
            raw = extract_semantic_markdown_from_pdf(Path(storage_path))
            parsed_documents.append(
                {
                    "source": storage_path,
                    "sourceType": ".pdf",
                    "title": Path(storage_path).name,
                    "raw": raw,
                    "lines": [line.strip() for line in raw.splitlines() if line.strip()],
                }
            )
        else:
            parsed_documents.append(read_supported_file(storage_path))

    if len(parsed_documents) == 1:
        document = parsed_documents[0]
    else:
        combined_parts: list[str] = []
        combined_lines: list[str] = []
        for index, item in enumerate(parsed_documents, start=1):
            title = str(item.get("title") or Path(str(item.get("source") or "")).name or f"File {index}")
            raw = str(item.get("raw") or "").strip()
            header = f"# Source File {index}: {title}"
            combined_parts.append(f"{header}\n\n{raw}" if raw else header)
            combined_lines.extend([header, *[line.strip() for line in raw.splitlines() if line.strip()]])

        document = {
            "source": [item.get("source") for item in parsed_documents],
            "sourceType": ".multi",
            "title": f"{len(parsed_documents)} uploaded files",
            "raw": "\n\n---\n\n".join(combined_parts).strip(),
            "lines": combined_lines,
            "documents": parsed_documents,
        }

    input_collection = build_project_intake(document, project_id=state.get("project_id"))
    project_context = _project_context_from_state(state)
    project_context_note = _project_context_text(project_context)
    project_information = input_collection.setdefault("projectInformation", {})
    if project_context.get("project_type"):
        project_information["project_type"] = project_context["project_type"]
        project_information["project_type_label"] = project_context["project_type_label"]
    if project_context.get("project_current_status"):
        project_information["project_current_status"] = project_context["project_current_status"]
        project_information["project_current_status_label"] = project_context["project_current_status_label"]
    combined_text = document["raw"]
    if project_context_note:
        combined_text = f"{project_context_note}\n\n{combined_text}"
    return {
        "raw_document": document,
        "input_collection": input_collection,
        "title": document["title"],
        "combined_text": combined_text,
        "project_context": project_context,
        "project_type": project_context.get("project_type"),
        "project_current_status": project_context.get("project_current_status"),
        "workflow_status": "triage_pending",
        "next_action": "continue",
        "llm_notes": {},
    }


def triage_node(state: RequirementStudioState) -> RequirementStudioState:
    document = state["raw_document"]
    # NLP sentencizer is disabled; do not derive any NLP summary.
    nlp_summary: dict[str, Any] = {}
    input_collection = state.get("input_collection", {})
    system_prompt, user_prompt = build_triage_prompts(document, state["combined_text"])
    triage_payload, triage_error = call_openai_json(
        system_prompt,
        user_prompt,
        llm_provider=state.get("llm_provider"),
        llm_model=resolve_model_name("triage", state.get("llm_model")),
    )
    if not triage_payload:
        raise RuntimeError(triage_error or "Triage failed.")

    score = triage_payload.get("score", 0)
    if isinstance(score, str) and score.isdigit():
        score = int(score)
    if not isinstance(score, int):
        raise RuntimeError("Triage returned an invalid score.")

    llm_missing_categories = [
        str(item).strip()
        for item in triage_payload.get("missingCategories", [])
        if str(item).strip()
    ]
    nlp_missing_categories: list[str] = []
    contradictions = _normalize_triage_contradictions(triage_payload)
    missing_categories = sorted({*llm_missing_categories, *nlp_missing_categories})
    if contradictions and "contradiction clarification" not in missing_categories:
        missing_categories.append("contradiction clarification")
        missing_categories.sort()

    derived_triage = _compute_triage_complexity(
        input_collection=input_collection,
        nlp_summary=nlp_summary,
        contradictions=contradictions,
        missing_categories=missing_categories,
    )
    complexity_score = _normalize_triage_complexity_scores(triage_payload, derived_triage["complexity_score"])
    recommended_track = str(
        triage_payload.get("recommended_track")
        or triage_payload.get("recommendedTrack")
        or _recommended_track_from_total(complexity_score["total"])
    ).strip() or _recommended_track_from_total(complexity_score["total"])
    discovery_hours_allocated = triage_payload.get("discovery_hours_allocated") or triage_payload.get("discoveryHoursAllocated")
    if isinstance(discovery_hours_allocated, str) and discovery_hours_allocated.isdigit():
        discovery_hours_allocated = int(discovery_hours_allocated)
    if not isinstance(discovery_hours_allocated, int):
        discovery_hours_allocated = int(derived_triage["discovery_hours_allocated"])
    estimation_confidence_target = str(
        triage_payload.get("estimation_confidence_target")
        or triage_payload.get("estimationConfidenceTarget")
        or derived_triage["estimation_confidence_target"]
    ).strip() or str(derived_triage["estimation_confidence_target"])
    risk_flags = _normalize_risk_flags(
        triage_payload,
        _derive_risk_flags(
            input_collection=input_collection,
            nlp_summary=nlp_summary,
            contradictions=contradictions,
            missing_categories=missing_categories,
            complexity_score=complexity_score,
        ),
    )
    assigned_estimator = str(
        triage_payload.get("assigned_estimator")
        or triage_payload.get("assignedEstimator")
        or _assign_estimator(complexity_score, risk_flags)
    ).strip() or _assign_estimator(complexity_score, risk_flags)
    triage_notes = str(
        triage_payload.get("triage_notes")
        or triage_payload.get("triageNotes")
        or triage_payload.get("summary")
        or ""
    ).strip()
    routing_reason = str(triage_payload.get("routingReason", "")).strip()
    if not routing_reason:
        routing_reason = (
            f"{recommended_track} selected with total complexity score {complexity_score['total']} "
            f"and discovery allocation of {discovery_hours_allocated} hours."
        )

    return {
        "triage": {
            **triage_payload,
            "project_id": input_collection.get("projectId", state.get("project_id")),
            "triage_date": input_collection.get("intakeTimestamp", ""),
            "complexity_score": complexity_score,
            "recommended_track": recommended_track,
            "discovery_hours_allocated": discovery_hours_allocated,
            "estimation_confidence_target": estimation_confidence_target,
            "risk_flags": risk_flags,
            "assigned_estimator": assigned_estimator,
            "triage_notes": triage_notes,
            "contradictions": contradictions,
            "nlpMissingCategories": [],
            "llmClarityScore": score,
            "complexityDimensions": derived_triage["dimensions"],
        },
        "triage_score": complexity_score["total"],
        "triage_track": recommended_track,
        "triage_date": input_collection.get("intakeTimestamp", ""),
        "triage_llm_clarity_score": score,
        "triage_complexity_score": complexity_score,
        "triage_dimensions": derived_triage["dimensions"],
        "triage_assigned_estimator": assigned_estimator,
        "triage_notes": triage_notes,
        "triage_llm_missing_categories": llm_missing_categories,
        "triage_nlp_missing_categories": [],
        "discovery_hours_allocated": discovery_hours_allocated,
        "estimation_confidence_target": estimation_confidence_target,
        "risk_flags": risk_flags,
        "missing_categories": missing_categories,
        "contradictions": contradictions,
        "routing_reason": routing_reason,
        "workflow_status": "triaged",
        "llm_notes": {
            **state.get("llm_notes", {}),
            "triage": {
                **triage_payload,
                "complexity_score": complexity_score,
                "recommended_track": recommended_track,
                "discovery_hours_allocated": discovery_hours_allocated,
                "estimation_confidence_target": estimation_confidence_target,
                "risk_flags": risk_flags,
                "assigned_estimator": assigned_estimator,
                "triage_notes": triage_notes,
                "contradictions": contradictions,
                "llmClarityScore": score,
                "complexityDimensions": derived_triage["dimensions"],
            },
        },
    }


def discovery_node(state: RequirementStudioState) -> RequirementStudioState:
    contradictions = state.get("contradictions", []) or []
    system_prompt, user_prompt = build_discovery_prompts(
        state["raw_document"],
        state["combined_text"],
        state.get("missing_categories", []),
        contradictions,
    )
    discovery_payload, discovery_error = call_openai_json(
        system_prompt,
        user_prompt,
        llm_provider=state.get("llm_provider"),
        llm_model=resolve_model_name("discovery", state.get("llm_model")),
    )
    if discovery_payload:
        questionnaire = _normalize_discovery_questionnaire(discovery_payload)
        llm_notes_discovery = {
            "used": True,
            "error": "",
            "fallback_used": False,
            "question_count": len(questionnaire.questions),
        }
    else:
        logger.warning(
            "Discovery LLM unavailable; using fallback questions (project_id=%s job_id=%s): %s",
            state.get("project_id"),
            state.get("job_id"),
            discovery_error or "Discovery question generation failed.",
        )
        questionnaire = DiscoveryQuestionnaire(questions=[])
        llm_notes_discovery = {
            "used": False,
            "error": discovery_error or "Discovery question generation failed.",
            "fallback_used": True,
            "question_count": 0,
        }

    ensured = _ensure_discovery_questions(
        list(questionnaire.questions),
        missing_categories=state.get("missing_categories", []) or [],
        contradictions=contradictions,
    )
    questions = [item.model_dump() for item in ensured]
    if not questions:
        raise RuntimeError("Discovery node returned no usable questions.")
    llm_notes_discovery["final_question_count"] = len(questions)

    discovery_plan = _build_discovery_plan(
        input_collection=state.get("input_collection", {}),
        triage_track=state.get("triage_track", ""),
        discovery_hours_allocated=int(state.get("discovery_hours_allocated") or 0),
        missing_categories=state.get("missing_categories", []) or [],
        contradictions=contradictions,
        questions=questions,
    )

    return {
        "discovery_questions": questions,
        "discovery_plan": discovery_plan,
        "review_type": "discovery",
        "review_payload": {
            "questions": questions,
            "discoveryPlan": discovery_plan,
            "triageScore": state.get("triage_score"),
            "triageTrack": state.get("triage_track"),
            "discoveryHoursAllocated": state.get("discovery_hours_allocated"),
            "estimationConfidenceTarget": state.get("estimation_confidence_target"),
            "riskFlags": state.get("risk_flags", {}),
            "missingCategories": state.get("missing_categories", []),
            "contradictions": contradictions,
        },
        "workflow_status": "awaiting_discovery_answers",
        "next_action": "awaiting_review",
        "llm_notes": {
            **state.get("llm_notes", {}),
            "discovery": llm_notes_discovery,
        },
    }


def merge_discovery_answers_node(state: RequirementStudioState) -> RequirementStudioState:
    answers = state.get("question_answers", []) or []
    questions = state.get("discovery_questions", []) or (state.get("review_payload", {}) or {}).get("questions") or []

    def _pick_best_option(options: list[str]) -> str:
        for option in options or []:
            lowered = str(option or "").strip().lower()
            if not lowered:
                continue
            if "unsure" in lowered or "other" in lowered:
                continue
            return str(option).strip()
        return str((options or ["Unsure"])[-1]).strip()

    def _assume_answer(question_text: str, payload: dict[str, Any]) -> str:
        text = str(question_text or "").lower()
        recommended_answer = str(payload.get("recommended_answer") or payload.get("recommendedAnswer") or "").strip()
        if recommended_answer:
            return recommended_answer

        options = payload.get("options") or []
        if isinstance(options, list) and options:
            recommended_option = str(payload.get("recommended_option") or payload.get("recommendedOption") or "").strip()
            if recommended_option:
                for option in options:
                    if str(option).strip().lower() == recommended_option.lower():
                        return str(option).strip()
                return recommended_option

            # Prefer the best concrete option.
            candidate = _pick_best_option([str(item) for item in options if str(item).strip()])
            # If the question clearly wants a web/mobile decision, bias to web by default.
            if "mobile" in text or "ios" in text or "android" in text:
                for option in options:
                    if "web" in str(option).lower():
                        return str(option)
            return candidate

        # Short text: choose a conservative but usable default.
        if any(token in text for token in ("platform", "web", "mobile")):
            return "Assume web-first (responsive) for MVP; mobile can follow in later phase if needed."
        if any(token in text for token in ("host", "cloud", "infrastructure", "aws", "azure", "gcp")):
            return "Assume cloud hosting on AWS with standard managed services."
        if any(token in text for token in ("auth", "login", "mfa", "sso")):
            return "Assume email/password login with optional MFA; RBAC for admin access."
        if any(token in text for token in ("compliance", "gdpr", "hipaa", "pci", "soc2")):
            return "Assume standard data privacy controls; confirm any regulatory compliance needs."
        if any(token in text for token in ("users", "volume", "scale", "performance", "latency", "concurrent")):
            return "Assume moderate scale (up to ~500 concurrent users) and typical web performance targets."
        if any(token in text for token in ("integration", "api", "third-party", "webhook")):
            return "Assume standard REST APIs and webhooks; confirm exact third-party systems."
        return "Assume standard, common-case requirements for MVP; confirm details during delivery kickoff."

    # If some questions were not answered, assume best-possible defaults and proceed.
    answered_by_id = {str(item.get("id", "")).strip(): item for item in answers if isinstance(item, dict)}
    completed_answers: list[dict[str, Any]] = []
    for idx, q in enumerate(questions):
        if not isinstance(q, dict):
            continue
        qid = str(q.get("id") or f"q-{idx}").strip()
        question_text = str(q.get("question") or "").strip()
        existing = answered_by_id.get(qid) or {}
        response = str(existing.get("answer") or "").strip()
        if not response:
            response = _assume_answer(question_text, q)
            completed_answers.append({"id": qid, "question": question_text, "answer": response, "assumed": True})
        else:
            completed_answers.append({"id": qid, "question": question_text, "answer": response, "assumed": False})

    # Also include any extra answers we got that don't map to a known question.
    known_ids = {str(item.get("id", "")).strip() for item in completed_answers}
    for extra in answers:
        if not isinstance(extra, dict):
            continue
        qid = str(extra.get("id", "")).strip()
        if qid and qid not in known_ids:
            completed_answers.append(
                {
                    "id": qid,
                    "question": str(extra.get("question", "")).strip(),
                    "answer": str(extra.get("answer", "")).strip(),
                    "assumed": False,
                }
            )

    answer_lines: list[str] = []
    for answer in completed_answers:
        question = str(answer.get("question", "")).strip()
        response = str(answer.get("answer", "")).strip()
        if question and response:
            answer_lines.append(f"- {question}: {response}")

    document = _ensure_raw_document_in_state(state)
    discovery_plan = state.get("discovery_plan") or (state.get("review_payload", {}) or {}).get("discoveryPlan") or {}
    project_context_note = _project_context_text(_project_context_from_state(state))
    combined_sections = [document["raw"]]
    if project_context_note:
        combined_sections.append(project_context_note)
    if discovery_plan:
        combined_sections.append("Discovery plan:\n" + json.dumps(discovery_plan, indent=2, default=str))
    combined_sections.append("Discovery clarifications:\n" + ("\n".join(answer_lines) if answer_lines else "No discovery answers were provided."))
    combined_text = "\n\n".join(combined_sections)
    discovery_summary = _build_discovery_summary(
        input_collection=state.get("input_collection", {}),
        discovery_hours_allocated=int(state.get("discovery_hours_allocated") or 0),
        questions=questions,
        answers=completed_answers,
        missing_categories=state.get("missing_categories", []) or [],
        contradictions=state.get("contradictions", []) or [],
    )
    return {
        "raw_document": document,
        "combined_text": combined_text,
        "discovery_summary": discovery_summary,
        "workflow_status": "discovery_answered",
        "review_type": None,
        "review_payload": {},
    }


def extraction_node(state: RequirementStudioState) -> RequirementStudioState:
    document = _ensure_raw_document_in_state(state)
    document["raw"] = state["combined_text"]
    document["lines"] = [line.strip() for line in state["combined_text"].splitlines() if line.strip()]

    model_name = resolve_model_name("extraction", state.get("llm_model"))
    extraction_output: ExtractionOutput | None = None
    try:
        extraction_output = _invoke_extraction_llm(document, model_name)
    except Exception as exc:
        # Log why we fell back (network issues, OpenAI errors, or ValidationError from Pydantic).
        # `logger.exception` includes the stack trace, which is useful for tracing the exact failure site.
        project_id = state.get("project_id")
        job_id = state.get("job_id")
        logger.exception(
            "Extraction fallback triggered (project_id=%s job_id=%s model=%s): %s",
            project_id,
            job_id,
            model_name,
            str(exc),
        )
        # IMPORTANT: The fallback output must fully replace any failed/partial LLM output.
        # We do not merge structures, because mixed payloads are hard to debug and can break downstream nodes.
        extraction_output = _fallback_extraction_output(document)

    # Defensive: ensure we never continue with a partial/invalid object.
    if not isinstance(extraction_output, ExtractionOutput):
        logger.error(
            "Extraction output was not a valid ExtractionOutput instance (model=%s). Forcing fallback.",
            model_name,
        )
        extraction_output = _fallback_extraction_output(document)

    # Quick signal log to detect whether we're still relying on deterministic generic WBS tasks.
    # If you see this phrase, the LLM didn't provide `features[].technical_sub_tasks` and we derived them.
    try:
        task_descriptions: list[str] = []
        for feat in extraction_output.features or []:
            tasks = feat.technical_sub_tasks if hasattr(feat, "technical_sub_tasks") else feat.get("technical_sub_tasks", [])
            for task in tasks or []:
                if hasattr(task, "description"):
                    task_descriptions.append(str(task.description))
                elif isinstance(task, dict):
                    task_descriptions.append(str(task.get("description", "")))
        all_task_text = " ".join(task_descriptions).lower()
        generic_hit = "data model: entities" in all_task_text and "audit trail" in all_task_text
        logger.info(
            "Extraction output summary (model=%s): features=%s generic_wbs_phrase=%s",
            model_name,
            len(extraction_output.features or []),
            generic_hit,
        )
    except Exception:
        logger.info("Extraction output summary (model=%s): <unavailable>", model_name)

    project_name = _normalize_project_name(extraction_output.project_name, document.get("title", "Project"))
    extraction_output = extraction_output.model_copy(
        update={"project_name": project_name, "executive_summary": _ensure_three_paragraphs(extraction_output.executive_summary)}
    )
    sanitized_roles = _sanitize_user_roles(extraction_output.user_roles)
    extraction_output = extraction_output.model_copy(update={"user_roles": sanitized_roles})
    domain_context = extraction_output.domain_context.model_dump()

    # If the document contains a "Department -> Requirements" table, prefer it.
    # It is much higher-signal than generic feature categorization and drives better estimates.
    table_categories = _extract_department_table_feature_categories(document.get("raw", ""))
    feature_categories = extraction_output.feature_categories
    if table_categories:
        seen = {str(c.category_name).strip().lower() for c in table_categories}
        merged = list(table_categories)
        for cat in feature_categories or []:
            key = str(cat.category_name).strip().lower()
            if key not in seen:
                merged.append(cat)
                seen.add(key)
        feature_categories = merged

    requirements = _build_requirements_from_features(feature_categories, document.get("title", ""))
    enriched_requirements, phase4_summary = _phase4_enrich_requirements(
        requirements=requirements,
        extracted_user_roles=_serialize_user_roles(extraction_output.user_roles),
        input_collection=state.get("input_collection", {}),
        triage_payload=state.get("triage", {}) or {},
        missing_categories=state.get("missing_categories", []) or [],
        contradictions=state.get("contradictions", []) or [],
    )
    requirements = enriched_requirements
    user_stories = build_user_stories(requirements)

    def _derive_feature_catalog() -> list[dict[str, Any]]:
        """
        Ensure we always have a structured feature catalog for exports.
        If the LLM provided `features[]`, use it; otherwise derive from requirements.
        """
        def _normalize_catalog_text(value: Any) -> str:
            return " ".join(str(value or "").strip().split())

        llm_features: list[dict[str, Any]] = []
        valid_layers = {"Frontend", "Backend", "Database", "DevOps", "AI", "QA", "PM"}
        valid_complexities = {"Low", "Medium", "Hard"}
        for index, feature in enumerate(extraction_output.features or [], start=1):
            item = feature.model_dump() if hasattr(feature, "model_dump") else dict(feature or {})
            feature_name = _normalize_catalog_text(item.get("feature_name") or item.get("featureName") or item.get("feature") or "")
            module = _normalize_catalog_text(item.get("module") or "Core Platform")
            raw_tasks = item.get("technical_sub_tasks") or item.get("technicalSubTasks") or item.get("subtasks") or []
            tasks: list[dict[str, Any]] = []
            for task_index, raw_task in enumerate(raw_tasks or [], start=1):
                task = raw_task.model_dump() if hasattr(raw_task, "model_dump") else dict(raw_task or {})
                description = _normalize_catalog_text(task.get("description") or "")
                if not description:
                    continue
                layer = _normalize_catalog_text(task.get("layer") or "Backend")
                complexity = _normalize_catalog_text(task.get("complexity") or "Medium")
                tasks.append(
                    {
                        "task_id": _normalize_catalog_text(task.get("task_id") or task.get("taskId") or f"T-{task_index:03d}"),
                        "description": description,
                        "layer": layer if layer in valid_layers else "Backend",
                        "complexity": complexity if complexity in valid_complexities else "Medium",
                    }
                )

            raw_stories = item.get("user_stories") or item.get("userStories") or []
            stories: list[dict[str, Any]] = []
            for story_index, raw_story in enumerate(raw_stories or [], start=1):
                story = raw_story.model_dump() if hasattr(raw_story, "model_dump") else dict(raw_story or {})
                stories.append(
                    {
                        "story_id": _normalize_catalog_text(story.get("story_id") or story.get("storyId") or f"US-{story_index:03d}"),
                        "given": _normalize_catalog_text(story.get("given") or ""),
                        "when": _normalize_catalog_text(story.get("when") or ""),
                        "then": _normalize_catalog_text(story.get("then") or ""),
                        "acceptance_criteria": [
                            _normalize_catalog_text(criterion)
                            for criterion in (story.get("acceptance_criteria") or story.get("acceptanceCriteria") or [])
                            if _normalize_catalog_text(criterion)
                        ],
                    }
                )

            if feature_name and tasks:
                llm_features.append(
                    {
                        "feature_id": _normalize_catalog_text(item.get("feature_id") or item.get("featureId") or f"F-{index:03d}"),
                        "module": module or "Core Platform",
                        "feature_name": feature_name,
                        "user_stories": stories,
                        "technical_sub_tasks": tasks,
                    }
                )

        if llm_features:
            return llm_features

        features_out: list[dict[str, Any]] = []
        feature_idx = 1
        story_idx = 1
        task_idx = 1

        def _strip_prefix(text: str, prefix: str) -> str:
            t = text.strip()
            if t.lower().startswith(prefix.lower()):
                return t[len(prefix) :].strip(" :.-")
            return t

        def _normalize_spaces(text: str) -> str:
            return " ".join(str(text or "").strip().split())

        def _clean_feature_name(raw_title: str, raw_statement: str, module_name: str) -> str:
            """
            Convert templated requirement statements/titles into a client-readable feature name.

            Examples:
            - "The system must support Contract management for Domestic Sales." -> "Contract management"
            - "Support ERP/CRM - Domestic Sales: Support rate difference (RD) tracking for Domestic Sales"
              -> "Rate difference (RD) tracking"
            """
            title = _normalize_spaces(raw_title)
            statement = _normalize_spaces(raw_statement)
            # Many UI payloads shorten `title` with "..." for display; never use that for exports.
            # Prefer the full statement in that case.
            if title.endswith("...") or "..." in title:
                title = ""
            text = title or statement
            if not text:
                return ""

            if ":" in text:
                parts = [p.strip() for p in text.split(":") if p.strip()]
                if len(parts) >= 2:
                    text = parts[-1]

            # Strip common leading phrases.
            text = re.sub(r"^(the\s+(system|platform|app)\s+must)\s+", "", text, flags=re.I)
            text = re.sub(r"^(users\s+must\s+be\s+able\s+to)\s+", "", text, flags=re.I)
            text = re.sub(r"^(support|provide|enable|allow|let)\s+", "", text, flags=re.I)
            text = text.strip().strip(".")

            # If module includes a department name, remove a repeating trailing "for <dept>".
            dept = ""
            if isinstance(module_name, str) and "-" in module_name:
                dept = module_name.split("-", 1)[1].strip()
            if dept:
                text = re.sub(rf"\\bfor\\s+{re.escape(dept)}\\b\\.?$", "", text, flags=re.I).strip()

            text = _normalize_spaces(text).strip(" -")
            if not text:
                return ""
            return text[:1].upper() + text[1:]

        def _subtasks_for_feature(module_name: str, feature_name: str) -> list[dict[str, Any]]:
            """
            Deterministic (non-LLM) WBS generator that produces feature-specific subtasks.
            Used for exports (feature listing workbook) so it reads like a real plan.
            """

            def pack(items: list[tuple[str, str]]) -> list[dict[str, Any]]:
                out: list[dict[str, Any]] = []
                for desc, layer in items:
                    desc_clean = _normalize_spaces(desc)
                    if desc_clean:
                        out.append({"description": desc_clean, "layer": layer})
                return out

            text = f"{module_name} {feature_name}".lower()

            if "contract" in text:
                return pack(
                    [
                        (
                            "Data model: Contracts (buyer/supplier, product, quantity, rate/currency, Incoterms, payment terms, effective/expiry dates, attachments, status history, audit log)",
                            "Database",
                        ),
                        (
                            "Backend: Contract APIs (create/update/approve/terminate), server-side validation (dates, currency, quantity/rate), and status transitions with audit trail",
                            "Backend",
                        ),
                        (
                            "UI: Contract list and detail views (search, filters by status/party/product), attachment upload/download, and approval actions with clear error states",
                            "Frontend",
                        ),
                        (
                            "Notifications: Expiry alerts and renewal reminders with configurable lead time and escalation rules",
                            "Backend",
                        ),
                        (
                            "QA: Test contract lifecycle scenarios, permissions (RBAC), attachment handling, and edge cases (overlapping dates, edits post-approval)",
                            "QA",
                        ),
                    ]
                )
            if "rate difference" in text or " rd" in text:
                return pack(
                    [
                        (
                            "Data model: Rate sheets, RD ledger entries (buyer/supplier/product, agreed rate vs actual, delta), adjustments, and audit trail",
                            "Database",
                        ),
                        (
                            "Backend: RD calculation rules (per contract/dispatch), posting/adjustment APIs, and reconciliation support with idempotent updates",
                            "Backend",
                        ),
                        (
                            "UI: RD tracker (filters by buyer/supplier/date/product), drill-down to source documents, and export (CSV/XLSX) with totals",
                            "Frontend",
                        ),
                        (
                            "Reporting: Outstanding RD summary dashboards and drill-down queries optimized for common filters",
                            "Backend",
                        ),
                        (
                            "QA: Validate calculations, rounding, adjustments, and reconciliation scenarios; confirm audit logging",
                            "QA",
                        ),
                    ]
                )
            if "dispatch" in text and "schedul" in text:
                return pack(
                    [
                        (
                            "Data model: Dispatch plans (orders, truck/container, dates/times), shipment milestones, and scheduling constraints (capacity, availability)",
                            "Database",
                        ),
                        (
                            "Backend: Scheduling APIs (create/reschedule/cancel), conflict checks (capacity/overlap), and shipment status updates with audit trail",
                            "Backend",
                        ),
                        (
                            "UI: Dispatch board/calendar (drag/drop or actions), assignment, status updates, and exception handling (conflicts shown clearly)",
                            "Frontend",
                        ),
                        (
                            "Notifications/Integrations: Notify stakeholders on dispatch changes; optional hooks to ERP/warehouse systems if needed",
                            "Backend",
                        ),
                        (
                            "QA: Test schedule conflicts, reschedules, role permissions, and multi-user concurrency edge cases",
                            "QA",
                        ),
                    ]
                )
            if "proforma" in text or "invoice" in text:
                return pack(
                    [
                        (
                            "Data model: Proforma/Invoice (numbering series, buyer, items, taxes, currency/FX, payment terms, attachments) and status history",
                            "Database",
                        ),
                        (
                            "Backend: Generate proforma numbers, PDF/Doc export, approval workflow, and validation (tax, currency, totals) with audit logging",
                            "Backend",
                        ),
                        (
                            "UI: Create/edit proforma with line items, preview/export, and approval actions; ensure strong validation + clear error messaging",
                            "Frontend",
                        ),
                        (
                            "Integration: Send proformas via email/WhatsApp, capture delivery status, and store correspondence links to the record",
                            "Backend",
                        ),
                        (
                            "QA: Test numbering uniqueness, edits after approval, export formats, and multi-currency calculations",
                            "QA",
                        ),
                    ]
                )
            if "document" in text or "checklist" in text:
                return pack(
                    [
                        (
                            "Storage model: Document types, tags, checklist items per workflow, versioning metadata, and retention flags",
                            "Database",
                        ),
                        (
                            "Backend: Upload/download APIs with access control (RBAC), checklist completion APIs, and virus/size/type validation",
                            "Backend",
                        ),
                        (
                            "UI: Document upload/review screens with required checklist status, version history, and row-level errors for failed uploads",
                            "Frontend",
                        ),
                        (
                            "Compliance/Audit: Retention rules, immutable audit log for uploads/deletes, and export of document register",
                            "Backend",
                        ),
                        (
                            "QA: Validate supported file types, permissions, missing-doc scenarios, and checklist gating rules",
                            "QA",
                        ),
                    ]
                )
            if "container" in text or "shipment" in text or "tracking" in text:
                return pack(
                    [
                        (
                            "Data model: Containers/Shipments, milestone definitions, tracking events, and exceptions (delays, holds) with history",
                            "Database",
                        ),
                        (
                            "Backend: Milestone update APIs (manual + automated), alerts/escalations for delays, and status calculation rules",
                            "Backend",
                        ),
                        (
                            "UI: Tracking timeline view (milestones, documents, notes), with filters by shipment/status/date and drill-down per record",
                            "Frontend",
                        ),
                        (
                            "Integration: Ingestion hooks for carrier/3rd-party tracking where available; retries and deduplication for event feeds",
                            "Backend",
                        ),
                        (
                            "QA: Validate milestone ordering, SLA alerts, retries/dedup, and audit logging",
                            "QA",
                        ),
                    ]
                )
            if "quotation" in text or "vendor" in text or "procurement" in text:
                return pack(
                    [
                        (
                            "Data model: Suppliers (300+), quotes, comparison matrices, selection decisions, and supplier rating history",
                            "Database",
                        ),
                        (
                            "Backend: Quote ingestion + comparison logic (price/terms/lead time), supplier rating APIs, and approval workflow",
                            "Backend",
                        ),
                        (
                            "UI: Side-by-side quote comparison (4-5 vendors), selection with justification, and audit trail visibility",
                            "Frontend",
                        ),
                        (
                            "Reporting: Supplier performance dashboards (win rate, quality issues) and exports for management review",
                            "Backend",
                        ),
                        (
                            "QA: Validate comparison math, permissions, approval steps, and report filters/exports",
                            "QA",
                        ),
                    ]
                )
            if "attendance" in text or "leave" in text or "payroll" in text:
                return pack(
                    [
                        (
                            "Data model: Attendance events, leave balances, payroll periods, and policy rules (holidays, carry-forward)",
                            "Database",
                        ),
                        (
                            "Backend: Attendance/leave rules engine (accrual, approvals), payroll calculations integration points, and audit log",
                            "Backend",
                        ),
                        (
                            "UI: Employee self-service (apply leave, view balance) + admin approvals with notifications and status history",
                            "Frontend",
                        ),
                        (
                            "Integration: Payroll export (CSV/API) and sync status tracking (retryable failures surfaced to admins)",
                            "Backend",
                        ),
                        (
                            "QA: Validate edge cases (half-day, holidays, carry-forward), approvals, and exports",
                            "QA",
                        ),
                    ]
                )
            if "ticket" in text or "complaint" in text or "escalation" in text:
                return pack(
                    [
                        (
                            "Data model: Tickets (buyer/supplier/internal), attachments/photos, assignees, SLA timers, and escalation rules",
                            "Database",
                        ),
                        (
                            "Backend: Ticket workflow APIs (create/assign/escalate/resolve), state machine, and audit trail with comments",
                            "Backend",
                        ),
                        (
                            "UI: Ticket inbox/queues, ticket detail with timeline/comments, attachment upload, and escalation visibility",
                            "Frontend",
                        ),
                        (
                            "Notifications: SLA reminders and escalation alerts (email/WhatsApp) with suppression to prevent spam",
                            "Backend",
                        ),
                        (
                            "QA: Validate workflows, attachments, SLA timers, and escalation timing under load",
                            "QA",
                        ),
                    ]
                )
            if "dashboard" in text or "kpi" in text or "report" in text:
                return pack(
                    [
                        (
                            "Data model: KPI definitions, saved filters/views, and metric ownership per department with audit logging",
                            "Database",
                        ),
                        (
                            "Backend: Aggregation queries, role-based dashboard APIs, and drill-down endpoints with pagination and caching",
                            "Backend",
                        ),
                        (
                            "UI: KPI dashboards (filters, drill-down), exports, and empty/error states tuned for operational users",
                            "Frontend",
                        ),
                        (
                            "Performance: Caching strategy and query optimization for common time windows and high-traffic dashboards",
                            "Backend",
                        ),
                        (
                            "QA: Validate KPI numbers vs source records, permissions, and export correctness",
                            "QA",
                        ),
                    ]
                )
            if "whatsapp" in text or "message" in text:
                return pack(
                    [
                        (
                            "Integration: WhatsApp Business API onboarding, webhook receiver, message ingest pipeline, retries, and idempotency",
                            "Backend",
                        ),
                        (
                            "Data model: Conversations, messages, extracted offers/rates, supplier/buyer linkage, and provenance/audit fields",
                            "Database",
                        ),
                        (
                            "Backend: Parsing + normalization pipeline (product, price, unit, location), validation rules, and storage of structured facts",
                            "Backend",
                        ),
                        (
                            "UI: Review/override extracted data, approve to publish to rate sheets, and track extraction confidence/errors",
                            "Frontend",
                        ),
                        (
                            "QA: Test message formats, attachments, retries, dedup, and compliance constraints (opt-in, data retention)",
                            "QA",
                        ),
                    ]
                )

            return pack(
                [
                    (f"Data model: entities and audit trail for {feature_name}", "Database"),
                    (f"Backend: APIs, validation rules, and workflow for {feature_name}", "Backend"),
                    (f"UI: screens, forms, and search/filters for {feature_name}", "Frontend"),
                    (f"QA: test cases and automation for {feature_name}", "QA"),
                ]
            )

        def _bdd_from_ac(ac: list[str]) -> tuple[str, str, str, list[str]]:
            given = when = then = ""
            crit: list[str] = []
            if isinstance(ac, list) and len(ac) >= 3:
                given = _strip_prefix(str(ac[0]), "Given")
                when = _strip_prefix(str(ac[1]), "When")
                then = _strip_prefix(str(ac[2]), "Then")
                crit = [str(x).strip() for x in ac[3:6] if str(x).strip()]
            # If no extra criteria, keep 2 generic but testable ones.
            if len(crit) < 2:
                crit = [
                    "Valid inputs are accepted and persisted correctly.",
                    "Invalid inputs return a clear, actionable error message.",
                ][: max(2, len(crit))]
            return given or "the user is authenticated", when or "they perform the action", then or "the system completes the expected outcome", crit[:5]

        def _complexity_to_layer_complexity(value: str) -> str:
            v = str(value or "").strip().lower()
            if v in {"hard", "high"}:
                return "Hard"
            if v in {"medium"}:
                return "Medium"
            return "Low"

        for req in requirements:
            if not isinstance(req, dict):
                continue
            module = str(req.get("module") or req.get("category") or "Core Platform").strip() or "Core Platform"
            feature_name = _clean_feature_name(
                str(req.get("title") or ""),
                str(req.get("statement") or ""),
                module,
            )
            if not feature_name:
                continue

            given, when, then, crit = _bdd_from_ac(req.get("acceptanceCriteria") or [])
            complexity = _complexity_to_layer_complexity(req.get("complexity") or "")

            generated_subtasks = _subtasks_for_feature(module, feature_name)
            subtasks: list[dict[str, Any]] = []
            for item in generated_subtasks[:7]:
                subtasks.append(
                    {
                        "task_id": f"T-{task_idx:03d}",
                        "description": item.get("description", ""),
                        "layer": item.get("layer", "Backend"),
                        "complexity": complexity,
                    }
                )
                task_idx += 1

            features_out.append(
                {
                    "feature_id": f"F-{feature_idx:03d}",
                    "module": module,
                    "feature_name": feature_name,
                    "user_stories": [
                        {
                            "story_id": f"US-{story_idx:03d}",
                            "given": given,
                            "when": when,
                            "then": then,
                            "acceptance_criteria": crit,
                        }
                    ],
                    "technical_sub_tasks": subtasks,
                }
            )
            feature_idx += 1
            story_idx += 1

        return features_out

    feature_catalog = _derive_feature_catalog()
    llm_metadata = {
        "used": True,
        "model": model_name,
        "error": "",
        "executiveSummary": extraction_output.executive_summary,
        "domainContext": domain_context,
        "techStackSummary": extraction_output.tech_stack_summary,
    }
    return {
        "raw_document": document,
        "domain_context": domain_context,
        "extracted_user_roles": _serialize_user_roles(extraction_output.user_roles),
        "feature_catalog": feature_catalog,
        "assumptions_log": phase4_summary.get("assumptions_log", []) or [],
        "requirements": requirements,
        "user_stories": user_stories,
        "review_type": "requirements",
        "review_payload": {
            "requirements": requirements,
            "userStories": user_stories,
            "features": feature_catalog,
            "executiveSummary": extraction_output.executive_summary,
            "domainContext": domain_context,
            "requirementsSummary": phase4_summary.get("requirements_summary", {}),
            "dependencySummary": phase4_summary.get("dependencies", {}),
            "dataFlows": phase4_summary.get("data_flows", []),
            "dataFlowsMapped": phase4_summary.get("data_flows_mapped", 0),
            "assumptionsLog": phase4_summary.get("assumptions_log", []),
            "duplicates": phase4_summary.get("duplicates", []),
            "conflicts": phase4_summary.get("conflicts", []),
            "dependencyVisualization": phase4_summary.get("dependency_visualization", {}),
            "extractionSummary": phase4_summary.get("extraction_summary", {}),
            "criticalPathIdentified": phase4_summary.get("critical_path_identified", True),
            "readyForReview": phase4_summary.get("ready_for_review", True),
            "featureCategories": [item.model_dump() for item in extraction_output.feature_categories],
            "featureCatalog": feature_catalog,
            "userRoles": [item.model_dump() for item in extraction_output.user_roles],
            "techStackSummary": extraction_output.tech_stack_summary,
            "ambiguities": sorted(
                {
                    *llm_metadata.get("ambiguities", []),
                    *document.get("nlp", {}).get("ambiguitySignals", []),
                }
            ),
            "assumptions": llm_metadata.get("assumptions", []),
            "nlpSummary": document.get("nlp", {}),
        },
        "workflow_status": "awaiting_requirements_approval",
        "next_action": "awaiting_review",
        "llm_notes": {
            **state.get("llm_notes", {}),
            "extraction": llm_metadata,
            "nlp": document.get("nlp", {}),
        },
    }


def apply_requirements_review_node(state: RequirementStudioState) -> RequirementStudioState:
    review_payload = state.get("review_payload", {})
    approved_requirements = review_payload.get("requirements") or state.get("requirements", [])
    approved_user_stories = review_payload.get("userStories") or review_payload.get("user_stories")
    approved_user_roles = review_payload.get("userRoles") or state.get("extracted_user_roles", [])
    approved_feature_catalog = review_payload.get("features") or review_payload.get("featureCatalog") or state.get("feature_catalog", [])
    if not approved_user_stories:
        approved_user_stories = build_user_stories(approved_requirements)

    # Right after requirements approval, we pause for a tech stack selection step.
    # This ensures architecture + estimation reflect the team's chosen technologies.
    existing_selection = state.get("tech_stack_selection") or {}
    if not existing_selection:
        return {
            "approved_requirements": approved_requirements,
            "approved_user_stories": approved_user_stories,
            "extracted_user_roles": approved_user_roles,
            "approved_feature_catalog": approved_feature_catalog,
            "review_type": "tech_stack",
            "review_payload": {
                "message": "Select the tech stack to use for this project before estimation starts.",
                "selections": {},
            },
            "workflow_status": "awaiting_tech_stack",
            "next_action": "awaiting_review",
        }

    return {
        "approved_requirements": approved_requirements,
        "approved_user_stories": approved_user_stories,
        "extracted_user_roles": approved_user_roles,
        "approved_feature_catalog": approved_feature_catalog,
        "review_type": None,
        "workflow_status": "requirements_approved",
        "next_action": "continue",
    }


def apply_tech_stack_review_node(state: RequirementStudioState) -> RequirementStudioState:
    review_payload = state.get("review_payload", {}) or {}
    selections = review_payload.get("selections") or {}
    return {
        "tech_stack_selection": selections if isinstance(selections, dict) else {},
        "review_type": None,
        "review_payload": {},
        "workflow_status": "tech_stack_selected",
        "next_action": "continue",
    }


def architect_node(state: RequirementStudioState) -> RequirementStudioState:
    requirements = state.get("approved_requirements") or state.get("requirements", [])
    selection = state.get("tech_stack_selection") or {}

    # If user selected a tech stack, honour it deterministically (no LLM).
    if isinstance(selection, dict) and selection:
        tech_stack = _tech_stack_from_selection(selection)
        tech_stack["core_technologies"] = _normalize_core_technologies(tech_stack)
        architecture_plan = _fallback_architecture_plan(tech_stack, requirements)
        return {
            "recommended_tech_stack": tech_stack,
            "architecture_plan": architecture_plan,
            "workflow_status": "architecture_defined",
            "llm_notes": {
                **state.get("llm_notes", {}),
                "architect": {"source": "user_selection", "selection": selection},
            },
        }

    system_prompt, user_prompt = build_architect_prompts(requirements)
    architect_payload, stack_error = call_openai_json(
        system_prompt,
        user_prompt,
        llm_provider=state.get("llm_provider"),
        llm_model=resolve_model_name("architect", state.get("llm_model")),
    )
    if not architect_payload:
        raise RuntimeError(stack_error or "Architect node failed.")
    if not isinstance(architect_payload, dict):
        raise RuntimeError("Architect node returned invalid JSON payload.")

    # Keep the estimation pipeline stable by extracting the classic tech-stack keys.
    tech_stack: dict[str, Any] = {
        key: architect_payload.get(key)
        for key in (
            "frontend",
            "backend",
            "database",
            "infrastructure",
            "security",
            "integrations",
            "core_technologies",
            "justification",
        )
        if key in architect_payload
    }
    tech_stack["core_technologies"] = _normalize_core_technologies(tech_stack)

    # Optional Phase 7 architecture plan. We keep this separate from the tech stack so downstream
    # consumers can choose how much detail to show in UI and exports.
    architecture_candidate: dict[str, Any] = {
        key: architect_payload.get(key)
        for key in (
            "architecture_summary",
            "components",
            "technology_stack",
            "scalability_targets",
            "security_controls",
            "performance_targets",
            "adrs",
            "ready_for_estimation",
        )
        if key in architect_payload
    }
    if architecture_candidate and "technology_stack" not in architecture_candidate:
        architecture_candidate["technology_stack"] = {
            "frontend": [str(tech_stack.get("frontend", "")).strip()] if tech_stack.get("frontend") else [],
            "backend": [str(tech_stack.get("backend", "")).strip()] if tech_stack.get("backend") else [],
            "database": [str(tech_stack.get("database", "")).strip()] if tech_stack.get("database") else [],
            "infrastructure": [str(tech_stack.get("infrastructure", "")).strip()] if tech_stack.get("infrastructure") else [],
        }

    if not architecture_candidate:
        architecture_plan = _fallback_architecture_plan(tech_stack, requirements)
    else:
        try:
            # model_dump() ensures nested Pydantic models become plain dicts (JSON-safe).
            architecture_plan = ArchitecturePlan.model_validate(architecture_candidate).model_dump()
        except ValidationError:
            architecture_plan = _fallback_architecture_plan(tech_stack, requirements)

    adrs = architecture_plan.get("adrs", []) or []
    if isinstance(adrs, list):
        summary = architecture_plan.get("architecture_summary", {}) or {}
        if isinstance(summary, dict):
            summary["adrs_created"] = len(adrs)
            architecture_plan["architecture_summary"] = summary

    return {
        "recommended_tech_stack": tech_stack,
        "architecture_plan": architecture_plan,
        "workflow_status": "architecture_defined",
        "llm_notes": {
            **state.get("llm_notes", {}),
            "architect": architect_payload,
        },
    }


def estimation_node(state: RequirementStudioState) -> RequirementStudioState:
    requirements = state.get("approved_requirements") or state.get("requirements", [])
    user_stories = state.get("approved_user_stories") or state.get("user_stories", [])
    llm_metadata = state.get("llm_notes", {}).get("extraction", {})
    # NLP sentencizer is disabled; keep downstream estimation deterministic without NLP signals.
    nlp_summary: dict[str, Any] = {}
    recommended_tech_stack = state.get("recommended_tech_stack", {})
    tech_stack_selection = state.get("tech_stack_selection") or {}
    architecture_plan = state.get("architecture_plan", {}) or {}
    domain_context = state.get("domain_context") or llm_metadata.get("domainContext", {})
    extracted_user_roles = state.get("extracted_user_roles", [])
    assumptions_log = state.get("assumptions_log", []) or []
    model_name = resolve_model_name("estimation", state.get("llm_model"))

    requirements = estimate_requirements(requirements, nlp_summary)
    fallback_module_estimates = estimate_by_module(requirements)
    raw_estimation_error = ""
    try:
        raw_estimation = _invoke_raw_estimation_llm(requirements, recommended_tech_stack, model_name)
        base_module_estimates = _merge_raw_estimation_into_modules(raw_estimation, fallback_module_estimates, requirements)
    except Exception as exc:
        base_module_estimates = _merge_raw_estimation_into_modules(
            RawEstimationOutput(module_estimates=[]),
            fallback_module_estimates,
            requirements,
        )
        raw_estimation_error = str(exc)
    base_module_estimates = attach_feature_estimates(base_module_estimates, requirements)
    historical_guidance = build_historical_estimate_guidance(
        requirements,
        base_module_estimates,
        nlp_summary,
    )
    module_estimates, calibration = calibrate_module_estimates(
        [dict(item) for item in base_module_estimates],
        requirements,
        nlp_summary,
        historical_guidance,
    )
    module_estimates = _calibrate_feature_estimates(base_module_estimates, module_estimates, historical_guidance)

    tech_stack_impact: dict[str, Any] = {}
    if isinstance(tech_stack_selection, dict) and tech_stack_selection:
        role_multipliers = compute_role_multipliers(tech_stack_selection)
        before_hours = float(sum(float(item.get("hours") or 0) for item in module_estimates))
        module_estimates = apply_tech_stack_factors_to_module_estimates(
            [dict(item) for item in module_estimates],
            role_multipliers=role_multipliers,
        )
        after_hours = float(sum(float(item.get("hours") or 0) for item in module_estimates))
        tech_stack_impact = build_tech_stack_impact(
            before_hours=before_hours,
            after_hours=after_hours,
            role_multipliers=role_multipliers,
            selection=tech_stack_selection,
        )

    dependency_graph = build_dependency_graph(requirements)
    timeline = simulate_timeline([dict(item) for item in module_estimates], dependency_graph)
    resource_plan = build_resource_plan(module_estimates)
    risks = merge_llm_risks(identify_risks(requirements, module_estimates, dependency_graph), llm_metadata)
    score = confidence_score(requirements, risks)
    cost_summary = _build_cost_summary(base_module_estimates, module_estimates, calibration)
    total_hours = float(sum(float(item.get("hours") or 0) for item in module_estimates))
    risk_assessment = build_risk_assessment(
        project_id=str((state.get("input_collection", {}) or {}).get("projectId") or state.get("project_id") or ""),
        requirements=requirements,
        base_total_hours=total_hours,
        risks=risks,
        input_collection=state.get("input_collection", {}) or {},
        triage=state.get("triage", {}) or {},
    )
    detailed_estimation = build_detailed_estimation(
        project_id=str((state.get("input_collection", {}) or {}).get("projectId") or state.get("project_id") or ""),
        module_estimates=[dict(item) for item in module_estimates],
        resource_plan=resource_plan,
        timeline=timeline,
        risk_assessment=risk_assessment,
        assumptions=llm_metadata.get("assumptions", []),
        input_collection=state.get("input_collection", {}) or {},
    )
    quality_review = build_quality_review(
        project_id=str((state.get("input_collection", {}) or {}).get("projectId") or state.get("project_id") or ""),
        requirements=requirements,
        module_estimates=[dict(item) for item in module_estimates],
        architecture_plan=architecture_plan,
        risk_assessment=risk_assessment,
        detailed_estimation=detailed_estimation,
        input_collection=state.get("input_collection", {}) or {},
        triage=state.get("triage", {}) or {},
    )

    analysis = {
        "input": state["raw_document"],
        "inputCollection": state.get("input_collection", {}),
        "requirements": requirements,
        "userStories": user_stories,
        "featureCatalog": state.get("approved_feature_catalog") or state.get("feature_catalog", []) or [],
        "moduleEstimates": module_estimates,
        "baseModuleEstimates": base_module_estimates,
        "estimateCalibration": calibration,
        "timeline": timeline,
        "resourcePlan": resource_plan,
        "risks": risks,
        "riskAssessment": risk_assessment,
        "detailedEstimation": detailed_estimation,
        "qualityReview": quality_review,
        "dependencyGraph": dependency_graph,
        "confidenceScore": score,
        "costSummary": cost_summary,
        "analysisProvider": "openai",
        "llmNotes": {
            "used": True,
            "model": model_name,
            "ambiguities": llm_metadata.get("ambiguities", []),
            "assumptions": llm_metadata.get("assumptions", []),
            "error": "",
            "rawEstimationError": raw_estimation_error,
            "triage": state.get("triage", {}),
            "nlpSummary": state.get("llm_notes", {}).get("nlp", {}),
        },
        "domainContext": domain_context,
        "recommendedTechStack": recommended_tech_stack,
        "techStackSelection": tech_stack_selection if isinstance(tech_stack_selection, dict) else {},
        "techStackImpact": tech_stack_impact,
        "architecturePlan": architecture_plan,
        "assumptionsLog": assumptions_log,
        "historicalEstimateGuidance": historical_guidance,
        "benchmarkMatches": historical_guidance.get("benchmarkMatches", []),
        "userRoles": extracted_user_roles,
        "graphState": {
            "workflowStatus": "completed",
            "triageScore": state.get("triage_score"),
            "triageTrack": state.get("triage_track"),
            "discoveryHoursAllocated": state.get("discovery_hours_allocated"),
            "riskFlags": state.get("risk_flags", {}),
            "missingCategories": state.get("missing_categories", []),
            "reviewPath": "discovery" if state.get("question_answers") else "direct",
            "estimateMethod": "math-firewall",
            "criticalPathModules": dependency_graph.get("criticalPathModules", []),
            "inputCollectionVersion": str(state.get("input_collection", {}).get("version", "")),
        },
    }
    analysis["scopeSummary"] = build_scope_summary(analysis)
    estimation_json = _build_estimation_json(
        requirements=requirements,
        user_stories=user_stories,
        module_estimates=module_estimates,
        timeline=timeline,
        resource_plan=resource_plan,
        risks=risks,
        recommended_tech_stack=recommended_tech_stack,
        architecture_plan=architecture_plan,
        scope_summary=analysis["scopeSummary"],
        assumptions=llm_metadata.get("assumptions", []),
        domain_context=domain_context,
        extracted_user_roles=extracted_user_roles,
        dependency_graph=dependency_graph,
        historical_guidance=historical_guidance,
    )
    estimation_json["detailedEstimation"] = detailed_estimation
    estimation_json["qualityReview"] = quality_review
    estimation_json["assumptionsLog"] = assumptions_log
    estimation_json["riskAssessment"] = {
        "risk_breakdown": risk_assessment.get("risk_breakdown", {}),
        "top_risks": risk_assessment.get("top_risks", []),
        "risk_reserve": risk_assessment.get("risk_reserve", {}),
        "ready_for_architecture": risk_assessment.get("ready_for_architecture", True),
    }
    estimation_json["riskAdjustedTotals"] = risk_assessment.get("risk_adjusted_totals", {})

    return {
        "analysis": analysis,
        "estimation_json": estimation_json,
        "historical_estimate_guidance": historical_guidance,
        "workflow_status": "completed",
        "next_action": "completed",
    }
