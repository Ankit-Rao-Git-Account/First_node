from __future__ import annotations

from functools import lru_cache
import re
from typing import Any

import spacy
from spacy.language import Language
from spacy.matcher import PhraseMatcher


REQUIREMENT_CUES = [
    "must",
    "should",
    "need",
    "shall",
    "allow",
    "enable",
    "support",
    "provide",
    "recommend",
    "detect",
    "generate",
]

FUNCTIONAL_TERMS = [
    "support",
    "login",
    "dashboard",
    "upload",
    "export",
    "ingest",
    "extract",
    "classify",
    "generate",
    "approve",
    "review",
    "estimate",
]

NON_FUNCTIONAL_TERMS = [
    "security",
    "performance",
    "latency",
    "uptime",
    "availability",
    "compliance",
    "audit",
    "encryption",
    "response time",
]

DOMAIN_TERMS = [
    "api",
    "integration",
    "sso",
    "dashboard",
    "workflow",
    "authentication",
    "authorization",
    "timeline",
    "estimate",
    "resource planning",
    "report",
    "export",
    "jwt",
    "rbac",
    "password reset",
    "audit logging",
    "pdf",
    "docx",
    "email",
]

AMBIGUITY_TERMS = [
    "etc",
    "as needed",
    "future",
    "user-friendly",
    "fast",
    "scalable",
    "all",
    "maybe",
]


@lru_cache(maxsize=1)
def get_nlp() -> Language:
    nlp = spacy.blank("en")
    if "sentencizer" not in nlp.pipe_names:
        nlp.add_pipe("sentencizer")
    return nlp


@lru_cache(maxsize=1)
def _phrase_matcher() -> PhraseMatcher:
    nlp = get_nlp()
    matcher = PhraseMatcher(nlp.vocab, attr="LOWER")
    matcher.add("NON_FUNCTIONAL", [nlp.make_doc(term) for term in NON_FUNCTIONAL_TERMS])
    matcher.add("DOMAIN", [nlp.make_doc(term) for term in DOMAIN_TERMS])
    matcher.add("AMBIGUITY", [nlp.make_doc(term) for term in AMBIGUITY_TERMS])
    return matcher


def enrich_document_with_nlp(document: dict[str, Any]) -> dict[str, Any]:
    nlp = get_nlp()
    matcher = _phrase_matcher()
    raw_text = str(document.get("raw", "") or "")
    parsed = nlp(raw_text)

    sentences = [sent.text.strip() for sent in parsed.sents if sent.text.strip()]
    candidate_requirements: list[dict[str, Any]] = []
    ambiguity_findings: list[str] = []
    domain_hits: set[str] = set()
    functional_hits: set[str] = set()
    non_functional_hits: set[str] = set()
    sentence_signals: list[dict[str, Any]] = []

    for sentence in sentences:
        lower = sentence.lower()
        sentence_ambiguities = [term for term in AMBIGUITY_TERMS if term in lower]
        sentence_functional_hits = [term for term in FUNCTIONAL_TERMS if term in lower]
        sentence_non_functional_hits = [term for term in NON_FUNCTIONAL_TERMS if term in lower]

        if any(cue in lower for cue in REQUIREMENT_CUES):
            candidate_requirements.append(
                {
                    "statement": sentence,
                    "requirementTypeHint": "non-functional" if sentence_non_functional_hits else "functional",
                    "functionalSignals": sentence_functional_hits,
                    "nonFunctionalSignals": sentence_non_functional_hits,
                    "ambiguitySignals": sentence_ambiguities,
                }
            )

        if sentence_functional_hits:
            functional_hits.update(sentence_functional_hits)
        if sentence_non_functional_hits:
            non_functional_hits.update(sentence_non_functional_hits)
        if sentence_ambiguities:
            ambiguity_findings.extend(sentence_ambiguities)

        sentence_signals.append(
            {
                "sentence": sentence,
                "functionalSignals": sentence_functional_hits,
                "nonFunctionalSignals": sentence_non_functional_hits,
                "ambiguitySignals": sentence_ambiguities,
            }
        )

    for match_id, start, end in matcher(parsed):
        label = parsed.vocab.strings[match_id]
        text = parsed[start:end].text.strip()
        if label == "AMBIGUITY":
            ambiguity_findings.append(text)
        elif label == "DOMAIN":
            domain_hits.add(text.lower())
        elif label == "NON_FUNCTIONAL":
            non_functional_hits.add(text.lower())

    nlp_summary = {
        "sentenceCount": len(sentences),
        "candidateRequirementCount": len(candidate_requirements),
        "candidateRequirements": candidate_requirements,
        "sentenceSignals": sentence_signals,
        "ambiguitySignals": sorted(set(ambiguity_findings)),
        "domainSignals": sorted(domain_hits),
        "functionalSignals": sorted(functional_hits),
        "nonFunctionalSignals": sorted(non_functional_hits),
        "documentStructure": extract_document_structure(document),
        "used": True,
        "pipeline": "spacy-blank-en-sentencizer",
    }

    enriched = dict(document)
    enriched["nlp"] = nlp_summary
    enriched["lines"] = [item["statement"] for item in candidate_requirements] or document.get("lines", [])
    return enriched


def extract_document_structure(document: dict[str, Any]) -> dict[str, Any]:
    raw_text = str(document.get("raw", "") or "")
    lines = [line.rstrip() for line in raw_text.splitlines()]

    heading_lines = [
        line.strip()
        for line in lines
        if line.strip() and (line.lstrip().startswith("#") or re.match(r"^(section|chapter)\s+[a-z0-9ivx]+[:.-]?\s+", line.strip(), re.IGNORECASE))
    ]
    bullet_lines = [
        line.strip()
        for line in lines
        if re.match(r"^\s*([-*]|\d+[\.\)])\s+", line)
    ]
    table_lines = [
        line.strip()
        for line in lines
        if line.count("|") >= 2
    ]
    section_titles: list[str] = []
    for line in heading_lines:
        cleaned = re.sub(r"^#+\s*", "", line).strip()
        if cleaned:
            section_titles.append(cleaned)

    return {
        "headingCount": len(heading_lines),
        "bulletCount": len(bullet_lines),
        "tableRowCount": len(table_lines),
        "sectionTitles": section_titles[:12],
        "sampleHeadings": section_titles[:6],
        "sampleBullets": bullet_lines[:6],
        "sampleTableRows": table_lines[:4],
    }


def build_nlp_context(document: dict[str, Any]) -> str:
    nlp_summary = document.get("nlp", {})
    structure_summary = nlp_summary.get("documentStructure", {}) or {}
    candidate_lines = [f"- {item['statement']} ({item['requirementTypeHint']})" for item in nlp_summary.get("candidateRequirements", [])]
    ambiguity_lines = [f"- {item}" for item in nlp_summary.get("ambiguitySignals", [])]
    domain_lines = [f"- {item}" for item in nlp_summary.get("domainSignals", [])]
    functional_lines = [f"- {item}" for item in nlp_summary.get("functionalSignals", [])]
    non_functional_lines = [f"- {item}" for item in nlp_summary.get("nonFunctionalSignals", [])]

    sections = [
        "NLP preprocessing summary:",
        f"- Sentence count: {nlp_summary.get('sentenceCount', 0)}",
        f"- Candidate requirement count: {nlp_summary.get('candidateRequirementCount', 0)}",
    ]
    if structure_summary:
        sections.append("Document structure signals:")
        sections.append(f"- Heading count: {structure_summary.get('headingCount', 0)}")
        sections.append(f"- Bullet count: {structure_summary.get('bulletCount', 0)}")
        sections.append(f"- Table row count: {structure_summary.get('tableRowCount', 0)}")
        if structure_summary.get("sampleHeadings"):
            sections.append("Section headings:")
            sections.extend(f"- {item}" for item in structure_summary.get("sampleHeadings", [])[:6])
        if structure_summary.get("sampleTableRows"):
            sections.append("Table row examples:")
            sections.extend(f"- {item}" for item in structure_summary.get("sampleTableRows", [])[:4])
    if functional_lines:
        sections.append("Functional signals:")
        sections.extend(functional_lines[:12])
    if non_functional_lines:
        sections.append("Non-functional signals:")
        sections.extend(non_functional_lines[:12])
    if domain_lines:
        sections.append("Domain signals:")
        sections.extend(domain_lines)
    if candidate_lines:
        sections.append("Candidate requirement sentences:")
        sections.extend(candidate_lines[:12])
    if ambiguity_lines:
        sections.append("Ambiguity signals:")
        sections.extend(ambiguity_lines[:12])
    return "\n".join(sections)
