from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from src.api.routes.projects import router as projects_router
from src.core.db import Base, get_db
from src.core.models import Project


def _build_client(tmp_path):
    database_path = tmp_path / "tech-stack-api.db"
    engine = create_engine(
        f"sqlite:///{database_path}",
        future=True,
        connect_args={"check_same_thread": False},
    )
    TestingSessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)
    Base.metadata.create_all(bind=engine)

    app = FastAPI()
    app.include_router(projects_router)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    return TestClient(app), TestingSessionLocal


def test_tech_stack_endpoint_recalculates_estimate(tmp_path):
    client, SessionLocal = _build_client(tmp_path)

    analysis = {
        "input": {"title": "test.txt", "source": "test", "sourceType": ".txt", "raw": "x", "lines": ["x"]},
        "inputCollection": {"projectId": "PRJ-00001", "version": "1.0", "projectInformation": {}},
        "requirements": [
            {
                "id": "REQ-001",
                "reqId": "FR-001",
                "title": "Login",
                "statement": "The platform must support login",
                "type": "functional",
                "category": "security",
                "module": "Security & Access",
                "estimatedHours": 12,
                "priority": "Must Have",
            }
        ],
        "userStories": [],
        "dependencyGraph": {"moduleExecutionLayers": [["Security & Access"]], "moduleEdges": []},
        "timeline": {"projectedDurationWeeks": 2, "dependencyLayers": [["Security & Access"]], "sprintPlan": []},
        "moduleEstimates": [
            {
                "module": "Security & Access",
                "categories": ["security"],
                "storyPoints": 2,
                "hours": 12,
                "personWeeks": 0.3,
                "featureEstimates": [
                    {
                        "feature": "Implement login",
                        "hours": 12,
                        "storyPoints": 2,
                        "notes": "auth",
                        "subtasks": [
                            {"description": "UI", "fe": 3, "be": 4, "ai": 0, "qa": 3, "pm": 2, "complexity": "Medium", "notes": ""},
                        ],
                    }
                ],
            }
        ],
        "riskAssessment": {"risk_adjusted_totals": {"base_total_hours": 12, "buffer_hours": 0, "risk_adjusted_hours": 12}},
        "llmNotes": {"extraction": {"ambiguities": [], "assumptions": []}, "triage": {}},
        "confidenceScore": 80,
    }
    # scopeSummary is expected by some exporters; provide minimal.
    analysis["scopeSummary"] = {
        "projectName": "test",
        "source": "test",
        "totalRequirements": 1,
        "totalUserStories": 0,
        "totalEstimatedHours": 12,
        "totalEstimatedPersonWeeks": 0.3,
        "projectedDurationWeeks": 2,
        "confidenceScore": 80,
    }

    with SessionLocal() as db:
        project = Project(name="Tech Stack Project", status="completed", workflow_status="completed", latest_payload_json=json.dumps(analysis))
        db.add(project)
        db.commit()
        db.refresh(project)
        project_id = project.id

    response = client.post(
        f"/api/projects/{project_id}/tech-stack",
        json={"selections": {"backend": [{"name": "Java/Spring", "proficiency": "New"}]}},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["saved"] is True
    assert "techStackImpact" in payload
    assert payload["techStackImpact"]["afterHours"] >= payload["techStackImpact"]["beforeHours"]
    assert "estimation" in payload
    assert payload["estimation"]["techStackSelection"]["backend"][0]["name"] == "Java/Spring"

