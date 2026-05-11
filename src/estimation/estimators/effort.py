from __future__ import annotations

import re
from typing import Any

from ..models import CATEGORY_EFFORT_MULTIPLIERS, COMPLEXITY_SIGNALS, DEFAULT_STORY_POINT_HOURS
from ..utils import round_value


def score_requirement(requirement: dict[str, Any]) -> int:
    lower = requirement["statement"].lower()
    score = 3 if requirement["type"] == "non-functional" else 2
    for signal in COMPLEXITY_SIGNALS:
        if signal["pattern"] in lower:
            score += signal["weight"]
    if len(lower) > 120:
        score += 1
    return max(2, min(score, 13))


def estimate_by_module(requirements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    module_map: dict[str, dict[str, Any]] = {}
    for requirement in requirements:
        story_points = int(requirement.get("estimatedStoryPoints") or score_requirement(requirement))
        hours = float(requirement.get("estimatedHours") or (story_points * DEFAULT_STORY_POINT_HOURS))
        module = requirement["module"]
        current = module_map.setdefault(
            module,
            {"module": module, "categories": set(), "requirementIds": [], "storyPoints": 0, "hours": 0},
        )
        current["categories"].add(requirement["category"])
        current["requirementIds"].append(requirement["id"])
        current["storyPoints"] += story_points
        current["hours"] += hours

    estimates: list[dict[str, Any]] = []
    for item in module_map.values():
        estimates.append(
            {
                "module": item["module"],
                "categories": sorted(item["categories"]),
                "requirementIds": item["requirementIds"],
                "storyPoints": item["storyPoints"],
                "hours": item["hours"],
                "personWeeks": round_value(item["hours"] / 40, 1),
            }
        )
    return estimates


def attach_feature_estimates(module_estimates: list[dict[str, Any]], requirements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def _normalize_spaces(text: Any) -> str:
        return " ".join(str(text or "").strip().split())

    def _clean_feature_label(requirement: dict[str, Any]) -> str:
        """
        Convert a requirement statement into a client-friendly feature label for estimates.
        We avoid listing everything as "The system must ..." because it reads poorly in Excel.
        """
        module_name = _normalize_spaces(requirement.get("module", ""))
        title = _normalize_spaces(requirement.get("title", ""))
        statement = _normalize_spaces(requirement.get("statement", ""))
        text = title or statement
        if not text:
            return ""

        if ":" in text:
            parts = [p.strip() for p in text.split(":") if p.strip()]
            if len(parts) >= 2:
                text = parts[-1]

        text = re.sub(r"^(the\s+(system|platform|app)\s+must)\s+", "", text, flags=re.I)
        text = re.sub(r"^(users\s+must\s+be\s+able\s+to)\s+", "", text, flags=re.I)
        text = re.sub(r"^(support|provide|enable|allow|let)\s+", "", text, flags=re.I)
        text = text.strip().strip(".")

        dept = ""
        if "-" in module_name:
            dept = module_name.split("-", 1)[1].strip()
        if dept:
            text = re.sub(rf"\\bfor\\s+{re.escape(dept)}\\b\\.?$", "", text, flags=re.I).strip()

        text = _normalize_spaces(text).strip(" -")
        if not text:
            return ""
        return text[:1].upper() + text[1:]

    requirements_by_module: dict[str, list[dict[str, Any]]] = {}
    for requirement in requirements:
        module_name = str(requirement.get("module", "Core Platform")).strip() or "Core Platform"
        requirements_by_module.setdefault(module_name, []).append(requirement)

    enriched: list[dict[str, Any]] = []
    for module in module_estimates:
        feature_estimates = module.get("featureEstimates", []) or []
        if not feature_estimates:
            feature_estimates = [
                {
                    "feature": _clean_feature_label(requirement) or str(requirement.get("statement", "")).strip(),
                    "rawHours": int(requirement.get("estimatedHours") or 0),
                    "hours": int(requirement.get("estimatedHours") or 0),
                    "personWeeks": round_value(int(requirement.get("estimatedHours") or 0) / 40, 2),
                    "notes": str(requirement.get("category", "")).strip(),
                }
                for requirement in requirements_by_module.get(module.get("module", ""), [])
                if str(requirement.get("statement", "")).strip()
            ]
        enriched.append({**module, "featureEstimates": feature_estimates})
    return enriched


def _ambiguity_contingency(nlp_summary: dict[str, Any]) -> float:
    ambiguity_count = len(nlp_summary.get("ambiguitySignals", []) or [])
    return 1.0 + min(0.2, ambiguity_count * 0.05)


def estimate_requirements(
    requirements: list[dict[str, Any]],
    nlp_summary: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    estimated: list[dict[str, Any]] = []
    ambiguity_factor = _ambiguity_contingency(nlp_summary or {})
    for requirement in requirements:
        base_points = score_requirement(requirement)
        base_hours = base_points * DEFAULT_STORY_POINT_HOURS
        category = requirement.get("category", "")
        category_factor = CATEGORY_EFFORT_MULTIPLIERS.get(category, 1.0)
        adjusted_hours = round(base_hours * category_factor * ambiguity_factor)
        adjusted_points = max(1, round(adjusted_hours / DEFAULT_STORY_POINT_HOURS)) if adjusted_hours else 0
        estimated.append(
            {
                **requirement,
                "estimatedStoryPoints": adjusted_points,
                "estimatedHours": adjusted_hours,
                "estimatedPersonWeeks": round_value(adjusted_hours / 40, 2),
                "estimateFactors": {
                    "baseStoryPoints": base_points,
                    "categoryMultiplier": category_factor,
                    "ambiguityFactor": round(ambiguity_factor, 3),
                },
            }
        )
    return estimated


def _module_effort_multiplier(categories: list[str]) -> float:
    if not categories:
        return 1.0
    return max(CATEGORY_EFFORT_MULTIPLIERS.get(category, 1.0) for category in categories)


def _non_functional_overhead(requirements: list[dict[str, Any]]) -> float:
    total = len(requirements)
    if total == 0:
        return 1.0
    non_functional = sum(1 for item in requirements if item.get("type") == "non-functional")
    ratio = non_functional / total
    return 1.0 + min(0.2, ratio * 0.25)


def calibrate_module_estimates(
    module_estimates: list[dict[str, Any]],
    requirements: list[dict[str, Any]],
    nlp_summary: dict[str, Any],
    historical_guidance: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    base_total_hours = sum(item.get("hours", 0) for item in module_estimates)
    if base_total_hours <= 0:
        return module_estimates, {"applied": False, "reason": "No base estimate hours were available."}

    non_functional_factor = _non_functional_overhead(requirements)
    ambiguity_factor = _ambiguity_contingency(nlp_summary)

    benchmark_adjusted = None
    benchmark_scale = 1.0
    if historical_guidance:
        benchmark_adjusted = historical_guidance.get("benchmarkAdjustedHours")
        if isinstance(benchmark_adjusted, (int, float)) and benchmark_adjusted > 0:
            benchmark_scale = max(0.85, min(1.5, benchmark_adjusted / base_total_hours))

    calibrated: list[dict[str, Any]] = []
    category_factors: dict[str, float] = {}
    for item in module_estimates:
        categories = list(item.get("categories", []))
        module_factor = _module_effort_multiplier(categories)
        category_factors[item.get("module", "unknown")] = module_factor

        base_hours = float(item.get("hours", 0))
        base_points = float(item.get("storyPoints", 0))
        calibration_factor = module_factor * non_functional_factor * ambiguity_factor * benchmark_scale
        adjusted_hours = max(0, round(base_hours * calibration_factor))
        adjusted_points = max(1, round(adjusted_hours / DEFAULT_STORY_POINT_HOURS)) if adjusted_hours else 0

        calibrated.append(
            {
                **item,
                "baseHours": round(base_hours),
                "baseStoryPoints": round(base_points),
                "hours": adjusted_hours,
                "storyPoints": adjusted_points,
                "personWeeks": round_value(adjusted_hours / 40, 1),
                "calibrationFactor": round(calibration_factor, 3),
            }
        )

    return calibrated, {
        "applied": True,
        "baseHours": base_total_hours,
        "benchmarkAdjustedHours": benchmark_adjusted,
        "benchmarkScale": round(benchmark_scale, 3),
        "nonFunctionalFactor": round(non_functional_factor, 3),
        "ambiguityFactor": round(ambiguity_factor, 3),
        "categoryFactors": category_factors,
    }


def calibrate_feature_estimates(
    raw_module_estimates: list[dict[str, Any]],
    calibrated_module_estimates: list[dict[str, Any]],
    historical_guidance: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    calibrated_by_module = {item.get("module"): item for item in calibrated_module_estimates}
    reference_rows = historical_guidance.get("featureBenchmarkReferences", []) if historical_guidance else []
    result: list[dict[str, Any]] = []

    for raw_module in raw_module_estimates:
        module_name = raw_module.get("module")
        calibrated_module = calibrated_by_module.get(module_name, {})
        calibration_factor = float(calibrated_module.get("calibrationFactor", 1.0) or 1.0)
        raw_features = raw_module.get("featureEstimates", []) or []
        calibrated_features: list[dict[str, Any]] = []

        for feature in raw_features:
            base_hours = int(feature.get("rawHours") or feature.get("hours") or 0)
            adjusted_hours = max(1, round(base_hours * calibration_factor)) if base_hours else 0
            feature_name = str(feature.get("feature", "")).strip()
            notes = str(feature.get("notes", "")).strip()

            matching_references = [
                item
                for item in reference_rows
                if str(item.get("module", "")).strip().lower() == str(module_name or "").strip().lower()
                and str(item.get("feature", "")).strip()
            ]
            matching_references.sort(
                key=lambda item: (
                    1 if feature_name.lower() in str(item.get("feature", "")).lower() else 0,
                    float(item.get("score") or 0),
                    float(item.get("referenceHours") or 0),
                ),
                reverse=True,
            )
            selected_reference = matching_references[0] if matching_references else None
            if selected_reference:
                reference_hours = selected_reference.get("referenceHours")
                if isinstance(reference_hours, (int, float)) and reference_hours > 0:
                    benchmark_adjusted_hours = round((adjusted_hours * 0.75) + (float(reference_hours) * 0.25))
                    adjusted_hours = max(1, benchmark_adjusted_hours)
                source_project = str(selected_reference.get("sourceProject", "")).strip()
                if source_project:
                    notes = f"{notes} | benchmark: {source_project}".strip(" |")

            calibrated_features.append(
                {
                    **feature,
                    "rawHours": base_hours,
                    "hours": adjusted_hours,
                    "personWeeks": round(adjusted_hours / 40, 2) if adjusted_hours else 0,
                    "notes": notes,
                }
            )

        target_hours = int(calibrated_module.get("hours") or 0)
        current_hours = sum(int(item.get("hours") or 0) for item in calibrated_features)
        if calibrated_features and target_hours and current_hours != target_hours:
            delta = target_hours - current_hours
            calibrated_features[-1]["hours"] = max(1, int(calibrated_features[-1].get("hours") or 0) + delta)
            calibrated_features[-1]["personWeeks"] = round(calibrated_features[-1]["hours"] / 40, 2)

        result.append({**calibrated_module, "featureEstimates": calibrated_features})

    return result
