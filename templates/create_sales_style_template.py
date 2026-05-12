from __future__ import annotations

from pathlib import Path
import json

from docx import Document


def _load_profile(profile_path: str | Path | None) -> dict[str, str]:
    if not profile_path:
        return {}
    profile_file = Path(profile_path).expanduser().resolve()
    if not profile_file.exists():
        return {}
    payload = json.loads(profile_file.read_text(encoding="utf-8"))
    titles = {}
    for section in payload.get("sections", []):
        key = section.get("key")
        title = section.get("title")
        if key and title:
            titles[key] = title
    return titles


def build_sales_style_template(output_path: str | Path, profile_path: str | Path | None = None) -> str:
    output_file = Path(output_path).expanduser().resolve()
    output_file.parent.mkdir(parents=True, exist_ok=True)
    titles = _load_profile(profile_path)

    document = Document()

    document.add_heading("{{ project_name }}", level=0)
    document.add_paragraph("Project Proposal")
    document.add_paragraph("{{ cover_subtitle }}")
    document.add_paragraph("Prepared for: {{ client_name }}")
    document.add_paragraph("Prepared by: {{ prepared_by }}")
    document.add_paragraph("Proposal Date: {{ proposal_date }}")

    document.add_page_break()

    document.add_heading("Table of Contents", level=1)
    for line in [
        "Section A: Company Profile",
        "Section B: Executive Summary",
        "Section C: Scope of Work",
        "Section D: Project Development Process",
        "Section E: Team Configuration and Expertise",
        "Section F: Project Timeline and Costing",
        "Section G: Support & Maintenance",
        "Section H: Assumptions and Exclusions",
        "Section I: Contact Details",
    ]:
        document.add_paragraph(line, style="List Bullet")

    document.add_page_break()

    document.add_paragraph("{% if company_profile %}")
    document.add_heading(titles.get("company_profile", "Section A: Company Profile"), level=1)
    document.add_paragraph("{{ company_profile }}")
    document.add_paragraph("{% endif %}")

    document.add_heading(titles.get("executive_summary", "Section B: Executive Summary"), level=1)
    document.add_paragraph("{% for paragraph in executive_summary_paragraphs %}")
    document.add_paragraph("{{ paragraph }}")
    document.add_paragraph("{% endfor %}")

    document.add_heading(titles.get("scope_of_work", "Section C: Scope of Work"), level=1)
    document.add_paragraph("{{ scope_intro }}")

    document.add_paragraph("{% if delivery_approach %}")
    document.add_heading("1. Delivery Approach", level=2)
    document.add_paragraph("{% for item in delivery_approach %}")
    document.add_paragraph("{{ item }}")
    document.add_paragraph("{% endfor %}")
    document.add_paragraph("{% endif %}")

    document.add_paragraph("{% if project_objectives %}")
    document.add_heading(titles.get("project_objective", "2. Project Objective"), level=2)
    document.add_paragraph("{% for objective in project_objectives %}")
    document.add_paragraph("{{ objective }}", style="List Bullet")
    document.add_paragraph("{% endfor %}")
    document.add_paragraph("{% endif %}")

    document.add_paragraph("{% if commercial_work_packages %}")
    document.add_heading("3. Commercial Work Packages", level=2)
    package_table = document.add_table(rows=4, cols=4)
    package_table.style = "Table Grid"
    package_table.cell(0, 0).text = "Package"
    package_table.cell(0, 1).text = "Summary"
    package_table.cell(0, 2).text = "Estimated Hours"
    package_table.cell(0, 3).text = "Included Modules"
    package_table.cell(1, 0).text = "{%tr for item in commercial_work_packages %}"
    package_table.cell(2, 0).text = "{{ item.name }}"
    package_table.cell(2, 1).text = "{{ item.summary }}"
    package_table.cell(2, 2).text = "{{ item.hours }}"
    package_table.cell(2, 3).text = "{{ item.included_modules }}"
    package_table.cell(3, 0).text = "{%tr endfor %}"
    document.add_paragraph("{% endif %}")

    document.add_paragraph("{% if features %}")
    document.add_heading(titles.get("features", "4. Features and Functionalities"), level=2)
    document.add_paragraph("{% for feature in features %}")
    document.add_paragraph("{{ feature }}", style="List Bullet")
    document.add_paragraph("{% endfor %}")
    document.add_paragraph("{% endif %}")

    document.add_paragraph("{% if user_roles %}")
    document.add_heading(titles.get("user_roles", "5. User Roles"), level=2)
    document.add_paragraph("{% for role in user_roles %}")
    document.add_paragraph("{{ role.name }}: {{ role.description }}", style="List Bullet")
    document.add_paragraph("{% endfor %}")
    document.add_paragraph("{% endif %}")

    document.add_paragraph("{% if deliverables %}")
    document.add_heading(titles.get("deliverables", "6. Deliverables"), level=2)
    document.add_paragraph("{% for item in deliverables %}")
    document.add_paragraph("{{ item }}", style="List Bullet")
    document.add_paragraph("{% endfor %}")
    document.add_paragraph("{% endif %}")

    document.add_paragraph("{% if deliverable_estimates %}")
    document.add_heading(titles.get("deliverables_estimates", "Deliverables & Estimates"), level=2)
    estimate_table = document.add_table(rows=4, cols=4)
    estimate_table.style = "Table Grid"
    estimate_table.cell(0, 0).text = "Deliverable"
    estimate_table.cell(0, 1).text = "Estimated Hours"
    estimate_table.cell(0, 2).text = "Person-Weeks"
    estimate_table.cell(0, 3).text = "Notes"
    estimate_table.cell(1, 0).text = "{%tr for item in deliverable_estimates %}"
    estimate_table.cell(2, 0).text = "{{ item.name }}"
    estimate_table.cell(2, 1).text = "{{ item.hours }}"
    estimate_table.cell(2, 2).text = "{{ item.person_weeks }}"
    estimate_table.cell(2, 3).text = "{{ item.categories }}"
    estimate_table.cell(3, 0).text = "{%tr endfor %}"
    document.add_paragraph("{% endif %}")

    document.add_paragraph("{% if estimation_rationale %}")
    document.add_heading("8. Estimation Rationale", level=2)
    document.add_paragraph("{{ estimation_rationale_intro }}")
    document.add_paragraph("{% for item in estimation_rationale %}")
    document.add_paragraph("{{ item }}", style="List Bullet")
    document.add_paragraph("{% endfor %}")
    document.add_paragraph("{% endif %}")

    document.add_heading(titles.get("technology_stack", "9. Technology Stack"), level=2)
    document.add_paragraph("{{ tech_stack_intro }}")
    document.add_paragraph("Frontend: {{ tech_stack.frontend }}", style="List Bullet")
    document.add_paragraph("Backend: {{ tech_stack.backend }}", style="List Bullet")
    document.add_paragraph("Database: {{ tech_stack.database }}", style="List Bullet")
    document.add_paragraph("Infrastructure: {{ tech_stack.infrastructure }}", style="List Bullet")
    document.add_paragraph("{% if tech_stack.mobile %}Mobile: {{ tech_stack.mobile }}{% endif %}", style="List Bullet")

    document.add_paragraph("{% if development_process %}")
    document.add_heading(titles.get("development_process", "Section D: Project Development Process"), level=1)
    document.add_paragraph("{% for step in development_process %}")
    document.add_paragraph("{{ step }}", style="List Bullet")
    document.add_paragraph("{% endfor %}")
    document.add_paragraph("{% endif %}")

    document.add_paragraph("{% if team_resources %}")
    document.add_heading(titles.get("team_configuration", "Section E: Team Configuration and Expertise"), level=1)
    team_table = document.add_table(rows=4, cols=4)
    team_table.style = "Table Grid"
    team_table.cell(0, 0).text = "Team Stack"
    team_table.cell(0, 1).text = "No. of Resources"
    team_table.cell(0, 2).text = "Experience"
    team_table.cell(0, 3).text = "Key Skills"
    team_table.cell(1, 0).text = "{%tr for member in team_resources %}"
    team_table.cell(2, 0).text = "{{ member.role }}"
    team_table.cell(2, 1).text = "{{ member.allocation }}"
    team_table.cell(2, 2).text = "{{ member.experience }}"
    team_table.cell(2, 3).text = "{{ member.skills }}"
    team_table.cell(3, 0).text = "{%tr endfor %}"
    document.add_paragraph("{% endif %}")

    document.add_heading(titles.get("timeline_costing", "Section F: Project Timeline and Costing"), level=1)
    document.add_heading("1. Development Timeline", level=2)
    document.add_paragraph("{{ timeline_intro }}")
    document.add_paragraph("Overall Timeline: {{ timeline_weeks }}")
    document.add_paragraph("{% if dependency_sequence %}")
    document.add_heading("2. Sequencing Considerations", level=2)
    document.add_paragraph("{% for item in dependency_sequence %}")
    document.add_paragraph("{{ item }}", style="List Bullet")
    document.add_paragraph("{% endfor %}")
    document.add_paragraph("{% endif %}")
    document.add_heading("3. Costing", level=2)
    document.add_paragraph("Total Development Cost: {{ total_cost }}")
    document.add_paragraph("{% if hourly_rate %}Hourly Rate: {{ hourly_rate }}{% endif %}")
    document.add_paragraph("{{ benchmark_reference_intro }}")
    document.add_paragraph("Benchmark Reference: {{ benchmark_reference }}")

    document.add_paragraph("{% if support_summary or maintenance_scope %}")
    document.add_heading(titles.get("support_maintenance", "Section G: Support & Maintenance"), level=1)
    document.add_paragraph("{{ support_summary }}")
    document.add_paragraph("{% for item in maintenance_scope %}")
    document.add_paragraph("{{ item }}", style="List Bullet")
    document.add_paragraph("{% endfor %}")
    document.add_paragraph("{% endif %}")

    document.add_paragraph("{% if assumptions %}")
    document.add_heading(titles.get("assumptions_exclusions", "Section H: Assumptions and Exclusions"), level=1)
    document.add_paragraph("{% for item in assumptions %}")
    document.add_paragraph("{{ item }}", style="List Bullet")
    document.add_paragraph("{% endfor %}")
    document.add_paragraph("{% endif %}")

    document.add_heading(titles.get("contact_details", "Section I: Contact Details"), level=1)
    document.add_paragraph("Name: {{ contact.name }}")
    document.add_paragraph("Title: {{ contact.title }}")
    document.add_paragraph("Email: {{ contact.email }}")
    document.add_paragraph("Phone: {{ contact.phone }}")

    document.save(output_file)
    return str(output_file)


if __name__ == "__main__":
    default_output = Path(__file__).resolve().parent / "sales_style_proposal_template.docx"
    profile = Path(__file__).resolve().parent / "sales_style_profile.json"
    created = build_sales_style_template(default_output, profile_path=profile if profile.exists() else None)
    print(f"Sales-style template created at: {created}")
