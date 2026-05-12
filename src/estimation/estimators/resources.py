from __future__ import annotations

from typing import Any


def build_resource_plan(module_estimates: list[dict[str, Any]]) -> list[dict[str, str]]:
    categories = {category for item in module_estimates for category in item["categories"]}
    team = [
        {
            "role": "Product / Business Analyst",
            "allocation": "1.0 FTE" if ("ui" in categories or "core-platform" in categories) else "0.5 FTE",
            "focus": "Requirement refinement, acceptance criteria, ambiguity removal",
        },
        {
            "role": "AI / NLP Engineer",
            "allocation": "1.0 FTE" if "ai" in categories else "0.5 FTE",
            "focus": "Extraction, classification, confidence scoring",
        },
        {"role": "Backend Engineer", "allocation": "2.0 FTE", "focus": "Ingestion pipelines, estimation services, integrations"},
        {
            "role": "Frontend Engineer",
            "allocation": "1.0 FTE" if ("ui" in categories or "reporting" in categories) else "0.5 FTE",
            "focus": "Review workspace, dashboards, export surfaces",
        },
        {"role": "QA / Test Engineer", "allocation": "1.0 FTE", "focus": "Requirement traceability, workflow validation, regression coverage"},
    ]

    if "security" in categories:
        team.append({"role": "Security Architect", "allocation": "0.5 FTE", "focus": "RBAC, audit, compliance, data governance"})
    return team
