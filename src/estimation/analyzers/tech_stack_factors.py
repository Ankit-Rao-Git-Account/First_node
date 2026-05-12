from __future__ import annotations

from typing import Any


_PROFICIENCY_MULTIPLIERS: dict[str, float] = {
    "expert": 1.0,
    "proficient": 1.05,
    "familiar": 1.15,
    "new": 1.3,
}


def _normalize_proficiency(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in _PROFICIENCY_MULTIPLIERS:
        return text
    # allow some variants
    mapping = {
        "advanced": "expert",
        "strong": "proficient",
        "intermediate": "familiar",
        "beginner": "new",
        "novice": "new",
    }
    return mapping.get(text, "familiar")


def _category_weights(category: str) -> dict[str, float]:
    # We apply the chosen technologies to effort areas, not to specific libraries.
    # These are stable engineering heuristics (not client pricing).
    category = str(category or "").strip().lower()
    if category == "frontend":
        return {"FE": 0.8, "BE": 0.1, "QA": 0.1}
    if category == "backend":
        return {"BE": 0.8, "FE": 0.05, "QA": 0.15}
    if category == "database":
        return {"BE": 0.75, "QA": 0.25}
    if category == "infrastructure":
        return {"BE": 0.45, "QA": 0.35, "PM": 0.2}
    if category == "mobile":
        return {"FE": 0.85, "BE": 0.1, "QA": 0.05}
    if category == "testing":
        return {"QA": 0.85, "FE": 0.05, "BE": 0.1}
    if category in {"devops", "cicd", "ci/cd"}:
        return {"BE": 0.4, "QA": 0.4, "PM": 0.2}
    return {"BE": 0.5, "FE": 0.2, "QA": 0.2, "PM": 0.1}


def compute_role_multipliers(selection: dict[str, Any]) -> dict[str, float]:
    """
    Returns deterministic multipliers by effort column: FE/BE/AI/QA/PM.

    selection example:
      {
        "frontend": [{"name": "React", "proficiency": "proficient"}, ...],
        "backend": [...],
        ...
      }
    """
    multipliers = {"FE": 1.0, "BE": 1.0, "AI": 1.0, "QA": 1.0, "PM": 1.0}
    if not isinstance(selection, dict):
        return multipliers

    # Combine per-category multipliers using weighted average (keeps numbers stable).
    for category, items in selection.items():
        if not isinstance(items, list) or not items:
            continue

        # Average proficiency multiplier inside the category.
        values: list[float] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            prof = _normalize_proficiency(item.get("proficiency"))
            values.append(float(_PROFICIENCY_MULTIPLIERS.get(prof, 1.15)))
        if not values:
            continue
        category_multiplier = sum(values) / len(values)

        weights = _category_weights(category)
        for role, weight in weights.items():
            if role not in multipliers:
                continue
            # Blend: 0.0 weight = no change; 1.0 weight = full category multiplier.
            multipliers[role] = (multipliers[role] * (1 - weight)) + (multipliers[role] * category_multiplier * weight)

    # Clamp to sane bounds so a huge selection doesn't explode the estimate.
    for key in list(multipliers.keys()):
        multipliers[key] = max(0.85, min(1.6, float(multipliers[key])))
    return multipliers


def apply_tech_stack_factors_to_module_estimates(
    module_estimates: list[dict[str, Any]],
    *,
    role_multipliers: dict[str, float],
) -> list[dict[str, Any]]:
    updated: list[dict[str, Any]] = []
    for module in module_estimates or []:
        module_copy = dict(module)
        feature_estimates = module_copy.get("featureEstimates", []) or []
        new_features: list[dict[str, Any]] = []
        module_hours = 0
        module_points = 0

        for feature in feature_estimates:
            feature_copy = dict(feature)
            subtasks = feature_copy.get("subtasks", []) or []
            if subtasks and isinstance(subtasks, list):
                new_subtasks: list[dict[str, Any]] = []
                feature_hours = 0
                for sub in subtasks:
                    if not isinstance(sub, dict):
                        continue
                    sub_copy = dict(sub)
                    # Apply multipliers to the effort columns and re-round.
                    for col in ("fe", "be", "ai", "qa", "pm"):
                        raw = float(sub_copy.get(col) or 0)
                        role_key = col.upper()
                        mult = float(role_multipliers.get(role_key, 1.0))
                        sub_copy[col] = int(round(raw * mult))
                    feature_hours += int(sub_copy.get("fe") or 0) + int(sub_copy.get("be") or 0) + int(sub_copy.get("ai") or 0) + int(sub_copy.get("qa") or 0) + int(sub_copy.get("pm") or 0)
                    new_subtasks.append(sub_copy)
                feature_copy["subtasks"] = new_subtasks
                feature_copy["hours"] = feature_hours
                feature_copy["storyPoints"] = max(1, round(feature_hours / 6)) if feature_hours else 0
            else:
                # If subtasks are absent, scale total feature hours.
                raw_hours = float(feature_copy.get("hours") or 0)
                # Blend by typical splits so we don't over/under shift single numbers.
                scaled = raw_hours * (0.3 * role_multipliers.get("FE", 1.0) + 0.6 * role_multipliers.get("BE", 1.0) + 0.1 * role_multipliers.get("QA", 1.0))
                feature_copy["hours"] = int(round(scaled))
                feature_copy["storyPoints"] = max(1, round(float(feature_copy["hours"]) / 6)) if feature_copy["hours"] else 0

            module_hours += int(feature_copy.get("hours") or 0)
            module_points += int(feature_copy.get("storyPoints") or 0)
            new_features.append(feature_copy)

        module_copy["featureEstimates"] = new_features
        module_copy["hours"] = module_hours
        module_copy["storyPoints"] = module_points
        module_copy["personWeeks"] = round(module_hours / 40, 1) if module_hours else 0
        updated.append(module_copy)
    return updated


def build_tech_stack_impact(
    *,
    before_hours: float,
    after_hours: float,
    role_multipliers: dict[str, float],
    selection: dict[str, Any],
) -> dict[str, Any]:
    delta = after_hours - before_hours
    pct = (delta / before_hours) * 100 if before_hours else 0.0
    chosen_count = sum(len(v) for v in selection.values() if isinstance(v, list))
    considerations: list[str] = []
    for category, items in selection.items():
        if not isinstance(items, list):
            continue
        for item in items:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name", "")).strip()
            if not name:
                continue
            prof = _normalize_proficiency(item.get("proficiency"))
            if prof == "new":
                considerations.append(f"Team is new to {name} in {category}, so delivery may take longer at first.")
            elif prof == "expert":
                considerations.append(f"Team has strong experience with {name} in {category}, reducing ramp-up time.")
    return {
        "selectedCount": int(chosen_count),
        "roleMultipliers": {k: round(float(v), 3) for k, v in role_multipliers.items()},
        "beforeHours": float(before_hours),
        "afterHours": float(after_hours),
        "deltaHours": float(delta),
        "deltaPercent": round(float(pct), 1),
        "considerations": considerations[:10],
    }
