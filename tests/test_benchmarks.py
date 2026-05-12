from __future__ import annotations

from pathlib import Path

from docx import Document
from openpyxl import Workbook
from reportlab.pdfgen import canvas

from src.data.benchmarks import (
    benchmark_index_status,
    build_benchmark_index_records,
    build_historical_estimate_guidance,
    find_similar_benchmarks,
    index_benchmarks_to_qdrant,
    load_sales_benchmark_projects,
)
from src.data.embeddings import cosine_similarity, hashed_text_embedding


def _requirements() -> list[dict]:
    return [
        {
            "id": "REQ-001",
            "statement": "The platform must ingest transcripts, documents, and emails into a unified workspace.",
            "type": "functional",
            "category": "integrations",
            "module": "Integration Hub",
            "source": "test.txt",
        },
        {
            "id": "REQ-002",
            "statement": "Enterprise customers require role-based access, audit logging, and secure file handling.",
            "type": "non-functional",
            "category": "security",
            "module": "Security & Access",
            "source": "test.txt",
        },
    ]


def _module_estimates() -> list[dict]:
    return [
        {
            "module": "Integration Hub",
            "categories": ["integrations"],
            "requirementIds": ["REQ-001"],
            "storyPoints": 8,
            "hours": 48,
            "personWeeks": 1.2,
        },
        {
            "module": "Security & Access",
            "categories": ["security"],
            "requirementIds": ["REQ-002"],
            "storyPoints": 5,
            "hours": 30,
            "personWeeks": 0.8,
        },
    ]


def test_find_similar_benchmarks_returns_ranked_matches():
    matches = find_similar_benchmarks(
        _requirements(),
        {"domainSignals": ["authentication", "integration", "audit"]},
        sales_directory=Path("__missing_sales_benchmarks__"),
    )

    assert matches
    assert matches[0]["projectName"] == "Enterprise Discovery Copilot"
    assert matches[0]["score"] >= matches[-1]["score"]
    assert "integrations" in matches[0]["matchedCategories"]
    assert "semanticSimilarity" in matches[0]
    assert matches[0]["retrievalSource"] in {"qdrant", "local_fallback"}


def test_historical_guidance_blends_current_and_reference_estimates():
    guidance = build_historical_estimate_guidance(
        _requirements(),
        _module_estimates(),
        {"domainSignals": ["authentication", "integration", "audit"]},
    )

    assert guidance["estimateMethod"] == "historical-guided"
    assert guidance["benchmarkMatches"]
    assert guidance["benchmarkAdjustedHours"] > 0
    assert "Top match" in guidance["historicalEstimateNotes"]


def test_load_sales_benchmark_projects_reads_docx_estimates(tmp_path: Path):
    sales_dir = tmp_path / "sales_benchmarks"
    sales_dir.mkdir()
    document_path = sales_dir / "estimate.docx"

    doc = Document()
    doc.add_paragraph("Enterprise Intake Modernization")
    doc.add_paragraph("Industry: Government IT Projects")
    doc.add_paragraph("Technology Stack")
    doc.add_paragraph("React, FastAPI, PostgreSQL, AWS")
    doc.add_paragraph("Team Configuration and Expertise")
    doc.add_paragraph("Project Manager")
    doc.add_paragraph("Business Analyst")
    doc.add_paragraph("The system must integrate with agency APIs and support audit logging.")
    doc.add_paragraph("Final estimate: 240 hours")
    doc.add_paragraph("Story points: 40")
    doc.add_paragraph("Assumptions and Exclusions")
    doc.add_paragraph("The client will provide secure API credentials before development begins.")
    doc.save(document_path)

    benchmarks = load_sales_benchmark_projects(sales_dir)

    assert benchmarks
    assert benchmarks[0]["name"] == "Enterprise Intake Modernization"
    assert benchmarks[0]["actualHours"] == 240
    assert "integrations" in benchmarks[0]["categories"]
    assert "security" in benchmarks[0]["categories"]
    assert "frontend" in benchmarks[0]["techStack"]
    assert "Project Manager".title() in benchmarks[0]["teamRoles"]
    assert benchmarks[0]["assumptions"]


def test_historical_guidance_prefers_sales_docx_benchmarks(tmp_path: Path):
    sales_dir = tmp_path / "sales_benchmarks"
    sales_dir.mkdir()
    document_path = sales_dir / "estimate.docx"

    doc = Document()
    doc.add_paragraph("Trusted Sales Estimate")
    doc.add_paragraph("Domain: IT Consulting")
    doc.add_paragraph("The platform must ingest transcripts and support audit logging.")
    doc.add_paragraph("Final estimate: 180 hours")
    doc.add_paragraph("Story points: 30")
    doc.save(document_path)

    guidance = build_historical_estimate_guidance(
        _requirements(),
        _module_estimates(),
        {"domainSignals": ["authentication", "integration", "audit"]},
        sales_directory=sales_dir,
    )

    assert guidance["benchmarkMatches"]
    assert guidance["benchmarkMatches"][0]["projectName"] == "Trusted Sales Estimate"
    assert "trusted sales-team DOCX benchmarks" in guidance["historicalEstimateNotes"]
    assert guidance["featureBenchmarkReferences"] == []


def test_build_benchmark_index_records_generates_vectors_and_ids(tmp_path: Path):
    sales_dir = tmp_path / "sales_benchmarks"
    sales_dir.mkdir()
    document_path = sales_dir / "estimate.docx"

    doc = Document()
    doc.add_paragraph("Platform Revamp Estimate")
    doc.add_paragraph("Industry: SaaS Product Teams")
    doc.add_paragraph("The platform must support SSO, dashboards, exports, and workflow approvals.")
    doc.add_paragraph("Final estimate: 220 hours")
    doc.save(document_path)

    records = build_benchmark_index_records(sales_directory=sales_dir)

    assert records
    assert records[0]["qdrantId"]
    assert records[0]["embeddingText"]
    assert records[0]["embeddingVector"]


def test_index_benchmarks_to_qdrant_reports_records_when_qdrant_unavailable(tmp_path: Path):
    sales_dir = tmp_path / "sales_benchmarks"
    sales_dir.mkdir()
    document_path = sales_dir / "estimate.docx"

    doc = Document()
    doc.add_paragraph("Operations Intelligence Platform")
    doc.add_paragraph("Industry: IT Consulting")
    doc.add_paragraph("The system must ingest documents and provide audit logging.")
    doc.add_paragraph("Final estimate: 160 hours")
    doc.save(document_path)

    result = index_benchmarks_to_qdrant(sales_directory=sales_dir)

    assert result["recordCount"] == 1
    assert "collectionName" in result
    assert result["indexedCount"] in {0, 1}


def test_benchmark_index_status_reports_source_and_collection_shape(tmp_path: Path):
    sales_dir = tmp_path / "sales_benchmarks"
    sales_dir.mkdir()
    document_path = sales_dir / "estimate.docx"

    doc = Document()
    doc.add_paragraph("Operations Intelligence Platform")
    doc.add_paragraph("Industry: IT Consulting")
    doc.add_paragraph("The system must ingest documents and provide audit logging.")
    doc.add_paragraph("Final estimate: 160 hours")
    doc.save(document_path)

    status = benchmark_index_status(sales_directory=sales_dir)

    assert status["recordCount"] == 1
    assert status["source"] == "sales_benchmarks"
    assert "qdrantStatus" in status
    assert "collectionStatus" in status


def test_hashed_embeddings_produce_stable_semantic_similarity():
    fintech_a = hashed_text_embedding("React FastAPI payment links vendor settlement dashboard")
    fintech_b = hashed_text_embedding("FastAPI React payments dashboard with vendor settlement workflows")
    gov_stack = hashed_text_embedding("case management intake portal for agencies with records archive")

    close_similarity = cosine_similarity(fintech_a, fintech_b)
    far_similarity = cosine_similarity(fintech_a, gov_stack)

    assert close_similarity > far_similarity
    assert close_similarity > 0


def test_load_sales_benchmark_projects_reads_pdf_estimates(tmp_path: Path):
    sales_dir = tmp_path / "sales_benchmarks"
    sales_dir.mkdir()
    pdf_path = sales_dir / "estimate.pdf"

    pdf = canvas.Canvas(str(pdf_path))
    y = 800
    for line in [
        "Data-driven Pharmacy Performance Web-Platform | Estimate",
        "Prepared for: Allwin Rx Buying Group",
        "Technology Stack",
        "React.js frontend, Python Django backend, PostgreSQL database, AWS infrastructure",
        "Section E: Team Configuration and Expertise",
        "Project Manager cum Technical Lead",
        "Frontend Developer",
        "Section F: Project Timeline and Costing",
        "Overall Timeline 10 - 12 Weeks",
        "Total Development Cost 18,200 USD",
        "The platform must support audit logging and integrate with vendor APIs.",
        "Section I: Assumptions and Exclusions",
        "The client will provide AWS access and sample anonymized Excel files.",
    ]:
        pdf.drawString(40, y, line)
        y -= 20
    pdf.save()

    benchmarks = load_sales_benchmark_projects(sales_dir)

    assert benchmarks
    assert benchmarks[0]["name"] == "Data-driven Pharmacy Performance Web-Platform"
    assert benchmarks[0]["client"] == "Allwin Rx Buying Group"
    assert benchmarks[0]["timelineWeeks"] == "10 - 12 Weeks"
    assert benchmarks[0]["costUSD"] == 18200.0
    assert "backend" in benchmarks[0]["techStack"]
    assert benchmarks[0]["teamRoles"]
    assert benchmarks[0]["assumptions"]


def test_load_sales_benchmark_projects_reads_csv_estimate_sheets(tmp_path: Path):
    sales_dir = tmp_path / "sales_benchmarks"
    sales_dir.mkdir()
    csv_path = sales_dir / "linkpay_estimate.csv"
    csv_path.write_text(
        "Module,Feature,Description,Role,BE,Priority\n"
        "Integration Hub,API Sync,Sync external payment APIs,Backend Engineer,24,MVP 1\n"
        "Security & Access,SSO Login,Azure AD SSO flow,Backend Engineer,18,MVP 1\n",
        encoding="utf-8",
    )

    benchmarks = load_sales_benchmark_projects(sales_dir)

    assert benchmarks
    benchmark = next(item for item in benchmarks if item["source"].endswith("linkpay_estimate.csv"))
    assert benchmark["actualHours"] == 42
    assert "Integration Hub" in benchmark["modules"]
    assert benchmark["teamRoles"]
    assert benchmark["stories"]
    assert benchmark["featureBenchmarks"]
    assert benchmark["featureBenchmarks"][0]["hours"] == 24


def test_load_sales_benchmark_projects_reads_xlsx_estimate_sheets(tmp_path: Path):
    sales_dir = tmp_path / "sales_benchmarks"
    sales_dir.mkdir()
    xlsx_path = sales_dir / "feature_listing.xlsx"

    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["Module", "Feature", "Description", "Role", "BE", "Phase"])
    worksheet.append(["Workspace UI", "Dashboard", "Operational dashboard for client users", "Frontend Engineer", 16, "MVP 1"])
    worksheet.append(["Reporting & Exports", "CSV Export", "Export filtered reports", "Backend Engineer", 12, "MVP 2"])
    workbook.save(xlsx_path)

    benchmarks = load_sales_benchmark_projects(sales_dir)

    assert benchmarks
    benchmark = next(item for item in benchmarks if item["source"].endswith("feature_listing.xlsx"))
    assert benchmark["actualHours"] == 28
    assert "Workspace UI" in benchmark["modules"]
    assert benchmark["stories"]
    assert benchmark["embeddingText"]
    assert benchmark["featureBenchmarks"]


def test_historical_guidance_includes_feature_benchmark_references_from_spreadsheets(tmp_path: Path):
    sales_dir = tmp_path / "sales_benchmarks"
    sales_dir.mkdir()
    csv_path = sales_dir / "structured_estimate.csv"
    csv_path.write_text(
        "Module,Feature,Description,Role,BE,Priority\n"
        "Integration Hub,API Sync,Sync external payment APIs,Backend Engineer,24,MVP 1\n"
        "Security & Access,SSO Login,Azure AD SSO flow,Backend Engineer,18,MVP 1\n",
        encoding="utf-8",
    )

    guidance = build_historical_estimate_guidance(
        _requirements(),
        _module_estimates(),
        {"domainSignals": ["authentication", "integration", "audit"]},
        sales_directory=sales_dir,
    )

    assert guidance["featureBenchmarkReferences"]
    assert any(item["module"] == "Integration Hub" for item in guidance["featureBenchmarkReferences"])
    assert any(item.get("referenceHours") for item in guidance["featureBenchmarkReferences"])


def test_spreadsheet_feature_references_filter_out_section_like_rows(tmp_path: Path):
    sales_dir = tmp_path / "sales_benchmarks"
    sales_dir.mkdir()
    csv_path = sales_dir / "noisy_estimate.csv"
    csv_path.write_text(
        "Module,Feature,Description,Role,BE,Priority\n"
        "Core Platform,Section A: Company Profile,,Backend Engineer,20,MVP 1\n"
        "Core Platform,Implement DAX query execution,Execute parameterized DAX queries,Backend Engineer,24,MVP 1\n",
        encoding="utf-8",
    )

    benchmarks = load_sales_benchmark_projects(sales_dir)

    benchmark = next(item for item in benchmarks if item["source"].endswith("noisy_estimate.csv"))
    assert len(benchmark["featureBenchmarks"]) == 1
    assert benchmark["featureBenchmarks"][0]["feature"] == "Implement DAX query execution: Execute parameterized DAX queries"
