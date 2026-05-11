from __future__ import annotations

import copy
import re
from datetime import date, datetime, timedelta
from io import BytesIO
from typing import Any

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter


ROLE_COLUMNS = ["FE", "BE", "AI", "QA", "PM"]


MODULE_ROLE_SPLITS: dict[str, dict[str, float]] = {
    "Workspace UI": {"FE": 0.5, "BE": 0.2, "AI": 0.0, "QA": 0.18, "PM": 0.12},
    "Core Platform": {"FE": 0.1, "BE": 0.58, "AI": 0.0, "QA": 0.2, "PM": 0.12},
    "Integration Hub": {"FE": 0.08, "BE": 0.6, "AI": 0.0, "QA": 0.2, "PM": 0.12},
    "Security & Access": {"FE": 0.14, "BE": 0.54, "AI": 0.0, "QA": 0.2, "PM": 0.12},
    "Performance & Reliability": {"FE": 0.05, "BE": 0.58, "AI": 0.0, "QA": 0.25, "PM": 0.12},
    "Reporting & Exports": {"FE": 0.35, "BE": 0.32, "AI": 0.0, "QA": 0.21, "PM": 0.12},
    "AI Analysis Engine": {"FE": 0.08, "BE": 0.28, "AI": 0.32, "QA": 0.2, "PM": 0.12},
}

FEATURE_PATTERNS: list[tuple[re.Pattern[str], list[str], dict[str, float]]] = [
    (
        re.compile(r"(login|register|sign[\s-]?in|auth)", re.I),
        [
            "User sign-up and sign-in",
            "Login session and auto sign-out",
            "Password reset help",
        ],
        {"FE": 0.28, "BE": 0.45, "AI": 0.0, "QA": 0.15, "PM": 0.12},
    ),
    (
        re.compile(r"(role|rbac|permission|access control)", re.I),
        [
            "Role setup and access levels",
            "Who can do what in the system",
            "Track access changes",
        ],
        {"FE": 0.18, "BE": 0.5, "AI": 0.0, "QA": 0.2, "PM": 0.12},
    ),
    (
        re.compile(r"(mfa|otp|two[\s-]?factor|authenticator)", re.I),
        [
            "Extra login verification setup",
            "Backup code or email fallback",
            "Verification rules by user role",
        ],
        {"FE": 0.16, "BE": 0.52, "AI": 0.0, "QA": 0.2, "PM": 0.12},
    ),
    (
        re.compile(r"(upload|import|ingest|excel|csv|file)", re.I),
        [
            "File upload and format checks",
            "Read and organise the uploaded data",
            "Handle failed uploads and retries",
        ],
        {"FE": 0.1, "BE": 0.56, "AI": 0.0, "QA": 0.22, "PM": 0.12},
    ),
    (
        re.compile(r"(dashboard|workspace|portal|screen|ui|page)", re.I),
        [
            "Page layout and easy navigation",
            "Filters, actions, and user views",
            "Clear messages for empty or invalid input",
        ],
        {"FE": 0.56, "BE": 0.12, "AI": 0.0, "QA": 0.2, "PM": 0.12},
    ),
    (
        re.compile(r"(report|export|analytics|insight)", re.I),
        [
            "Report screen and filter options",
            "Download and export support",
            "Report access by user role",
        ],
        {"FE": 0.3, "BE": 0.26, "AI": 0.0, "QA": 0.22, "PM": 0.12},
    ),
    (
        re.compile(r"(api|integration|sync|connector|webhook)", re.I),
        [
            "Connect with the external system",
            "Match incoming data to our format",
            "Handle sync issues and alerts",
        ],
        {"FE": 0.08, "BE": 0.58, "AI": 0.0, "QA": 0.22, "PM": 0.12},
    ),
    (
        re.compile(r"(workflow|approval|queue|process)", re.I),
        [
            "Process steps and status updates",
            "Actions, reminders, and notifications",
            "Track history and key changes",
        ],
        {"FE": 0.22, "BE": 0.42, "AI": 0.0, "QA": 0.24, "PM": 0.12},
    ),
    (
        re.compile(r"(ai|llm|classification|extraction|prompt)", re.I),
        [
            "Set up the AI assistant behaviour",
            "Handle AI responses safely",
            "Confidence checks and manual review",
        ],
        {"FE": 0.08, "BE": 0.22, "AI": 0.38, "QA": 0.2, "PM": 0.12},
    ),
]

GENERIC_SUBTASKS = [
    "Main user flow setup",
    "Business rules and checks",
    "Error handling and uncommon cases",
]

BENCHMARK_ROLE_WEIGHTS: dict[str, dict[str, float]] = {
    "frontend engineer": {"FE": 0.18, "QA": 0.04},
    "ui/ux designer": {"FE": 0.14, "PM": 0.04},
    "backend engineer": {"BE": 0.16, "QA": 0.04},
    "qa engineer": {"QA": 0.22},
    "qa / test engineer": {"QA": 0.22},
    "test engineer": {"QA": 0.22},
    "project manager": {"PM": 0.2},
    "business analyst": {"PM": 0.12},
    "ai / nlp engineer": {"AI": 0.16, "QA": 0.04},
    "devops engineer": {"BE": 0.08, "QA": 0.05},
}


def _normalize_text(value: Any) -> str:
    return " ".join(str(value or "").strip().split())


def _tokenize_text(value: Any) -> set[str]:
    return {
        token
        for token in re.findall(r"[a-z0-9]+", _normalize_text(value).lower())
        if len(token) > 2
    }


def _normalize_module_name(value: Any) -> str:
    text = _normalize_text(value)
    canonical = {
        "security access": "Security & Access",
        "performance reliability": "Performance & Reliability",
        "reporting exports": "Reporting & Exports",
    }
    return canonical.get(text.lower(), text)


def _simplify_feature_name(value: Any) -> str:
    text = _normalize_text(value)
    if not text:
        return ""
    replacements = [
        r"^the platform must ",
        r"^the system must ",
        r"^users must be able to ",
        r"^the solution should ",
        r"^implement ",
        r"^build ",
        r"^provide ",
        r"^support ",
    ]
    lowered = text.lower()
    for pattern in replacements:
        lowered = re.sub(pattern, "", lowered, flags=re.I).strip()
    lowered = lowered.strip(".")
    if not lowered:
        lowered = text
    simplified = lowered[:1].upper() + lowered[1:]
    replacements = {
        "rbac": "role-based access",
        "mfa": "extra login verification",
        "api": "system connection",
        "jwt": "secure login session",
        "llm": "AI assistant",
        "ui": "screen experience",
    }
    for source, target in replacements.items():
        simplified = re.sub(rf"\b{source}\b", target, simplified, flags=re.I)
    return simplified


def _derive_phase_map(analysis: dict[str, Any]) -> dict[str, str]:
    phase_map: dict[str, str] = {}
    detailed_phases = _detailed_phase_names(analysis)
    if detailed_phases:
        core_phase = _phase_by_number(detailed_phases, 2) or detailed_phases[min(2, len(detailed_phases) - 1)]
        integration_phase = _phase_by_number(detailed_phases, 3) or core_phase
        foundation_phase = _phase_by_number(detailed_phases, 1) or detailed_phases[0]
        qa_phase = _phase_by_number(detailed_phases, 4) or integration_phase
        deploy_phase = _phase_by_number(detailed_phases, 5) or integration_phase
        support_phase = _phase_by_number(detailed_phases, 6) or deploy_phase
        for module in analysis.get("moduleEstimates", []) or []:
            module_name = _normalize_module_name(module.get("module", ""))
            if not module_name:
                continue
            lowered = module_name.lower()
            if re.search(r"(security|access|foundation|architecture|identity)", lowered):
                phase_map[module_name] = foundation_phase
            elif re.search(r"(integration|api|power bi|dataverse|pipeline|ingestion|sync|data flow)", lowered):
                phase_map[module_name] = integration_phase
            elif re.search(r"(test|qa|quality assurance|uat)", lowered):
                phase_map[module_name] = qa_phase
            elif re.search(r"(deploy|release|devops|environment)", lowered):
                phase_map[module_name] = deploy_phase
            elif re.search(r"(support|maintenance|monitoring|operations)", lowered):
                phase_map[module_name] = support_phase
            else:
                phase_map[module_name] = core_phase
        return phase_map

    dependency_graph = analysis.get("dependencyGraph", {}) or {}
    layers = dependency_graph.get("moduleExecutionLayers", []) or analysis.get("timeline", {}).get("dependencyLayers", []) or []
    for index, layer in enumerate(layers, start=1):
        for module_name in layer or []:
            normalized = _normalize_module_name(module_name)
            phase_map[normalized] = f"PHASE {index} - MVP"

    sprint_plan = analysis.get("timeline", {}).get("sprintPlan", []) or []
    for sprint in sprint_plan:
        sprint_label = f"PHASE {sprint.get('sprint')} - MVP"
        for item in sprint.get("plannedModules", []) or []:
            module_name = _normalize_module_name(item.get("module", ""))
            if module_name and module_name not in phase_map:
                phase_map[module_name] = sprint_label
    return phase_map


def _detailed_phase_names(analysis: dict[str, Any]) -> list[str]:
    phases = (analysis.get("detailedEstimation", {}) or {}).get("phases", []) or []
    names = [str(item.get("phase") or "").strip() for item in phases if isinstance(item, dict) and str(item.get("phase") or "").strip()]
    return sorted(dict.fromkeys(names), key=_phase_sort_key)


def _phase_by_number(phase_names: list[str], number: int) -> str:
    for phase in phase_names:
        match = re.search(r"phase\s+(\d+)", phase, flags=re.I)
        if match and int(match.group(1)) == number:
            return phase
    return ""


def _phase_sort_key(phase_name: str) -> tuple[int, str]:
    text = _normalize_text(phase_name)
    match = re.search(r"phase\s+(\d+)", text, flags=re.I)
    if match:
        return (int(match.group(1)), text.lower())
    sprint_match = re.search(r"sprint\s+(\d+)", text, flags=re.I)
    if sprint_match:
        return (int(sprint_match.group(1)), text.lower())
    return (9999, text.lower())


def _phase_banner_rows(phase_order: list[str], phase_modules: dict[str, list[str]]) -> dict[str, str]:
    banners: dict[str, str] = {}
    for phase in sorted(phase_order, key=_phase_sort_key):
        modules = phase_modules.get(phase, [])
        module_text = " | ".join(dict.fromkeys(modules)) if modules else "Planned feature delivery"
        banners[phase] = f"{phase}  |  {module_text}"
    return banners


def _module_sort_key(module: dict[str, Any]) -> tuple[int, str, str]:
    phase = _normalize_text(module.get("phase", ""))
    name = _normalize_module_name(module.get("name", ""))
    discovery_rank = 0 if name == "Discovery & Solution Design" else 1
    return (_phase_sort_key(phase)[0], discovery_rank, name.lower())


def _row_sort_key(row: dict[str, Any]) -> tuple[int, int, str, str, str]:
    phase = _normalize_text(row.get("Phase", ""))
    module_name = _normalize_module_name(row.get("Module", ""))
    feature_name = _normalize_text(row.get("Feature", ""))
    subtask = _normalize_text(row.get("Sub-task / Description", ""))
    discovery_rank = 0 if module_name == "Discovery & Solution Design" else 1
    return (_phase_sort_key(phase)[0], discovery_rank, module_name.lower(), feature_name.lower(), subtask.lower())


def _role_splits_for_module(module_name: str) -> dict[str, float]:
    return MODULE_ROLE_SPLITS.get(module_name, {"FE": 0.18, "BE": 0.45, "AI": 0.0, "QA": 0.25, "PM": 0.12})


def _normalize_weights(weights: dict[str, float]) -> dict[str, float]:
    total = sum(max(0.0, float(value)) for value in weights.values())
    if total <= 0:
        return {"FE": 0.18, "BE": 0.45, "AI": 0.0, "QA": 0.25, "PM": 0.12}
    return {
        column: max(0.0, float(weights.get(column, 0.0))) / total
        for column in ROLE_COLUMNS
    }


def _blend_weights(primary: dict[str, float], secondary: dict[str, float], primary_weight: float = 0.7) -> dict[str, float]:
    return _normalize_weights(
        {
            column: (primary.get(column, 0.0) * primary_weight) + (secondary.get(column, 0.0) * (1 - primary_weight))
            for column in ROLE_COLUMNS
        }
    )


def _allocate_column_hours(total_hours: float, weights: dict[str, float]) -> dict[str, int]:
    ordered = list(weights.items())
    allocations: dict[str, int] = {}
    assigned = 0
    rounded_total = max(1, round(total_hours)) if total_hours else 0
    for index, (column, weight) in enumerate(ordered):
        if index == len(ordered) - 1:
            value = max(0, rounded_total - assigned)
        else:
            value = max(0, round(total_hours * weight))
            assigned += value
        allocations[column] = value
    return allocations


def _split_across_subtasks(total_hours: float, count: int) -> list[int]:
    if count <= 0:
        return []
    rounded_total = max(1, round(total_hours)) if total_hours else count
    base = rounded_total // count
    remainder = rounded_total % count
    allocations = []
    for index in range(count):
        allocations.append(base + (1 if index < remainder else 0))
    return allocations


def _derive_complexity(hours: float) -> str:
    if hours >= 10:
        return "Hard"
    if hours >= 5:
        return "Medium"
    return "Low"


def _normalize_complexity(value: Any) -> str:
    text = _normalize_text(value).lower()
    mapping = {
        "l": "Low",
        "low": "Low",
        "m": "Medium",
        "medium": "Medium",
        "h": "Hard",
        "hard": "Hard",
        "high": "Hard",
    }
    return mapping.get(text, "Medium")


def _to_float_hours(value: Any) -> float:
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        for key in ("hours", "total_hours", "totalHours", "rawHours", "raw_hours", "value"):
            if key in value:
                return _to_float_hours(value.get(key))
        return 0.0
    text = str(value or "").strip()
    if not text:
        return 0.0
    try:
        return float(text)
    except ValueError:
        match = re.search(r"\d+(?:\.\d+)?", text)
        return float(match.group(0)) if match else 0.0


def _clamp(value: int, lower: int, upper: int) -> int:
    return max(lower, min(upper, value))


def _build_phase_one_foundation_rows(analysis: dict[str, Any]) -> list[dict[str, Any]]:
    requirements = analysis.get("requirements", []) or []
    module_estimates = analysis.get("moduleEstimates", []) or []
    ambiguity_signals = (
        analysis.get("llmNotes", {}).get("nlpSummary", {}).get("ambiguitySignals", [])
        or analysis.get("input", {}).get("nlp", {}).get("ambiguitySignals", [])
        or []
    )

    total_requirements = len(requirements)
    total_modules = len(module_estimates)
    integration_modules = sum(1 for item in module_estimates if _normalize_module_name(item.get("module", "")) == "Integration Hub")
    ai_modules = sum(1 for item in module_estimates if _normalize_module_name(item.get("module", "")) == "AI Analysis Engine")
    ui_modules = sum(1 for item in module_estimates if _normalize_module_name(item.get("module", "")) == "Workspace UI")
    security_modules = sum(1 for item in module_estimates if _normalize_module_name(item.get("module", "")) == "Security & Access")
    blocked_count = int(analysis.get("dependencyGraph", {}).get("blockedRequirementCount", 0) or 0)
    ambiguity_count = len(ambiguity_signals)

    discovery_fe = _clamp(1 + (ui_modules > 0) + (total_requirements // 8), 1, 5)
    discovery_be = _clamp(1 + (integration_modules > 0) + (security_modules > 0) + (ambiguity_count // 2), 1, 5)
    design_fe = _clamp(2 + ui_modules + max(0, total_modules - 2) // 2, 2, 7)
    design_be = _clamp(1 + integration_modules + security_modules, 1, 5)
    research_fe = _clamp(1 if ui_modules and total_modules > 3 else 0, 0, 2)
    research_be = _clamp(2 + integration_modules + security_modules + (blocked_count // 2), 2, 7)
    research_ai = _clamp(ai_modules + (1 if ai_modules and ambiguity_count else 0), 0, 4)

    discovery_qa = _clamp(1 + (ambiguity_count // 3), 1, 3)
    discovery_pm = _clamp(1 + (total_requirements // 10), 1, 3)
    design_qa = _clamp(1 + (ui_modules > 0), 1, 3)
    design_pm = _clamp(1 + (1 if total_modules > 2 else 0), 1, 3)
    research_qa = _clamp(1 + (1 if blocked_count else 0), 1, 3)
    research_pm = _clamp(1 + (1 if ambiguity_count or blocked_count else 0), 1, 3)

    discovery_hours = discovery_fe + discovery_be + discovery_qa + discovery_pm
    design_hours = design_fe + design_be + design_qa + design_pm
    research_hours = research_fe + research_be + research_ai + research_qa + research_pm

    return [
        {
            "Feature": "Discovery and requirement alignment",
            "Sub-task / Description": "Review the scope, confirm goals, and list open questions",
            "Complexity": _derive_complexity(discovery_hours),
            "FE": discovery_fe,
            "BE": discovery_be,
            "AI": 0,
            "QA": discovery_qa,
            "PM": discovery_pm,
            "Notes / Assumptions": "This step helps align the team before development starts",
        },
        {
            "Feature": "Solution design and user journey planning",
            "Sub-task / Description": "Outline key screens, user flow, and high-level solution approach",
            "Complexity": _derive_complexity(design_hours),
            "FE": design_fe,
            "BE": design_be,
            "AI": 0,
            "QA": design_qa,
            "PM": design_pm,
            "Notes / Assumptions": "Design direction may be refined once client feedback is received",
        },
        {
            "Feature": "Technical research and feasibility checks",
            "Sub-task / Description": "Validate integrations, data dependencies, and technical risks early",
            "Complexity": _derive_complexity(research_hours),
            "FE": research_fe,
            "BE": research_be,
            "AI": research_ai,
            "QA": research_qa,
            "PM": research_pm,
            "Notes / Assumptions": "This reduces rework during implementation",
        },
    ]


def _feature_profile(
    analysis: dict[str, Any],
    module_name: str,
    feature_name: str,
    notes: str,
) -> tuple[list[str], dict[str, float], dict[str, Any] | None]:
    source_text = f"{feature_name} {notes}".strip()
    benchmark_reference = _matching_benchmark_reference(analysis, module_name, feature_name, notes)
    for pattern, subtasks, weights in FEATURE_PATTERNS:
        if pattern.search(source_text):
            blended = _blend_weights(weights, _role_splits_for_module(module_name))
            blended = _apply_weight_adjustments(blended, _role_signal_adjustments(feature_name, notes))
            blended = _apply_weight_adjustments(blended, _benchmark_weight_adjustments(benchmark_reference))
            return _benchmark_subtasks(benchmark_reference) or subtasks, blended, benchmark_reference

    if module_name == "Workspace UI":
        subtasks = [
            "Page layout and navigation",
            "User actions and responses",
            "Validation and helpful messages",
        ]
    elif module_name == "Integration Hub":
        subtasks = [
            "Connection setup",
            "Move data into the right format",
            "Handle failures clearly",
        ]
    elif module_name == "Security & Access":
        subtasks = [
            "Access rule setup",
            "Admin controls",
            "Track important access changes",
        ]
    elif module_name == "AI Analysis Engine":
        subtasks = [
            "AI setup and instructions",
            "Process AI responses",
            "Confidence checks and fallback rules",
        ]
    else:
        subtasks = GENERIC_SUBTASKS

    blended = _role_splits_for_module(module_name)
    blended = _apply_weight_adjustments(blended, _role_signal_adjustments(feature_name, notes))
    blended = _apply_weight_adjustments(blended, _benchmark_weight_adjustments(benchmark_reference))
    return _benchmark_subtasks(benchmark_reference) or subtasks, blended, benchmark_reference


def _feature_context_phrase(feature_name: str, fallback: str) -> str:
    text = _normalize_text(feature_name)
    if not text:
        return fallback
    lowered = text.lower()
    stopwords = {
        "the", "and", "for", "with", "from", "into", "this", "that", "must", "should",
        "able", "provide", "support", "build", "implement", "create", "system", "platform",
    }
    keywords = [word for word in re.findall(r"[a-z0-9]+", lowered) if word not in stopwords]

    def _short_phrase(limit: int = 4) -> str:
        if not keywords:
            return fallback
        return " ".join(keywords[:limit])

    if re.search(r"(dashboard|report|portal|workspace|screen|page|form)", lowered):
        return _short_phrase()
    if re.search(r"(login|sign|auth|role|access|permission)", lowered):
        return _short_phrase()
    if re.search(r"(upload|import|export|sync|integration|file|data)", lowered):
        return _short_phrase()
    if re.search(r"(ai|assistant|classification|extraction|prompt)", lowered):
        return _short_phrase()
    words = text.split()
    if len(words) <= 5:
        return text.lower()
    return _short_phrase(3)


def _contextualize_subtasks(feature_name: str, subtasks: list[str]) -> list[str]:
    context = _feature_context_phrase(feature_name, "this feature")
    contextualized: list[str] = []
    for item in subtasks:
        lowered = item.lower()
        if lowered == "page layout and navigation":
            contextualized.append(f"{context.capitalize()} layout and navigation")
        elif lowered == "user actions and responses":
            contextualized.append(f"{context.capitalize()} actions and responses")
        elif lowered == "validation and helpful messages":
            contextualized.append(f"{context.capitalize()} validation and messages")
        elif lowered == "filters, actions, and user views":
            contextualized.append(f"{context.capitalize()} filters and user views")
        elif lowered == "clear messages for empty or invalid input":
            contextualized.append(f"Clear messages for {context}")
        elif lowered == "clear messages for this feature":
            contextualized.append(f"Clear messages for {context}")
        elif lowered == "report screen and filter options":
            contextualized.append(f"{context.capitalize()} view and filter options")
        elif lowered == "download and export support":
            contextualized.append(f"{context.capitalize()} download and export support")
        elif lowered == "report access by user role":
            contextualized.append(f"{context.capitalize()} access by user role")
        elif lowered == "connect with the external system":
            contextualized.append(f"Connect {context} with the external system")
        elif lowered == "match incoming data to our format":
            contextualized.append(f"Match {context} data to our format")
        elif lowered == "handle sync issues and alerts":
            contextualized.append(f"Handle {context} issues and alerts")
        elif lowered == "connection setup":
            contextualized.append(f"{context.capitalize()} connection setup")
        elif lowered == "move data into the right format":
            contextualized.append(f"Move {context} data into the right format")
        elif lowered == "handle failures clearly":
            contextualized.append(f"Handle {context} failures clearly")
        elif lowered == "process steps and status updates":
            contextualized.append(f"{context.capitalize()} steps and status updates")
        elif lowered == "actions, reminders, and notifications":
            contextualized.append(f"{context.capitalize()} actions, reminders, and notifications")
        elif lowered == "track history and key changes":
            contextualized.append(f"Track {context} history and key changes")
        elif lowered == "main user flow setup":
            contextualized.append(f"{context.capitalize()} user flow setup")
        elif lowered == "business rules and checks":
            contextualized.append(f"{context.capitalize()} business rules and checks")
        elif lowered == "error handling and uncommon cases":
            contextualized.append(f"{context.capitalize()} error handling and edge cases")
        elif lowered == "access rule setup":
            contextualized.append(f"{context.capitalize()} access rule setup")
        elif lowered == "admin controls":
            contextualized.append(f"{context.capitalize()} admin controls")
        elif lowered == "track important access changes":
            contextualized.append(f"Track important {context} access changes")
        elif lowered == "ai setup and instructions":
            contextualized.append(f"{context.capitalize()} AI setup and instructions")
        elif lowered == "process ai responses":
            contextualized.append(f"Process {context} AI responses")
        elif lowered == "handle ai responses safely":
            contextualized.append(f"Handle {context} AI responses safely")
        elif lowered == "confidence checks and manual review":
            contextualized.append(f"{context.capitalize()} confidence checks and manual review")
        elif lowered == "confidence checks and fallback rules":
            contextualized.append(f"{context.capitalize()} confidence checks and fallback rules")
        else:
            contextualized.append(item)
    return contextualized


def _feature_notes(note: str, depends_on: str) -> str:
    cleaned_note = note
    replacements = {
        "integration connector": "Needs connection details from the client",
        "ui experience": "User experience details may be refined during design",
        "security": "Security rules may need client approval",
        "integrations": "External system details may affect final effort",
    }
    cleaned_note = replacements.get(cleaned_note.lower(), cleaned_note)
    parts = [part for part in [cleaned_note, f"Starts after: {depends_on}" if depends_on else ""] if part]
    return " | ".join(parts)


def _score_text_overlap(left: str, right: str) -> float:
    left_tokens = _tokenize_text(left)
    right_tokens = _tokenize_text(right)
    if not left_tokens or not right_tokens:
        return 0.0
    return len(left_tokens & right_tokens) / max(len(left_tokens), len(right_tokens))


def _matching_benchmark_reference(
    analysis: dict[str, Any],
    module_name: str,
    feature_name: str,
    notes: str,
) -> dict[str, Any] | None:
    historical_guidance = analysis.get("historicalEstimateGuidance", {}) or {}
    references = historical_guidance.get("featureBenchmarkReferences", []) or []
    best_match: dict[str, Any] | None = None
    best_score = 0.0
    query_text = f"{feature_name} {notes}".strip()
    for reference in references:
        if not isinstance(reference, dict):
            continue
        reference_feature = _normalize_text(reference.get("feature", ""))
        if not reference_feature:
            continue
        score = _score_text_overlap(query_text, reference_feature)
        reference_module = _normalize_module_name(reference.get("module", ""))
        if reference_module and reference_module == module_name:
            score += 0.2
        if score > best_score:
            best_score = score
            best_match = reference
    return best_match if best_match and best_score >= 0.25 else None


def _role_signal_adjustments(feature_name: str, notes: str) -> dict[str, float]:
    source_text = f"{feature_name} {notes}".lower()
    adjustments = {column: 0.0 for column in ROLE_COLUMNS}
    if re.search(r"(security|permission|audit|compliance|validation|approval)", source_text):
        adjustments["QA"] += 0.08
    if re.search(r"(integration|sync|upload|import|migration|data)", source_text):
        adjustments["QA"] += 0.05
        adjustments["PM"] += 0.03
    if re.search(r"(dashboard|screen|portal|ui|page|form|journey)", source_text):
        adjustments["FE"] += 0.06
    if re.search(r"(ai|assistant|classification|prompt|extraction)", source_text):
        adjustments["AI"] += 0.08
        adjustments["QA"] += 0.04
    if re.search(r"(workflow|approval|stakeholder|review|rollout)", source_text):
        adjustments["PM"] += 0.08
    return adjustments


def _apply_weight_adjustments(base: dict[str, float], adjustments: dict[str, float]) -> dict[str, float]:
    combined = {
        column: float(base.get(column, 0.0)) + float(adjustments.get(column, 0.0))
        for column in ROLE_COLUMNS
    }
    return _normalize_weights(combined)


def _benchmark_weight_adjustments(reference: dict[str, Any] | None) -> dict[str, float]:
    adjustments = {column: 0.0 for column in ROLE_COLUMNS}
    if not reference:
        return adjustments
    role_text = _normalize_text(reference.get("role", "")).lower()
    for role_name, role_adjustments in BENCHMARK_ROLE_WEIGHTS.items():
        if role_name in role_text:
            for column, value in role_adjustments.items():
                adjustments[column] += value
    reference_hours = float(reference.get("referenceHours") or 0)
    if reference_hours >= 24:
        adjustments["QA"] += 0.04
    if reference_hours >= 40:
        adjustments["PM"] += 0.04
    if _normalize_text(reference.get("phase", "")):
        adjustments["PM"] += 0.03
    return adjustments


def _benchmark_subtasks(reference: dict[str, Any] | None) -> list[str]:
    if not reference:
        return []
    feature_text = _normalize_text(reference.get("feature", ""))
    if not feature_text:
        return []
    if re.search(r"(report|export|insight)", feature_text, flags=re.I):
        return [
            "Choose the report view and filters",
            "Prepare the output and download flow",
            "Check shared access and final numbers",
        ]
    if re.search(r"(upload|import|excel|csv|file)", feature_text, flags=re.I):
        return [
            "Receive the file and check the format",
            "Move the data into the expected structure",
            "Review failed rows and retry handling",
        ]
    if re.search(r"(login|auth|permission|access|role)", feature_text, flags=re.I):
        return [
            "Set up sign-in or access rules",
            "Apply access checks across the workflow",
            "Review audit trail and support cases",
        ]
    if re.search(r"(dashboard|portal|screen|workspace)", feature_text, flags=re.I):
        return [
            "Lay out the main page and navigation",
            "Show the right actions and user states",
            "Review helpful messages and edge cases",
        ]
    return []


def _parse_dependency_note(note: str) -> str:
    cleaned = _normalize_text(note)
    if not cleaned:
        return ""
    match = re.search(r"(starts after|depends on):\s*(.+)$", cleaned, flags=re.I)
    if match:
        return _normalize_text(match.group(2))
    return ""


def _phase_effort_hours(analysis: dict[str, Any], phase_name: str) -> int:
    for item in (analysis.get("detailedEstimation", {}) or {}).get("phases", []) or []:
        if str(item.get("phase") or "").strip() != phase_name:
            continue
        effort_days = int(item.get("effort_days") or 0)
        if effort_days:
            return effort_days * 8
    return 0


def _phase_service_rows(analysis: dict[str, Any], phase_name: str) -> list[dict[str, Any]]:
    """
    Add phase-level planning work so the Studio and XLSX schedule share the same
    multi-phase backbone, even when no product module naturally lives in a phase.
    """

    total_hours = _phase_effort_hours(analysis, phase_name)
    if total_hours <= 0:
        return []

    phase_number = _phase_sort_key(phase_name)[0]
    phase_profiles: dict[int, dict[str, Any]] = {
        0: {
            "module": "Project Setup & Environment",
            "feature": "Project setup, access, and environment readiness",
            "tasks": [
                ("Confirm environments, tenant access, repositories, and delivery workflow", {"PM": 0.45, "BE": 0.35, "QA": 0.10, "FE": 0.10}),
                ("Configure development, test, and deployment foundations with secrets and permissions", {"BE": 0.55, "PM": 0.20, "QA": 0.15, "FE": 0.10}),
                ("Create kickoff checklist, baseline delivery plan, and initial risk register", {"PM": 0.70, "BE": 0.15, "QA": 0.15}),
            ],
        },
        1: {
            "module": "Foundation & Solution Design",
            "feature": "Architecture, UX flow, and implementation blueprint",
            "tasks": [
                ("Finalize solution architecture, data flow, security model, and integration decisions", {"BE": 0.45, "PM": 0.25, "QA": 0.15, "FE": 0.15}),
                ("Define user journeys, screen map, acceptance criteria, and feature sequencing", {"FE": 0.45, "PM": 0.35, "QA": 0.10, "BE": 0.10}),
                ("Prepare technical backlog with dependencies, estimates, and delivery checkpoints", {"PM": 0.50, "BE": 0.25, "QA": 0.15, "FE": 0.10}),
            ],
        },
        3: {
            "module": "Integration & Data Flow",
            "feature": "Integration hardening, data handoff, and end-to-end flow validation",
            "tasks": [
                ("Validate source-to-target data contracts, field mappings, auth scopes, and retry behavior", {"BE": 0.55, "QA": 0.25, "PM": 0.10, "FE": 0.10}),
                ("Connect feature modules across APIs, queues, storage, notifications, and downstream consumers", {"BE": 0.60, "QA": 0.20, "FE": 0.10, "PM": 0.10}),
                ("Run end-to-end integration checks for happy paths, failures, deduplication, and observability", {"QA": 0.45, "BE": 0.40, "PM": 0.10, "FE": 0.05}),
            ],
        },
        4: {
            "module": "Testing & QA",
            "feature": "System testing, UAT readiness, and regression coverage",
            "tasks": [
                ("Build and execute functional test cases for all approved feature workflows", {"QA": 0.70, "BE": 0.15, "FE": 0.15}),
                ("Validate integrations, data quality, permissions, failure handling, and audit traces", {"QA": 0.55, "BE": 0.35, "PM": 0.10}),
                ("Coordinate UAT fixes, regression pass, release readiness, and sign-off evidence", {"QA": 0.45, "PM": 0.35, "BE": 0.15, "FE": 0.05}),
            ],
        },
        5: {
            "module": "Deployment & Release",
            "feature": "Production deployment and go-live readiness",
            "tasks": [
                ("Prepare production configuration, secrets, environment variables, and deployment runbook", {"BE": 0.55, "PM": 0.20, "QA": 0.15, "FE": 0.10}),
                ("Execute release checklist, smoke tests, rollback plan, and stakeholder communication", {"QA": 0.35, "PM": 0.35, "BE": 0.25, "FE": 0.05}),
                ("Monitor go-live, resolve launch blockers, and document operational handover", {"BE": 0.40, "PM": 0.30, "QA": 0.20, "FE": 0.10}),
            ],
        },
        6: {
            "module": "Post-Launch Support",
            "feature": "Hypercare, stabilization, and handover support",
            "tasks": [
                ("Monitor production behavior, triage incidents, and resolve priority defects", {"BE": 0.45, "QA": 0.30, "PM": 0.15, "FE": 0.10}),
                ("Support users with training, issue reproduction, and operational guidance", {"PM": 0.45, "QA": 0.25, "FE": 0.20, "BE": 0.10}),
                ("Finalize documentation, maintenance plan, and backlog for next-phase enhancements", {"PM": 0.55, "BE": 0.20, "QA": 0.15, "FE": 0.10}),
            ],
        },
    }
    profile = phase_profiles.get(phase_number)
    if not profile:
        return []

    task_hours = _split_across_subtasks(total_hours, len(profile["tasks"]))
    rows: list[dict[str, Any]] = []
    for index, (description, weights) in enumerate(profile["tasks"]):
        allocations = _allocate_column_hours(task_hours[index], _normalize_weights(weights))
        rows.append(
            {
                "Phase": phase_name,
                "Module": profile["module"],
                "Feature": profile["feature"],
                "Sub-task / Description": description,
                "Complexity": _derive_complexity(task_hours[index]),
                "FE": allocations.get("FE", 0),
                "BE": allocations.get("BE", 0),
                "AI": allocations.get("AI", 0),
                "QA": allocations.get("QA", 0),
                "PM": allocations.get("PM", 0),
                "Notes / Assumptions": f"Aligned to {phase_name} schedule effort." if index == 0 else "",
            }
        )
    return rows


def _subtask_rows(analysis: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str], dict[str, list[str]]]:
    phase_map = _derive_phase_map(analysis)
    rows: list[dict[str, Any]] = []
    detailed_phase_order = _detailed_phase_names(analysis)
    phase_order: list[str] = detailed_phase_order[:] if detailed_phase_order else ["PHASE 1 - MVP"]
    phase_modules: dict[str, list[str]] = {phase: [] for phase in phase_order}
    dependency_edges = analysis.get("dependencyGraph", {}).get("moduleEdges", []) or []

    # Prefer authored subtasks from the analysis payload over any exporter-generated templates.
    # The "featureCatalog" is produced upstream (Extraction) and contains concrete WBS-style tasks.
    feature_catalog = (
        analysis.get("featureCatalog")
        or analysis.get("feature_catalog")
        or analysis.get("approved_feature_catalog")
        or []
    )

    def _norm_key(value: Any) -> str:
        return " ".join(_normalize_text(value).lower().split())

    def _catalog_feature_key(item: dict[str, Any]) -> tuple[str, str]:
        mod = _normalize_module_name(item.get("module") or item.get("module_name") or item.get("moduleName") or "")
        feat = _simplify_feature_name(item.get("feature_name") or item.get("featureName") or item.get("feature") or "")
        return _norm_key(mod), _norm_key(feat)

    catalog_index: dict[tuple[str, str], list[dict[str, Any]]] = {}
    catalog_fallback: list[tuple[str, str, list[dict[str, Any]]]] = []
    for item in feature_catalog or []:
        if not isinstance(item, dict):
            continue
        mod_key, feat_key = _catalog_feature_key(item)
        if not feat_key:
            continue
        tasks = (
            item.get("technical_sub_tasks")
            or item.get("technicalSubTasks")
            or item.get("technical_subtasks")
            or []
        )
        if not isinstance(tasks, list) or not tasks:
            continue
        catalog_index[(mod_key, feat_key)] = [t for t in tasks if isinstance(t, dict)]
        catalog_fallback.append((mod_key, feat_key, catalog_index[(mod_key, feat_key)]))

    def _find_catalog_tasks(module_name: str, feature_name: str) -> list[dict[str, Any]]:
        mod_key = _norm_key(_normalize_module_name(module_name))
        feat_key = _norm_key(_simplify_feature_name(feature_name))
        if not feat_key:
            return []

        direct = catalog_index.get((mod_key, feat_key))
        if direct:
            return direct

        # Best-effort fallback: match by token overlap within same module first, then globally.
        feat_tokens = _tokenize_text(feat_key)
        best: list[dict[str, Any]] = []
        best_score = 0
        for cand_mod, cand_feat, cand_tasks in catalog_fallback:
            if cand_mod != mod_key:
                continue
            score = len(feat_tokens & _tokenize_text(cand_feat))
            if score > best_score:
                best_score = score
                best = cand_tasks
        if best_score >= 2:
            return best

        for cand_mod, cand_feat, cand_tasks in catalog_fallback:
            score = len(feat_tokens & _tokenize_text(cand_feat))
            if score > best_score:
                best_score = score
                best = cand_tasks
        return best if best_score >= 2 else []

    if detailed_phase_order:
        for phase in detailed_phase_order:
            service_rows = _phase_service_rows(analysis, phase)
            if not service_rows:
                continue
            module_name = str(service_rows[0].get("Module") or "").strip()
            if module_name:
                phase_modules.setdefault(phase, []).append(module_name)
            rows.extend(service_rows)
    else:
        phase_modules.setdefault("PHASE 1 - MVP", []).append("Discovery & Solution Design")
        for index, foundation_row in enumerate(_build_phase_one_foundation_rows(analysis)):
            rows.append(
                {
                    "Phase": "PHASE 1 - MVP",
                    "Module": "Discovery & Solution Design",
                    **foundation_row,
                }
            )

    for module in analysis.get("moduleEstimates", []) or []:
        module_name = _normalize_module_name(module.get("module", ""))
        feature_estimates = module.get("featureEstimates", []) or []
        phase = phase_map.get(module_name, "PHASE 1 - MVP")
        if phase not in phase_order:
            phase_order.append(phase)
        phase_modules.setdefault(phase, []).append(module_name)

        depends_on = ", ".join(
            _normalize_module_name(edge.get("from", ""))
            for edge in dependency_edges
            if _normalize_module_name(edge.get("to", "")) == module_name and _normalize_module_name(edge.get("from", ""))
        )

        if not feature_estimates:
            feature_estimates = [
                {
                    "feature": module_name,
                    "hours": module.get("hours"),
                    "personWeeks": module.get("personWeeks"),
                    "notes": ", ".join(module.get("categories", []) or []),
                }
            ]

        for feature in feature_estimates:
            feature_name = _simplify_feature_name(feature.get("feature", ""))
            if not feature_name:
                continue
            total_hours = _to_float_hours(feature.get("hours") or feature.get("rawHours") or feature.get("raw_hours") or 0)
            notes = _normalize_text(feature.get("notes", ""))
            saved_subtasks = (
                feature.get("subtasks")
                or feature.get("technical_sub_tasks")
                or feature.get("technicalSubTasks")
                or []
            )
            if not isinstance(saved_subtasks, list):
                saved_subtasks = []

            if saved_subtasks:
                for index, subtask in enumerate(saved_subtasks):
                    rows.append(
                        {
                            "Phase": phase,
                            "Module": module_name,
                            "Feature": feature_name,
                            "Sub-task / Description": _normalize_text(subtask.get("description", "")),
                            "Complexity": _normalize_complexity(subtask.get("complexity", "")) or _derive_complexity(
                                int(subtask.get("fe") or 0)
                                + int(subtask.get("be") or 0)
                                + int(subtask.get("ai") or 0)
                                + int(subtask.get("qa") or 0)
                                + int(subtask.get("pm") or 0)
                            ),
                            "FE": int(subtask.get("fe") or 0),
                            "BE": int(subtask.get("be") or 0),
                            "AI": int(subtask.get("ai") or 0),
                            "QA": int(subtask.get("qa") or 0),
                            "PM": int(subtask.get("pm") or 0),
                            "Notes / Assumptions": _normalize_text(subtask.get("notes", "")) if index == 0 else "",
                        }
                    )
                continue

            # No saved subtasks on the estimate payload. Prefer upstream "featureCatalog" tasks.
            catalog_tasks = _find_catalog_tasks(module_name, feature_name)
            catalog_tasks = catalog_tasks[:10] if catalog_tasks else []

            # If we still don't have tasks, emit a single row instead of guessing (keeps exporter deterministic).
            if not catalog_tasks:
                effort_columns = _allocate_column_hours(total_hours, _role_splits_for_module(module_name))
                rows.append(
                    {
                        "Phase": phase,
                        "Module": module_name,
                        "Feature": feature_name,
                        "Sub-task / Description": feature_name,
                        "Complexity": _derive_complexity(total_hours),
                        "FE": effort_columns.get("FE", 0),
                        "BE": effort_columns.get("BE", 0),
                        "AI": effort_columns.get("AI", 0),
                        "QA": effort_columns.get("QA", 0),
                        "PM": effort_columns.get("PM", 0),
                        "Notes / Assumptions": _feature_notes(notes, depends_on),
                    }
                )
                continue

            # Split hours across catalog tasks and allocate role hours using module role splits.
            subtask_hours = _split_across_subtasks(total_hours, len(catalog_tasks))
            feature_weights = _role_splits_for_module(module_name)

            for index, subtask in enumerate(catalog_tasks):
                desc = _normalize_text(subtask.get("description") or "")
                if not desc:
                    continue
                subtask_total = subtask_hours[index] if index < len(subtask_hours) else 0
                effort_columns = _allocate_column_hours(subtask_total, feature_weights)
                rows.append(
                    {
                        "Phase": phase,
                        "Module": module_name,
                        "Feature": feature_name,
                        "Sub-task / Description": desc,
                        "Complexity": _normalize_complexity(subtask.get("complexity") or "") or _derive_complexity(subtask_total),
                        "FE": effort_columns.get("FE", 0),
                        "BE": effort_columns.get("BE", 0),
                        "AI": effort_columns.get("AI", 0),
                        "QA": effort_columns.get("QA", 0),
                        "PM": effort_columns.get("PM", 0),
                        "Notes / Assumptions": _feature_notes(notes if index == 0 else "", depends_on if index == 0 else ""),
                    }
                )

    ordered_phases = sorted(dict.fromkeys(phase_order), key=_phase_sort_key)
    rows.sort(key=_row_sort_key)
    return rows, ordered_phases, phase_modules


def _recalculate_editor_payload_totals(payload: dict[str, Any], analysis: dict[str, Any] | None = None) -> dict[str, Any]:
    """
    Preserve the saved editor layout exactly while refreshing only derived totals.
    Manual edits should not cause the planning view to be regenerated from module estimates.
    """

    out = copy.deepcopy(payload or {})
    modules = out.get("modules", []) or []
    total_features = 0
    total_hours = 0
    total_story_points = 0

    for module in modules:
        module_hours = 0
        module_story_points = 0
        features = module.get("features", []) or []
        total_features += len(features)
        for feature in features:
            subtasks = feature.get("subtasks", []) or []
            feature_hours = 0
            for subtask in subtasks:
                feature_hours += sum(int(subtask.get(role.lower()) or subtask.get(role) or 0) for role in ROLE_COLUMNS)
            if not feature_hours:
                feature_hours = int(feature.get("hours") or 0)
            feature["hours"] = feature_hours
            feature["storyPoints"] = max(1, round(feature_hours / 6)) if feature_hours else 0
            module_hours += feature_hours
            module_story_points += int(feature.get("storyPoints") or 0)
        module["hours"] = module_hours
        module["storyPoints"] = module_story_points

    total_hours = sum(int(module.get("hours") or 0) for module in modules)
    total_story_points = sum(int(module.get("storyPoints") or 0) for module in modules)
    out["totals"] = {
        **dict(out.get("totals", {}) or {}),
        "modules": len(modules),
        "features": total_features,
        "storyPoints": total_story_points,
        "hours": total_hours,
        "estimatedWeeks": max(1, round(total_hours / 40)) if total_hours else 0,
    }
    if analysis:
        out["projectName"] = _normalize_text(
            out.get("projectName")
            or (analysis.get("scopeSummary", {}) or {}).get("projectName")
            or "Project Estimate"
        )
        out["projectId"] = out.get("projectId") or analysis.get("projectId")
        out["workflowStatus"] = out.get("workflowStatus") or analysis.get("workflowStatus") or analysis.get("graphState", {}).get("workflowStatus") or "completed"
        out["techStackSelection"] = out.get("techStackSelection") or analysis.get("techStackSelection", {}) or {}
        out["techStackImpact"] = out.get("techStackImpact") or analysis.get("techStackImpact", {}) or {}
    return out


def build_estimation_editor_payload(analysis: dict[str, Any]) -> dict[str, Any]:
    saved_payload = analysis.get("estimationEditorPayload")
    if isinstance(saved_payload, dict) and saved_payload.get("modules"):
        return _recalculate_editor_payload_totals(saved_payload, analysis)

    rows, phase_order, phase_modules = _subtask_rows(analysis)
    grouped_modules: list[dict[str, Any]] = []
    module_index: dict[str, dict[str, Any]] = {}
    current_phase = phase_order[0] if phase_order else "PHASE 1 - MVP"
    current_module = ""
    current_feature = ""

    for row in rows:
        if row.get("Phase"):
            current_phase = str(row.get("Phase") or "").strip()
        if row.get("Module"):
            current_module = _normalize_module_name(row.get("Module", ""))
        if row.get("Feature"):
            current_feature = _normalize_text(row.get("Feature", ""))

        module_name = current_module
        feature_name = current_feature
        phase = current_phase or next(
            (item for item, modules in phase_modules.items() if module_name in modules),
            phase_order[0] if phase_order else "PHASE 1 - MVP",
        )
        if not module_name or not feature_name:
            continue

        module_entry = module_index.get(module_name)
        if module_entry is None:
            module_entry = {
                "id": f"module-{len(grouped_modules) + 1}",
                "name": module_name,
                "phase": phase,
                "features": [],
            }
            module_index[module_name] = module_entry
            grouped_modules.append(module_entry)

        feature_entry = next(
            (item for item in module_entry["features"] if item["feature"] == feature_name),
            None,
        )
        if feature_entry is None:
            feature_entry = {
                "id": f"{module_entry['id']}-feature-{len(module_entry['features']) + 1}",
                "feature": feature_name,
                "complexity": _normalize_complexity(row.get("Complexity", "Medium")),
                "storyPoints": 0,
                "hours": 0,
                "dependencies": "",
                "risk": "Low",
                "notes": "",
                "subtasks": [],
            }
            module_entry["features"].append(feature_entry)

        subtask = {
            "description": row.get("Sub-task / Description", ""),
            "complexity": _normalize_complexity(row.get("Complexity", "Medium")),
            "fe": int(row.get("FE") or 0),
            "be": int(row.get("BE") or 0),
            "ai": int(row.get("AI") or 0),
            "qa": int(row.get("QA") or 0),
            "pm": int(row.get("PM") or 0),
            "notes": row.get("Notes / Assumptions", ""),
        }
        feature_entry["subtasks"].append(subtask)
        feature_entry["hours"] += subtask["fe"] + subtask["be"] + subtask["ai"] + subtask["qa"] + subtask["pm"]
        feature_entry["complexity"] = _normalize_complexity(row.get("Complexity", feature_entry["complexity"]))
        feature_entry["storyPoints"] = max(1, round(feature_entry["hours"] / 6)) if feature_entry["hours"] else 0
        feature_entry["notes"] = feature_entry["notes"] or row.get("Notes / Assumptions", "")

        notes_lower = str(row.get("Notes / Assumptions", "")).lower()
        dependency_value = _parse_dependency_note(str(row.get("Notes / Assumptions", "")))
        if dependency_value:
            feature_entry["dependencies"] = dependency_value
        if feature_entry["complexity"] == "Hard":
            feature_entry["risk"] = "High"
        elif feature_entry["complexity"] == "Medium" and feature_entry["risk"] != "High":
            feature_entry["risk"] = "Medium"

    total_features = sum(len(module["features"]) for module in grouped_modules)
    total_hours = sum(
        feature["hours"]
        for module in grouped_modules
        for feature in module["features"]
    )
    total_story_points = sum(
        feature["storyPoints"]
        for module in grouped_modules
        for feature in module["features"]
    )
    grouped_modules.sort(key=_module_sort_key)

    return {
        "projectName": _normalize_text(analysis.get("scopeSummary", {}).get("projectName", "Project Estimate")),
        "projectId": analysis.get("projectId"),
        "workflowStatus": analysis.get("workflowStatus") or analysis.get("graphState", {}).get("workflowStatus") or "completed",
        "techStackSelection": analysis.get("techStackSelection", {}) or {},
        "techStackImpact": analysis.get("techStackImpact", {}) or {},
        "totals": {
            "modules": len(grouped_modules),
            "features": total_features,
            "storyPoints": total_story_points,
            "hours": total_hours,
            "estimatedWeeks": max(1, round(total_hours / 40)) if total_hours else 0,
        },
        "phases": [
            {
                "name": phase,
                "modules": list(dict.fromkeys(phase_modules.get(phase, []))),
            }
            for phase in phase_order
        ],
        "modules": grouped_modules,
    }


def apply_estimation_editor_payload(analysis: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    updated = dict(analysis)
    incoming_modules = payload.get("modules", []) or []
    module_estimates: list[dict[str, Any]] = []

    for module in incoming_modules:
        module_name = _normalize_module_name(module.get("name", ""))
        feature_estimates: list[dict[str, Any]] = []
        total_hours = 0
        total_story_points = 0

        for feature in module.get("features", []) or []:
            feature_name = _normalize_text(feature.get("feature", ""))
            if not feature_name:
                continue
            subtasks = feature.get("subtasks", []) or []
            feature_hours = 0
            notes = _normalize_text(feature.get("notes", ""))
            dependencies = _normalize_text(feature.get("dependencies", ""))

            for subtask in subtasks:
                feature_hours += (
                    int(subtask.get("fe") or 0)
                    + int(subtask.get("be") or 0)
                    + int(subtask.get("ai") or 0)
                    + int(subtask.get("qa") or 0)
                    + int(subtask.get("pm") or 0)
                )

            if not feature_hours:
                feature_hours = int(feature.get("hours") or 0)

            story_points = max(1, round(feature_hours / 6)) if feature_hours else 0
            total_hours += feature_hours
            total_story_points += story_points

            note_parts = [notes]
            if dependencies:
                note_parts.append(f"Depends on: {dependencies}")

            feature_estimates.append(
                {
                    "feature": feature_name,
                    "rawHours": feature_hours,
                    "hours": feature_hours,
                    "personWeeks": round(feature_hours / 40, 2) if feature_hours else 0,
                    "notes": " | ".join(part for part in note_parts if part),
                    "complexity": _normalize_complexity(feature.get("complexity", "Medium")),
                    "storyPoints": story_points,
                    "dependencies": dependencies,
                    "risk": feature.get("risk", "Low"),
                    "subtasks": subtasks,
                }
            )

        module_estimates.append(
            {
                "module": module_name,
                "categories": [],
                "requirementIds": [],
                "storyPoints": total_story_points,
                "hours": total_hours,
                "personWeeks": round(total_hours / 40, 1) if total_hours else 0,
                "featureEstimates": feature_estimates,
                "phase": module.get("phase", ""),
            }
        )

    updated["moduleEstimates"] = module_estimates
    scope_summary = dict(updated.get("scopeSummary", {}) or {})
    scope_summary["projectName"] = payload.get("projectName") or scope_summary.get("projectName") or updated.get("input", {}).get("title", "Project Estimate")
    scope_summary["totalEstimatedHours"] = sum(item.get("hours", 0) for item in module_estimates)
    scope_summary["totalEstimatedPersonWeeks"] = round(scope_summary["totalEstimatedHours"] / 40, 2) if scope_summary["totalEstimatedHours"] else 0
    scope_summary["totalRequirements"] = sum(len(item.get("featureEstimates", []) or []) for item in module_estimates)
    updated["scopeSummary"] = scope_summary
    updated["estimationEditorPayload"] = _recalculate_editor_payload_totals(payload, updated)
    updated["timeline"] = {
        **dict(updated.get("timeline", {}) or {}),
        "dependencyLayers": [
            phase.get("modules", [])
            for phase in payload.get("phases", []) or []
            if phase.get("modules")
        ],
        "projectedDurationWeeks": max(1, round(scope_summary["totalEstimatedHours"] / 40)) if scope_summary["totalEstimatedHours"] else 0,
    }
    updated["dependencyGraph"] = {
        **dict(updated.get("dependencyGraph", {}) or {}),
        "moduleExecutionLayers": [
            phase.get("modules", [])
            for phase in payload.get("phases", []) or []
            if phase.get("modules")
        ],
    }
    if "projectName" in payload:
        updated.setdefault("input", {})
        updated["input"]["title"] = payload["projectName"]
    return updated


def build_estimation_workbook(analysis: dict[str, Any]) -> bytes:
    workbook = Workbook()
    # We will create the Phase 10 workbook structure as the primary output.
    # All values come from the analysis payload (no example/hardcoded numbers).
    _build_phase10_workbook(workbook, analysis)

    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _sheet_header(sheet, title: str, subtitle: str | None = None) -> int:
    sheet.merge_cells("A1:J1")
    sheet["A1"] = title
    sheet["A1"].font = Font(size=16, bold=True, color="FFFFFF")
    sheet["A1"].fill = PatternFill("solid", fgColor="1F4E78")
    sheet["A1"].alignment = Alignment(horizontal="center", vertical="center")
    if subtitle:
        sheet.merge_cells("A2:J2")
        sheet["A2"] = subtitle
        sheet["A2"].font = Font(italic=True, color="5A5A5A")
        sheet["A2"].alignment = Alignment(horizontal="center")
        return 4
    return 3


def _write_table(
    sheet,
    *,
    start_row: int,
    headers: list[str],
    rows: list[list[Any]],
    column_widths: dict[int, int] | None = None,
    freeze_row: int | None = None,
) -> int:
    for col, header in enumerate(headers, start=1):
        cell = sheet.cell(row=start_row, column=col, value=header)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="2F3E4E")
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)

    current_row = start_row + 1
    for row in rows:
        for col, value in enumerate(row, start=1):
            cell = sheet.cell(row=current_row, column=col, value=value)
            cell.alignment = Alignment(vertical="top", wrap_text=True)
        current_row += 1

    if column_widths:
        for col_idx, width in column_widths.items():
            # Row 1 is often merged for the sheet title, so don't rely on a cell object here.
            letter = get_column_letter(int(col_idx))
            sheet.column_dimensions[letter].width = width

    if freeze_row:
        sheet.freeze_panes = f"A{freeze_row}"
    return current_row


def _analysis_project_id(analysis: dict[str, Any]) -> str:
    input_collection = analysis.get("inputCollection", {}) or {}
    project_id = (input_collection.get("projectId") or "").strip()
    if project_id:
        return str(project_id)
    return str(analysis.get("projectId") or analysis.get("project_id") or "").strip() or "PRJ-UNKNOWN"


def _analysis_project_name(analysis: dict[str, Any]) -> str:
    return _normalize_text((analysis.get("scopeSummary", {}) or {}).get("projectName") or (analysis.get("input", {}) or {}).get("title") or "Project Estimate")


def _kickoff_date(analysis: dict[str, Any]) -> date:
    detailed = analysis.get("detailedEstimation", {}) or {}
    milestones = detailed.get("milestones", []) or []
    for item in milestones:
        if "kickoff" in str(item.get("milestone", "")).lower():
            try:
                return date.fromisoformat(str(item.get("target_date")))
            except Exception:
                break
    return date.today()


def _phase_starts(analysis: dict[str, Any]) -> dict[str, date]:
    detailed = analysis.get("detailedEstimation", {}) or {}
    phases = detailed.get("phases", []) or []
    starts: dict[str, date] = {}
    current = _kickoff_date(analysis)
    for item in phases:
        name = str(item.get("phase", "")).strip()
        if not name:
            continue
        starts[name] = current
        current = current + timedelta(days=int(item.get("adjusted_duration") or item.get("duration_days") or 0))
    return starts


def _avg_hourly_rate(analysis: dict[str, Any]) -> float:
    detailed = analysis.get("detailedEstimation", {}) or {}
    summary = detailed.get("summary", {}) or {}
    labor = float(summary.get("total_labor_cost") or 0.0)
    risk_totals = (analysis.get("riskAssessment", {}) or {}).get("risk_adjusted_totals", {}) or {}
    hours = float(risk_totals.get("risk_adjusted_hours") or risk_totals.get("base_total_hours") or 0.0)
    if labor > 0 and hours > 0:
        return labor / hours
    # Fall back to the math-firewall hourly rate if present.
    cost_summary = analysis.get("costSummary", {}) or {}
    rate = float(cost_summary.get("hourlyRateUSD") or 0.0)
    return rate if rate > 0 else 0.0


def _phase_label(value: str) -> str:
    text = _normalize_text(value)
    match = re.search(r"phase\s+(\d+)", text, flags=re.I)
    if match:
        return f"Phase {match.group(1)}"
    return text or "Phase 1"


def _module_phase_map(analysis: dict[str, Any]) -> dict[str, str]:
    # Reuse existing phase map but normalize to "Phase N".
    raw = _derive_phase_map(analysis)
    mapped: dict[str, str] = {}
    for module_name, phase in raw.items():
        mapped[_normalize_module_name(module_name)] = _phase_label(phase)
    return mapped


def _build_wbs_rows(analysis: dict[str, Any]) -> tuple[list[str], list[list[Any]], dict[str, str]]:
    module_estimates = analysis.get("moduleEstimates", []) or []
    requirements = analysis.get("requirements", []) or []
    req_by_module: dict[str, list[dict[str, Any]]] = {}
    for req in requirements:
        module = _normalize_module_name(req.get("module", ""))
        if module:
            req_by_module.setdefault(module, []).append(req)

    phase_map = _module_phase_map(analysis)
    dependency_edges = (analysis.get("dependencyGraph", {}) or {}).get("moduleEdges", []) or []
    phase_names = sorted({phase_map.get(_normalize_module_name(m.get("module", "")), "Phase 1") for m in module_estimates}, key=_phase_sort_key)

    # Build WBS code mapping for phase and module levels.
    phase_index: dict[str, int] = {phase: i + 1 for i, phase in enumerate(phase_names)}
    module_codes: dict[str, str] = {}
    module_phase_codes: dict[str, str] = {}

    # Sort modules by phase then name.
    sorted_modules = sorted(
        [
            {
                "name": _normalize_module_name(m.get("module", "")),
                "phase": phase_map.get(_normalize_module_name(m.get("module", "")), "Phase 1"),
                "featureEstimates": m.get("featureEstimates", []) or [],
                "categories": m.get("categories", []) or [],
            }
            for m in module_estimates
            if _normalize_module_name(m.get("module", ""))
        ],
        key=lambda item: (_phase_sort_key(item["phase"])[0], item["name"].lower()),
    )

    module_counter_by_phase: dict[str, int] = {phase: 0 for phase in phase_names}
    for module in sorted_modules:
        phase = module["phase"]
        module_counter_by_phase[phase] += 1
        code = f"{phase_index.get(phase, 1)}.{module_counter_by_phase[phase]}"
        module_codes[module["name"]] = code
        module_phase_codes[module["name"]] = str(phase)

    # Start dates by Phase 8 phases (Phase 0..6) if present; otherwise use kickoff only.
    phase_starts = _phase_starts(analysis)
    kickoff = _kickoff_date(analysis)
    avg_rate = _avg_hourly_rate(analysis)

    headers = [
        "WBS Code",
        "Task Name",
        "Description",
        "Category",
        "Priority",
        "Assigned To (Role)",
        "Optimistic (days)",
        "Most Likely (days)",
        "Pessimistic (days)",
        "Expected Estimate (days)",
        "Confidence Level",
        "Dependencies (WBS codes)",
        "Start Date",
        "End Date",
        "Duration (calendar days)",
        "Cost (USD)",
        "Status",
        "Notes",
    ]

    rows: list[list[Any]] = []

    for phase in phase_names:
        phase_code = str(phase_index.get(phase, 1))
        rows.append([phase_code, phase, "", "Phase", "", "", "", "", "", "", "", "", "", "", "", "", "Not Started", ""])

        modules_in_phase = [m for m in sorted_modules if m["phase"] == phase]
        for module in modules_in_phase:
            module_name = module["name"]
            module_code = module_codes.get(module_name, f"{phase_code}.1")
            rows.append([module_code, module_name, "", "Work Package", "", "", "", "", "", "", "", "", "", "", "", "", "Not Started", ""])

            # Map module dependencies to WBS codes.
            deps = []
            for edge in dependency_edges:
                to_mod = _normalize_module_name(edge.get("to", ""))
                if to_mod != module_name:
                    continue
                from_mod = _normalize_module_name(edge.get("from", ""))
                if from_mod and from_mod in module_codes:
                    deps.append(module_codes[from_mod])
            deps_text = ", ".join(sorted(dict.fromkeys(deps)))

            # Features as tasks.
            features = module.get("featureEstimates", []) or []
            if not features:
                # Fallback: generate one task from module hours.
                features = [{"feature": module_name, "hours": 0, "notes": ""}]

            # Task scheduling within the phase: sequential in-file, anchored to kickoff.
            phase_start = kickoff
            if phase_starts:
                # If we have the Phase 8 detailed plan, use its kickoff.
                phase_start = list(phase_starts.values())[0]

            task_start = phase_start
            for idx, feature in enumerate(features, start=1):
                feature_name = _simplify_feature_name(feature.get("feature", ""))
                if not feature_name:
                    continue
                hours = _to_float_hours(feature.get("hours") or feature.get("rawHours") or feature.get("raw_hours") or 0.0)
                most_likely_days = max(0.5, round(hours / 8.0, 2)) if hours else 0.5
                optimistic_days = max(0.5, round(most_likely_days * 0.8, 2))
                pessimistic_days = round(most_likely_days * 1.4, 2)

                # Use formula for expected.
                expected_formula = f"=(G{len(rows) + 2}+4*H{len(rows) + 2}+I{len(rows) + 2})/6"

                # Confidence heuristic: smaller tasks tend to be higher confidence.
                confidence = "High" if most_likely_days <= 1.5 else "Medium" if most_likely_days <= 3.0 else "Low"

                # Priority: choose from the first matching requirement in this module (if present).
                priority = ""
                module_reqs = req_by_module.get(module_name, [])
                if module_reqs:
                    priority = str(module_reqs[0].get("priority") or "")

                categories = set(str(c).lower() for c in (module.get("categories") or []))
                assigned_role = "Backend Engineer"
                if "ui" in categories or "reporting" in categories:
                    assigned_role = "Frontend Engineer"
                if "ai" in categories:
                    assigned_role = "AI / NLP Engineer"
                if "security" in categories:
                    assigned_role = "Security Architect"

                start_date = task_start
                duration_days = int(max(1, round(most_likely_days)))
                end_date = start_date + timedelta(days=duration_days)
                task_start = end_date

                cost = round((hours if hours else 4.0) * avg_rate, 2) if avg_rate else ""

                task_code = f"{module_code}.{idx}"
                task_deps = deps_text if idx == 1 else f"{module_code}.{idx - 1}"
                notes = _normalize_text(feature.get("notes", ""))
                rows.append(
                    [
                        task_code,
                        feature_name,
                        _normalize_text(feature.get("feature", "")),
                        "Task",
                        priority,
                        assigned_role,
                        optimistic_days,
                        most_likely_days,
                        pessimistic_days,
                        expected_formula,
                        confidence,
                        task_deps,
                        start_date.isoformat(),
                        end_date.isoformat(),
                        duration_days,
                        cost,
                        "Not Started",
                        notes,
                    ]
                )

    return headers, rows, module_codes


def _build_planning_view_sheet(workbook: Workbook, analysis: dict[str, Any]) -> None:
    sheet = workbook.create_sheet("Planning View")
    _sheet_header(sheet, "Planning View", "Same phase/module/feature/sub-task structure used by Estimation Studio")
    editor_payload = build_estimation_editor_payload(analysis)
    rows: list[list[Any]] = []
    for phase in editor_payload.get("phases", []) or []:
        phase_name = str(phase.get("name") or "").strip()
        phase_modules = set(str(item) for item in (phase.get("modules") or []))
        modules = [
            module
            for module in editor_payload.get("modules", []) or []
            if str(module.get("phase") or "").strip() == phase_name or str(module.get("name") or "") in phase_modules
        ]
        if not modules:
            rows.append([phase_name, "", "", "", "", "", "", "", "", "", "No planned feature rows in this phase."])
            continue

        for module in modules:
            module_name = str(module.get("name") or "").strip()
            for feature in module.get("features", []) or []:
                feature_name = str(feature.get("feature") or "").strip()
                subtasks = feature.get("subtasks", []) or []
                if not subtasks:
                    rows.append([phase_name, module_name, feature_name, "", feature.get("complexity", ""), "", "", "", "", "", feature.get("notes", "")])
                    continue
                for index, subtask in enumerate(subtasks):
                    rows.append(
                        [
                            phase_name if index == 0 else "",
                            module_name if index == 0 else "",
                            feature_name if index == 0 else "",
                            subtask.get("description", ""),
                            subtask.get("complexity", ""),
                            int(subtask.get("fe") or 0),
                            int(subtask.get("be") or 0),
                            int(subtask.get("ai") or 0),
                            int(subtask.get("qa") or 0),
                            int(subtask.get("pm") or 0),
                            subtask.get("notes", "") if index == 0 else "",
                        ]
                    )

    if not rows:
        rows.append(["", "", "", "", "", "", "", "", "", "", "No planning rows available."])

    last_row = _write_table(
        sheet,
        start_row=4,
        headers=["Phase", "Module", "Feature", "Sub-task / Description", "Complexity", "FE", "BE", "AI", "QA", "PM", "Notes / Assumptions"],
        rows=rows,
        column_widths={1: 28, 2: 28, 3: 36, 4: 62, 5: 14, 6: 8, 7: 8, 8: 8, 9: 8, 10: 8, 11: 44},
        freeze_row=5,
    )
    sheet.auto_filter.ref = f"A4:K{max(5, last_row - 1)}"


def _build_phase10_workbook(workbook: Workbook, analysis: dict[str, Any]) -> None:
    title = _analysis_project_name(analysis)
    project_id = _analysis_project_id(analysis)
    scope = analysis.get("scopeSummary", {}) or {}
    detailed = analysis.get("detailedEstimation", {}) or {}
    risk = analysis.get("riskAssessment", {}) or {}
    quality = analysis.get("qualityReview", {}) or {}

    # Tab 1: Executive Summary
    exec_sheet = workbook.active
    exec_sheet.title = "Executive Summary"
    _sheet_header(exec_sheet, "Executive Summary", "Client-ready estimation overview")

    confidence_level = _normalize_text(detailed.get("confidence_level", "")) or _normalize_text(scope.get("confidenceScore", ""))
    confidence_ranges = detailed.get("confidence_ranges", {}) or {}
    summary = detailed.get("summary", {}) or {}
    top_risks = (risk.get("top_risks", []) or [])[:5]
    assumptions = detailed.get("assumptions", []) or analysis.get("llmNotes", {}).get("assumptions", []) or []
    recommendations = quality.get("recommendations", []) or []

    info_rows = [
        ["Project Name", title],
        ["Project ID", project_id],
        ["Prepared Date", str(detailed.get("estimation_date") or date.today().isoformat())],
        ["Version", str((analysis.get("inputCollection", {}) or {}).get("version") or "1.0")],
        ["Confidence Level", confidence_level],
    ]
    _write_table(exec_sheet, start_row=4, headers=["Project Information", ""], rows=info_rows, column_widths={1: 24, 2: 56}, freeze_row=6)

    estimate_rows = [
        ["Total Effort (person-days)", summary.get("total_effort_days", "")],
        ["Duration (calendar days)", summary.get("total_duration_days", "")],
        ["Total Labor Cost (USD)", summary.get("total_labor_cost", "")],
        ["Total Non-Labor Cost (USD)", summary.get("total_non_labor_cost", "")],
        ["Contingency (USD)", summary.get("contingency", "")],
        ["Total Budget (USD)", summary.get("total_budget", "")],
        ["P50 / P85 / P95 (days)", f"{confidence_ranges.get('p50_days','')}/{confidence_ranges.get('p85_days','')}/{confidence_ranges.get('p95_days','')}"],
    ]
    _write_table(exec_sheet, start_row=11, headers=["Estimate Summary", ""], rows=estimate_rows, column_widths={1: 24, 2: 56})

    risk_rows = []
    for item in top_risks:
        risk_rows.append([item.get("risk_id", ""), item.get("title", ""), item.get("score", ""), item.get("response_strategy", "")])
    if not risk_rows:
        risk_rows.append(["", "No risks were recorded.", "", ""])
    _write_table(exec_sheet, start_row=20, headers=["Risk ID", "Risk", "Score", "Strategy"], rows=risk_rows, column_widths={1: 10, 2: 56, 3: 8, 4: 18}, freeze_row=21)

    ass_rows = [[f"ASSUMP-{i+1:02d}", str(text)] for i, text in enumerate(assumptions[:10])]
    if not ass_rows:
        ass_rows.append(["", "No assumptions recorded."])
    _write_table(exec_sheet, start_row=28, headers=["Assumption", "Description"], rows=ass_rows, column_widths={1: 12, 2: 72})

    rec_rows = [[i + 1, str(text)] for i, text in enumerate(recommendations[:8])]
    if not rec_rows:
        rec_rows.append(["", "No recommendations recorded."])
    _write_table(exec_sheet, start_row=41, headers=["#", "Recommendations"], rows=rec_rows, column_widths={1: 5, 2: 78})

    # Tab 2: Estimate Summary
    summary_sheet = workbook.create_sheet("Estimate Summary")
    _sheet_header(summary_sheet, "Estimate Summary", "Phase-wise totals and milestones")
    phase_rows = []
    for item in detailed.get("phases", []) or []:
        phase_rows.append(
            [
                item.get("phase", ""),
                item.get("effort_days", ""),
                item.get("duration_days", ""),
                item.get("risk_buffer", ""),
                item.get("adjusted_duration", ""),
                item.get("confidence", ""),
            ]
        )
    if not phase_rows:
        phase_rows.append(["", "", "", "", "", ""])
    _write_table(
        summary_sheet,
        start_row=4,
        headers=["Phase", "Effort (days)", "Duration (days)", "Risk Buffer (days)", "Adjusted Duration", "Confidence"],
        rows=phase_rows,
        column_widths={1: 30, 2: 14, 3: 16, 4: 18, 5: 18, 6: 14},
        freeze_row=5,
    )

    milestones = detailed.get("milestones", []) or []
    ms_rows = [[m.get("milestone", ""), m.get("target_date", ""), ", ".join(m.get("dependencies", []) or [])] for m in milestones]
    if not ms_rows:
        ms_rows.append(["", "", ""])
    _write_table(summary_sheet, start_row=4 + len(phase_rows) + 3, headers=["Milestone", "Target Date", "Dependencies"], rows=ms_rows, column_widths={1: 30, 2: 16, 3: 40})

    # Tab 3: Detailed WBS
    wbs_sheet = workbook.create_sheet("Detailed WBS")
    _sheet_header(wbs_sheet, "Detailed WBS", "Phase > Work Package > Task breakdown")
    wbs_headers, wbs_rows, module_codes = _build_wbs_rows(analysis)
    last_row = _write_table(
        wbs_sheet,
        start_row=4,
        headers=wbs_headers,
        rows=wbs_rows,
        column_widths={
            1: 10, 2: 32, 3: 46, 4: 16, 5: 14, 6: 20, 7: 12, 8: 14, 9: 14, 10: 18, 11: 14,
            12: 18, 13: 14, 14: 14, 15: 14, 16: 14, 17: 14, 18: 36,
        },
        freeze_row=5,
    )
    # Auto-filter for WBS.
    wbs_sheet.auto_filter.ref = f"A4:R{max(5, last_row - 1)}"

    # Tab 4: Planning View
    _build_planning_view_sheet(workbook, analysis)

    # Tab 5: Resource Plan
    res_sheet = workbook.create_sheet("Resource Plan")
    _sheet_header(res_sheet, "Resource Plan", "Team roles, allocation, and derived costs")
    resource_plan = analysis.get("resourcePlan", []) or []
    avg_rate = _avg_hourly_rate(analysis)
    total_hours = float((analysis.get("riskAssessment", {}) or {}).get("risk_adjusted_totals", {}).get("risk_adjusted_hours") or 0.0)
    total_hours = total_hours or float(scope.get("totalEstimatedHours") or 0.0)
    res_rows = []
    for item in resource_plan:
        role = _normalize_text(item.get("role", ""))
        allocation = _normalize_text(item.get("allocation", ""))
        fte = 0.0
        try:
            fte = float(allocation.split()[0])
        except Exception:
            fte = 0.0
        derived_hours = round(total_hours * (fte / max(1.0, sum(float(str(r.get("allocation","0")).split()[0]) if str(r.get("allocation","")).split() else 0.0 for r in resource_plan) or 1.0)), 1) if total_hours else ""
        rate = round(avg_rate, 2) if avg_rate else ""
        cost = round((float(derived_hours) if derived_hours != "" else 0.0) * avg_rate, 2) if avg_rate and derived_hours != "" else ""
        res_rows.append([role, allocation, item.get("focus", ""), rate, derived_hours, cost])
    if not res_rows:
        res_rows.append(["", "", "", "", "", ""])
    _write_table(
        res_sheet,
        start_row=4,
        headers=["Role", "Allocation", "Focus", "Rate/Hr (USD)", "Derived Hours", "Derived Cost (USD)"],
        rows=res_rows,
        column_widths={1: 24, 2: 14, 3: 44, 4: 14, 5: 14, 6: 18},
        freeze_row=5,
    )

    # Tab 6: Schedule (Gantt)
    sched_sheet = workbook.create_sheet("Schedule (Gantt)")
    _sheet_header(sched_sheet, "Schedule", "Phases and milestones (Gantt-ready table)")
    phase_starts = _phase_starts(analysis)
    sched_rows = []
    for item in detailed.get("phases", []) or []:
        name = str(item.get("phase", "")).strip()
        start = phase_starts.get(name, _kickoff_date(analysis)).isoformat()
        end = (phase_starts.get(name, _kickoff_date(analysis)) + timedelta(days=int(item.get("adjusted_duration") or 0))).isoformat()
        sched_rows.append([name, start, end, item.get("adjusted_duration", ""), item.get("confidence", "")])
    if not sched_rows:
        sched_rows.append(["", "", "", "", ""])
    _write_table(
        sched_sheet,
        start_row=4,
        headers=["Phase", "Start Date", "End Date", "Duration (days)", "Confidence"],
        rows=sched_rows,
        column_widths={1: 30, 2: 14, 3: 14, 4: 16, 5: 14},
        freeze_row=5,
    )
    ms_rows = [[m.get("milestone", ""), m.get("target_date", "")] for m in (detailed.get("milestones", []) or [])]
    if not ms_rows:
        ms_rows.append(["", ""])
    _write_table(sched_sheet, start_row=4 + len(sched_rows) + 3, headers=["Milestone", "Target Date"], rows=ms_rows, column_widths={1: 34, 2: 14})

    # Tab 7: Cost Breakdown
    cost_sheet = workbook.create_sheet("Cost Breakdown")
    _sheet_header(cost_sheet, "Cost Breakdown", "Derived cost views by phase and totals")
    total_labor = summary.get("total_labor_cost", "")
    total_non = summary.get("total_non_labor_cost", "")
    contingency = summary.get("contingency", "")
    total_budget = summary.get("total_budget", "")
    cost_sheet_rows = [
        ["Total Labor Cost (USD)", total_labor],
        ["Total Non-Labor Cost (USD)", total_non],
        ["Contingency (USD)", contingency],
        ["Total Budget (USD)", total_budget],
    ]
    _write_table(cost_sheet, start_row=4, headers=["Cost Summary", ""], rows=cost_sheet_rows, column_widths={1: 28, 2: 22})
    phase_cost_rows = []
    phases = detailed.get("phases", []) or []
    total_effort = sum(float(p.get("effort_days") or 0) for p in phases) or 1.0
    labor_total = float(total_labor or 0) if isinstance(total_labor, (int, float)) else float(total_labor or 0) if str(total_labor).strip().isdigit() else 0.0
    for p in phases:
        effort = float(p.get("effort_days") or 0)
        phase_labor = round(labor_total * (effort / total_effort), 2) if labor_total else ""
        phase_cost_rows.append([p.get("phase", ""), p.get("effort_days", ""), phase_labor])
    if not phase_cost_rows:
        phase_cost_rows.append(["", "", ""])
    _write_table(cost_sheet, start_row=10, headers=["Phase", "Effort (days)", "Labor Cost (USD)"], rows=phase_cost_rows, column_widths={1: 30, 2: 14, 3: 18}, freeze_row=11)

    # Tab 8: Risk Register
    risk_sheet = workbook.create_sheet("Risk Register")
    _sheet_header(risk_sheet, "Risk Register", "Risks, mitigation, and triggers")
    register = risk.get("risk_register", []) or []
    risk_rows = []
    for item in register:
        plan = item.get("mitigation_plan", {}) or {}
        risk_rows.append(
            [
                item.get("risk_id", ""),
                item.get("category", ""),
                item.get("title", ""),
                item.get("description", ""),
                item.get("probability", ""),
                item.get("impact", ""),
                item.get("score", ""),
                item.get("response_strategy", ""),
                _normalize_text(item.get("mitigation", "")),
                item.get("mitigation_cost_days", ""),
                item.get("residual_score", ""),
                _normalize_text(", ".join(plan.get("trigger_conditions", []) or [])),
                item.get("owner", ""),
                "Not Started",
            ]
        )
    if not risk_rows:
        risk_rows.append(["", "", "", "", "", "", "", "", "", "", "", "", "", ""])
    _write_table(
        risk_sheet,
        start_row=4,
        headers=[
            "Risk ID",
            "Category",
            "Title",
            "Description",
            "Probability (1-5)",
            "Impact (1-5)",
            "Score",
            "Strategy",
            "Mitigation",
            "Mitigation Cost (days)",
            "Residual Score",
            "Triggers",
            "Owner",
            "Status",
        ],
        rows=risk_rows,
        column_widths={1: 10, 2: 18, 3: 28, 4: 44, 5: 14, 6: 12, 7: 8, 8: 14, 9: 36, 10: 16, 11: 14, 12: 28, 13: 14, 14: 12},
        freeze_row=5,
    )

    # Tab 9: Assumptions Log
    ass_sheet = workbook.create_sheet("Assumptions Log")
    _sheet_header(ass_sheet, "Assumptions Log", "Assumptions captured during extraction and discovery")
    assumptions_log = analysis.get("assumptionsLog", []) or analysis.get("assumptions_log", []) or []
    ass_rows = []
    for item in assumptions_log:
        ass_rows.append(
            [
                item.get("assumptionId", "") or item.get("id", ""),
                item.get("description", "") or item.get("assumption", ""),
                item.get("impactIfWrong", "") or item.get("impact", ""),
                item.get("validation", "") or item.get("howToValidate", ""),
                item.get("owner", ""),
                item.get("status", "Pending"),
            ]
        )
    if not ass_rows:
        # Fall back to the simple assumptions list if no structured log exists.
        for idx, text in enumerate(assumptions[:18], start=1):
            ass_rows.append([f"ASSUMP-{idx:02d}", str(text), "", "", "", "Pending"])
    _write_table(
        ass_sheet,
        start_row=4,
        headers=["Assumption ID", "Description", "Impact If Wrong", "How To Validate", "Owner", "Status"],
        rows=ass_rows,
        column_widths={1: 14, 2: 54, 3: 22, 4: 28, 5: 14, 6: 12},
        freeze_row=5,
    )

    # Tab 9: Requirements Traceability
    trace_sheet = workbook.create_sheet("Requirements Traceability")
    _sheet_header(trace_sheet, "Requirements Traceability", "Requirement to WBS mapping")
    trace_rows = []
    for req in analysis.get("requirements", []) or []:
        module = _normalize_module_name(req.get("module", ""))
        wbs = module_codes.get(module, "")
        trace_rows.append(
            [
                req.get("reqId", req.get("id", "")),
                req.get("title", ""),
                req.get("statement", ""),
                req.get("priority", ""),
                wbs,
                "",
            ]
        )
    if not trace_rows:
        trace_rows.append(["", "", "", "", "", ""])
    _write_table(
        trace_sheet,
        start_row=4,
        headers=["Requirement ID", "Title", "Description", "Priority (MoSCoW)", "WBS Mapping", "Test Case Mapping"],
        rows=trace_rows,
        column_widths={1: 16, 2: 28, 3: 54, 4: 18, 5: 12, 6: 18},
        freeze_row=5,
    )

    # Tab 10: Change Log
    change_sheet = workbook.create_sheet("Change Log")
    _sheet_header(change_sheet, "Change Log", "Version history and change tracking")
    version = str((analysis.get("inputCollection", {}) or {}).get("version") or "1.0")
    prepared_by = str(((analysis.get("inputCollection", {}) or {}).get("projectInformation", {}) or {}).get("prepared_by") or "")
    change_rows = [
        [version, str(detailed.get("estimation_date") or date.today().isoformat()), prepared_by, "Initial", "Initial estimate generated", "All", ""],
    ]
    _write_table(
        change_sheet,
        start_row=4,
        headers=["Version", "Date", "Changed By", "Change Type", "Description", "Sections Affected", "Reason"],
        rows=change_rows,
        column_widths={1: 10, 2: 14, 3: 18, 4: 12, 5: 40, 6: 18, 7: 26},
        freeze_row=5,
    )
