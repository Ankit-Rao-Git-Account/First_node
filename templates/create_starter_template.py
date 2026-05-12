from __future__ import annotations

from pathlib import Path

from docx import Document


def build_starter_template(output_path: str | Path) -> str:
    output_file = Path(output_path).expanduser().resolve()
    output_file.parent.mkdir(parents=True, exist_ok=True)

    document = Document()

    document.add_heading("{{ project_name }}", level=0)
    document.add_paragraph("Proposal")
    document.add_paragraph("Prepared for: {{ client_name }}")
    document.add_paragraph("Prepared by: {{ prepared_by }}")
    document.add_paragraph("Proposal Date: {{ proposal_date }}")

    document.add_heading("Executive Summary", level=1)
    document.add_paragraph("{{ executive_summary }}")

    document.add_heading("Commercial Summary", level=1)
    document.add_paragraph("Total Cost: {{ total_cost }}")
    document.add_paragraph("Timeline: {{ timeline_weeks }}")
    document.add_paragraph("Currency: {{ currency }}")

    document.add_heading("Technology Stack", level=1)
    document.add_paragraph("Frontend: {{ tech_stack.frontend }}", style="List Bullet")
    document.add_paragraph("Backend: {{ tech_stack.backend }}", style="List Bullet")
    document.add_paragraph("Database: {{ tech_stack.database }}", style="List Bullet")
    document.add_paragraph("Infrastructure: {{ tech_stack.infrastructure }}", style="List Bullet")

    document.add_heading("Sprint Plan", level=1)
    sprint_table = document.add_table(rows=4, cols=3)
    sprint_table.style = "Table Grid"
    sprint_table.cell(0, 0).text = "Sprint"
    sprint_table.cell(0, 1).text = "Duration"
    sprint_table.cell(0, 2).text = "Focus"
    sprint_table.cell(1, 0).text = "{%tr for sprint in sprints %}"
    sprint_table.cell(2, 0).text = "{{ sprint.name }}"
    sprint_table.cell(2, 1).text = "{{ sprint.duration }}"
    sprint_table.cell(2, 2).text = "{{ sprint.focus }}"
    sprint_table.cell(3, 0).text = "{%tr endfor %}"

    document.add_paragraph("")
    document.add_heading("Team Configuration", level=1)
    team_table = document.add_table(rows=4, cols=3)
    team_table.style = "Table Grid"
    team_table.cell(0, 0).text = "Role"
    team_table.cell(0, 1).text = "Allocation"
    team_table.cell(0, 2).text = "Skills"
    team_table.cell(1, 0).text = "{%tr for member in team_resources %}"
    team_table.cell(2, 0).text = "{{ member.role }}"
    team_table.cell(2, 1).text = "{{ member.allocation }}"
    team_table.cell(2, 2).text = "{{ member.skills }}"
    team_table.cell(3, 0).text = "{%tr endfor %}"

    document.add_paragraph("")
    document.add_heading("Assumptions and Exclusions", level=1)
    document.add_paragraph("{% if assumptions %}")
    document.add_paragraph("{% for item in assumptions %}")
    document.add_paragraph("{{ item }}", style="List Bullet")
    document.add_paragraph("{% endfor %}")
    document.add_paragraph("{% endif %}")

    document.save(output_file)
    return str(output_file)


if __name__ == "__main__":
    default_output = Path(__file__).resolve().parent / "starter_proposal_template.docx"
    created = build_starter_template(default_output)
    print(f"Starter template created at: {created}")
