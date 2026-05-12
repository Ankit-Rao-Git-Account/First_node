from __future__ import annotations

from src.nlp import build_nlp_context, enrich_document_with_nlp


def test_enrich_document_with_nlp_extracts_candidate_requirements():
    document = {
        "source": "inline",
        "sourceType": ".txt",
        "title": "scope.txt",
        "raw": (
            "The platform must support SSO for enterprise users. "
            "Performance should stay under 2 seconds. "
            "It should be user-friendly and scalable."
        ),
        "lines": [],
    }

    enriched = enrich_document_with_nlp(document)

    assert enriched["nlp"]["used"] is True
    assert enriched["nlp"]["sentenceCount"] >= 3
    assert enriched["nlp"]["candidateRequirementCount"] >= 2
    assert any("sso" in item for item in enriched["nlp"]["domainSignals"])
    assert any("scalable" in item for item in enriched["nlp"]["ambiguitySignals"])
    assert any("support" in item for item in enriched["nlp"]["functionalSignals"])
    assert any("performance" in item for item in enriched["nlp"]["nonFunctionalSignals"])
    assert enriched["lines"]


def test_build_nlp_context_contains_summary_sections():
    document = enrich_document_with_nlp(
        {
            "source": "inline",
            "sourceType": ".txt",
            "title": "scope.txt",
            "raw": "The system must export estimate documents and support audit logging.",
            "lines": [],
        }
    )

    context = build_nlp_context(document)

    assert "NLP preprocessing summary" in context
    assert "Candidate requirement sentences" in context
    assert "Domain signals" in context
    assert "Functional signals" in context


def test_build_nlp_context_contains_document_structure_signals():
    document = enrich_document_with_nlp(
        {
            "source": "inline",
            "sourceType": ".md",
            "title": "scope.md",
            "raw": "# Project Scope\n- Enable SSO\n| Module | Feature |\n| Security | Audit logging |",
            "lines": [],
        }
    )

    context = build_nlp_context(document)

    assert "Document structure signals" in context
    assert "Section headings" in context
    assert "Table row examples" in context
