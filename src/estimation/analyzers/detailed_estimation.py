from __future__ import annotations

from datetime import date, timedelta
from math import ceil
from typing import Any


def _parse_fte(value: str) -> float:
    text = str(value or "").strip().lower()
    if not text:
        return 0.0
    # Expected inputs look like: "1.0 FTE"
    try:
        return float(text.split()[0])
    except Exception:
        return 0.0


def _role_rates_usd(input_collection: dict[str, Any]) -> dict[str, int]:
    # Deterministic defaults; can be overridden later by adding a rate card to input_collection.
    rates = {
        "Tech Lead": 150,
        "Senior Developer": 120,
        "Mid Developer": 90,
        "QA Engineer": 80,
        "DevOps Engineer": 110,
        "UI/UX Designer": 100,
        "Product Owner/BA": 100,
    }
    overrides = (input_collection.get("projectInformation", {}) or {}).get("rate_card_usd_per_hour", {}) or {}
    if isinstance(overrides, dict):
        for key, value in overrides.items():
            try:
                rates[str(key)] = int(value)
            except Exception:
                continue
    return rates


def _allocate_engineering_hours(module_estimates: list[dict[str, Any]]) -> dict[str, float]:
    totals = {"fe": 0.0, "be": 0.0, "ai": 0.0}
    for module in module_estimates:
        hours = float(module.get("hours") or 0)
        categories = set(str(item).strip().lower() for item in (module.get("categories") or []))
        if "ai" in categories or "nlp" in categories:
            totals["ai"] += hours
            continue
        if "ui" in categories or "reporting" in categories:
            totals["fe"] += hours * 0.6
            totals["be"] += hours * 0.4
            continue
        if "integrations" in categories:
            totals["be"] += hours * 0.75
            totals["fe"] += hours * 0.15
            totals["ai"] += hours * 0.10
            continue
        totals["be"] += hours * 0.7
        totals["fe"] += hours * 0.3
    return totals


def _task_three_point(hours_most_likely: float) -> dict[str, float]:
    # Three-point (O, M, P) as deterministic multipliers.
    m = max(4.0, float(hours_most_likely))
    o = max(4.0, round(m * 0.8, 2))
    p = round(m * 1.4, 2)
    expected = round((o + 4 * m + p) / 6.0, 2)
    sd = round((p - o) / 6.0, 2)
    return {"optimistic": o, "most_likely": m, "pessimistic": p, "expected": expected, "sd": sd}


def _build_phase(
    *,
    phase: str,
    effort_hours: float,
    duration_days: int,
    confidence: str,
    risk_buffer_days: int,
) -> dict[str, Any]:
    effort_days = int(ceil(max(0.0, float(effort_hours)) / 8.0))
    adjusted = int(duration_days + max(0, risk_buffer_days))
    return {
        "phase": phase,
        "effort_days": effort_days,
        "duration_days": int(duration_days),
        "confidence": confidence,
        "risk_buffer": int(risk_buffer_days),
        "adjusted_duration": adjusted,
    }


def build_detailed_estimation(
    *,
    project_id: str,
    module_estimates: list[dict[str, Any]],
    resource_plan: list[dict[str, Any]],
    timeline: dict[str, Any],
    risk_assessment: dict[str, Any],
    assumptions: list[str] | None = None,
    input_collection: dict[str, Any] | None = None,
) -> dict[str, Any]:
    input_collection = input_collection or {}
    assumptions = assumptions or []

    today = date.today().isoformat()
    base_total_hours = float(risk_assessment.get("risk_adjusted_totals", {}).get("base_total_hours") or 0.0)
    buffer_hours = float(risk_assessment.get("risk_adjusted_totals", {}).get("buffer_hours") or 0.0)
    risk_adjusted_hours = float(risk_assessment.get("risk_adjusted_totals", {}).get("risk_adjusted_hours") or base_total_hours)

    reserve_days = int((risk_assessment.get("risk_reserve", {}) or {}).get("total_buffer_days") or 0)
    reserve_days = max(0, reserve_days)

    projected_weeks = int(timeline.get("projectedDurationWeeks") or 0)
    dev_duration_days = max(10, projected_weeks * 5)

    # Phase effort model:
    # - Phase 0/5/6 are fixed baselines; rest comes from engineering hours.
    setup_hours = 13 * 8
    deploy_hours = 8 * 8
    support_hours = 10 * 8

    eng_hours = max(0.0, risk_adjusted_hours)
    eng_hours_minus_fixed = max(0.0, eng_hours - (setup_hours + deploy_hours + support_hours))
    foundation_hours = eng_hours_minus_fixed * 0.18
    core_hours = eng_hours_minus_fixed * 0.52
    integration_hours = eng_hours_minus_fixed * 0.20
    qa_hours = eng_hours_minus_fixed * 0.30  # QA effort overlaps in time but is still real effort.

    # Duration model (parallelism): compress QA duration vs effort; keep deterministic.
    setup_days = 13
    foundation_days = max(10, int(round(dev_duration_days * 0.18)))
    core_days = max(20, int(round(dev_duration_days * 0.52)))
    integration_days = max(10, int(round(dev_duration_days * 0.20)))
    qa_days = max(10, int(round((qa_hours / 8.0) * 0.5)))  # parallelism adjustment
    deploy_days = 8
    support_days = 10

    # Risk buffer distribution per your guidance: 40% early, 35% middle, 25% late.
    early_buffer = int(round(reserve_days * 0.40))
    mid_buffer = int(round(reserve_days * 0.35))
    late_buffer = max(0, reserve_days - early_buffer - mid_buffer)

    phases = [
        _build_phase(phase="Phase 0: Setup", effort_hours=setup_hours, duration_days=setup_days, confidence="High", risk_buffer_days=max(1, int(round(early_buffer * 0.2))) if reserve_days else 0),
        _build_phase(phase="Phase 1: Foundation", effort_hours=foundation_hours, duration_days=foundation_days, confidence="Medium-High", risk_buffer_days=max(0, early_buffer - int(round(early_buffer * 0.2))) if reserve_days else 0),
        _build_phase(phase="Phase 2: Core Development", effort_hours=core_hours, duration_days=core_days, confidence="Medium", risk_buffer_days=int(round(mid_buffer * 0.6)) if reserve_days else 0),
        _build_phase(phase="Phase 3: Integration", effort_hours=integration_hours, duration_days=integration_days, confidence="Medium", risk_buffer_days=max(0, mid_buffer - int(round(mid_buffer * 0.6))) if reserve_days else 0),
        _build_phase(phase="Phase 4: Testing & QA", effort_hours=qa_hours, duration_days=qa_days, confidence="Medium", risk_buffer_days=int(round(late_buffer * 0.6)) if reserve_days else 0),
        _build_phase(phase="Phase 5: Deployment", effort_hours=deploy_hours, duration_days=deploy_days, confidence="High", risk_buffer_days=max(0, late_buffer - int(round(late_buffer * 0.6))) if reserve_days else 0),
        _build_phase(phase="Phase 6: Post-Launch Support", effort_hours=support_hours, duration_days=support_days, confidence="High", risk_buffer_days=0),
    ]

    total_duration_days = sum(int(item["adjusted_duration"]) for item in phases)
    estimation_date = date.fromisoformat(today)
    milestones = []
    offsets = {
        "M1: Project Kickoff": 0,
        "M2: Infrastructure Ready": setup_days + foundation_days,
        "M3: Core Features Complete": setup_days + foundation_days + core_days,
        "M4: Integration Complete": setup_days + foundation_days + core_days + integration_days,
        "M5: UAT Sign-off": setup_days + foundation_days + core_days + integration_days + qa_days,
        "M6: Production Deployment": setup_days + foundation_days + core_days + integration_days + qa_days + deploy_days,
        "M7: Hypercare Complete": total_duration_days,
    }
    for name, day_offset in offsets.items():
        milestones.append(
            {
                "milestone": name,
                "target_date": (estimation_date + timedelta(days=int(day_offset))).isoformat(),
                "dependencies": [],
            }
        )

    # Resources: derive avg/peak from the resource plan FTEs.
    peak = 0.0
    for item in resource_plan or []:
        peak += _parse_fte(item.get("allocation", "0"))
    peak = max(1.0, peak)
    avg = round(peak * 0.87, 2)
    utilization = 0.87

    # Cost model: split risk-adjusted engineering hours into coarse buckets then apply rate card.
    rates = _role_rates_usd(input_collection)
    eng_split = _allocate_engineering_hours(module_estimates)
    fe_hours = eng_split["fe"]
    be_hours = eng_split["be"]
    ai_hours = eng_split["ai"]
    qa_role_hours = eng_hours_minus_fixed * 0.20
    pm_role_hours = eng_hours_minus_fixed * 0.10
    devops_hours = eng_hours_minus_fixed * 0.08
    design_hours = eng_hours_minus_fixed * (0.05 if any("ui" in (m.get("categories") or []) for m in module_estimates) else 0.02)
    lead_hours = eng_hours_minus_fixed * 0.06

    labor_cost = 0.0
    labor_cost += lead_hours * rates["Tech Lead"]
    labor_cost += (be_hours * 0.6) * rates["Senior Developer"]
    labor_cost += (be_hours * 0.4) * rates["Mid Developer"]
    labor_cost += (fe_hours * 0.6) * rates["Senior Developer"]
    labor_cost += (fe_hours * 0.4) * rates["Mid Developer"]
    labor_cost += ai_hours * rates["Senior Developer"]
    labor_cost += qa_role_hours * rates["QA Engineer"]
    labor_cost += pm_role_hours * rates["Product Owner/BA"]
    labor_cost += devops_hours * rates["DevOps Engineer"]
    labor_cost += design_hours * rates["UI/UX Designer"]
    labor_cost = float(int(round(labor_cost)))

    # Non-labor: simple monthly infra/tools estimate proportional to duration.
    months = max(1.0, total_duration_days / 30.0)
    non_labor_cost = float(int(round(months * 9500)))

    contingency_pct = int((risk_assessment.get("risk_reserve", {}) or {}).get("total_buffer_percentage") or 15)
    contingency_pct = max(10, min(60, contingency_pct))
    contingency = float(int(round((labor_cost + non_labor_cost) * (contingency_pct / 100.0))))
    total_budget = float(int(round(labor_cost + non_labor_cost + contingency)))

    confidence = (risk_assessment.get("risk_reserve", {}) or {}).get("confidence_level") or "±10% (Definitive)"
    if isinstance(confidence, str) and "%" in confidence and "±" not in confidence:
        confidence = f"±{confidence.replace('%', '')}%"

    # Confidence ranges: derive p50 as base schedule, p85 using buffer, p95 using 1.5x buffer.
    p50 = int(round(total_duration_days))
    p85 = int(round(total_duration_days + reserve_days))
    p95 = int(round(total_duration_days + (reserve_days * 1.5)))

    return {
        "project_id": project_id,
        "estimation_date": today,
        "estimation_method": "Three-Point with Risk Buffer",
        "confidence_level": str(confidence),
        "summary": {
            "total_effort_days": int(ceil(risk_adjusted_hours / 8.0)),
            "total_duration_days": int(total_duration_days),
            "total_labor_cost": float(labor_cost),
            "total_non_labor_cost": float(non_labor_cost),
            "contingency": float(contingency),
            "total_budget": float(total_budget),
        },
        "phases": phases,
        "resources": {
            "team_size_avg": float(avg),
            "team_size_peak": float(round(peak, 2)),
            "utilization_rate": float(utilization),
        },
        "milestones": milestones,
        "risks_factored": int(risk_assessment.get("risks_identified") or 0),
        "assumptions": [str(item) for item in assumptions if str(item).strip()][:18],
        "confidence_ranges": {"p50_days": p50, "p85_days": p85, "p95_days": p95},
        "ready_for_review": True,
        "wbs": {
            "task_size_rules_hours": {"min": 4, "max": 40, "ideal_range": [8, 24]},
            "three_point_template": _task_three_point(16.0),
            "engineering_hours_split": {
                "frontend_hours": round(fe_hours, 1),
                "backend_hours": round(be_hours, 1),
                "ai_hours": round(ai_hours, 1),
                "qa_hours": round(qa_role_hours, 1),
                "pm_hours": round(pm_role_hours, 1),
            },
            "notes": [
                "Task-level WBS is derived from feature estimates and standard delivery baselines.",
                "QA effort is estimated separately but scheduled with parallelism against development.",
            ],
        },
    }

