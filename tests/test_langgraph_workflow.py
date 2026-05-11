from __future__ import annotations

import pytest

from src.worker.graph import run_graph


def _requirement(statement: str, requirement_id: str = "REQ-001") -> dict:
    return {
        "id": requirement_id,
        "statement": statement,
        "type": "functional",
        "category": "core-platform",
        "module": "Core Platform",
        "source": "test.txt",
    }


def _story(requirement_id: str = "REQ-001", story_id: str = "US-001") -> dict:
    return {
        "id": story_id,
        "requirementId": requirement_id,
        "title": "Example story",
        "category": "core-platform",
        "story": "As a team, I want a stable workflow so that delivery is predictable.",
        "acceptanceCriteria": [
            "The workflow supports review.",
            "The workflow supports estimation.",
        ],
    }


def test_vague_input_routes_to_discovery_review(monkeypatch):
    calls: list[str] = []

    def fake_read_supported_file(_path: str) -> dict:
        return {
            "source": "test",
            "sourceType": ".txt",
            "title": "test.txt",
            "raw": "Build a portal for users.",
            "lines": ["Build a portal for users."],
        }

    def fake_call_openai_json(system_prompt: str, *_args, **_kwargs):
        calls.append(system_prompt)
        prompt = system_prompt.lower()
        if "senior delivery triage analyst" in prompt:
            return {
                "score": 4,
                "summary": "The scope is too vague.",
                "missingCategories": ["authentication", "integrations"],
                "routingReason": "Missing major scoping details.",
            }, None
        if "senior business analyst" in prompt:
            return {
                "questions": [
                    {
                        "id": "q1",
                        "question": "What authentication mode is required?",
                        "type": "multiple_choice",
                        "options": ["Email/password", "Google SSO"],
                        "rationale": "Authentication impacts scope.",
                    }
                ]
            }, None
        raise AssertionError(f"Unexpected prompt: {system_prompt}")

    monkeypatch.setattr("src.worker.nodes.read_supported_file", fake_read_supported_file)
    monkeypatch.setattr("src.worker.nodes.call_openai_json", fake_call_openai_json)

    result = run_graph(
        {
            "project_id": 1,
            "job_id": 1,
            "storage_path": "dummy.txt",
            "llm_provider": "openai",
            "llm_model": "test-model",
        }
    )

    assert result["next_action"] == "awaiting_review"
    assert result["review_type"] == "discovery"
    assert result["workflow_status"] == "awaiting_discovery_answers"
    assert result["triage"]["llmClarityScore"] == 4
    assert result["triage_score"] >= 15
    assert result["triage_track"] in {"STANDARD TRACK", "DETAILED TRACK", "DEEP DISCOVERY TRACK"}
    assert result["review_payload"]["questions"][0]["id"] == "q1"
    assert "discoveryPlan" in result["review_payload"]
    assert "authentication" in result["missing_categories"]
    assert result["input_collection"]["projectId"] == "PRJ-00001"
    assert result["input_collection"]["version"] == "1.0"
    assert result["input_collection"]["validation"]["initial_scope_statement_captured"] is True


def test_triage_contradictions_force_discovery_review(monkeypatch):
    def fake_read_supported_file(_path: str) -> dict:
        return {
            "source": "test",
            "sourceType": ".txt",
            "title": "conflict-rfp.txt",
            "raw": "Page 2 says build an iOS app. Page 8 says web only.",
            "lines": ["Page 2 says build an iOS app.", "Page 8 says web only."],
        }

    def fake_call_openai_json(system_prompt: str, *_args, **_kwargs):
        prompt = system_prompt.lower()
        if "senior delivery triage analyst" in prompt:
            return {
                "score": 8,
                "summary": "Mostly complete, but conflicting channel requirements were found.",
                "missingCategories": [],
                "contradictions": [
                    {
                        "statementA": "We need an iOS app",
                        "statementB": "Web only",
                        "reason": "The requested delivery channels conflict.",
                    }
                ],
                "routingReason": "A contradiction must be clarified before extraction.",
            }, None
        if "senior business analyst" in prompt:
            return {
                "questions": [
                    {
                        "id": "q-conflict-1",
                        "question": "Should the first release include iOS, web, or both?",
                        "type": "multiple_choice",
                        "options": ["iOS only", "Web only", "Both"],
                        "rationale": "This resolves the conflicting platform direction.",
                    }
                ]
            }, None
        raise AssertionError(f"Unexpected prompt: {system_prompt}")

    monkeypatch.setattr("src.worker.nodes.read_supported_file", fake_read_supported_file)
    monkeypatch.setattr("src.worker.nodes.call_openai_json", fake_call_openai_json)

    result = run_graph(
        {
            "project_id": 1,
            "job_id": 11,
            "storage_path": "dummy.txt",
            "llm_provider": "openai",
            "llm_model": "test-model",
        }
    )

    assert result["review_type"] == "discovery"
    assert result["workflow_status"] == "awaiting_discovery_answers"
    assert result["contradictions"][0]["statementA"] == "We need an iOS app"
    assert result["triage"]["llmClarityScore"] == 8
    assert result["triage"]["recommended_track"] in {"STANDARD TRACK", "DETAILED TRACK", "DEEP DISCOVERY TRACK"}
    assert result["triage"]["risk_flags"]["red"] or result["triage"]["risk_flags"]["yellow"]
    assert "contradiction clarification" in result["missing_categories"]
    assert result["review_payload"]["contradictions"][0]["statementB"] == "Web only"


def test_nlp_triage_baseline_enriches_missing_categories(monkeypatch):
    def fake_read_supported_file(_path: str) -> dict:
        return {
            "source": "test",
            "sourceType": ".txt",
            "title": "test.txt",
            "raw": "Build a portal. It should be scalable and user-friendly.",
            "lines": ["Build a portal.", "It should be scalable and user-friendly."],
        }

    def fake_call_openai_json(system_prompt: str, *_args, **_kwargs):
        prompt = system_prompt.lower()
        if "senior delivery triage analyst" in prompt:
            return {
                "score": 6,
                "summary": "Moderately clear input.",
                "missingCategories": ["timeline"],
                "routingReason": "Some constraints are still missing.",
            }, None
        if "senior business analyst" in prompt:
            return {"questions": [{"id": "q1", "question": "What login method is needed?"}]}, None
        raise AssertionError(f"Unexpected prompt: {system_prompt}")

    monkeypatch.setattr("src.worker.nodes.read_supported_file", fake_read_supported_file)
    monkeypatch.setattr("src.worker.nodes.call_openai_json", fake_call_openai_json)

    result = run_graph(
        {
            "project_id": 1,
            "job_id": 10,
            "storage_path": "dummy.txt",
            "llm_provider": "openai",
            "llm_model": "test-model",
        }
    )

    assert result["triage"]["llmClarityScore"] == 6
    assert result["triage"]["complexity_score"]["total"] == result["triage_score"]
    assert "authentication" in result["missing_categories"]
    assert "scope clarification" in result["missing_categories"]
    assert result["review_type"] == "discovery"
    assert result["triage_track"] in {"STANDARD TRACK", "DETAILED TRACK", "DEEP DISCOVERY TRACK"}


def test_discovery_questions_are_dynamic_and_normalized(monkeypatch):
    def fake_read_supported_file(_path: str) -> dict:
        return {
            "source": "test",
            "sourceType": ".txt",
            "title": "test.txt",
            "raw": "Build a portal with unclear authentication, hosting, reporting, and integrations.",
            "lines": ["Build a portal with unclear authentication, hosting, reporting, and integrations."],
        }

    def fake_call_openai_json(system_prompt: str, *_args, **_kwargs):
        prompt = system_prompt.lower()
        if "senior delivery triage analyst" in prompt:
            return {
                "score": 3,
                "summary": "The scope is incomplete.",
                "missingCategories": ["authentication", "hosting", "reporting", "integrations"],
                "routingReason": "Major architectural inputs are missing.",
            }, None
        if "senior business analyst" in prompt:
            return {
                "questions": [
                    {"id": "q1", "question": "Do you need SSO or Email/Password?", "type": "multiple_choice", "options": ["SSO", "Email/Password"], "recommended_option": "SSO", "recommended_answer": "SSO", "rationale": "Auth impacts architecture."},
                    {"id": "q2", "question": "Will hosting be client-managed or vendor-managed?", "type": "multiple_choice", "options": ["Client-managed", "Vendor-managed"], "recommended_option": "Vendor-managed", "recommended_answer": "Vendor-managed", "rationale": "Hosting affects infrastructure."},
                    {"id": "q3", "question": "Do you need dashboards or exports?", "type": "multiple_choice", "options": ["Dashboards", "Exports", "Both"], "recommended_option": "Both", "recommended_answer": "Both", "rationale": "Reporting scope affects effort."},
                    {"id": "q4", "question": "Which integrations are mandatory for phase 1?", "type": "short_text", "options": [], "recommended_answer": "Assume standard REST API integrations for MVP.", "rationale": "Integrations affect delivery scope."},
                ]
            }, None
        raise AssertionError(f"Unexpected prompt: {system_prompt}")

    monkeypatch.setattr("src.worker.nodes.read_supported_file", fake_read_supported_file)
    monkeypatch.setattr("src.worker.nodes.call_openai_json", fake_call_openai_json)

    result = run_graph(
        {
            "project_id": 1,
            "job_id": 12,
            "storage_path": "dummy.txt",
            "llm_provider": "openai",
            "llm_model": "test-model",
        }
    )

    questions = result["review_payload"]["questions"]
    assert len(questions) == 4
    assert "discoveryPlan" in result["review_payload"]
    assert result["review_payload"]["triageTrack"] == result["triage_track"]
    assert result["review_payload"]["discoveryHoursAllocated"] == result["discovery_hours_allocated"]
    assert questions[0]["type"] == "multiple_choice"
    assert questions[0]["options"] == ["SSO", "Email/Password", "Other (please specify)", "Unsure"]
    assert questions[0]["recommended_option"] == "SSO"
    assert questions[0]["recommended_answer"] == "SSO"
    assert questions[3]["type"] == "short_text"
    assert questions[3]["recommended_answer"] == "Assume standard REST API integrations for MVP."
    assert all("question" in item and item["question"] for item in questions)


def test_discovery_timeout_uses_fallback_questions(monkeypatch):
    def fake_read_supported_file(_path: str) -> dict:
        return {
            "source": "test",
            "sourceType": ".txt",
            "title": "test.txt",
            "raw": "Build an enterprise portal with unclear hosting and authentication.",
            "lines": ["Build an enterprise portal with unclear hosting and authentication."],
        }

    def fake_call_openai_json(system_prompt: str, *_args, **_kwargs):
        prompt = system_prompt.lower()
        if "senior delivery triage analyst" in prompt:
            return {
                "score": 3,
                "summary": "The scope is incomplete.",
                "missingCategories": ["authentication", "hosting"],
                "routingReason": "Major architectural inputs are missing.",
            }, None
        if "senior business analyst" in prompt:
            return None, "OpenAI request failed: Request timed out."
        raise AssertionError(f"Unexpected prompt: {system_prompt}")

    monkeypatch.setattr("src.worker.nodes.read_supported_file", fake_read_supported_file)
    monkeypatch.setattr("src.worker.nodes.call_openai_json", fake_call_openai_json)

    result = run_graph(
        {
            "project_id": 1,
            "job_id": 13,
            "storage_path": "dummy.txt",
            "llm_provider": "openai",
            "llm_model": "test-model",
            "project_context": {
                "project_type": "enterprise",
                "project_current_status": "not_developed",
            },
        }
    )

    questions = result["review_payload"]["questions"]
    assert result["workflow_status"] == "awaiting_discovery_answers"
    assert questions
    assert result["llm_notes"]["discovery"]["fallback_used"] is True
    assert result["review_payload"]["discoveryPlan"]["project_context"]["project_type_label"] == "Enterprise"


def test_discovery_resume_flows_to_requirements_review(monkeypatch):
    def fake_call_openai_json(system_prompt: str, *_args, **_kwargs):
        prompt = system_prompt.lower()
        if "senior delivery triage analyst" in prompt:
            return {
                "score": 4,
                "summary": "The scope is too vague.",
                "missingCategories": ["authentication"],
                "routingReason": "Missing authentication details.",
            }, None
        raise AssertionError(f"Unexpected prompt: {system_prompt}")

    def fake_extract_requirements_with_openai(document: dict, **_kwargs):
        assert "Email/password with Google SSO later" in document["raw"]
        return (
            [_requirement("The platform must support email/password login.")],
            {
                "provider": "openai",
                "used": True,
                "ambiguities": [],
                "assumptions": [],
                "confidenceScore": 86,
                "model": "test-model",
                "error": "",
            },
        )

    monkeypatch.setattr("src.worker.nodes.call_openai_json", fake_call_openai_json)
    monkeypatch.setattr(
        "src.worker.nodes.extract_requirements_with_openai",
        fake_extract_requirements_with_openai,
    )

    result = run_graph(
        {
            "project_id": 1,
            "job_id": 2,
            "review_type": "discovery",
            "question_answers": [
                {
                    "id": "q1",
                    "question": "What authentication mode is required?",
                    "answer": "Email/password with Google SSO later",
                }
            ],
            "raw_document": {
                "source": "test",
                "sourceType": ".txt",
                "title": "test.txt",
                "raw": "Build a portal for users.",
                "lines": ["Build a portal for users."],
            },
            "combined_text": "Build a portal for users.",
            "llm_provider": "openai",
            "llm_model": "test-model",
        }
    )

    assert result["next_action"] == "awaiting_review"
    assert result["review_type"] == "requirements"
    assert result["workflow_status"] == "awaiting_requirements_approval"
    assert result["requirements"][0]["id"] == "REQ-001"
    assert "domainContext" in result["review_payload"]


def test_requirements_approval_resume_completes_workflow(monkeypatch):
    def fake_call_openai_json(system_prompt: str, *_args, **_kwargs):
        prompt = system_prompt.lower()
        if "principal technical architect" in prompt:
            return {
                "frontend": "Next.js",
                "backend": "FastAPI",
                "database": "PostgreSQL",
                "infrastructure": "Docker",
                "security": "JWT + RBAC",
                "integrations": "REST APIs",
                "justification": "Balanced delivery speed and maintainability.",
            }, None
        raise AssertionError(f"Unexpected prompt: {system_prompt}")

    monkeypatch.setattr("src.worker.nodes.call_openai_json", fake_call_openai_json)

    result = run_graph(
        {
            "project_id": 1,
            "job_id": 3,
            "review_type": "requirements",
            "review_payload": {
                "requirements": [_requirement("The platform must support email/password login.")],
                "userStories": [_story()],
            },
            "raw_document": {
                "source": "test",
                "sourceType": ".txt",
                "title": "test.txt",
                "raw": "Build a portal for users.",
                "lines": ["Build a portal for users."],
            },
            "triage_score": 8,
            "triage_track": "QUICK TRACK",
            "missing_categories": [],
            "llm_provider": "openai",
            "llm_model": "test-model",
            "llm_notes": {"extraction": {"ambiguities": [], "assumptions": []}},
        }
    )

    assert result["next_action"] == "completed"
    assert result["workflow_status"] == "completed"
    assert result["analysis"]["recommendedTechStack"]["backend"] == "FastAPI"
    assert result["analysis"]["scopeSummary"]["totalRequirements"] == 1
    assert result["analysis"]["historicalEstimateGuidance"]["estimateMethod"] in {"historical-guided", "rule-based"}
    assert "benchmarkMatches" in result["analysis"]
    assert result["analysis"]["graphState"]["workflowStatus"] == "completed"
    assert "riskAssessment" in result["analysis"]
    assert "risk_reserve" in result["analysis"]["riskAssessment"]
    assert "architecturePlan" in result["analysis"]
    assert len(result["analysis"]["architecturePlan"].get("adrs", [])) >= 5
    assert "detailedEstimation" in result["analysis"]
    assert "phases" in result["analysis"]["detailedEstimation"]
    assert "qualityReview" in result["analysis"]
    assert "review_status" in result["analysis"]["qualityReview"]
    assert "estimation_json" in result


def test_discovery_resume_rehydrates_missing_raw_document(monkeypatch):
    def fake_read_supported_file(_path: str) -> dict:
        return {
            "source": "test",
            "sourceType": ".txt",
            "title": "rehydrate.txt",
            "raw": "Build a portal for users.",
            "lines": ["Build a portal for users."],
        }

    def fake_enrich_document_with_nlp(document: dict) -> dict:
        enriched = dict(document)
        enriched["nlp"] = {"ambiguitySignals": [], "domainSignals": ["portal"]}
        return enriched

    monkeypatch.setattr("src.worker.nodes.read_supported_file", fake_read_supported_file)
    monkeypatch.setattr("src.worker.nodes.enrich_document_with_nlp", fake_enrich_document_with_nlp)
    monkeypatch.setattr("src.worker.nodes._invoke_extraction_llm", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("force fallback")))

    result = run_graph(
        {
            "project_id": 1,
            "job_id": 10,
            "review_type": "discovery",
            "question_answers": [
                {
                    "id": "q1",
                    "question": "What authentication mode is required?",
                    "answer": "Email and password",
                }
            ],
            "storage_path": "rehydrate.txt",
            "combined_text": "Build a portal for users.",
            "llm_provider": "openai",
            "llm_model": "test-model",
        }
    )

    assert result["workflow_status"] == "awaiting_requirements_approval"
    assert result["raw_document"]["title"] == "rehydrate.txt"
    assert "Discovery clarifications" in result["raw_document"]["raw"]


def test_fallback_extraction_tolerates_short_ambiguity_signals(monkeypatch):
    def fake_read_supported_file(_path: str) -> dict:
        return {
            "source": "test",
            "sourceType": ".txt",
            "title": "short-ambiguity.txt",
            "raw": "Build all modules for the platform.",
            "lines": ["Build all modules for the platform."],
        }

    def fake_enrich_document_with_nlp(document: dict) -> dict:
        enriched = dict(document)
        enriched["nlp"] = {
            "ambiguitySignals": ["all"],
            "domainSignals": ["platform"],
            "functionalSignals": [],
            "nonFunctionalSignals": [],
        }
        return enriched

    def fake_call_openai_json(system_prompt: str, *_args, **_kwargs):
        prompt = system_prompt.lower()
        if "senior delivery triage analyst" in prompt:
            return {
                "score": 8,
                "summary": "The scope is clear enough to extract.",
                "complexity_score": {"technical": 6, "business": 6, "project": 6, "total": 18},
                "recommended_track": "QUICK TRACK",
                "discovery_hours_allocated": 4,
                "estimation_confidence_target": "70-80%",
                "risk_flags": {"red": [], "yellow": []},
                "assigned_estimator": "Estimator_Analyst_1",
                "triage_notes": "Quick-track scope for extraction fallback test.",
                "missingCategories": [],
                "routingReason": "Proceed to extraction.",
            }, None
        raise AssertionError(f"Unexpected prompt: {system_prompt}")

    monkeypatch.setattr("src.worker.nodes.read_supported_file", fake_read_supported_file)
    monkeypatch.setattr("src.worker.nodes.enrich_document_with_nlp", fake_enrich_document_with_nlp)
    monkeypatch.setattr("src.worker.nodes.call_openai_json", fake_call_openai_json)
    monkeypatch.setattr("src.worker.nodes._invoke_extraction_llm", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("force fallback")))

    result = run_graph(
        {
            "project_id": 1,
            "job_id": 11,
            "storage_path": "short-ambiguity.txt",
            "llm_provider": "openai",
            "llm_model": "test-model",
        }
    )

    assert result["workflow_status"] == "awaiting_requirements_approval"
    constraints = result["review_payload"]["domainContext"]["constraints"]
    assert constraints == []


def test_extraction_expands_vague_feature_labels_into_analyst_ready_requirements(monkeypatch):
    def fake_read_supported_file(_path: str) -> dict:
        return {
            "source": "test",
            "sourceType": ".txt",
            "title": "vague-features.txt",
            "raw": "Need a dashboard, reporting, and integrations.",
            "lines": ["Need a dashboard, reporting, and integrations."],
        }

    def fake_enrich_document_with_nlp(document: dict) -> dict:
        enriched = dict(document)
        enriched["nlp"] = {
            "ambiguitySignals": [],
            "domainSignals": ["reporting", "integration"],
            "functionalSignals": ["dashboard"],
            "nonFunctionalSignals": [],
        }
        return enriched

    def fake_call_openai_json(system_prompt: str, *_args, **_kwargs):
        prompt = system_prompt.lower()
        if "senior delivery triage analyst" in prompt:
            return {
                "score": 8,
                "summary": "The scope is clear enough to extract.",
                "complexity_score": {"technical": 6, "business": 6, "project": 6, "total": 18},
                "recommended_track": "QUICK TRACK",
                "discovery_hours_allocated": 4,
                "estimation_confidence_target": "70-80%",
                "risk_flags": {"red": [], "yellow": []},
                "assigned_estimator": "Estimator_Analyst_1",
                "triage_notes": "Proceed to extraction.",
                "missingCategories": [],
                "routingReason": "Proceed to extraction.",
            }, None
        raise AssertionError(f"Unexpected prompt: {system_prompt}")

    monkeypatch.setattr("src.worker.nodes.read_supported_file", fake_read_supported_file)
    monkeypatch.setattr("src.worker.nodes.enrich_document_with_nlp", fake_enrich_document_with_nlp)
    monkeypatch.setattr("src.worker.nodes.call_openai_json", fake_call_openai_json)
    monkeypatch.setattr("src.worker.nodes._invoke_extraction_llm", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("force fallback")))

    result = run_graph(
        {
            "project_id": 1,
            "job_id": 13,
            "storage_path": "vague-features.txt",
            "llm_provider": "openai",
            "llm_model": "test-model",
        }
    )

    statements = [item["statement"] for item in result["review_payload"]["requirements"]]
    assert any("role-based dashboards and reports" in item for item in statements)
    assert any("validated integrations" in item for item in statements)
    assert all(item.startswith("The system must") for item in statements)


def test_fallback_extraction_filters_section_headers_and_scaffold_lines(monkeypatch):
    def fake_read_supported_file(_path: str) -> dict:
        return {
            "source": "test",
            "sourceType": ".txt",
            "title": "scaffold-heavy.txt",
            "raw": "\n".join(
                [
                    "What We Need Built",
                    "The table below gives a summary of each module and what it should do.",
                    "WhatsApp group monitoring for trade conversations",
                    "Multi-currency support including INR, USD, and BDT",
                ]
            ),
            "lines": [
                "What We Need Built",
                "The table below gives a summary of each module and what it should do.",
                "WhatsApp group monitoring for trade conversations",
                "Multi-currency support including INR, USD, and BDT",
            ],
        }

    def fake_enrich_document_with_nlp(document: dict) -> dict:
        enriched = dict(document)
        enriched["nlp"] = {
            "ambiguitySignals": [],
            "domainSignals": ["whatsapp", "currency"],
            "functionalSignals": ["monitoring", "support"],
            "nonFunctionalSignals": [],
        }
        return enriched

    def fake_call_openai_json(system_prompt: str, *_args, **_kwargs):
        prompt = system_prompt.lower()
        if "senior delivery triage analyst" in prompt:
            return {
                "score": 8,
                "summary": "The scope is clear enough to extract.",
                "complexity_score": {"technical": 6, "business": 6, "project": 6, "total": 18},
                "recommended_track": "QUICK TRACK",
                "discovery_hours_allocated": 4,
                "estimation_confidence_target": "70-80%",
                "risk_flags": {"red": [], "yellow": []},
                "assigned_estimator": "Estimator_Analyst_1",
                "triage_notes": "Proceed to extraction.",
                "missingCategories": [],
                "routingReason": "Proceed to extraction.",
            }, None
        raise AssertionError(f"Unexpected prompt: {system_prompt}")

    monkeypatch.setattr("src.worker.nodes.read_supported_file", fake_read_supported_file)
    monkeypatch.setattr("src.worker.nodes.enrich_document_with_nlp", fake_enrich_document_with_nlp)
    monkeypatch.setattr("src.worker.nodes.call_openai_json", fake_call_openai_json)
    monkeypatch.setattr("src.worker.nodes._invoke_extraction_llm", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("force fallback")))

    result = run_graph(
        {
            "project_id": 1,
            "job_id": 14,
            "storage_path": "scaffold-heavy.txt",
            "llm_provider": "openai",
            "llm_model": "test-model",
        }
    )

    statements = [item["statement"] for item in result["review_payload"]["requirements"]]
    assert all("what we need built" not in item.lower() for item in statements)
    assert all("table below gives a summary" not in item.lower() for item in statements)
    assert len(statements) >= 1


def test_triage_invalid_score_raises_runtime_error(monkeypatch):
    def fake_read_supported_file(_path: str) -> dict:
        return {
            "source": "test",
            "sourceType": ".txt",
            "title": "test.txt",
            "raw": "Build a portal for users.",
            "lines": ["Build a portal for users."],
        }

    def fake_call_openai_json(system_prompt: str, *_args, **_kwargs):
        prompt = system_prompt.lower()
        if "senior delivery triage analyst" in prompt:
            return {
                "score": "unclear",
                "summary": "The scope is too vague.",
                "missingCategories": ["authentication"],
                "routingReason": "Missing authentication details.",
            }, None
        raise AssertionError(f"Unexpected prompt: {system_prompt}")

    monkeypatch.setattr("src.worker.nodes.read_supported_file", fake_read_supported_file)
    monkeypatch.setattr("src.worker.nodes.call_openai_json", fake_call_openai_json)

    with pytest.raises(RuntimeError, match="invalid score"):
        run_graph(
            {
                "project_id": 1,
                "job_id": 9,
                "storage_path": "dummy.txt",
                "llm_provider": "openai",
                "llm_model": "test-model",
            }
        )
