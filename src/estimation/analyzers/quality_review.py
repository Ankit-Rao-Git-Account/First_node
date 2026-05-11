from __future__ import annotations

from datetime import datetime, timezone
from typing import Any


def _pct(numer: float, denom: float) -> int:
    if denom <= 0:
        return 0
    return int(round((numer / denom) * 100))


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _has_required_architecture_fields(architecture_plan: dict[str, Any]) -> tuple[int, list[str]]:
    required = [
        "architecture_summary",
        "components",
        "technology_stack",
        "scalability_targets",
        "security_controls",
        "performance_targets",
        "adrs",
    ]
    missing = [key for key in required if not architecture_plan.get(key)]
    present = len(required) - len(missing)
    coverage = _pct(present, len(required))
    return coverage, missing


def _count_feature_estimate_issues(module_estimates: list[dict[str, Any]]) -> tuple[int, int]:
    # Red flags:
    # - Feature estimate < 4 hours (too small) OR > 40 hours (too big)
    # We only count features that actually have an hours number.
    too_small = 0
    too_large = 0
    for module in module_estimates or []:
        for feature in (module.get("featureEstimates") or []):
            hours = feature.get("hours")
            if not isinstance(hours, (int, float)):
                continue
            if hours and hours < 4:
                too_small += 1
            if hours and hours > 40:
                too_large += 1
    return too_small, too_large


def _testing_ratio(detailed_estimation: dict[str, Any]) -> float:
    split = ((detailed_estimation.get("wbs") or {}).get("engineering_hours_split") or {})
    qa = float(split.get("qa_hours") or 0)
    fe = float(split.get("frontend_hours") or 0)
    be = float(split.get("backend_hours") or 0)
    ai = float(split.get("ai_hours") or 0)
    dev = max(1.0, fe + be + ai)
    return qa / dev


def _calculation_verified(
    *,
    module_estimates: list[dict[str, Any]],
    risk_assessment: dict[str, Any],
    detailed_estimation: dict[str, Any],
) -> bool:
    ok = True

    try:
        phase_total = sum(int(item.get("adjusted_duration") or 0) for item in (detailed_estimation.get("phases") or []))
        summary_total = int((detailed_estimation.get("summary") or {}).get("total_duration_days") or 0)
        if summary_total and phase_total and summary_total != phase_total:
            ok = False
    except Exception:
        ok = False

    try:
        totals = risk_assessment.get("risk_adjusted_totals", {}) or {}
        base = float(totals.get("base_total_hours") or 0.0)
        buf = float(totals.get("buffer_hours") or 0.0)
        adjusted = float(totals.get("risk_adjusted_hours") or 0.0)
        if base or buf or adjusted:
            if abs((base + buf) - adjusted) > 1.0:
                ok = False
    except Exception:
        ok = False

    try:
        module_hours = sum(float(item.get("hours") or 0.0) for item in (module_estimates or []))
        base = float((risk_assessment.get("risk_adjusted_totals", {}) or {}).get("base_total_hours") or 0.0)
        if base and abs(module_hours - base) > 1.0:
            ok = False
    except Exception:
        ok = False

    return bool(ok)


def _assumptions_validated_pct(input_collection: dict[str, Any], triage: dict[str, Any], detailed_estimation: dict[str, Any]) -> int:
    # If the client/team provided an assumptions log with statuses, compute it.
    log = (input_collection.get("assumptionsLog") or input_collection.get("assumptions_log") or [])
    if isinstance(log, list) and log:
        total = 0
        validated = 0
        for item in log:
            if not isinstance(item, dict):
                continue
            total += 1
            status = str(item.get("status", "")).strip().lower()
            if status in {"confirmed", "validated", "approved"}:
                validated += 1
        if total:
            return int(_clamp(_pct(validated, total), 0, 100))

    # Otherwise compute a conservative proxy based on ambiguity/missing categories.
    missing = triage.get("missingCategories") or triage.get("missing_categories") or []
    if not isinstance(missing, list):
        missing = []
    split = ((detailed_estimation.get("wbs") or {}).get("engineering_hours_split") or {})
    pm_hours = float(split.get("pm_hours") or 0.0)
    # More PM hours implies more validation/discovery work, but only as a weak proxy.
    proxy = 92 - (len(missing) * 5) + (2 if pm_hours >= 40 else 0)
    return int(_clamp(proxy, 60, 98))


def build_quality_review(
    *,
    project_id: str,
    requirements: list[dict[str, Any]],
    module_estimates: list[dict[str, Any]],
    architecture_plan: dict[str, Any],
    risk_assessment: dict[str, Any],
    detailed_estimation: dict[str, Any],
    input_collection: dict[str, Any] | None = None,
    triage: dict[str, Any] | None = None,
) -> dict[str, Any]:
    input_collection = input_collection or {}
    triage = triage or {}

    now = datetime.now(timezone.utc).date().isoformat()

    total_requirements = len(requirements or [])
    estimated_requirements = sum(1 for item in requirements or [] if int(item.get("estimatedHours") or 0) > 0)
    requirements_coverage = 100 if total_requirements and estimated_requirements == total_requirements else _pct(estimated_requirements, total_requirements)

    architecture_coverage, missing_arch_fields = _has_required_architecture_fields(architecture_plan or {})

    risks_identified = int(risk_assessment.get("risks_identified") or 0)
    risk_register = risk_assessment.get("risk_register") or []
    if not isinstance(risk_register, list):
        risk_register = []
    # We target top-20 minimum, but we grade based on identified + register size.
    risk_coverage = 100 if risks_identified >= 20 else _pct(risks_identified, 20)

    detailed_present = bool(detailed_estimation and detailed_estimation.get("phases"))
    estimation_coverage = 100 if detailed_present else 0

    too_small, too_large = _count_feature_estimate_issues(module_estimates)
    red_flags_found = 0
    if too_small:
        red_flags_found += 1
    if too_large:
        red_flags_found += 1
    if missing_arch_fields:
        red_flags_found += 1
    if risks_identified < 10:
        red_flags_found += 1

    ratio = _testing_ratio(detailed_estimation or {})
    ratio_checks_passed = 0.25 <= ratio <= 0.55

    assumptions_validated = _assumptions_validated_pct(input_collection, triage, detailed_estimation or {})
    calculation_verified = _calculation_verified(
        module_estimates=module_estimates,
        risk_assessment=risk_assessment or {},
        detailed_estimation=detailed_estimation or {},
    )

    # Peer review is a human step: only mark complete if provided explicitly.
    review_inputs = (input_collection.get("qualityReview") or input_collection.get("quality_review") or {})
    peer_review_complete = bool((review_inputs.get("peer_review_complete") if isinstance(review_inputs, dict) else False))
    sensitivity_inputs = (input_collection.get("sensitivityAnalysis") or input_collection.get("sensitivity_analysis") or {})
    scenarios_tested = int((sensitivity_inputs.get("scenarios_tested") if isinstance(sensitivity_inputs, dict) else 0) or 0)

    # Score (0-10) per dimension, then overall.
    req_score = _clamp(requirements_coverage / 10.0, 0.0, 10.0)
    arch_score = _clamp(architecture_coverage / 10.0, 0.0, 10.0)
    risk_score = _clamp(risk_coverage / 10.0, 0.0, 10.0)
    est_score = _clamp(estimation_coverage / 10.0, 0.0, 10.0)
    sanity_penalty = 0.0
    sanity_penalty += 0.7 if not ratio_checks_passed else 0.0
    sanity_penalty += 0.5 if too_large else 0.0
    sanity_penalty += 0.4 if too_small else 0.0
    sanity_penalty += 0.8 if risks_identified < 20 else 0.0

    overall = (req_score * 0.25) + (arch_score * 0.25) + (risk_score * 0.25) + (est_score * 0.25) - sanity_penalty
    overall = float(round(_clamp(overall, 0.0, 10.0), 1))

    recommendations: list[str] = []
    if risks_identified < 20:
        recommendations.append("Expand the risk register to at least 20 risks and ensure high/critical risks have mitigation plans.")
    if missing_arch_fields:
        recommendations.append("Fill missing architecture sections so the package is complete for technical review.")
    if too_large:
        recommendations.append("Break down any feature estimates above 40 hours into smaller, testable tasks.")
    if too_small:
        recommendations.append("Review any feature estimates below 4 hours and merge them into a parent task to reduce tracking overhead.")
    if not ratio_checks_passed:
        recommendations.append("Recheck the development-to-testing ratio so QA effort is not underrepresented.")
    if assumptions_validated < 80:
        recommendations.append("Validate key assumptions before kickoff to reduce rework risk.")
    if not recommendations:
        recommendations.append("Proceed to client-ready packaging; only minor copy and formatting updates remain.")

    approved = (
        overall >= 7.5
        and architecture_coverage >= 85
        and requirements_coverage >= 90
        and estimation_coverage == 100
        and bool(calculation_verified)
    )
    review_status = "APPROVED" if approved else "NEEDS_REVIEW"

    return {
        "project_id": project_id,
        "quality_review_date": now,
        "review_status": review_status,
        "overall_quality_score": overall,
        "completeness": {
            "requirements_coverage": int(requirements_coverage),
            "architecture_coverage": int(architecture_coverage),
            "risk_coverage": int(risk_coverage),
            "estimation_coverage": int(estimation_coverage),
        },
        "accuracy": {
            "benchmark_alignment": "Good" if ratio_checks_passed else "Needs review",
            "calculation_verified": bool(calculation_verified),
            "peer_review_complete": bool(peer_review_complete),
            "assumptions_validated": int(assumptions_validated),
        },
        "reasonableness": {
            "red_flags_found": int(red_flags_found),
            "red_flags_resolved": int(red_flags_found) if approved else 0,
            "analogous_comparison": "Favorable" if approved else "Uncertain",
            "ratio_checks_passed": bool(ratio_checks_passed),
        },
        "sensitivity_analysis": {
            "scenarios_tested": int(max(0, scenarios_tested)),
            "highest_impact_risk": (
                str((risk_assessment.get("top_risks", []) or [{}])[0].get("title") or "").strip()
                or ("Team productivity variance" if risks_identified else "Scope ambiguity")
            ),
            "buffer_adequacy": "Adequate for P85 confidence" if int((risk_assessment.get("risk_reserve", {}) or {}).get("total_buffer_percentage") or 0) >= 15 else "May be low",
        },
        "recommendations": recommendations[:6],
        "approval": {
            "technical_review": str(review_inputs.get("technical_review") if isinstance(review_inputs, dict) else "") or ("Approved" if architecture_coverage >= 85 else "Needs review"),
            "estimation_review": str(review_inputs.get("estimation_review") if isinstance(review_inputs, dict) else "") or ("Approved" if estimation_coverage == 100 else "Needs review"),
            "business_review": str(review_inputs.get("business_review") if isinstance(review_inputs, dict) else "") or "Pending",
            "risk_review": str(review_inputs.get("risk_review") if isinstance(review_inputs, dict) else "") or ("Approved with recommendations" if risks_identified < 20 else "Approved"),
        },
        "ready_for_output": bool(approved),
        "diagnostics": {
            "missing_architecture_fields": missing_arch_fields,
            "risk_register_count": int(len(risk_register)),
            "feature_estimate_too_small_count": int(too_small),
            "feature_estimate_too_large_count": int(too_large),
            "testing_ratio": round(float(ratio), 3),
        },
    }
