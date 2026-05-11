from __future__ import annotations

import re
from typing import Any

from ...core.config import resolve_model_name
from ..classifiers.requirement_classifier import classify_requirement, infer_dependency_hints, requirement_type, to_module_name
from ..models.llm_client import call_openai_requirement_extraction
from ..models.payloads import normalize_llm_payload


def clean_requirement_candidate(text: str) -> str:
    cleaned = " ".join(str(text or "").strip().split())
    cleaned = cleaned.strip(" -*:#\t")
    cleaned = re.sub(r"^(?:\d+[\.\)]\s*)", "", cleaned)
    return cleaned.strip()


def _looks_like_document_scaffold(text: str) -> bool:
    cleaned = clean_requirement_candidate(text)
    lower = cleaned.lower()
    if not cleaned:
        return True

    scaffold_phrases = (
        "what we need built",
        "the table below",
        "summary of each module",
        "the platform has three main parts",
        "there are five specific areas",
        "this needs to cover every department",
        "the following modules",
        "scope brief",
        "introduction",
        "overview",
        "background",
        "objective",
        "goals",
    )
    if any(phrase in lower for phrase in scaffold_phrases):
        return True
    if "###" in cleaned or cleaned.count(":") >= 2:
        return True
    if cleaned.endswith(":"):
        return True
    if len(cleaned.split()) <= 4 and cleaned == cleaned.title():
        return True
    if re.match(r"^[A-Z][A-Za-z /&-]{2,40}$", cleaned) and len(cleaned.split()) <= 6:
        return True
    if cleaned.count("•") >= 1 and len(cleaned.split()) > 12:
        return True
    return False


def is_actionable_requirement_line(text: str) -> bool:
    cleaned = clean_requirement_candidate(text)
    lower = cleaned.lower()
    if _looks_like_document_scaffold(cleaned):
        return False
    if len(re.findall(r"[a-z0-9]+", lower)) < 4:
        return False

    action_terms = (
        "must",
        "should",
        "shall",
        "able to",
        "support",
        "allow",
        "provide",
        "capture",
        "track",
        "manage",
        "generate",
        "process",
        "export",
        "import",
        "sync",
        "authenticate",
        "notify",
        "search",
        "filter",
        "report",
        "dashboard",
        "workflow",
        "approval",
        "integration",
        "api",
        "whatsapp",
        "multi-currency",
    )
    return any(term in lower for term in action_terms)


def extract_requirements(document: dict[str, Any]) -> list[dict[str, Any]]:
    requirements: list[dict[str, Any]] = []
    requirement_index = 1
    for line in document["lines"]:
        cleaned = clean_requirement_candidate(line)
        if not is_actionable_requirement_line(cleaned):
            continue
        category = classify_requirement(cleaned)
        requirements.append(
            {
                "id": f"REQ-{requirement_index:03d}",
                "statement": cleaned,
                "type": requirement_type(cleaned),
                "category": category,
                "module": to_module_name(category),
                "source": document["title"],
                "dependencyHints": infer_dependency_hints(cleaned, to_module_name(category)),
            }
        )
        requirement_index += 1
    return requirements


def extract_requirements_with_openai(
    document: dict[str, Any],
    llm_provider: str | None = None,
    llm_model: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    llm_payload, llm_error = call_openai_requirement_extraction(
        document,
        llm_provider=llm_provider,
        llm_model=llm_model,
    )
    if not llm_payload:
        raise RuntimeError(llm_error or "OpenAI extraction failed.")

    structured_requirements, normalized_metadata = normalize_llm_payload(llm_payload, document["title"])
    if not structured_requirements:
        raise RuntimeError(normalized_metadata.get("error") or "OpenAI returned no usable requirements.")

    metadata = {
        "provider": "openai",
        "used": True,
        "nlpUsed": bool(document.get("nlp")),
        "nlpSummary": document.get("nlp", {}),
        "ambiguities": normalized_metadata.get("ambiguities", []),
        "assumptions": normalized_metadata.get("assumptions", []),
        "confidenceScore": normalized_metadata.get("confidenceScore"),
        "model": resolve_model_name("extraction", llm_model),
        "error": "",
    }
    return structured_requirements, metadata
