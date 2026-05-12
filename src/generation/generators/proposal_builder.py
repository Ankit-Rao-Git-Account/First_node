from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from html import escape
from io import BytesIO
from typing import Any

from docx import Document
from openpyxl import load_workbook
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.platypus import (
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)


@dataclass
class ProposalSummary:
    phase_count: int
    module_count: int
    feature_count: int
    subtask_count: int
    fe_hours: int
    be_hours: int
    ai_hours: int
    qa_hours: int
    pm_hours: int

    @property
    def total_hours(self) -> int:
        return self.fe_hours + self.be_hours + self.ai_hours + self.qa_hours + self.pm_hours


@dataclass
class ProposalContext:
    domain: str
    summary: str
    business_goals: list[str]
    constraints: list[str]
    integrations: list[str]
    compliance_requirements: list[str]
    success_metrics: list[str]
    tech_stack: list[str]
    timeline_weeks: int | None = None
    confidence_score: int | None = None


def _to_int(value: Any) -> int:
    try:
        if value is None:
            return 0
        return int(float(value))
    except Exception:
        return 0


def _as_text_list(value: Any, *, key: str | None = None, limit: int | None = None) -> list[str]:
    out: list[str] = []
    for item in value or []:
        if isinstance(item, dict):
            if key:
                text = item.get(key)
            else:
                text = item.get("goal") or item.get("name") or item.get("notes") or item.get("constraint")
                if item.get("impact"):
                    text = f"{text}: {item.get('impact')}" if text else item.get("impact")
                elif item.get("notes") and item.get("name"):
                    text = f"{item.get('name')}: {item.get('notes')}"
        else:
            text = item
        cleaned = _clean_cell(text)
        if cleaned:
            out.append(cleaned)
        if limit and len(out) >= limit:
            break
    return out


def _proposal_context_from_analysis(analysis_context: dict[str, Any] | None) -> ProposalContext:
    context = analysis_context or {}
    domain_context = context.get("domainContext") or context.get("domain_context") or {}
    scope = context.get("scopeSummary") or context.get("scope_summary") or {}
    tech = context.get("recommendedTechStack") or context.get("recommended_tech_stack") or {}

    tech_items: list[str] = []
    if isinstance(tech, dict):
        for label, value in tech.items():
            if isinstance(value, str) and value.strip():
                tech_items.append(f"{label.replace('_', ' ').title()}: {value.strip()}")
            elif isinstance(value, list):
                joined = ", ".join(_as_text_list(value, limit=4))
                if joined:
                    tech_items.append(f"{label.replace('_', ' ').title()}: {joined}")
    elif isinstance(tech, list):
        tech_items = _as_text_list(tech, limit=8)

    return ProposalContext(
        domain=_clean_cell(domain_context.get("domain")) or "Digital Platform",
        summary=_clean_cell(domain_context.get("summary")) or "",
        business_goals=_as_text_list(domain_context.get("business_goals"), key="goal", limit=6),
        constraints=_as_text_list(domain_context.get("constraints"), limit=6),
        integrations=_as_text_list(domain_context.get("integrations"), limit=8),
        compliance_requirements=_as_text_list(domain_context.get("compliance_requirements"), limit=6),
        success_metrics=_as_text_list(domain_context.get("success_metrics"), limit=8),
        tech_stack=tech_items[:8],
        timeline_weeks=_to_int(scope.get("projectedDurationWeeks")) or None,
        confidence_score=_to_int(context.get("confidenceScore") or scope.get("confidenceScore")) or None,
    )


def summarize_estimation_workbook(xlsx_bytes: bytes) -> tuple[ProposalSummary, list[dict[str, str]]]:
    wb = load_workbook(filename=BytesIO(xlsx_bytes), data_only=True, read_only=True)
    ws = wb.active

    phase_set: set[str] = set()
    module_set: set[str] = set()
    feature_set: set[tuple[str, str, str]] = set()
    rows: list[dict[str, str]] = []

    fe_hours = 0
    be_hours = 0
    ai_hours = 0
    qa_hours = 0
    pm_hours = 0

    # Template headers are on row 3 in our generated workbook.
    # Data starts on row 4; phase separator rows are merged text in column A.
    for row_idx, values in enumerate(ws.iter_rows(min_row=4, values_only=True), start=4):
        phase = str(values[0] or "").strip()
        module = str(values[1] or "").strip()
        feature = str(values[2] or "").strip()
        subtask = str(values[3] or "").strip()

        # Skip phase separator rows and empty rows.
        if phase and not module and not feature and not subtask:
            phase_set.add(phase)
            continue
        if not any((phase, module, feature, subtask)):
            continue

        fe = _to_int(values[5] if len(values) > 5 else 0)
        be = _to_int(values[6] if len(values) > 6 else 0)
        ai = _to_int(values[7] if len(values) > 7 else 0)
        qa = _to_int(values[8] if len(values) > 8 else 0)
        pm = _to_int(values[9] if len(values) > 9 else 0)
        clean_phase = _clean_cell(phase) or "PHASE 1 - MVP"
        clean_module = _clean_cell(module) or "Core Platform"
        clean_feature = _clean_cell(feature)
        clean_subtask = _clean_cell(subtask)
        if not clean_feature or not clean_subtask:
            continue
        phase_set.add(clean_phase)
        module_set.add(clean_module)
        feature_set.add((clean_phase, clean_module, clean_feature))
        fe_hours += fe
        be_hours += be
        ai_hours += ai
        qa_hours += qa
        pm_hours += pm

        rows.append(
            {
                "phase": clean_phase,
                "module": clean_module,
                "feature": clean_feature,
                "subtask": clean_subtask,
                "complexity": str(values[4] or "").strip() if len(values) > 4 else "",
                "fe": str(fe),
                "be": str(be),
                "ai": str(ai),
                "qa": str(qa),
                "pm": str(pm),
                "notes": str(values[10] or "").strip() if len(values) > 10 else "",
            }
        )

    summary = ProposalSummary(
        phase_count=max(1, len(phase_set)),
        module_count=max(1, len(module_set)),
        feature_count=max(1, len(feature_set)),
        subtask_count=max(1, len(rows)),
        fe_hours=fe_hours,
        be_hours=be_hours,
        ai_hours=ai_hours,
        qa_hours=qa_hours,
        pm_hours=pm_hours,
    )
    return summary, rows


def _clean_cell(value: Any) -> str:
    text = " ".join(str(value or "").replace("|", "/").split())
    lowered = text.lower()
    if "_truncated" in lowered and "type" in lowered:
        return ""
    return text


def _group_workbook_rows(rows: list[dict[str, str]]) -> list[dict[str, Any]]:
    phases: list[dict[str, Any]] = []
    phase_lookup: dict[str, dict[str, Any]] = {}

    for row in rows:
        phase_name = _clean_cell(row.get("phase")) or "PHASE 1 - MVP"
        module_name = _clean_cell(row.get("module")) or "Core Platform"
        feature_name = _clean_cell(row.get("feature"))
        subtask_text = _clean_cell(row.get("subtask"))
        if not feature_name or not subtask_text:
            continue

        phase = phase_lookup.get(phase_name)
        if phase is None:
            phase = {"name": phase_name, "modules": [], "_module_lookup": {}}
            phases.append(phase)
            phase_lookup[phase_name] = phase

        module_lookup = phase["_module_lookup"]
        module = module_lookup.get(module_name)
        if module is None:
            module = {"name": module_name, "features": [], "_feature_lookup": {}}
            phase["modules"].append(module)
            module_lookup[module_name] = module

        feature_lookup = module["_feature_lookup"]
        feature = feature_lookup.get(feature_name)
        if feature is None:
            feature = {"name": feature_name, "subtasks": []}
            module["features"].append(feature)
            feature_lookup[feature_name] = feature

        feature["subtasks"].append(
            {
                "description": subtask_text,
                "complexity": _clean_cell(row.get("complexity")) or "Medium",
                "fe": _clean_cell(row.get("fe")) or "0",
                "be": _clean_cell(row.get("be")) or "0",
                "ai": _clean_cell(row.get("ai")) or "0",
                "qa": _clean_cell(row.get("qa")) or "0",
                "pm": _clean_cell(row.get("pm")) or "0",
                "notes": _clean_cell(row.get("notes")),
            }
        )

    for phase in phases:
        phase.pop("_module_lookup", None)
        for module in phase["modules"]:
            module.pop("_feature_lookup", None)
    return phases


def _article_for(label: str) -> str:
    first = (label or "").strip()[:1].lower()
    return "an" if first in {"a", "e", "i", "o", "u"} else "a"


def _display_project_name(project_name: str) -> str:
    name = _clean_cell(project_name).replace("_", " ")
    for suffix in (".feature-listing.xlsx", ".proposal.pdf", ".pdf", ".docx", ".xlsx", ".md"):
        if name.lower().endswith(suffix):
            name = name[: -len(suffix)].strip()
    return name or "Project"


def _client_ready_project_name(project_name: str, context: ProposalContext) -> str:
    name = _display_project_name(project_name)
    lowered = name.lower()
    fileish_terms = ("scope brief", "requirements", "vendor", "document", "(1)")
    if "alltex" in lowered:
        return "Alltex Exim ERP, CRM & Automation Platform"
    if any(term in lowered for term in fileish_terms):
        domain = context.domain if context.domain and context.domain != "Digital Platform" else "Business"
        return f"{domain} Platform"
    return name


def _phase_effort(rows: list[dict[str, str]]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for row in rows:
        phase = _clean_cell(row.get("phase")) or "PHASE 1 - MVP"
        total = sum(_to_int(row.get(key)) for key in ("fe", "be", "ai", "qa", "pm"))
        totals[phase] = totals.get(phase, 0) + total
    return totals


def _module_effort(rows: list[dict[str, str]]) -> dict[str, int]:
    totals: dict[str, int] = {}
    for row in rows:
        module = _clean_cell(row.get("module")) or "Core Platform"
        total = sum(_to_int(row.get(key)) for key in ("fe", "be", "ai", "qa", "pm"))
        totals[module] = totals.get(module, 0) + total
    return totals


def _feature_summary(feature: dict[str, Any], *, max_tasks: int = 3) -> str:
    tasks = [_clean_cell(item.get("description")) for item in feature.get("subtasks", [])]
    tasks = [task for task in tasks if task]
    if not tasks:
        return "Configuration, implementation, validation and release readiness."
    return "; ".join(tasks[:max_tasks])


def _phase_label(index: int, raw_name: str) -> str:
    name = _clean_cell(raw_name)
    if name.lower().startswith("phase "):
        return name
    return f"Phase {index}: {name}"


def _module_focus(module_name: str) -> str:
    text = module_name.lower()
    if "ai" in text or "nlp" in text or "automation" in text:
        return "Message/document parsing, automation orchestration, confidence review and exception handling"
    if "market" in text or "intelligence" in text:
        return "Data ingestion, normalization, trend dashboards, alerting and report distribution"
    if "finance" in text or "account" in text:
        return "Payment tracking, reconciliation, approvals, accounting sync and compliance reporting"
    if "export" in text or "import" in text:
        return "Trade workflow management, documentation, container milestones, duties and compliance controls"
    if "sales" in text or "contract" in text or "procurement" in text or "supplier" in text:
        return "Commercial workflows, party records, contracts/orders, approvals, reporting and audit trail"
    if "dashboard" in text or "management" in text:
        return "Role-based dashboards, KPI visibility, task ownership, drilldowns and exports"
    if "mobile" in text or "field" in text:
        return "Field CRM workflows, mobile access, notifications and offline/low-friction updates where applicable"
    if "testing" in text or "qa" in text:
        return "Functional validation, regression coverage, UAT support, release readiness and defect verification"
    if "deployment" in text or "release" in text or "support" in text:
        return "Environment readiness, deployment, monitoring, hypercare and operational handover"
    return "Workflow implementation, data model, API support, UI screens and QA validation"


def _proposal_type_sentence(label: str) -> str:
    return "contract-based" if label.lower().startswith("contract") else "project-based"


def build_proposal_markdown(
    *,
    project_name: str,
    industry: str,
    proposal_type: str,
    project_type: str,
    project_status: str,
    summary: ProposalSummary,
    sample_rows: list[dict[str, str]],
    analysis_context: dict[str, Any] | None = None,
) -> bytes:
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    context = _proposal_context_from_analysis(analysis_context)
    display_name = _client_ready_project_name(project_name, context)
    proposal_type_label = "Contract Based" if proposal_type == "contract_based" else "Project Based"
    project_type_label = {
        "enterprise": "Enterprise",
        "mvp": "MVP",
        "mid_scale": "Mid-scale",
        "startup": "Startup / Pilot",
        "internal_tool": "Internal Tool",
        "other": "Other / Unsure",
    }.get(project_type, project_type.replace("_", " ").title())
    project_status_label = {
        "not_developed": "Not developed / Greenfield",
        "partial_fe": "Partially developed - frontend exists",
        "partial_be": "Partially developed - backend exists",
        "partial_full_stack": "Partially developed - FE + BE exist",
        "code_improvement": "Code improvement / Refactor",
        "other": "Other / Unsure",
    }.get(project_status, project_status.replace("_", " ").title())

    role_hours_table = [
        ("Frontend (FE)", summary.fe_hours),
        ("Backend (BE)", summary.be_hours),
        ("AI / Automation", summary.ai_hours),
        ("Quality Assurance (QA)", summary.qa_hours),
        ("Project Management (PM)", summary.pm_hours),
        ("Total", summary.total_hours),
    ]

    workbook_rows = sample_rows
    grouped_scope = _group_workbook_rows(workbook_rows)
    phase_hours = _phase_effort(workbook_rows)
    module_hours = _module_effort(workbook_rows)
    top_modules = sorted(module_hours.items(), key=lambda x: x[1], reverse=True)
    timeline_weeks = context.timeline_weeks or max(8, round(summary.total_hours / 120))

    goals = context.business_goals or [
        "Centralize the approved workflows into a single operating platform.",
        "Reduce manual effort through structured automation and clear ownership.",
        "Provide reliable reporting, traceability and management visibility.",
    ]
    integrations = context.integrations or [
        "Accounting and finance systems",
        "Email and document ingestion",
        "Role-based notifications and exports",
    ]
    compliance = context.compliance_requirements or [
        "Role-based access control",
        "Audit trails for critical records",
        "Secure handling of business documents and commercial data",
    ]
    success_metrics = context.success_metrics or [
        "Approved scope delivered phase by phase",
        "Reduced manual processing effort for target workflows",
        "Operational dashboards available for management review",
    ]
    tech_stack = context.tech_stack or [
        "React-based frontend for web workflows",
        "Python backend services with API-first integration design",
        "Relational database for transactional records and reporting",
        "Cloud deployment with monitoring, backups and controlled releases",
    ]

    lines: list[str] = [
        f"# {display_name} | Proposal",
        "",
        "Prepared by: Ahex Technologies",
        f"Generated: {generated_at}",
        "",
        "Confidential",
        "",
        "## Table of Contents",
        "Section A: Company Profile",
        "Section B: Executive Summary",
        "Section C: Scope of Work",
        "Section D: Project Development Process",
        "Section E: Deliverables, Team and Governance",
        "Section F: Timeline and Costing",
        "Section G: Support and Maintenance",
        "Section H: Why Ahex Technologies",
        "Section I: Assumptions and Exclusions",
        "Section J: Contact Details",
        "",
        "## Section A: Company Profile",
        "Ahex Technologies is a software engineering and digital transformation partner with experience delivering secure web, mobile, cloud, data and AI-enabled platforms for startups, growth-stage businesses and enterprise teams.",
        "Our delivery model combines product discovery, architecture planning, UI/UX design, full-stack engineering, quality assurance and post-launch support under one accountable team.",
        "",
        "Core capabilities include:",
        "- Custom web and mobile application development",
        "- ERP, CRM and workflow automation platforms",
        "- Cloud architecture, DevOps and managed deployment",
        "- Data platforms, dashboards and analytics",
        "- AI-enabled document, message and process automation",
        "- QA, UAT support, release management and maintenance",
        "",
        "## Section B: Executive Summary",
        f"Ahex Technologies is pleased to present this {_proposal_type_sentence(proposal_type_label)} proposal for the design, development and rollout of {display_name}.",
        (
            context.summary
            if context.summary
            else f"The proposed engagement is positioned as {_article_for(project_type_label)} {project_type_label.lower()} initiative in the {industry} domain, with the current project status marked as {project_status_label.lower()}."
        ),
        "The solution will be delivered as a structured, phase-wise program so that core workflows, integrations, reporting needs and release readiness are handled with clear ownership and measurable checkpoints.",
        f"The current estimation baseline includes {summary.phase_count} delivery phases, {summary.module_count} functional modules, {summary.feature_count} features and {summary.subtask_count} engineering work items across frontend, backend, QA, PM and automation responsibilities.",
        "",
        "Primary business outcomes expected from this engagement:",
    ]
    lines.extend([f"- {goal}" for goal in goals])
    lines.extend(
        [
            "",
            "## Section C: Scope of Work",
            "### 1. Project Objective",
            f"The objective is to build a reliable {context.domain.lower()} platform that supports the approved business workflows, improves operational visibility, and gives the client a maintainable foundation for future growth.",
            "",
            "### 2. Engagement Context",
            f"- Industry: {industry}",
            f"- Proposal Type: {proposal_type_label}",
            f"- Project Type: {project_type_label}",
            f"- Current Project Status: {project_status_label}",
            f"- Estimated Duration: {timeline_weeks} weeks",
            f"- Estimated Effort: {summary.total_hours} hours",
            "",
            "### 3. Solution Scope Snapshot",
            "| Scope Area | Count / Effort |",
            "|---|---:|",
            f"| Delivery Phases | {summary.phase_count} |",
            f"| Functional Modules | {summary.module_count} |",
            f"| Features | {summary.feature_count} |",
            f"| Engineering Work Items | {summary.subtask_count} |",
            f"| Total Estimated Effort | {summary.total_hours} hours |",
            "",
            "### 4. Proposed Functional Modules",
            "| Module | Estimated Effort | Delivery Focus |",
            "|---|---:|---|",
        ]
    )
    for module_name, hours in top_modules:
        focus = _module_focus(module_name)
        lines.append(f"| {_clean_cell(module_name)} | {hours}h | {focus} |")

    lines.extend(
        [
            "",
            "### 5. Features and Functionalities",
            "The following scope is organized for client review. Detailed engineering tasks remain traceable in Annexure A, while this section keeps the proposal readable and outcome-focused.",
        ]
    )
    for phase_index, phase in enumerate(grouped_scope, start=1):
        phase_name = _phase_label(phase_index, phase["name"])
        phase_total = phase_hours.get(phase["name"], 0)
        lines.extend(["", f"#### {phase_name}", f"Estimated effort: {phase_total} hours"])
        for module in phase["modules"]:
            lines.extend(["", f"**{module['name']}**"])
            lines.append("| Feature | Functional Scope |")
            lines.append("|---|---|")
            for feature in module["features"]:
                lines.append(f"| {feature['name']} | {_feature_summary(feature)} |")

    lines.extend(
        [
            "",
            "### 6. Key Integrations",
        ]
    )
    lines.extend([f"- {item}" for item in integrations])
    lines.extend(
        [
            "",
            "### 7. Compliance, Security and Operational Controls",
        ]
    )
    lines.extend([f"- {item}" for item in compliance])
    lines.extend(
        [
            "",
            "### 8. Technology Stack",
        ]
    )
    lines.extend([f"- {item}" for item in tech_stack])
    lines.extend(
        [
            "",
            "### 9. Future Scope",
            "- Advanced analytics, benchmarking and executive reporting packs",
            "- Additional integrations and deeper bi-directional sync coverage",
            "- Expanded automation coverage for repetitive operational workflows",
            "- Performance, scale and observability enhancements based on production usage",
            "",
            "## Section D: Project Development Process",
            "### 1. Technical Approach",
            "1. Requirement validation, gap analysis and delivery planning",
            "2. UX flows, information architecture and screen-level acceptance criteria",
            "3. Solution architecture, data model, integration contracts and security model",
            "4. Iterative development with sprint demos and review checkpoints",
            "5. QA, regression testing, UAT support and controlled production rollout",
            "",
            "### 2. Delivery Governance",
            "- Weekly status reporting covering progress, blockers, risks and next steps",
            "- Bi-weekly working demos for stakeholder feedback",
            "- Change-request log for scope additions and priority changes",
            "- Shared risk, dependency and decision register",
            "- Release notes and acceptance sign-off for each milestone",
            "",
            "### 3. Success Measures",
        ]
    )
    lines.extend([f"- {item}" for item in success_metrics])
    lines.extend(
        [
            "",
            "## Section E: Deliverables, Team and Governance",
            "### 1. Key Deliverables",
            "- Production-ready application modules aligned with approved scope",
            "- Backend services, database schema, APIs and integration workflows",
            "- Role-based access controls, audit-friendly records and operational logs",
            "- Admin/configuration workflows for business users",
            "- QA test evidence, UAT support, release notes and deployment handover",
            "- Knowledge transfer and user training sessions",
            "",
            "### 2. Proposed Delivery Team",
            "| Role | Responsibility |",
            "|---|---|",
            "| Project Manager / Scrum Lead | Delivery planning, stakeholder communication, sprint governance and risk tracking |",
            "| Solution Architect | Architecture, integration design, security model and technical decision ownership |",
            "| UI/UX Designer | User journeys, wireframes, interface patterns and usability alignment |",
            "| Frontend Engineer(s) | Web/mobile UI implementation, state management and frontend integration |",
            "| Backend Engineer(s) | APIs, business logic, data model, integrations and background jobs |",
            "| QA Engineer(s) | Test planning, regression, UAT support, defect verification and release quality |",
            "| DevOps Support | Environment setup, deployment pipeline, monitoring and release readiness |",
            "",
            "## Section F: Timeline and Costing",
            "### 1. Effort Summary by Role",
            "| Role | Hours |",
            "|---|---:|",
        ]
    )
    for role, hrs in role_hours_table:
        lines.append(f"| {role} | {hrs} |")

    lines.extend(
        [
            "",
            "### 2. Indicative Phase Plan",
            "| Phase | Estimated Effort | Delivery Outcome |",
            "|---|---:|---|",
        ]
    )
    for phase_index, phase in enumerate(grouped_scope, start=1):
        phase_name = _phase_label(phase_index, phase["name"])
        phase_total = phase_hours.get(phase["name"], 0)
        outcome = "Planned module delivery, validation and review sign-off"
        lines.append(f"| {phase_name} | {phase_total}h | {outcome} |")

    lines.extend(
        [
            "",
            "### 3. Commercial Structure",
            "- Recommended billing model: milestone-based payments linked to accepted deliverables",
            "- Commercial values, taxes and payment schedule to be finalized in the formal commercial annexure",
            "- Scope additions after approval will be handled through a documented change-request process",
            "",
            "## Section G: Support and Maintenance",
            "- Hypercare support after go-live for production stabilization",
            "- Defect triage, prioritization and resolution support",
            "- Knowledge transfer for business users and internal administrators",
            "- Monitoring guidance, operational handover and release documentation",
            "- Optional ongoing enhancement retainer for roadmap delivery",
            "",
            "## Section H: Why Ahex Technologies",
            "- End-to-end ownership from discovery through release and support",
            "- Practical architecture decisions aligned with business operations",
            "- Experienced engineering team across web, mobile, cloud, data and AI-enabled workflows",
            "- Transparent delivery governance with regular demos and measurable milestones",
            "- Long-term partnership approach focused on maintainability, scalability and business value",
            "",
            "## Section I: Assumptions and Exclusions",
            "- Final workflows, data fields, approval rules and exception cases will be confirmed during kickoff and discovery workshops.",
            "- Client will provide timely access to stakeholders, source systems, credentials, sample data and third-party vendor contacts.",
            "- Third-party subscription, licensing, WhatsApp/API usage, hosting and marketplace costs are excluded unless added to the commercial annexure.",
            "- Data migration effort assumes reasonably structured source files and may change if data cleanup, deduplication or historical reconciliation is extensive.",
            "- Major changes to scope, compliance obligations or integration availability may impact timeline and effort.",
            "",
            "## Section J: Contact Details",
            "- Ahex Technologies",
            "- Email: sales@ahex.co.in",
            "- Website: https://ahex.co",
            "",
            "## Annexure A: Detailed Work Breakdown",
            "The following annexure preserves the estimation workbook detail for implementation traceability.",
        ]
    )
    for phase_index, phase in enumerate(grouped_scope, start=1):
        lines.extend(["", f"### {_phase_label(phase_index, phase['name'])}"])
        for module in phase["modules"]:
            lines.extend(["", f"#### {module['name']}"])
            lines.append("| Feature | Engineering Work Items | Effort |")
            lines.append("|---|---|---:|")
            for feature in module["features"]:
                task_parts = []
                feature_effort = 0
                for subtask in feature["subtasks"]:
                    task_parts.append(f"{subtask['description']} ({subtask['complexity']})")
                    feature_effort += sum(_to_int(subtask.get(k)) for k in ("fe", "be", "ai", "qa", "pm"))
                lines.append(f"| {feature['name']} | {'; '.join(task_parts)} | {feature_effort}h |")

    lines.extend(["", "End of Proposal", ""])
    return "\n".join(lines).encode("utf-8")


def build_proposal_html(
    *,
    project_name: str,
    industry: str,
    proposal_type: str,
    project_type: str,
    project_status: str,
    summary: ProposalSummary,
    sample_rows: list[dict[str, str]],
    analysis_context: dict[str, Any] | None = None,
) -> bytes:
    markdown = build_proposal_markdown(
        project_name=project_name,
        industry=industry,
        proposal_type=proposal_type,
        project_type=project_type,
        project_status=project_status,
        summary=summary,
        sample_rows=sample_rows,
        analysis_context=analysis_context,
    ).decode("utf-8")

    # Lightweight markdown -> html conversion for proposal readability.
    html_lines: list[str] = []
    in_list = False
    in_table = False
    table_rows: list[list[str]] = []
    for raw in markdown.splitlines():
        line = raw.rstrip()
        if not line.strip():
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            if in_table:
                # Flush table.
                html_lines.append("<table>")
                for idx, row in enumerate(table_rows):
                    tag = "th" if idx == 0 else "td"
                    html_lines.append("<tr>" + "".join(f"<{tag}>{escape(cell)}</{tag}>" for cell in row) + "</tr>")
                html_lines.append("</table>")
                in_table = False
                table_rows = []
            html_lines.append("<p></p>")
            continue

        if line.startswith("|") and line.endswith("|"):
            cols = [c.strip() for c in line.strip("|").split("|")]
            # Skip markdown separator row.
            if all(set(col) <= {"-", ":"} for col in cols):
                continue
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            in_table = True
            table_rows.append(cols)
            continue

        if in_table:
            html_lines.append("<table>")
            for idx, row in enumerate(table_rows):
                tag = "th" if idx == 0 else "td"
                html_lines.append("<tr>" + "".join(f"<{tag}>{escape(cell)}</{tag}>" for cell in row) + "</tr>")
            html_lines.append("</table>")
            in_table = False
            table_rows = []

        if line.startswith("#### "):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f"<h4>{escape(line[5:].strip())}</h4>")
        elif line.startswith("### "):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f"<h3>{escape(line[4:].strip())}</h3>")
        elif line.startswith("## "):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f"<h2>{escape(line[3:].strip())}</h2>")
        elif line.startswith("# "):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f"<h1>{escape(line[2:].strip())}</h1>")
        elif line.startswith("- ") or line.startswith("  - "):
            if not in_list:
                html_lines.append("<ul>")
                in_list = True
            html_lines.append(f"<li>{escape(line.lstrip()[2:].strip())}</li>")
        elif line.startswith("**") and line.endswith("**"):
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f"<p><strong>{escape(line.strip('*'))}</strong></p>")
        elif line[:3].isdigit() and line[1:3] == ". ":
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f"<p>{escape(line)}</p>")
        else:
            if in_list:
                html_lines.append("</ul>")
                in_list = False
            html_lines.append(f"<p>{escape(line)}</p>")

    if in_list:
        html_lines.append("</ul>")
    if in_table:
        html_lines.append("<table>")
        for idx, row in enumerate(table_rows):
            tag = "th" if idx == 0 else "td"
            html_lines.append("<tr>" + "".join(f"<{tag}>{escape(cell)}</{tag}>" for cell in row) + "</tr>")
        html_lines.append("</table>")

    html = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{project_name} Proposal</title>
  <style>
    body {{ font-family: "Calibri", "Segoe UI", sans-serif; max-width: 980px; margin: 30px auto; color: #122033; line-height: 1.6; }}
    h1 {{ color: #007fb3; border-bottom: 2px solid #00ABE4; padding-bottom: 6px; }}
    h2 {{ color: #007fb3; margin-top: 26px; }}
    h3 {{ color: #1d3f5f; margin-top: 18px; }}
    h4 {{ color: #244b6f; margin: 14px 0 6px; }}
    ul {{ margin-top: 6px; }}
    table {{ border-collapse: collapse; width: 100%; margin: 10px 0 16px; }}
    th, td {{ border: 1px solid #c9deef; padding: 8px; vertical-align: top; text-align: left; font-size: 13px; }}
    th {{ background: #E9F1FA; }}
    p {{ margin: 8px 0; }}
  </style>
</head>
<body>
{''.join(html_lines)}
</body>
</html>"""
    return html.encode("utf-8")


def build_proposal_docx(
    *,
    project_name: str,
    industry: str,
    proposal_type: str,
    project_type: str,
    project_status: str,
    summary: ProposalSummary,
    sample_rows: list[dict[str, str]],
    analysis_context: dict[str, Any] | None = None,
) -> bytes:
    markdown = build_proposal_markdown(
        project_name=project_name,
        industry=industry,
        proposal_type=proposal_type,
        project_type=project_type,
        project_status=project_status,
        summary=summary,
        sample_rows=sample_rows,
        analysis_context=analysis_context,
    ).decode("utf-8")

    doc = Document()
    doc.add_heading(f"{project_name} - Proposal", level=0)

    table_rows: list[list[str]] = []

    def flush_table() -> None:
        nonlocal table_rows
        if not table_rows:
            return
        table = doc.add_table(rows=0, cols=len(table_rows[0]))
        table.style = "Table Grid"
        for row_idx, row_values in enumerate(table_rows):
            cells = table.add_row().cells
            for col_idx, value in enumerate(row_values):
                cells[col_idx].text = value
                if row_idx == 0:
                    for paragraph in cells[col_idx].paragraphs:
                        for run in paragraph.runs:
                            run.bold = True
        table_rows = []

    for line in markdown.splitlines():
        text = line.strip()
        if not text:
            flush_table()
            doc.add_paragraph("")
            continue
        if text.startswith("|") and text.endswith("|"):
            cells = [cell.strip() for cell in text.strip("|").split("|")]
            if all(set(cell) <= {"-", ":"} for cell in cells):
                continue
            table_rows.append(cells)
            continue

        flush_table()
        if text.startswith("#### "):
            doc.add_heading(text[5:].strip(), level=4)
            continue
        if text.startswith("### "):
            doc.add_heading(text[4:].strip(), level=3)
            continue
        if text.startswith("## "):
            doc.add_heading(text[3:].strip(), level=2)
            continue
        if text.startswith("# "):
            doc.add_heading(text[2:].strip(), level=1)
            continue
        if text.startswith("- ") or text.startswith("  - "):
            doc.add_paragraph(text.lstrip()[2:].strip(), style="List Bullet")
            continue
        doc.add_paragraph(text)

    flush_table()
    out = BytesIO()
    doc.save(out)
    return out.getvalue()


def build_proposal_pdf(
    *,
    project_name: str,
    industry: str,
    proposal_type: str,
    project_type: str,
    project_status: str,
    summary: ProposalSummary,
    sample_rows: list[dict[str, str]],
    analysis_context: dict[str, Any] | None = None,
) -> bytes:
    markdown = build_proposal_markdown(
        project_name=project_name,
        industry=industry,
        proposal_type=proposal_type,
        project_type=project_type,
        project_status=project_status,
        summary=summary,
        sample_rows=sample_rows,
        analysis_context=analysis_context,
    ).decode("utf-8")

    out = BytesIO()
    doc = SimpleDocTemplate(
        out,
        pagesize=A4,
        rightMargin=0.55 * inch,
        leftMargin=0.55 * inch,
        topMargin=0.65 * inch,
        bottomMargin=0.65 * inch,
        title=f"{project_name} Proposal",
    )
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="ProposalTitle", parent=styles["Title"], fontSize=22, leading=26, textColor=colors.HexColor("#007FB3"), spaceAfter=18))
    styles.add(ParagraphStyle(name="CoverKicker", parent=styles["Heading2"], fontSize=13, leading=16, textColor=colors.HexColor("#00ABE4"), spaceAfter=10))
    styles.add(ParagraphStyle(name="CoverTitle", parent=styles["Title"], fontSize=25, leading=31, textColor=colors.HexColor("#122033"), spaceAfter=18, alignment=0))
    styles.add(ParagraphStyle(name="CoverMeta", parent=styles["BodyText"], fontSize=10, leading=14, textColor=colors.HexColor("#34495E"), spaceAfter=6))
    styles.add(ParagraphStyle(name="ProposalH2", parent=styles["Heading2"], fontSize=15, leading=19, textColor=colors.HexColor("#007FB3"), spaceBefore=12, spaceAfter=8))
    styles.add(ParagraphStyle(name="ProposalH3", parent=styles["Heading3"], fontSize=12, leading=15, textColor=colors.HexColor("#1D3F5F"), spaceBefore=8, spaceAfter=5))
    styles.add(ParagraphStyle(name="ProposalH4", parent=styles["Heading4"], fontSize=10.5, leading=13, textColor=colors.HexColor("#244B6F"), spaceBefore=6, spaceAfter=3))
    styles.add(ParagraphStyle(name="ProposalBody", parent=styles["BodyText"], fontSize=9, leading=12, spaceAfter=5))
    styles.add(ParagraphStyle(name="ProposalBullet", parent=styles["BodyText"], fontSize=8.5, leading=11, leftIndent=14, firstLineIndent=-8, spaceAfter=3))

    story: list[Any] = []
    table_rows: list[list[str]] = []
    bullet_buffer: list[Any] = []

    def flush_bullets() -> None:
        nonlocal bullet_buffer
        if not bullet_buffer:
            return
        story.extend(bullet_buffer)
        bullet_buffer = []

    def flush_table() -> None:
        nonlocal table_rows
        if not table_rows:
            return
        flush_bullets()
        table_data = [
            [Paragraph(escape(cell), styles["ProposalBody"]) for cell in row]
            for row in table_rows
        ]
        table = Table(table_data, repeatRows=1, hAlign="LEFT")
        table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#E9F1FA")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.HexColor("#122033")),
                    ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#C9DEEF")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                    ("TOPPADDING", (0, 0), (-1, -1), 4),
                    ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ]
            )
        )
        story.append(table)
        story.append(Spacer(1, 8))
        table_rows = []

    markdown_lines = markdown.splitlines()
    proposal_title = next((line[2:].strip() for line in markdown_lines if line.startswith("# ")), project_name)
    generated_line = next((line for line in markdown_lines if line.startswith("Generated:")), "")
    story.append(Spacer(1, 75))
    story.append(Paragraph("PROPOSAL", styles["CoverKicker"]))
    story.append(Paragraph(escape(proposal_title), styles["CoverTitle"]))
    story.append(Spacer(1, 18))
    meta_table = Table(
        [
            [Paragraph("<b>Prepared by</b>", styles["ProposalBody"]), Paragraph("Ahex Technologies", styles["ProposalBody"])],
            [Paragraph("<b>Document Type</b>", styles["ProposalBody"]), Paragraph("Confidential client proposal", styles["ProposalBody"])],
            [Paragraph("<b>Generated</b>", styles["ProposalBody"]), Paragraph(escape(generated_line.replace("Generated:", "").strip()), styles["ProposalBody"])],
        ],
        colWidths=[1.45 * inch, 4.6 * inch],
    )
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#E9F1FA")),
                ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#C9DEEF")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 7),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(meta_table)
    story.append(Spacer(1, 110))
    story.append(Paragraph("http://ahex.co | sales@ahex.co.in", styles["CoverMeta"]))
    story.append(PageBreak())

    skip_front_matter = True
    for raw in markdown_lines:
        text = raw.strip()
        if skip_front_matter:
            if text.startswith("## Table of Contents"):
                skip_front_matter = False
            else:
                continue
        if not text:
            flush_table()
            flush_bullets()
            story.append(Spacer(1, 5))
            continue
        if text.startswith("|") and text.endswith("|"):
            cells = [cell.strip() for cell in text.strip("|").split("|")]
            if all(set(cell) <= {"-", ":"} for cell in cells):
                continue
            table_rows.append(cells)
            continue

        flush_table()
        if text.startswith("# "):
            flush_bullets()
            story.append(Paragraph(escape(text[2:].strip()), styles["ProposalTitle"]))
            story.append(Spacer(1, 8))
        elif text.startswith("## "):
            flush_bullets()
            story.append(Paragraph(escape(text[3:].strip()), styles["ProposalH2"]))
        elif text.startswith("### "):
            flush_bullets()
            story.append(Paragraph(escape(text[4:].strip()), styles["ProposalH3"]))
        elif text.startswith("#### "):
            flush_bullets()
            story.append(Paragraph(escape(text[5:].strip()), styles["ProposalH4"]))
        elif text.startswith("- ") or text.startswith("  - "):
            bullet_text = escape(text.lstrip()[2:].strip())
            bullet_buffer.append(Paragraph(bullet_text, styles["ProposalBullet"], bulletText="-"))
        elif text.startswith("**") and text.endswith("**"):
            flush_bullets()
            story.append(Paragraph(f"<b>{escape(text.strip('*'))}</b>", styles["ProposalBody"]))
        else:
            flush_bullets()
            story.append(Paragraph(escape(text), styles["ProposalBody"]))

    flush_table()
    flush_bullets()

    def footer(canvas, _doc):
        canvas.saveState()
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(colors.HexColor("#5E7185"))
        canvas.drawString(0.55 * inch, 0.35 * inch, "Ahex Technologies | Confidential")
        canvas.drawRightString(A4[0] - 0.55 * inch, 0.35 * inch, f"Page {_doc.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return out.getvalue()
