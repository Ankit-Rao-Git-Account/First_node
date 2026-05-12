from __future__ import annotations

from io import BytesIO

from openpyxl import load_workbook

from src.generation import apply_estimation_editor_payload, build_estimation_editor_payload, build_estimation_workbook


def test_build_estimation_workbook_creates_phased_subtask_rows():
    analysis = {
        "scopeSummary": {
            "projectName": "Bot Requirements 2",
            "totalRequirements": 3,
            "totalEstimatedHours": 120,
            "projectedDurationWeeks": 6,
            "confidenceScore": 82,
        },
        "historicalEstimateGuidance": {"estimateMethod": "historical-guided"},
        "moduleEstimates": [
            {
                "module": "Integration Hub",
                "hours": 40,
                "personWeeks": 1.0,
                "featureEstimates": [
                    {
                        "feature": "Implement Power BI metadata discovery",
                        "hours": 24,
                        "personWeeks": 0.6,
                        "notes": "integration connector",
                    }
                ],
            },
            {
                "module": "Workspace UI",
                "hours": 20,
                "personWeeks": 0.5,
                "featureEstimates": [
                    {
                        "feature": "Build Teams bot interaction surface",
                        "hours": 12,
                        "personWeeks": 0.3,
                        "notes": "ui experience",
                    }
                ],
            },
        ],
        "timeline": {
            "dependencyLayers": [["Core Platform", "Security & Access"], ["Integration Hub", "Workspace UI"]],
        },
        "dependencyGraph": {
            "moduleExecutionLayers": [["Core Platform", "Security & Access"], ["Integration Hub", "Workspace UI"]],
            "moduleEdges": [{"from": "Core Platform", "to": "Integration Hub"}],
        },
        "detailedEstimation": {
            "estimation_date": "2026-04-22",
            "confidence_level": "±10% (Definitive)",
            "summary": {
                "total_effort_days": 30,
                "total_duration_days": 45,
                "total_labor_cost": 100000,
                "total_non_labor_cost": 5000,
                "contingency": 20000,
                "total_budget": 125000,
            },
            "phases": [
                {"phase": "Phase 0: Setup", "effort_days": 5, "duration_days": 5, "risk_buffer": 0, "adjusted_duration": 5, "confidence": "High"},
                {"phase": "Phase 1: Foundation", "effort_days": 10, "duration_days": 10, "risk_buffer": 1, "adjusted_duration": 11, "confidence": "Medium-High"},
            ],
            "milestones": [{"milestone": "M1: Project Kickoff", "target_date": "2026-04-22", "dependencies": []}],
            "confidence_ranges": {"p50_days": 45, "p85_days": 52, "p95_days": 60},
            "assumptions": ["Assumption A", "Assumption B"],
            "wbs": {"engineering_hours_split": {"frontend_hours": 10, "backend_hours": 20, "ai_hours": 0, "qa_hours": 8, "pm_hours": 4}},
        },
        "riskAssessment": {"top_risks": [], "risk_register": [], "risk_adjusted_totals": {"risk_adjusted_hours": 120}},
        "qualityReview": {"recommendations": []},
    }

    content = build_estimation_workbook(analysis)
    workbook = load_workbook(BytesIO(content))

    assert "Executive Summary" in workbook.sheetnames
    assert "Estimate Summary" in workbook.sheetnames
    assert "Detailed WBS" in workbook.sheetnames
    assert "Risk Register" in workbook.sheetnames

    sheet = workbook["Detailed WBS"]
    headers = [sheet.cell(row=4, column=index).value for index in range(1, 6)]
    assert headers == ["WBS Code", "Task Name", "Description", "Category", "Priority"]


def test_saved_estimation_payload_preserves_manual_planning_layout():
    analysis = {
        "scopeSummary": {"projectName": "Manual Estimate"},
        "moduleEstimates": [
            {
                "module": "Workspace UI",
                "hours": 20,
                "featureEstimates": [
                    {
                        "feature": "Original dashboard",
                        "hours": 20,
                        "subtasks": [
                            {"description": "Generated UI task", "fe": 8, "be": 2, "ai": 0, "qa": 2, "pm": 1},
                        ],
                    }
                ],
            }
        ],
    }
    payload = {
        "projectName": "Manual Estimate",
        "phases": [{"name": "Phase 9: Custom Manual Phase", "modules": ["Workspace UI"]}],
        "modules": [
            {
                "id": "module-1",
                "name": "Workspace UI",
                "phase": "Phase 9: Custom Manual Phase",
                "features": [
                    {
                        "id": "feature-1",
                        "feature": "Renamed dashboard",
                        "complexity": "Medium",
                        "hours": 0,
                        "storyPoints": 0,
                        "subtasks": [
                            {"description": "Only edited FE cell", "fe": 13, "be": 2, "ai": 0, "qa": 2, "pm": 1},
                        ],
                    }
                ],
            }
        ],
    }

    updated = apply_estimation_editor_payload(analysis, payload)
    editor_payload = build_estimation_editor_payload(updated)

    assert editor_payload["phases"][0]["name"] == "Phase 9: Custom Manual Phase"
    assert editor_payload["modules"][0]["features"][0]["feature"] == "Renamed dashboard"
    assert editor_payload["modules"][0]["features"][0]["subtasks"][0]["description"] == "Only edited FE cell"
    assert editor_payload["modules"][0]["features"][0]["hours"] == 18
    assert editor_payload["totals"]["hours"] == 18
