from __future__ import annotations

from src.estimation import build_dependency_graph, identify_risks, simulate_timeline
from src.extraction import infer_dependency_hints


def _requirements() -> list[dict]:
    return [
        {
            "id": "REQ-001",
            "statement": "The core platform must support tenant setup and shared workflows.",
            "category": "core-platform",
            "module": "Core Platform",
        },
        {
            "id": "REQ-002",
            "statement": "The application must support role-based access and audit controls.",
            "category": "security",
            "module": "Security & Access",
        },
        {
            "id": "REQ-003",
            "statement": "Users need a workspace dashboard to view project status and actions.",
            "category": "ui",
            "module": "Workspace UI",
        },
        {
            "id": "REQ-004",
            "statement": "The platform must integrate with external APIs and file ingestion sources.",
            "category": "integrations",
            "module": "Integration Hub",
        },
    ]


def _module_estimates() -> list[dict]:
    return [
        {"module": "Core Platform", "storyPoints": 10, "hours": 60, "personWeeks": 1.5},
        {"module": "Security & Access", "storyPoints": 8, "hours": 48, "personWeeks": 1.2},
        {"module": "Workspace UI", "storyPoints": 13, "hours": 78, "personWeeks": 2.0},
        {"module": "Integration Hub", "storyPoints": 11, "hours": 66, "personWeeks": 1.7},
    ]


def test_build_dependency_graph_returns_layers_and_edges():
    graph = build_dependency_graph(_requirements())

    assert graph["moduleEdges"]
    assert graph["moduleExecutionLayers"]
    assert "Core Platform" in graph["criticalPathModules"]
    assert graph["blockedRequirementCount"] >= 1


def test_dependency_hints_from_source_text_create_statement_edges():
    hints = infer_dependency_hints(
        "The dashboard depends on authentication being configured before users can access reporting.",
        "Workspace UI",
    )

    assert "Security & Access" in hints["modules"]

    graph = build_dependency_graph(
        [
            {
                "id": "REQ-001",
                "statement": "Authentication must be configured for all users.",
                "category": "security",
                "module": "Security & Access",
                "dependencyHints": {"modules": [], "phrases": []},
            },
            {
                "id": "REQ-002",
                "statement": "The dashboard depends on authentication being configured before users can access reporting.",
                "category": "ui",
                "module": "Workspace UI",
                "dependencyHints": hints,
            },
        ]
    )

    assert any(edge["from"] == "Security & Access" and edge["to"] == "Workspace UI" for edge in graph["moduleEdges"])


def test_simulate_timeline_uses_dependency_layers():
    dependency_graph = build_dependency_graph(_requirements())
    timeline = simulate_timeline(_module_estimates(), dependency_graph)

    assert timeline["dependencyLayers"]
    assert timeline["criticalPathModules"]
    assert timeline["sprintPlan"][0]["plannedModules"]


def test_identify_risks_adds_dependency_risk_when_many_requirements_are_blocked():
    dependency_graph = build_dependency_graph(_requirements())
    risks = identify_risks(_requirements(), _module_estimates(), dependency_graph)

    assert any("blocked" in item["risk"].lower() or "dependency" in item["risk"].lower() for item in risks)
