from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .parsers.docx_parser import extract_docx_from_bytes, extract_markdown_from_docx
from .parsers.email_parser import extract_eml_from_bytes, extract_text_from_eml
from .parsers.pdf_parser import extract_pdf_from_bytes, extract_markdown_from_pdf
from .parsers.text_parser import extract_text_from_bytes
from .preprocessors.text_cleaner import normalize_lines
from .validators.input_validator import DOC_PARSER_ENV, SUPPORTED_EXTENSIONS, validate_extension


COMPLIANCE_TERMS = ("GDPR", "HIPAA", "PCI-DSS", "SOC2", "ISO 27001")
SECURITY_TERMS = ("SSO", "MFA", "RBAC", "OAuth", "encryption", "audit log", "JWT", "role-based")
PERFORMANCE_TERMS = ("latency", "uptime", "response time", "concurrent", "throughput", "availability", "SLA")
TECHNOLOGY_TERMS = (
    "React",
    "Next.js",
    "Angular",
    "Vue",
    "Node.js",
    "FastAPI",
    "Django",
    "Python",
    "Java",
    "PostgreSQL",
    "MySQL",
    "MongoDB",
    "Redis",
    "AWS",
    "Azure",
    "GCP",
    "Docker",
    "Kubernetes",
)
INDUSTRY_KEYWORDS = {
    "Healthcare": ("healthcare", "hospital", "clinic", "patient", "pharmacy", "emr"),
    "Finance": ("finance", "fintech", "bank", "wallet", "payment", "invoice"),
    "E-commerce": ("e-commerce", "ecommerce", "store", "cart", "checkout", "catalog"),
    "Education": ("education", "school", "student", "teacher", "learning", "lms"),
    "Logistics": ("logistics", "warehouse", "shipment", "fleet", "delivery", "inventory"),
    "Government": ("government", "agency", "citizen", "public sector", "department"),
}


def _extract_labeled_value(text: str, labels: tuple[str, ...]) -> str | None:
    for label in labels:
        pattern = rf"(?im)^\s*(?:[-*]\s*)?{re.escape(label)}\s*[:\-]\s*(.+?)\s*$"
        match = re.search(pattern, text)
        if match:
            value = match.group(1).strip()
            if value:
                return value
    return None


def _extract_first_matching_line(text: str, patterns: tuple[str, ...]) -> str | None:
    for line in normalize_lines(text):
        lowered = line.lower()
        if any(pattern in lowered for pattern in patterns):
            return line.strip()
    return None


def _extract_project_type(text: str) -> str:
    lowered = text.lower()
    if any(keyword in lowered for keyword in ("migration", "migrate")):
        return "Migration"
    if any(keyword in lowered for keyword in ("integration", "integrate", "api sync", "third-party")):
        return "Integration"
    if any(keyword in lowered for keyword in ("enhancement", "enhance", "upgrade", "improvement", "revamp")):
        return "Enhancement"
    if any(keyword in lowered for keyword in ("build", "develop", "create", "new platform", "new system")):
        return "New Development"
    return "Unclassified"


def _extract_industry_domain(text: str) -> str | None:
    lowered = text.lower()
    for domain, keywords in INDUSTRY_KEYWORDS.items():
        if any(keyword in lowered for keyword in keywords):
            return domain
    return None


def _extract_unique_terms(text: str, terms: tuple[str, ...]) -> list[str]:
    lowered = text.lower()
    matches: list[str] = []
    seen: set[str] = set()
    for term in terms:
        if term.lower() in lowered and term.lower() not in seen:
            matches.append(term)
            seen.add(term.lower())
    return matches


def _extract_stakeholder_contacts(text: str) -> list[str]:
    contacts: list[str] = []
    seen: set[str] = set()

    labeled = _extract_labeled_value(
        text,
        ("Client", "Client Name", "Stakeholder", "Stakeholder Name", "Primary Contact", "Contact Person"),
    )
    if labeled:
        seen.add(labeled.lower())
        contacts.append(labeled)

    for email in re.findall(r"[\w.+-]+@[\w.-]+\.\w+", text):
        lowered = email.lower()
        if lowered not in seen:
            contacts.append(email)
            seen.add(lowered)

    return contacts[:5]


def _extract_budget_range(text: str) -> str | None:
    labeled = _extract_labeled_value(text, ("Budget", "Budget Range", "Estimated Budget"))
    if labeled:
        return labeled
    match = re.search(r"(?i)(USD|INR|\$|Rs\.?)\s?[\d,]+(?:\s?-\s?(?:USD|INR|\$|Rs\.?)?\s?[\d,]+)?", text)
    return match.group(0).strip() if match else None


def _extract_timeline_constraints(text: str) -> str | None:
    labeled = _extract_labeled_value(text, ("Timeline", "Timeline Constraint", "Deadline", "Submission Deadline", "Target Go-Live"))
    if labeled:
        return labeled
    return _extract_first_matching_line(text, ("deadline", "go-live", "launch", "within ", "weeks", "months"))


def _extract_success_criteria(text: str) -> list[str]:
    labeled = _extract_labeled_value(text, ("Success Criteria", "Success Metric", "Acceptance Criteria"))
    if labeled:
        return [part.strip() for part in re.split(r";|,|\|", labeled) if part.strip()][:4]

    criteria: list[str] = []
    for line in normalize_lines(text):
        lowered = line.lower()
        if any(token in lowered for token in ("success", "reduce", "increase", "improve", "target", "kpi")):
            criteria.append(line.strip())
        if len(criteria) == 4:
            break
    return criteria


def _extract_objectives(text: str) -> list[str]:
    objectives: list[str] = []
    labeled = _extract_labeled_value(text, ("Business Objective", "Business Objectives", "Objective", "Objectives", "Goals"))
    if labeled:
        return [part.strip() for part in re.split(r";|,|\|", labeled) if part.strip()][:5]

    for line in normalize_lines(text):
        lowered = line.lower()
        if any(token in lowered for token in ("objective", "goal", "improve", "reduce", "increase", "automate", "streamline")):
            objectives.append(line.strip())
        if len(objectives) == 5:
            break
    return objectives


def _extract_scope_statement(document: dict[str, Any]) -> str | None:
    lines = [str(line).strip() for line in document.get("lines", []) if str(line).strip()]
    for line in lines:
        if len(line) >= 12:
            return line
    raw = str(document.get("raw", "")).strip()
    if raw:
        return raw[:240].strip()
    return None


def _build_generated_project_id(document: dict[str, Any], project_id: int | None) -> str:
    if project_id is not None:
        return f"PRJ-{project_id:05d}"
    title = Path(str(document.get("title", "project"))).stem
    cleaned = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").upper() or "PROJECT"
    return f"PRJ-{cleaned[:24]}"


def build_project_intake(document: dict[str, Any], project_id: int | None = None) -> dict[str, Any]:
    raw_text = str(document.get("raw", ""))
    project_name = (
        _extract_labeled_value(raw_text, ("Project Name", "Project"))
        or Path(str(document.get("title", "Project"))).stem
    )
    stakeholder_contacts = _extract_stakeholder_contacts(raw_text)
    project_type = _extract_project_type(raw_text)
    industry_domain = (
        _extract_labeled_value(raw_text, ("Industry Domain", "Domain", "Industry"))
        or _extract_industry_domain(raw_text)
    )
    initial_scope_statement = _extract_scope_statement(document)
    mandatory_fields = {
        "project_name": bool(project_name),
        "client_or_stakeholder_name": bool(stakeholder_contacts),
        "project_type": project_type != "Unclassified",
        "initial_scope_statement": bool(initial_scope_statement),
    }

    return {
        "projectId": _build_generated_project_id(document, project_id),
        "intakeTimestamp": datetime.now(timezone.utc).isoformat(),
        "version": "1.0",
        "inputSources": [str(document.get("sourceType", "")), "Client brief/RFP document"],
        "projectInformation": {
            "project_name": project_name,
            "client_or_stakeholder_name": stakeholder_contacts[0] if stakeholder_contacts else None,
            "stakeholder_contacts": stakeholder_contacts,
            "submission_deadline": _extract_labeled_value(raw_text, ("Submission Deadline", "Deadline")),
            "project_type": project_type,
            "industry_domain": industry_domain,
            "budget_range": _extract_budget_range(raw_text),
            "timeline_constraints": _extract_timeline_constraints(raw_text),
            "success_criteria": _extract_success_criteria(raw_text),
            "initial_scope_statement": initial_scope_statement,
        },
        "technicalContext": {
            "existing_systems_or_platforms": [
                item.strip() for item in re.split(r";|,|\|", _extract_labeled_value(raw_text, ("Existing Systems", "Current Systems", "Platforms")) or "")
                if item.strip()
            ],
            "technology_preferences_or_constraints": _extract_unique_terms(raw_text, TECHNOLOGY_TERMS),
            "integration_requirements": [
                line for line in normalize_lines(raw_text)
                if any(token in line.lower() for token in ("integration", "api", "webhook", "third-party"))
            ][:5],
            "compliance_requirements": _extract_unique_terms(raw_text, COMPLIANCE_TERMS),
            "performance_requirements": [
                line for line in normalize_lines(raw_text)
                if any(token in line.lower() for token in PERFORMANCE_TERMS)
            ][:4],
            "security_requirements": [
                line for line in normalize_lines(raw_text)
                if any(token in line.lower() for token in tuple(term.lower() for term in SECURITY_TERMS))
            ][:4],
        },
        "businessContext": {
            "business_objectives": _extract_objectives(raw_text),
            "target_users_or_audience": [
                item.strip() for item in re.split(r";|,|\|", _extract_labeled_value(raw_text, ("Target Users", "Users", "Audience")) or "")
                if item.strip()
            ],
            "geographic_scope": _extract_labeled_value(raw_text, ("Geographic Scope", "Region", "Geography")),
            "expected_transaction_volume": _extract_labeled_value(raw_text, ("Transaction Volume", "Expected Volume", "Expected Transaction Volume")),
            "growth_projections": _extract_labeled_value(raw_text, ("Growth Projections", "Growth", "Scalability")),
        },
        "validation": {
            "all_mandatory_fields_populated": all(mandatory_fields.values()),
            "at_least_one_stakeholder_contact_identified": bool(stakeholder_contacts),
            "project_type_classified": project_type != "Unclassified",
            "initial_scope_statement_captured": bool(initial_scope_statement),
            "missing_mandatory_fields": [key for key, present in mandatory_fields.items() if not present],
        },
    }


def read_supported_file(file_path: str | Path) -> dict[str, str | list[str]]:
    absolute_path = Path(file_path).resolve()
    suffix = validate_extension(absolute_path.suffix.lower())

    if suffix in {".txt", ".md"}:
        raw = absolute_path.read_text(encoding="utf-8")
    elif suffix == ".pdf":
        raw = extract_markdown_from_pdf(absolute_path)
    elif suffix == ".docx":
        raw = extract_markdown_from_docx(absolute_path)
    else:
        raw = extract_text_from_eml(absolute_path)

    return {
        "source": str(absolute_path),
        "sourceType": suffix or ".txt",
        "title": absolute_path.name,
        "raw": raw,
        "lines": normalize_lines(raw),
    }


def read_uploaded_bytes(filename: str, content: bytes) -> dict[str, str | list[str]]:
    suffix = validate_extension(Path(filename).suffix.lower())
    temp_path = Path(filename)

    if suffix in {".txt", ".md"}:
        raw = extract_text_from_bytes(content)
    elif suffix == ".pdf":
        raw = extract_pdf_from_bytes(content)
    elif suffix == ".docx":
        raw = extract_docx_from_bytes(content)
    else:
        raw = extract_eml_from_bytes(content)

    return {
        "source": "upload",
        "sourceType": suffix or ".txt",
        "title": temp_path.name,
        "raw": raw,
        "lines": normalize_lines(raw),
    }
