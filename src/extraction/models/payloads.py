from __future__ import annotations

from typing import Any

from ..classifiers.requirement_classifier import classify_requirement, infer_dependency_hints, requirement_type, to_module_name


def build_requirement_from_llm(item: dict[str, Any], index: int, source_title: str) -> dict[str, Any]:
    statement = str(item.get("statement", "")).strip()
    category = str(item.get("category", "")).strip().lower() or classify_requirement(statement)
    requirement_kind = str(item.get("type", "")).strip().lower() or requirement_type(statement)
    module = str(item.get("module", "")).strip() or to_module_name(category)
    dependency_hints = infer_dependency_hints(statement, module)
    return {
        "id": f"REQ-{index:03d}",
        "statement": statement,
        "type": requirement_kind,
        "category": category,
        "module": module,
        "source": source_title,
        "dependencyHints": dependency_hints,
    }


def normalize_llm_payload(payload: dict[str, Any], source_title: str) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    raw_requirements = payload.get("requirements", [])
    if not isinstance(raw_requirements, list):
        return [], {"error": "The 'requirements' field was not a list."}

    structured_requirements = []
    for index, item in enumerate(raw_requirements, start=1):
        if not isinstance(item, dict):
            continue
        statement = str(item.get("statement", "")).strip()
        if not statement:
            continue
        structured_requirements.append(build_requirement_from_llm(item, index, source_title))

    confidence = payload.get("confidenceScore")
    if isinstance(confidence, str) and confidence.isdigit():
        confidence = int(confidence)
    if not isinstance(confidence, int):
        confidence = None

    metadata = {
        "ambiguities": [str(item).strip() for item in payload.get("ambiguities", []) if str(item).strip()],
        "assumptions": [str(item).strip() for item in payload.get("assumptions", []) if str(item).strip()],
        "confidenceScore": confidence,
        "error": "",
    }
    return structured_requirements, metadata
