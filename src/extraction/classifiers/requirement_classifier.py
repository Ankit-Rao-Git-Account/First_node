from __future__ import annotations

import re


FUNCTIONAL_SIGNALS = [
    "must",
    "should",
    "need",
    "allow",
    "enable",
    "support",
    "ingest",
    "extract",
    "generate",
    "estimate",
    "recommend",
    "detect",
    "convert",
    "export",
]

NON_FUNCTIONAL_SIGNALS = [
    "security",
    "performance",
    "latency",
    "availability",
    "audit",
    "compliance",
    "scalable",
    "uptime",
    "response time",
    "encryption",
]

MODULE_LABELS = {
    "integrations": "Integration Hub",
    "security": "Security & Access",
    "performance": "Performance & Reliability",
    "ui": "Workspace UI",
    "ai": "AI Analysis Engine",
    "reporting": "Reporting & Exports",
    "core-platform": "Core Platform",
}

DEPENDENCY_HINTS = {
    "Core Platform": [
        "core platform",
        "platform foundation",
        "shared workflow",
        "tenant setup",
        "base platform",
    ],
    "Security & Access": [
        "authentication",
        "authorization",
        "login",
        "sso",
        "role-based access",
        "access control",
        "audit",
        "permissions",
    ],
    "Integration Hub": [
        "integration",
        "api",
        "upload",
        "import",
        "ingestion",
        "external system",
    ],
    "Workspace UI": [
        "dashboard",
        "portal",
        "workspace",
        "screen",
        "view",
        "frontend",
    ],
    "Reporting & Exports": [
        "report",
        "analytics",
        "export",
        "reporting",
    ],
    "AI Analysis Engine": [
        "ai",
        "nlp",
        "classification",
        "extraction",
        "recommendation",
    ],
}

DEPENDENCY_TRIGGER_TERMS = [
    "depends on",
    "after",
    "once",
    "requires",
    "must use",
    "built on",
    "following",
    "before users can",
]


def has_phrase(text: str, phrase: str) -> bool:
    pattern = re.compile(rf"(^|[^a-z0-9]){re.escape(phrase.lower())}([^a-z0-9]|$)", re.IGNORECASE)
    return bool(pattern.search(text))


def has_any_phrase(text: str, phrases: list[str]) -> bool:
    return any(has_phrase(text, phrase) for phrase in phrases)


def classify_requirement(text: str) -> str:
    lower = text.lower()
    if has_any_phrase(lower, ["ai-assisted", "ai", "nlp", "extract", "classification", "classify", "confidence"]):
        return "ai"
    if has_any_phrase(lower, ["performance", "latency", "throughput", "uptime", "response time", "5 minutes"]):
        return "performance"
    if has_any_phrase(lower, ["security", "role-based", "audit", "authentication", "authorization", "access"]):
        return "security"
    if has_any_phrase(lower, ["ingest", "email", "transcript", "document", "url", "reference", "api", "integration"]):
        return "integrations"
    if has_any_phrase(lower, ["report", "analytics", "export", "estimate-ready"]):
        return "reporting"
    if has_any_phrase(lower, ["dashboard", "screen", "page", "form", "portal", "view", "workspace"]):
        return "ui"
    return "core-platform"


def requirement_type(text: str) -> str:
    lower = text.lower()
    if any(keyword in lower for keyword in NON_FUNCTIONAL_SIGNALS):
        return "non-functional"
    if any(keyword in lower for keyword in FUNCTIONAL_SIGNALS):
        return "functional"
    return "functional"


def to_module_name(category: str) -> str:
    return MODULE_LABELS.get(category, "Core Platform")


def infer_dependency_hints(text: str, module: str = "") -> dict[str, list[str]]:
    lower = text.lower()
    if not any(term in lower for term in DEPENDENCY_TRIGGER_TERMS):
        return {"modules": [], "phrases": []}

    matched_modules: list[str] = []
    for module_name, hints in DEPENDENCY_HINTS.items():
        if module and module_name == module:
            continue
        if any(has_phrase(lower, hint) for hint in hints):
            matched_modules.append(module_name)

    matched_phrases = [term for term in DEPENDENCY_TRIGGER_TERMS if term in lower]
    return {
        "modules": matched_modules,
        "phrases": matched_phrases,
    }
