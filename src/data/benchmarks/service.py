from __future__ import annotations

import csv
import json
import re
import hashlib
from pathlib import Path
from typing import Any

from docx import Document
from pypdf import PdfReader

from ...core.config import QDRANT_COLLECTION_BENCHMARKS
from ..embeddings import DEFAULT_EMBEDDING_MODEL, embed_texts
from ..vector_store import rank_records_by_semantic_similarity
from ..vector_store.qdrant_store import qdrant_collection_status, qdrant_status, upsert_records_to_qdrant_with_status


DEFAULT_BENCHMARK_PATH = Path(__file__).resolve().parents[3] / "data" / "historical_projects.json"
DEFAULT_SALES_BENCHMARK_DIR = Path(__file__).resolve().parents[3] / "sales_benchmarks"

STOPWORDS = {
    "a", "an", "and", "as", "at", "be", "by", "for", "from", "in", "into", "is", "it", "of", "on", "or", "that", "the", "to", "with",
}

CATEGORY_KEYWORDS = {
    "integrations": ["integration", "api", "email", "transcript", "document", "upload", "ingest"],
    "security": ["security", "audit", "rbac", "access", "authentication", "sso", "compliance"],
    "performance": ["performance", "latency", "throughput", "scalable", "uptime", "response time"],
    "ui": ["dashboard", "portal", "workspace", "screen", "form", "ui"],
    "ai": ["ai", "nlp", "classification", "extraction", "confidence"],
    "reporting": ["export", "estimate", "report", "reporting"],
    "core-platform": ["workflow", "timeline", "estimate", "planning", "resource"],
}

MODULE_LABELS = {
    "integrations": "Integration Hub",
    "security": "Security & Access",
    "performance": "Performance & Reliability",
    "ui": "Workspace UI",
    "ai": "AI Analysis Engine",
    "reporting": "Reporting & Exports",
    "core-platform": "Core Platform",
}

STACK_KEYWORDS = {
    "frontend": ["react", "next.js", "vue", "angular"],
    "backend": ["python", "django", "fastapi", "node.js", "express", "nest.js", "java", "spring"],
    "database": ["postgresql", "mysql", "mongodb", "sql server", "redis"],
    "infrastructure": ["aws", "azure", "gcp", "docker", "kubernetes", "s3", "ec2", "rds"],
}

TEAM_ROLE_KEYWORDS = [
    "project manager",
    "technical lead",
    "business analyst",
    "ui/ux designer",
    "frontend developer",
    "back-end developer",
    "backend developer",
    "qa engineer",
    "devops",
]

BENCHMARK_REFERENCE_EXCLUDE_TERMS = {
    "table of contents",
    "company profile",
    "executive summary",
    "scope of work",
    "future scope",
    "deliverables",
    "technology stack",
    "project development process",
    "team configuration",
    "timeline and costing",
    "support & maintenance",
    "support maintenance",
    "assumptions and exclusions",
    "contact details",
    "why ahex technologies",
    "communication:",
    "project objective",
}


def _tokenize(text: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]+", text.lower()) if token and token not in STOPWORDS and len(token) > 2}


def load_benchmark_projects(path: str | Path | None = None) -> list[dict[str, Any]]:
    benchmark_path = Path(path) if path else DEFAULT_BENCHMARK_PATH
    if not benchmark_path.exists():
        return []
    payload = json.loads(benchmark_path.read_text(encoding="utf-8"))
    projects = payload.get("projects", [])
    return [item for item in projects if isinstance(item, dict) and item.get("name")]


def _complexity_band_from_hours(total_hours: int) -> str:
    if total_hours >= 300:
        return "high"
    if total_hours >= 160:
        return "medium"
    return "low"


def _extract_docx_text(document_path: str | Path) -> list[str]:
    doc = Document(str(document_path))
    lines: list[str] = []
    for paragraph in doc.paragraphs:
        text = paragraph.text.strip()
        if text:
            lines.append(text)
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                text = cell.text.strip()
                if text:
                    lines.append(text)
    return lines


def _extract_pdf_text(document_path: str | Path) -> list[str]:
    reader = PdfReader(str(document_path))
    parts: list[str] = []
    for page in reader.pages:
        text = (page.extract_text() or "").replace("\x00", "").strip()
        if text:
            parts.extend(line.strip() for line in text.splitlines() if line.strip())
    return parts


def _normalize_column_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")


def _normalize_whitespace(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "").strip())


def _extract_csv_rows(document_path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with Path(document_path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            return rows
        normalized_fields = [_normalize_column_name(field) for field in reader.fieldnames]
        for raw_row in reader:
            row = {
                normalized_fields[index]: str(value).strip()
                for index, value in enumerate(raw_row.values())
                if index < len(normalized_fields)
            }
            if any(str(value).strip() for value in row.values()):
                rows.append(row)
    return rows


def _extract_xlsx_rows(document_path: str | Path) -> list[dict[str, Any]]:
    try:
        from openpyxl import load_workbook
    except Exception:
        return []

    workbook = load_workbook(filename=str(document_path), read_only=True, data_only=True)
    worksheet = workbook.active
    values = list(worksheet.iter_rows(values_only=True))
    if not values:
        return []

    headers = [_normalize_column_name(value or "") for value in values[0]]
    rows: list[dict[str, Any]] = []
    for raw_row in values[1:]:
        row = {
            headers[index]: str(value).strip()
            for index, value in enumerate(raw_row)
            if index < len(headers) and headers[index]
        }
        if any(str(value).strip() for value in row.values()):
            rows.append(row)
    return rows


def _extract_first_number(pattern: str, text: str) -> float | None:
    match = re.search(pattern, text, flags=re.IGNORECASE)
    if not match:
        return None
    try:
        return float(match.group(1))
    except (TypeError, ValueError):
        return None


def _extract_industry(lines: list[str]) -> str:
    for line in lines:
        match = re.match(r"^(industry|domain|sector)\s*:\s*(.+)$", line, flags=re.IGNORECASE)
        if match:
            return match.group(2).strip()
    text = " ".join(lines).lower()
    if "pharmacy" in text or "health" in text:
        return "Healthcare"
    if "government" in text or "agency" in text:
        return "Government IT Projects"
    if "saas" in text:
        return "SaaS Product Teams"
    return "Sales Benchmark"


def _extract_client_name(lines: list[str]) -> str:
    for line in lines:
        match = re.match(r"^prepared\s+for\s*:\s*(.+)$", line, flags=re.IGNORECASE)
        if match:
            return match.group(1).strip()
    return ""


def _extract_project_name(lines: list[str], document_path: Path) -> str:
    for line in lines[:12]:
        cleaned = re.sub(r"\s+\|\s+estimate$", "", line, flags=re.IGNORECASE).strip()
        if cleaned.lower().startswith("estimate"):
            cleaned = re.sub(r"^estimate\s+", "", cleaned, flags=re.IGNORECASE).strip()
        if len(cleaned) > 10 and "confidential" not in cleaned.lower():
            return cleaned
    return document_path.stem


def _extract_timeline_weeks(text: str) -> str:
    match = re.search(r"overall\s+timeline\s+(\d+\s*(?:-|to)\s*\d+\s*weeks|\d+\s*weeks)", text, flags=re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return ""


def _extract_cost_usd(text: str) -> float | None:
    match = re.search(r"total\s+development\s+cost\s+([\d,]+(?:\.\d+)?)\s*usd", text, flags=re.IGNORECASE)
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", ""))
    except ValueError:
        return None


def _to_float(value: Any) -> float | None:
    cleaned = str(value or "").strip()
    if not cleaned:
        return None
    cleaned = cleaned.replace(",", "")
    match = re.search(r"-?\d+(?:\.\d+)?", cleaned)
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def _is_clean_feature_reference(text: str) -> bool:
    cleaned = _normalize_whitespace(text)
    lowered = cleaned.lower()
    if not cleaned or len(cleaned) < 8:
        return False
    if len(cleaned) > 220:
        return False
    if any(term in lowered for term in BENCHMARK_REFERENCE_EXCLUDE_TERMS):
        return False
    if lowered.startswith(("section ", "prepared for:", "prepared by:", "estimate date:")):
        return False
    if cleaned.count("■") or cleaned.count("○") or cleaned.count("●"):
        return False
    if ":" in cleaned and len(cleaned.split(":", 1)[0].split()) > 6:
        return False
    return True


def _collect_section_lines(lines: list[str], heading_terms: list[str], stop_terms: list[str]) -> list[str]:
    collected: list[str] = []
    capturing = False
    for line in lines:
        lowered = line.lower()
        if any(term in lowered for term in heading_terms):
            capturing = True
            continue
        if capturing and any(term in lowered for term in stop_terms):
            break
        if capturing:
            collected.append(line)
    return collected


def _extract_candidate_stories(lines: list[str]) -> list[dict[str, str]]:
    stories = []
    for line in lines:
        lowered = line.lower()
        if any(term in lowered for term in ["must", "should", "need", "support", "allow", "require"]):
            stories.append({"statement": line})
    return stories[:12]


def _extract_scope_highlights(lines: list[str]) -> list[str]:
    section_lines = _collect_section_lines(lines, ["features and functionalities", "scope of work", "project objective"], ["future scope", "deliverables", "technology stack", "project development process", "team configuration"])
    highlights = []
    for line in section_lines:
        lowered = line.lower()
        if any(term in lowered for term in ["must", "should", "support", "provide", "implement", "automate"]):
            highlights.append(line)
    return highlights[:15]


def _extract_assumptions(lines: list[str]) -> list[str]:
    section_lines = _collect_section_lines(lines, ["assumptions and exclusions", "assumptions", "exclusions"], ["contact details", "section j", "payment terms"])
    assumptions = [line for line in section_lines if len(line) > 20 and not line.lower().startswith("section ")]
    return assumptions[:12]


def _extract_team_roles(lines: list[str]) -> list[str]:
    text = " ".join(lines).lower()
    roles = [role.title() for role in TEAM_ROLE_KEYWORDS if role in text]
    return sorted(set(roles))


def _extract_team_roles_from_rows(rows: list[dict[str, Any]]) -> list[str]:
    roles: set[str] = set()
    for row in rows:
        for key in ("role", "user_role", "actor", "owner", "resource"):
            value = str(row.get(key, "")).strip()
            if value:
                roles.add(value.title())
    return sorted(roles)


def _extract_tech_stack(lines: list[str]) -> dict[str, list[str]]:
    section_lines = _collect_section_lines(lines, ["technology stack", "preferred stack alignment", "technical approach"], ["project development process", "team configuration", "timeline and costing"])
    text = " ".join(section_lines or lines).lower()
    stack: dict[str, list[str]] = {}
    for category, keywords in STACK_KEYWORDS.items():
        matches = [keyword for keyword in keywords if keyword in text]
        if matches:
            stack[category] = sorted(set(matches))
    return stack


def _extract_tech_stack_from_rows(rows: list[dict[str, Any]]) -> dict[str, list[str]]:
    text = " ".join(
        str(value)
        for row in rows
        for value in row.values()
        if str(value).strip()
    ).lower()
    stack: dict[str, list[str]] = {}
    for category, keywords in STACK_KEYWORDS.items():
        matches = [keyword for keyword in keywords if keyword in text]
        if matches:
            stack[category] = sorted(set(matches))
    return stack


def _infer_categories_from_text(text: str) -> list[str]:
    lowered = text.lower()
    categories = []
    for category, keywords in CATEGORY_KEYWORDS.items():
        if any(keyword in lowered for keyword in keywords):
            categories.append(category)
    return sorted(categories or ["core-platform"])


def _infer_modules_from_categories(categories: list[str]) -> list[str]:
    return sorted({MODULE_LABELS.get(category, "Core Platform") for category in categories})


def _rows_to_benchmark(document_path: Path, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not rows:
        return None

    combined_lines = [
        " | ".join(f"{key}: {value}" for key, value in row.items() if str(value).strip())
        for row in rows
    ]
    combined_text = "\n".join(combined_lines)

    feature_keys = ("feature", "feature_name", "requirement", "requirement_name", "item", "description", "task")
    module_keys = ("module", "module_name", "component", "section")
    role_keys = ("role", "user_role", "actor", "owner", "resource")
    hour_keys = ("be", "hours", "estimated_hours", "backend_hours", "effort_hours")
    story_point_keys = ("story_points", "points", "sp")
    phase_keys = ("mvp", "phase", "release", "priority")

    stories: list[dict[str, str]] = []
    scope_highlights: list[str] = []
    feature_benchmarks: list[dict[str, Any]] = []
    module_names: set[str] = set()
    team_roles: set[str] = set()
    phases: set[str] = set()
    total_hours = 0.0
    total_story_points = 0.0

    for row in rows:
        feature_text = ""
        for key in feature_keys:
            candidate = str(row.get(key, "")).strip()
            if candidate:
                feature_text = candidate
                break

        detail_text = feature_text
        extra_description = str(row.get("description", "")).strip()
        if extra_description and extra_description not in detail_text:
            detail_text = f"{feature_text}: {extra_description}" if feature_text else extra_description

        if detail_text:
            stories.append({"statement": detail_text})
            scope_highlights.append(detail_text)

        for key in module_keys:
            candidate = str(row.get(key, "")).strip()
            if candidate:
                module_names.add(candidate)
                break

        for key in role_keys:
            candidate = str(row.get(key, "")).strip()
            if candidate:
                team_roles.add(candidate.title())
                break

        for key in phase_keys:
            candidate = str(row.get(key, "")).strip()
            if candidate:
                phases.add(candidate)

        for key in hour_keys:
            value = _to_float(row.get(key))
            if value is not None:
                total_hours += value
                if detail_text and _is_clean_feature_reference(detail_text):
                    feature_benchmarks.append(
                        {
                            "module": next((str(row.get(key, "")).strip() for key in module_keys if str(row.get(key, "")).strip()), ""),
                            "feature": detail_text,
                            "hours": round(value, 2),
                            "role": next((str(row.get(key, "")).strip() for key in role_keys if str(row.get(key, "")).strip()), ""),
                            "phase": next((str(row.get(key, "")).strip() for key in phase_keys if str(row.get(key, "")).strip()), ""),
                            "source": str(document_path),
                        }
                    )
                break

        for key in story_point_keys:
            value = _to_float(row.get(key))
            if value is not None:
                total_story_points += value
                break

    if total_hours <= 0:
        return None

    categories = _infer_categories_from_text(combined_text)
    modules = sorted(module_names) or _infer_modules_from_categories(categories)
    project_name = document_path.stem.replace("_", " ").strip() or "Spreadsheet Benchmark"

    benchmark = {
        "name": project_name,
        "client": "",
        "industry": _extract_industry(combined_lines) or "Sales Benchmark Spreadsheet",
        "categories": categories,
        "modules": modules,
        "domainSignals": sorted({keyword for keywords in CATEGORY_KEYWORDS.values() for keyword in keywords if keyword in combined_text.lower()}),
        "complexityBand": _complexity_band_from_hours(int(round(total_hours))),
        "actualHours": int(round(total_hours)),
        "actualStoryPoints": int(round(total_story_points)) if total_story_points > 0 else int(max(8, round(total_hours / 6))),
        "timelineWeeks": "",
        "costUSD": None,
        "teamRoles": sorted(team_roles) or _extract_team_roles_from_rows(rows),
        "techStack": _extract_tech_stack_from_rows(rows),
        "scopeHighlights": scope_highlights[:20],
        "assumptions": [f"Benchmark spreadsheet phases: {', '.join(sorted(phases))}"] if phases else [],
        "stories": stories[:20],
        "featureBenchmarks": feature_benchmarks[:40],
        "sourceType": document_path.suffix.lower().lstrip(".") or "spreadsheet",
        "source": str(document_path),
    }
    benchmark["embeddingText"] = _build_benchmark_embedding_text(benchmark)
    return benchmark


def _build_benchmark_embedding_text(project: dict[str, Any]) -> str:
    stack_parts: list[str] = []
    for category, values in project.get("techStack", {}).items():
        if values:
            stack_parts.append(f"{category}: {' '.join(str(item) for item in values)}")

    sections = [
        str(project.get("name", "")),
        str(project.get("industry", "")),
        " ".join(project.get("categories", [])),
        " ".join(project.get("modules", [])),
        " ".join(project.get("domainSignals", [])),
        " ".join(item.get("statement", "") for item in project.get("stories", []) if isinstance(item, dict)),
        " ".join(
            f"{item.get('module', '')} {item.get('feature', '')}"
            for item in project.get("featureBenchmarks", [])
            if isinstance(item, dict)
        ),
        " ".join(project.get("scopeHighlights", [])),
        " ".join(project.get("assumptions", [])),
        " ".join(project.get("teamRoles", [])),
        " ".join(stack_parts),
    ]
    return "\n".join(part for part in sections if part.strip())


def _build_requirement_query_text(requirements: list[dict[str, Any]], nlp_summary: dict[str, Any]) -> str:
    requirement_lines = [
        f"{item.get('module', 'Core Platform')} {item.get('category', '')} {item.get('statement', '')}".strip()
        for item in requirements
        if item.get("statement")
    ]
    context_lines = [
        " ".join(str(item) for item in nlp_summary.get("domainSignals", [])),
        " ".join(str(item) for item in nlp_summary.get("functionalSignals", [])),
        " ".join(str(item) for item in nlp_summary.get("nonFunctionalSignals", [])),
        " ".join(str(item) for item in nlp_summary.get("ambiguitySignals", [])),
    ]
    return "\n".join(line for line in [*requirement_lines, *context_lines] if line.strip())


def _stable_benchmark_id(project: dict[str, Any]) -> int:
    fingerprint = "|".join(
        [
            str(project.get("source", "")),
            str(project.get("name", "")),
            str(project.get("industry", "")),
            str(project.get("actualHours", "")),
        ]
    )
    digest = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()
    return int(digest[:15], 16)


def _score_feature_reference(
    module_name: str,
    query_text: str,
    reference: dict[str, Any],
) -> float:
    module_lower = module_name.lower()
    reference_module = str(reference.get("module", "")).strip().lower()
    reference_text = " ".join(
        str(reference.get(key, "")).strip()
        for key in ("feature", "notes", "description")
    ).strip()
    query_tokens = _tokenize(query_text)
    reference_tokens = _tokenize(reference_text)
    overlap = len(query_tokens & reference_tokens)

    score = overlap * 0.5
    if module_lower and reference_module and module_lower == reference_module:
        score += 1.5
    elif module_lower and reference_module and (module_lower in reference_module or reference_module in module_lower):
        score += 1.0
    if reference.get("hours") not in (None, "", 0):
        score += 0.2
    return score


def _derive_feature_references(
    requirements: list[dict[str, Any]],
    benchmark_project: dict[str, Any],
    *,
    limit: int = 8,
) -> list[dict[str, Any]]:
    requirement_groups: dict[str, list[str]] = {}
    for requirement in requirements:
        module_name = str(requirement.get("module", "Core Platform")).strip() or "Core Platform"
        statement = str(requirement.get("statement", "")).strip()
        if statement:
            requirement_groups.setdefault(module_name, []).append(statement)

    raw_references = [
        item
        for item in (benchmark_project.get("featureBenchmarks", []) or [])
        if _is_clean_feature_reference(str(item.get("feature", "")))
    ]
    if not raw_references:
        return []

    scored_references: list[dict[str, Any]] = []
    for module_name, statements in requirement_groups.items():
        query_text = " ".join(statements)
        for reference in raw_references:
            reference_feature = str(reference.get("feature", "")).strip()
            if not reference_feature:
                continue
            score = _score_feature_reference(module_name, query_text, reference)
            if score <= 0:
                continue
            scored_references.append(
                {
                    "module": module_name,
                    "feature": reference_feature,
                    "referenceHours": reference.get("hours"),
                    "sourceProject": benchmark_project.get("name", ""),
                    "source": benchmark_project.get("source", ""),
                    "phase": reference.get("phase", ""),
                    "role": reference.get("role", ""),
                    "score": round(score, 3),
                }
            )

    scored_references.sort(
        key=lambda item: (item["score"], float(item.get("referenceHours") or 0)),
        reverse=True,
    )
    deduped: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for item in scored_references:
        key = (item["module"].lower(), item["feature"].lower())
        if key in seen:
            continue
        deduped.append(item)
        seen.add(key)
        if len(deduped) >= limit:
            break
    return deduped


def load_sales_benchmark_projects(directory: str | Path | None = None) -> list[dict[str, Any]]:
    sales_dir = Path(directory) if directory else DEFAULT_SALES_BENCHMARK_DIR
    if not sales_dir.exists():
        return []
    benchmarks: list[dict[str, Any]] = []
    document_paths = (
        sorted(sales_dir.glob("*.docx"))
        + sorted(sales_dir.glob("*.pdf"))
        + sorted(sales_dir.glob("*.csv"))
        + sorted(sales_dir.glob("*.xlsx"))
    )
    for document_path in document_paths:
        suffix = document_path.suffix.lower()
        if suffix == ".csv":
            benchmark = _rows_to_benchmark(document_path, _extract_csv_rows(document_path))
            if benchmark:
                benchmarks.append(benchmark)
            continue
        if suffix == ".xlsx":
            benchmark = _rows_to_benchmark(document_path, _extract_xlsx_rows(document_path))
            if benchmark:
                benchmarks.append(benchmark)
            continue
        lines = _extract_docx_text(document_path) if suffix == ".docx" else _extract_pdf_text(document_path)
        if not lines:
            continue
        full_text = "\n".join(lines)
        hours = _extract_first_number(r"(\d+(?:\.\d+)?)\s*(?:hours|hrs|person-hours)", full_text)
        person_weeks = _extract_first_number(r"(\d+(?:\.\d+)?)\s*(?:person-weeks|person weeks|weeks)", full_text)
        story_points = _extract_first_number(r"(\d+(?:\.\d+)?)\s*(?:story points|points)", full_text)
        cost_usd = _extract_cost_usd(full_text)
        timeline_weeks = _extract_timeline_weeks(full_text)
        if hours is None and person_weeks is not None:
            hours = round(person_weeks * 40)
        if hours is None:
            continue
        categories = _infer_categories_from_text(full_text)
        modules = _infer_modules_from_categories(categories)
        stories = _extract_candidate_stories(lines)
        scope_highlights = _extract_scope_highlights(lines)
        assumptions = _extract_assumptions(lines)
        team_roles = _extract_team_roles(lines)
        tech_stack = _extract_tech_stack(lines)
        benchmark = {
            "name": _extract_project_name(lines, document_path),
            "client": _extract_client_name(lines),
            "industry": _extract_industry(lines),
            "categories": categories,
            "modules": modules,
            "domainSignals": sorted({keyword for keywords in CATEGORY_KEYWORDS.values() for keyword in keywords if keyword in full_text.lower()}),
            "complexityBand": _complexity_band_from_hours(int(hours)),
            "actualHours": int(hours),
            "actualStoryPoints": int(story_points or max(8, round(hours / 6))),
            "timelineWeeks": timeline_weeks,
            "costUSD": cost_usd,
            "teamRoles": team_roles,
            "techStack": tech_stack,
            "scopeHighlights": scope_highlights,
            "assumptions": assumptions,
            "stories": stories or [{"statement": line} for line in lines[:8]],
            "featureBenchmarks": [],
            "sourceType": suffix.lstrip("."),
            "source": str(document_path),
        }
        benchmark["embeddingText"] = _build_benchmark_embedding_text(benchmark)
        benchmarks.append(benchmark)
    return benchmarks


def build_benchmark_index_records(
    *,
    sales_directory: str | Path | None = None,
    path: str | Path | None = None,
    model: str = DEFAULT_EMBEDDING_MODEL,
) -> list[dict[str, Any]]:
    source_projects = load_sales_benchmark_projects(sales_directory)
    if not source_projects:
        source_projects = load_benchmark_projects(path)

    prepared_records: list[dict[str, Any]] = []
    embedding_texts: list[str] = []
    for project in source_projects:
        embedding_text = project.get("embeddingText") or _build_benchmark_embedding_text(project)
        prepared_records.append(
            {
                **project,
                "embeddingText": embedding_text,
                "qdrantId": _stable_benchmark_id(project),
            }
        )
        embedding_texts.append(embedding_text)

    vectors = embed_texts(embedding_texts, model=model) if embedding_texts else []
    for record, vector in zip(prepared_records, vectors):
        record["embeddingVector"] = vector

    return prepared_records


def index_benchmarks_to_qdrant(
    *,
    sales_directory: str | Path | None = None,
    path: str | Path | None = None,
    model: str = DEFAULT_EMBEDDING_MODEL,
    collection_name: str = QDRANT_COLLECTION_BENCHMARKS,
) -> dict[str, Any]:
    records = build_benchmark_index_records(
        sales_directory=sales_directory,
        path=path,
        model=model,
    )
    qdrant_result = upsert_records_to_qdrant_with_status(records, collection_name=collection_name)
    source_projects = load_sales_benchmark_projects(sales_directory)
    return {
        "collectionName": collection_name,
        "indexedCount": qdrant_result.get("indexedCount", 0),
        "recordCount": len(records),
        "qdrantEnabled": bool(qdrant_result.get("ok")),
        "source": "sales_benchmarks" if sales_directory or source_projects else "historical_projects",
        "qdrantStatus": qdrant_status(),
        "collectionStatus": qdrant_collection_status(collection_name),
        "error": qdrant_result.get("error", ""),
    }


def benchmark_index_status(
    *,
    sales_directory: str | Path | None = None,
    path: str | Path | None = None,
    collection_name: str = QDRANT_COLLECTION_BENCHMARKS,
) -> dict[str, Any]:
    sales_projects = load_sales_benchmark_projects(sales_directory)
    fallback_projects = [] if sales_projects else load_benchmark_projects(path)
    return {
        "collectionName": collection_name,
        "recordCount": len(sales_projects or fallback_projects),
        "source": "sales_benchmarks" if sales_projects else "historical_projects",
        "qdrantStatus": qdrant_status(),
        "collectionStatus": qdrant_collection_status(collection_name),
    }


def score_benchmark_similarity(requirements: list[dict[str, Any]], nlp_summary: dict[str, Any], benchmark_project: dict[str, Any]) -> dict[str, Any]:
    requirement_categories = {item.get("category", "") for item in requirements if item.get("category")}
    requirement_modules = {item.get("module", "") for item in requirements if item.get("module")}
    requirement_tokens = set()
    for item in requirements:
        requirement_tokens.update(_tokenize(str(item.get("statement", ""))))

    benchmark_categories = set(benchmark_project.get("categories", []))
    benchmark_modules = set(benchmark_project.get("modules", []))
    benchmark_tokens = set()
    for story in benchmark_project.get("stories", []):
        benchmark_tokens.update(_tokenize(str(story.get("statement", ""))))

    nlp_domain_signals = set(nlp_summary.get("domainSignals", []))
    benchmark_domain_signals = set(benchmark_project.get("domainSignals", []))
    benchmark_stack_tokens = set()
    for values in benchmark_project.get("techStack", {}).values():
        benchmark_stack_tokens.update(values)
    benchmark_scope_tokens = set()
    for item in benchmark_project.get("scopeHighlights", []):
        benchmark_scope_tokens.update(_tokenize(item))

    category_overlap = requirement_categories & benchmark_categories
    module_overlap = requirement_modules & benchmark_modules
    token_overlap = requirement_tokens & benchmark_tokens
    domain_overlap = nlp_domain_signals & benchmark_domain_signals
    stack_overlap = requirement_tokens & benchmark_stack_tokens
    scope_overlap = requirement_tokens & benchmark_scope_tokens

    score = 0.0
    score += len(category_overlap) * 0.35
    score += len(module_overlap) * 0.3
    score += min(len(token_overlap), 8) * 0.08
    score += len(domain_overlap) * 0.18
    score += min(len(stack_overlap), 3) * 0.1
    score += min(len(scope_overlap), 4) * 0.06
    if benchmark_project.get("complexityBand") in {"medium", "high"} and len(requirements) >= 5:
        score += 0.2

    semantic_similarity = float(benchmark_project.get("semanticSimilarity", 0.0) or 0.0)
    weighted_score = (score * 0.72) + (max(0.0, semantic_similarity) * 4.0)

    return {
        "projectName": benchmark_project.get("name", ""),
        "industry": benchmark_project.get("industry", ""),
        "score": round(weighted_score, 2),
        "ruleScore": round(score, 2),
        "semanticSimilarity": round(semantic_similarity, 4),
        "retrievalSource": benchmark_project.get("retrievalSource", "local_fallback"),
        "matchedCategories": sorted(category_overlap),
        "matchedModules": sorted(module_overlap),
        "matchedSignals": sorted(domain_overlap),
        "matchedStack": sorted(stack_overlap),
        "referenceHours": int(benchmark_project.get("actualHours", 0) or 0),
        "referenceStoryPoints": int(benchmark_project.get("actualStoryPoints", 0) or 0),
        "complexityBand": benchmark_project.get("complexityBand", "unknown"),
        "timelineWeeks": benchmark_project.get("timelineWeeks", ""),
        "costUSD": benchmark_project.get("costUSD"),
        "teamRoles": benchmark_project.get("teamRoles", []),
        "techStack": benchmark_project.get("techStack", {}),
        "scopeHighlights": benchmark_project.get("scopeHighlights", []),
        "assumptions": benchmark_project.get("assumptions", []),
        "featureReferences": _derive_feature_references(requirements, benchmark_project),
    }


def find_similar_benchmarks(requirements: list[dict[str, Any]], nlp_summary: dict[str, Any], *, limit: int = 3, path: str | Path | None = None, sales_directory: str | Path | None = None) -> list[dict[str, Any]]:
    source_projects = load_sales_benchmark_projects(sales_directory)
    if not source_projects:
        source_projects = load_benchmark_projects(path)
    query_text = _build_requirement_query_text(requirements, nlp_summary)
    ranked_projects = rank_records_by_semantic_similarity(
        query_text,
        [
            {
                **project,
                "embeddingText": project.get("embeddingText") or _build_benchmark_embedding_text(project),
            }
            for project in source_projects
        ],
        model=DEFAULT_EMBEDDING_MODEL,
    )
    scored = [score_benchmark_similarity(requirements, nlp_summary, project) for project in ranked_projects]
    ranked = [item for item in scored if item["score"] > 0]
    ranked.sort(
        key=lambda item: (item["score"], item.get("semanticSimilarity", 0.0), item["referenceHours"]),
        reverse=True,
    )
    return ranked[:limit]


def build_historical_estimate_guidance(requirements: list[dict[str, Any]], module_estimates: list[dict[str, Any]], nlp_summary: dict[str, Any], *, path: str | Path | None = None, sales_directory: str | Path | None = None) -> dict[str, Any]:
    sales_projects = load_sales_benchmark_projects(sales_directory)
    matches = find_similar_benchmarks(requirements, nlp_summary, path=path, sales_directory=sales_directory)
    current_hours = sum(item.get("hours", 0) for item in module_estimates)
    current_story_points = sum(item.get("storyPoints", 0) for item in module_estimates)

    if not matches:
        return {
            "estimateMethod": "rule-based",
            "benchmarkMatches": [],
            "featureBenchmarkReferences": [],
            "historicalEstimateNotes": "No benchmark matches were available for this estimate.",
            "benchmarkAdjustedHours": current_hours,
            "benchmarkAdjustedStoryPoints": current_story_points,
        }

    reference_hours = [item["referenceHours"] for item in matches if item["referenceHours"] > 0]
    reference_story_points = [item["referenceStoryPoints"] for item in matches if item["referenceStoryPoints"] > 0]
    average_reference_hours = round(sum(reference_hours) / len(reference_hours)) if reference_hours else current_hours
    average_reference_story_points = round(sum(reference_story_points) / len(reference_story_points)) if reference_story_points else current_story_points
    blended_hours = round((current_hours * 0.65) + (average_reference_hours * 0.35))
    blended_story_points = round((current_story_points * 0.7) + (average_reference_story_points * 0.3))

    top_match = matches[0]
    notes = (
        f"Historical guidance blended the current estimate with {len(matches)} similar benchmark project(s). "
        f"Top match: {top_match['projectName']} ({top_match['industry']}) with similarity {top_match['score']}."
    )
    notes += f" Retrieval source: {top_match.get('retrievalSource', 'local_fallback')}."
    if sales_projects:
        notes += " Source: trusted sales-team DOCX benchmarks."
    else:
        notes += " Source: fallback seed benchmark dataset."

    feature_reference_candidates: list[dict[str, Any]] = []
    for match in matches:
        for reference in match.get("featureReferences", []) or []:
            feature_reference_candidates.append(reference)
    feature_reference_candidates.sort(
        key=lambda item: (float(item.get("score") or 0), float(item.get("referenceHours") or 0)),
        reverse=True,
    )
    feature_benchmark_references: list[dict[str, Any]] = []
    seen_feature_refs: set[tuple[str, str]] = set()
    for reference in feature_reference_candidates:
        key = (
            str(reference.get("module", "")).strip().lower(),
            str(reference.get("feature", "")).strip().lower(),
        )
        if not key[1] or key in seen_feature_refs:
            continue
        feature_benchmark_references.append(reference)
        seen_feature_refs.add(key)
        if len(feature_benchmark_references) >= 12:
            break

    return {
        "estimateMethod": "historical-guided",
        "benchmarkMatches": matches,
        "featureBenchmarkReferences": feature_benchmark_references,
        "historicalEstimateNotes": notes,
        "benchmarkAdjustedHours": blended_hours,
        "benchmarkAdjustedStoryPoints": blended_story_points,
    }
