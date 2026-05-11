from __future__ import annotations

from typing import Any

from ..models import RISK_SIGNALS


def identify_risks(
    requirements: list[dict[str, Any]],
    module_estimates: list[dict[str, Any]],
    dependency_graph: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    risks: list[dict[str, str]] = []
    combined_text = " ".join(item["statement"].lower() for item in requirements)

    for requirement in requirements:
        lower = requirement["statement"].lower()
        for signal in RISK_SIGNALS:
            if signal["pattern"] in lower:
                risks.append(
                    {
                        "requirementId": requirement["id"],
                        "severity": "medium",
                        "risk": signal["message"],
                        "mitigation": "Clarify release boundaries and turn vague language into testable acceptance criteria.",
                    }
                )

    if "security" not in combined_text and "access" not in combined_text:
        risks.append(
            {
                "requirementId": "GLOBAL",
                "severity": "high",
                "risk": "Security and access-control requirements are not explicitly defined.",
                "mitigation": "Add authentication, authorization, audit logging, and data retention requirements.",
            }
        )

    if "performance" not in combined_text and "latency" not in combined_text:
        risks.append(
            {
                "requirementId": "GLOBAL",
                "severity": "medium",
                "risk": "Performance targets are missing, making estimate confidence lower.",
                "mitigation": "Define expected document volume, concurrency, and response-time thresholds.",
            }
        )

    for module in module_estimates:
        if module["personWeeks"] >= 3:
            risks.append(
                {
                    "requirementId": "GLOBAL",
                    "severity": "medium",
                    "risk": f"{module['module']} is large enough to require phased delivery decisions.",
                    "mitigation": "Break the module into MVP, phase 2, and deferred enhancements.",
                }
            )

    dependency_graph = dependency_graph or {}
    circular_dependencies = dependency_graph.get("circularDependencies", []) or []
    blocked_requirement_count = int(dependency_graph.get("blockedRequirementCount", 0) or 0)

    if circular_dependencies:
        risks.append(
            {
                "requirementId": "GLOBAL",
                "severity": "high",
                "risk": "Circular requirement dependencies were detected across delivery modules.",
                "mitigation": "Break the cycle by defining a clear dependency order and isolating shared platform prerequisites.",
            }
        )

    if blocked_requirement_count:
        severity = "low" if blocked_requirement_count == 1 else "medium" if blocked_requirement_count <= 3 else "high"
        risks.append(
            {
                "requirementId": "GLOBAL",
                "severity": severity,
                "risk": (
                    "Some requirements are blocked by module dependencies and foundational work, "
                    "which can delay downstream delivery."
                ),
                "mitigation": "Prioritize foundational modules early and confirm sequencing assumptions with the delivery team.",
            }
        )
    return risks


def merge_llm_risks(risks: list[dict[str, str]], llm_metadata: dict[str, Any]) -> list[dict[str, str]]:
    merged = list(risks)
    for item in llm_metadata.get("ambiguities", []):
        merged.append(
            {
                "requirementId": "LLM",
                "severity": "medium",
                "risk": item,
                "mitigation": "Clarify this ambiguity with stakeholders before locking the scope baseline.",
            }
        )
    return merged


def confidence_score(requirements: list[dict[str, Any]], risks: list[dict[str, str]]) -> int:
    ambiguity_count = sum(1 for risk in risks if risk["severity"] != "low")
    base = 92
    penalty = ambiguity_count * 4 + max(0, 6 - len(requirements)) * 2
    return max(45, min(95, base - penalty))
