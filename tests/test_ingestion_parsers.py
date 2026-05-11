from __future__ import annotations

from pathlib import Path

from docx import Document
from reportlab.pdfgen import canvas

from src.ingestion import build_project_intake
from src.ingestion.parsers.docx_parser import extract_markdown_from_docx
from src.ingestion.parsers.pdf_parser import extract_markdown_from_pdf


def test_extract_markdown_from_docx_preserves_heading_bullets_and_tables(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("DOC_PARSER", "structured")
    file_path = tmp_path / "structured.docx"

    doc = Document()
    doc.add_heading("Project Scope", level=1)
    doc.add_paragraph("Core workflow requirements")
    doc.add_paragraph("Enable user login", style="List Bullet")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "Module"
    table.cell(0, 1).text = "Feature"
    table.cell(1, 0).text = "Security"
    table.cell(1, 1).text = "SSO"
    doc.save(file_path)

    markdown = extract_markdown_from_docx(file_path)

    assert "# Project Scope" in markdown
    assert "- Enable user login" in markdown
    assert "| Module | Feature |" in markdown
    assert "| Security | SSO |" in markdown


def test_extract_markdown_from_pdf_applies_heading_heuristics(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("DOC_PARSER", "structured")
    file_path = tmp_path / "estimate.pdf"

    pdf = canvas.Canvas(str(file_path))
    y = 800
    for line in [
        "PROJECT OVERVIEW",
        "Section 1: Scope",
        "- User authentication and audit logging",
    ]:
        pdf.drawString(40, y, line)
        y -= 18
    pdf.save()

    markdown = extract_markdown_from_pdf(file_path)

    assert "## Project Overview" in markdown
    assert "## Section 1: Scope" in markdown or "### Section 1: Scope" in markdown
    assert "- User authentication and audit logging" in markdown


def test_build_project_intake_collects_structured_input_fields():
    document = {
        "source": "upload",
        "sourceType": ".docx",
        "title": "pharmacy-modernization.docx",
        "raw": (
            "Project Name: Pharmacy Procurement Modernization\n"
            "Client: Apex Pharmacy Group\n"
            "Submission Deadline: 2026-06-30\n"
            "Industry Domain: Healthcare\n"
            "Budget Range: USD 50,000 - USD 80,000\n"
            "Timeline: Go live within 4 months\n"
            "Success Criteria: Reduce manual ordering effort by 50%; Improve purchase visibility\n"
            "Existing Systems: SAP, Legacy Inventory Tool\n"
            "Target Users: Procurement Managers, Operations Team\n"
            "Expected Transaction Volume: 10,000 purchase records per month\n"
            "Growth Projections: Expand to 3 new regions next year\n"
            "The project will build a centralized procurement portal with role-based access and ERP integrations.\n"
            "Compliance Requirements include HIPAA and SOC2.\n"
            "Security Requirements include SSO, MFA, and audit logs.\n"
        ),
        "lines": [
            "Project Name: Pharmacy Procurement Modernization",
            "Client: Apex Pharmacy Group",
            "The project will build a centralized procurement portal with role-based access and ERP integrations.",
        ],
    }

    intake = build_project_intake(document, project_id=42)

    assert intake["projectId"] == "PRJ-00042"
    assert intake["version"] == "1.0"
    assert intake["projectInformation"]["project_name"] == "Pharmacy Procurement Modernization"
    assert intake["projectInformation"]["client_or_stakeholder_name"] == "Apex Pharmacy Group"
    assert intake["projectInformation"]["project_type"] == "Integration"
    assert intake["technicalContext"]["compliance_requirements"] == ["HIPAA", "SOC2"]
    assert "SSO" in " ".join(intake["technicalContext"]["security_requirements"])
    assert intake["businessContext"]["geographic_scope"] is None
    assert intake["validation"]["all_mandatory_fields_populated"] is True
