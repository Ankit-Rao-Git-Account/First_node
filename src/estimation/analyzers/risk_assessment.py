from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass(frozen=True)
class _ImpactProfile:
    schedule: int
    budget: int
    quality: int
    scope: int

    @property
    def overall(self) -> int:
        # Prioritize quality/schedule slightly, then budget/scope.
        return max(1, min(5, int(round((self.schedule * 0.35) + (self.quality * 0.35) + (self.budget * 0.2) + (self.scope * 0.1)))))


def _clamp_1_5(value: Any, default: int = 3) -> int:
    if isinstance(value, str) and value.strip().isdigit():
        value = int(value.strip())
    if not isinstance(value, int):
        return default
    return max(1, min(5, value))


def _risk_severity_from_score(score: int) -> str:
    if score >= 21:
        return "critical"
    if score >= 13:
        return "high"
    if score >= 6:
        return "medium"
    return "low"


def _response_strategy(score: int) -> str:
    if score >= 21:
        return "Mitigate"
    if score >= 13:
        return "Mitigate"
    if score >= 6:
        return "Mitigate"
    return "Accept"


def _category_for_risk_text(text: str) -> str:
    lower = text.lower()
    if any(term in lower for term in ("api", "integration", "vendor", "third-party", "webhook", "rate limit", "gateway")):
        return "Technical-Integration"
    if any(term in lower for term in ("migration", "data", "schema", "volume", "quality", "legacy")):
        return "Technical-Data"
    if any(term in lower for term in ("security", "audit", "compliance", "gdpr", "hipaa", "pci", "soc2", "encryption", "mfa", "sso")):
        return "Technical-Security"
    if any(term in lower for term in ("deployment", "devops", "environment", "pipeline", "cloud", "infrastructure")):
        return "Technical-Infrastructure"
    if any(term in lower for term in ("scope creep", "changing priorities", "unclear", "vague", "missing requirements")):
        return "Business-Requirements"
    if any(term in lower for term in ("timeline", "deadline", "approval", "delay", "go-live")):
        return "Business-Timeline"
    if any(term in lower for term in ("budget", "cost", "underestimate")):
        return "Business-Budget"
    if any(term in lower for term in ("skill", "availability", "key person", "vendor reliability", "knowledge transfer")):
        return "Business-Resource"
    return "Business-Requirements"


def _estimate_mitigation_days(category: str, score: int) -> int:
    # Coarse, deterministic heuristics to make the register concrete.
    base_by_category = {
        "Technical-Integration": 8,
        "Technical-Data": 10,
        "Technical-Security": 7,
        "Technical-Infrastructure": 6,
        "Business-Requirements": 4,
        "Business-Resource": 5,
        "Business-Timeline": 3,
        "Business-Budget": 2,
    }
    base = base_by_category.get(category, 4)
    if score >= 21:
        return base + 6
    if score >= 13:
        return base + 3
    if score >= 6:
        return max(2, base - 1)
    return 0


def _contingency_days_from_impact(impact: int) -> int:
    # Map to the measurable schedule impact guidelines.
    if impact >= 5:
        return 30
    if impact == 4:
        return 14
    if impact == 3:
        return 7
    if impact == 2:
        return 3
    return 1


def _build_mitigation_plan(category: str) -> dict[str, Any]:
    # Template-driven, category-aware mitigation plan.
    if category == "Technical-Integration":
        return {
            "preventive_actions": [
                {"action": "Confirm API documentation quality and versioning policy", "owner": "Integration Lead", "timeline": "Design phase"},
                {"action": "Subscribe to vendor status and change notifications", "owner": "Tech Lead", "timeline": "Immediate"},
                {"action": "Design retries, idempotency, and circuit-breaker behavior", "owner": "Architect", "timeline": "Design phase"},
            ],
            "contingency_actions": [
                {"action": "Queue requests for retry and implement graceful degradation", "owner": "Dev Team", "timeline": "Phase 1"},
                {"action": "Add monitoring and alerting for integration health", "owner": "DevOps", "timeline": "Before go-live"},
            ],
            "trigger_conditions": [
                "2+ unplanned API outages in a month",
                "Sustained API latency above agreed threshold",
                "Breaking API change with short notice",
            ],
            "monitoring_plan": [
                "Weekly review of vendor status page",
                "Real-time integration health dashboard",
                "Monthly review of error rates and retries",
            ],
        }
    if category == "Technical-Data":
        return {
            "preventive_actions": [
                {"action": "Perform sample data profiling and quality checks", "owner": "Data Lead", "timeline": "Discovery"},
                {"action": "Agree data mapping rules and edge cases", "owner": "BA/Architect", "timeline": "Design phase"},
            ],
            "contingency_actions": [
                {"action": "Implement re-runnable migration scripts and reconciliation reports", "owner": "Dev Team", "timeline": "Phase 1"},
                {"action": "Add rollback plan for migration batches", "owner": "DevOps", "timeline": "Before go-live"},
            ],
            "trigger_conditions": [
                "High error rate in sample migration run",
                "Unexpected data volume or missing fields discovered",
            ],
            "monitoring_plan": [
                "Migration dry-run metrics review",
                "Reconciliation report sign-off",
            ],
        }
    if category == "Technical-Security":
        return {
            "preventive_actions": [
                {"action": "Confirm compliance requirements and data classification", "owner": "Security Lead", "timeline": "Discovery"},
                {"action": "Define authentication and authorization model (RBAC/SSO/MFA)", "owner": "Architect", "timeline": "Design phase"},
            ],
            "contingency_actions": [
                {"action": "Add audit logging and security hardening backlog", "owner": "Dev Team", "timeline": "Phase 1"},
                {"action": "Schedule security review before production go-live", "owner": "Security Lead", "timeline": "Before go-live"},
            ],
            "trigger_conditions": [
                "New compliance requirement added",
                "High severity vulnerability discovered during build",
            ],
            "monitoring_plan": [
                "Security checklist review each sprint",
                "Vulnerability scan before release",
            ],
        }
    if category == "Business-Timeline":
        return {
            "preventive_actions": [
                {"action": "Confirm decision makers and approval SLAs", "owner": "PM", "timeline": "Discovery"},
                {"action": "Lock MVP scope and sequencing before build", "owner": "PM/BA", "timeline": "Design phase"},
            ],
            "contingency_actions": [
                {"action": "Plan phased rollout with hard cut lines", "owner": "PM", "timeline": "Phase 1"},
                {"action": "De-scope non-essential features when dates slip", "owner": "PM/Client", "timeline": "As needed"},
            ],
            "trigger_conditions": [
                "Repeated approval delays",
                "Hard deadline is moved earlier",
            ],
            "monitoring_plan": [
                "Weekly delivery risk review",
                "Approval turnaround tracking",
            ],
        }
    return {
        "preventive_actions": [{"action": "Clarify assumptions and scope boundaries early", "owner": "BA", "timeline": "Discovery"}],
        "contingency_actions": [{"action": "Track changes and re-estimate on scope shifts", "owner": "PM", "timeline": "Ongoing"}],
        "trigger_conditions": ["Major scope change requested"],
        "monitoring_plan": ["Weekly risk review"],
    }


def build_risk_assessment(
    *,
    project_id: str,
    requirements: list[dict[str, Any]],
    base_total_hours: float,
    risks: list[dict[str, Any]],
    input_collection: dict[str, Any] | None = None,
    triage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    input_collection = input_collection or {}
    triage = triage or {}

    normalized_risks: list[dict[str, Any]] = []
    for index, item in enumerate(risks, start=1):
        risk_text = str(item.get("risk", "")).strip() or "Unspecified risk"
        mitigation = str(item.get("mitigation", "")).strip() or "Add clarity and mitigate during design and delivery."
        category = _category_for_risk_text(f"{risk_text} {mitigation}")

        severity = str(item.get("severity", "")).strip().lower() or "medium"
        if severity not in {"low", "medium", "high", "critical"}:
            severity = "medium"

        # Probability and impact heuristics: deterministic mapping that we can later improve with history.
        probability = {"low": 2, "medium": 3, "high": 4, "critical": 5}.get(severity, 3)
        impact_profile = _ImpactProfile(
            schedule={"low": 2, "medium": 3, "high": 4, "critical": 5}.get(severity, 3),
            budget={"low": 1, "medium": 2, "high": 3, "critical": 4}.get(severity, 2),
            quality={"low": 2, "medium": 3, "high": 4, "critical": 5}.get(severity, 3),
            scope={"low": 1, "medium": 2, "high": 2, "critical": 3}.get(severity, 2),
        )
        impact = impact_profile.overall
        score = probability * impact
        derived_severity = _risk_severity_from_score(score)
        response = _response_strategy(score)
        mitigation_days = _estimate_mitigation_days(category, score)

        residual_probability = max(1, probability - 2) if score >= 13 else max(1, probability - 1)
        residual_impact = max(1, impact - 1) if score >= 13 else impact
        residual_score = residual_probability * residual_impact

        plan = _build_mitigation_plan(category if score >= 13 else "default")

        normalized_risks.append(
            {
                "risk_id": f"RISK-{index:03d}",
                "title": risk_text[:80],
                "probability": probability,
                "impact": impact,
                "score": score,
                "category": category,
                "response_strategy": response,
                "mitigation_cost_days": mitigation_days,
                "residual_score": residual_score,
                "description": risk_text,
                "mitigation": mitigation,
                "requirementId": item.get("requirementId", "GLOBAL"),
                "impact_profile": {
                    "schedule": impact_profile.schedule,
                    "budget": impact_profile.budget,
                    "quality": impact_profile.quality,
                    "scope": impact_profile.scope,
                },
                "mitigation_plan": plan,
                "owner": "Tech Lead" if category.startswith("Technical") else "PM",
            }
        )

    breakdown = {"critical": 0, "high": 0, "medium": 0, "low": 0}
    for item in normalized_risks:
        breakdown[_risk_severity_from_score(int(item["score"]))] += 1

    # Build top 10 register.
    top = sorted(normalized_risks, key=lambda r: (int(r["score"]), int(r["probability"])), reverse=True)[:10]

    # Risk reserve calculation (risk-based) + a derived percentage.
    base_days = max(1.0, float(base_total_hours) / 8.0)
    reserve_days = 0.0
    for item in top:
        if int(item["score"]) < 13:
            continue
        contingency_days = _contingency_days_from_impact(int(item["impact"]))
        reserve_days += contingency_days * (float(item["probability"]) / 5.0)

    reserve_percentage = int(round((reserve_days / base_days) * 100))
    reserve_percentage = max(10, min(60, reserve_percentage))

    confidence_level = "75%"
    if breakdown["critical"]:
        confidence_level = "55%"
    elif breakdown["high"] >= 5:
        confidence_level = "65%"
    elif breakdown["high"] >= 2 or breakdown["medium"] >= 8:
        confidence_level = "75%"
    else:
        confidence_level = "80%"

    mitigation_actions = sum(len(item.get("mitigation_plan", {}).get("preventive_actions", []) or []) + len(item.get("mitigation_plan", {}).get("contingency_actions", []) or []) for item in top)
    monitoring_triggers = sum(len(item.get("mitigation_plan", {}).get("trigger_conditions", []) or []) for item in top)

    ready_for_architecture = breakdown["critical"] == 0
    if triage.get("risk_flags", {}).get("red"):
        ready_for_architecture = False

    return {
        "project_id": project_id,
        "risk_assessment_date": datetime.now(timezone.utc).date().isoformat(),
        "risks_identified": len(normalized_risks),
        "risk_breakdown": breakdown,
        "top_risks": [
            {
                "risk_id": item["risk_id"],
                "title": item["title"],
                "probability": item["probability"],
                "impact": item["impact"],
                "score": item["score"],
                "category": item["category"],
                "response_strategy": item["response_strategy"],
                "mitigation_cost_days": item["mitigation_cost_days"],
                "residual_score": item["residual_score"],
            }
            for item in top
        ],
        "risk_reserve": {
            "method": "Risk-Based Calculation",
            "total_buffer_days": int(round(reserve_days)),
            "total_buffer_percentage": reserve_percentage,
            "confidence_level": confidence_level,
        },
        "mitigation_actions": int(mitigation_actions),
        "monitoring_triggers": int(monitoring_triggers),
        "ready_for_architecture": bool(ready_for_architecture),
        "risk_register": top,
        "risk_adjusted_totals": {
            "base_total_hours": float(base_total_hours),
            "buffer_hours": float(int(round(reserve_days * 8))),
            "risk_adjusted_hours": float(base_total_hours) + float(int(round(reserve_days * 8))),
        },
        "inputs": {
            "triage_track": triage.get("recommended_track") or triage.get("recommendedTrack") or "",
            "risk_flags": triage.get("risk_flags") or {},
            "known_integrations": (input_collection.get("technicalContext", {}) or {}).get("integration_requirements", []) or [],
            "known_compliance": (input_collection.get("technicalContext", {}) or {}).get("compliance_requirements", []) or [],
        },
    }

