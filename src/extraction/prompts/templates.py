from __future__ import annotations

from ...nlp import build_nlp_context


def build_requirement_extraction_prompt(document: dict[str, object]) -> tuple[str, str]:
    raw_text = str(document.get("raw", "") or "")
    title = str(document.get("title", "input.txt") or "input.txt")
    nlp_context = build_nlp_context(document)
    system_prompt = (
        "You extract project requirements from unstructured discovery input. "
        "Return strict JSON only. "
        "Schema: {"
        '"requirements":[{"statement":"string","type":"functional|non-functional","category":"integrations|security|performance|ui|ai|reporting|core-platform","module":"string"}],'
        '"ambiguities":["string"],'
        '"assumptions":["string"],'
        '"confidenceScore": 0'
        "}."
        "Treat document structure as meaningful. Section headings indicate topic boundaries, bullet lists often contain scope items, "
        "and table rows may contain modules, features, integrations, or estimates. Prefer extracting requirements from headings, bullets, "
        "and structured rows before free-form narrative text."
    )
    user_prompt = (
        f"Title: {title}\n"
        "Extract the most important project requirements from the text below.\n"
        "Use concise statements, valid category values, and a confidence score from 0 to 100.\n"
        "Use the NLP preprocessing summary to stay grounded in requirement-like sentences.\n\n"
        f"{nlp_context}\n\n"
        f"{raw_text}"
    )
    return system_prompt, user_prompt
