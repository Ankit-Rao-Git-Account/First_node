from __future__ import annotations

from typing import Any

from ..utils import round_value, strip_extension


def build_scope_summary(analysis: dict[str, Any]) -> dict[str, Any]:
    total_hours = sum(item["hours"] for item in analysis["moduleEstimates"])
    total_weeks = round_value(total_hours / 40, 1)
    return {
        "projectName": strip_extension(analysis["input"]["title"]),
        "source": analysis["input"]["source"],
        "totalRequirements": len(analysis["requirements"]),
        "totalUserStories": len(analysis["userStories"]),
        "totalEstimatedHours": total_hours,
        "totalEstimatedPersonWeeks": total_weeks,
        "projectedDurationWeeks": analysis["timeline"]["projectedDurationWeeks"],
        "confidenceScore": analysis["confidenceScore"],
    }
