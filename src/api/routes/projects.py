from __future__ import annotations

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ...core.db import get_db
from ...core.models import JobRun
from ...core.schemas import (
    EstimationSaveRequest,
    ProcessProjectRequest,
    ProjectCreate,
    ReviewSubmissionRequest,
    TechStackSelectionRequest,
)
from ...core.services.project_service import (
    add_project_file,
    create_job,
    create_project,
    persist_analysis_result,
    project_graph_state,
    get_project,
    list_project_files,
)
from ...core.storage import save_project_file
from ...generation import apply_estimation_editor_payload, build_estimation_editor_payload, build_estimation_workbook
from ...generation.generators import (
    build_proposal_docx,
    build_proposal_html,
    build_proposal_markdown,
    build_proposal_pdf,
    summarize_estimation_workbook,
)
from ...exporters import build_feature_listing_workbook
from ...ingestion import read_supported_file
from ...worker.tasks import analyze_project_task
from ...estimation import (
    apply_tech_stack_factors_to_module_estimates,
    build_detailed_estimation,
    build_quality_review,
    build_risk_assessment,
    build_scope_summary,
    build_tech_stack_impact,
    compute_role_multipliers,
    confidence_score,
    identify_risks,
    merge_llm_risks,
    simulate_timeline,
    build_resource_plan,
)


router = APIRouter(prefix="/api/projects", tags=["projects"])


def _safe_doc_text(value: object) -> str:
    return " ".join(str(value or "").replace("\x00", "").split()).strip()


def _build_questionnaire_docx(project_name: str, questions: list[dict]) -> bytes:
    from datetime import datetime
    from io import BytesIO

    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    section = doc.sections[0]
    section.top_margin = Inches(0.65)
    section.bottom_margin = Inches(0.65)
    section.left_margin = Inches(0.7)
    section.right_margin = Inches(0.7)

    styles = doc.styles
    styles["Normal"].font.name = "Calibri"
    styles["Normal"].font.size = Pt(10.5)
    for style_name in ("Title", "Heading 1", "Heading 2"):
        styles[style_name].font.name = "Calibri"

    title = doc.add_paragraph()
    title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_run = title.add_run("Discovery Questionnaire")
    title_run.bold = True
    title_run.font.size = Pt(20)
    title_run.font.color.rgb = RGBColor(0, 171, 228)

    subtitle = doc.add_paragraph()
    subtitle.alignment = WD_ALIGN_PARAGRAPH.CENTER
    subtitle_run = subtitle.add_run(_safe_doc_text(project_name) or "Project")
    subtitle_run.bold = True
    subtitle_run.font.size = Pt(12)

    meta = doc.add_paragraph()
    meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
    meta_run = meta.add_run(f"Prepared by Ahex Technologies | Exported {datetime.now().strftime('%d %b %Y, %I:%M %p')}")
    meta_run.font.size = Pt(9)
    meta_run.font.color.rgb = RGBColor(90, 103, 120)

    doc.add_paragraph(
        "Please review the questions below and provide answers before estimation proceeds. "
        "If a question is left unanswered, the recommended assumption may be used for planning."
    )

    for index, item in enumerate(questions, start=1):
        question = _safe_doc_text(item.get("question"))
        if not question:
            continue

        heading = doc.add_paragraph()
        heading_run = heading.add_run(f"Q{index}. {question}")
        heading_run.bold = True
        heading_run.font.size = Pt(12)
        heading_run.font.color.rgb = RGBColor(0, 79, 113)

        category = _safe_doc_text(item.get("category"))
        if category:
            p = doc.add_paragraph()
            p.add_run("Category: ").bold = True
            p.add_run(category)

        rationale = _safe_doc_text(item.get("rationale"))
        if rationale:
            p = doc.add_paragraph()
            p.add_run("Why this matters: ").bold = True
            p.add_run(rationale)

        options = item.get("options") or []
        if not isinstance(options, list):
            options = []
        recommended = _safe_doc_text(item.get("recommended_option") or item.get("recommendedOption") or (options[0] if options else ""))
        recommended_answer = _safe_doc_text(item.get("recommended_answer") or item.get("recommendedAnswer") or recommended)

        if options:
            doc.add_paragraph("Options:", style=None).runs[0].bold = True
            for option in options[:4]:
                option_text = _safe_doc_text(option)
                marker = " (Recommended)" if option_text.lower() == recommended.lower() and recommended else ""
                doc.add_paragraph(f"{option_text}{marker}", style="List Bullet")

        if recommended_answer:
            p = doc.add_paragraph()
            p.add_run("Recommended assumption if unanswered: ").bold = True
            p.add_run(recommended_answer)

        p = doc.add_paragraph()
        p.add_run("Client answer:").bold = True
        doc.add_paragraph("_" * 95)
        doc.add_paragraph("")

    buffer = BytesIO()
    doc.save(buffer)
    return buffer.getvalue()


@router.post("")
def create_project_endpoint(payload: ProjectCreate, db: Session = Depends(get_db)) -> dict:
    project = create_project(db, payload.name, payload.llm_provider, payload.llm_model)
    return {
        "id": project.id,
        "name": project.name,
        "status": project.status,
        "workflow_status": project.workflow_status,
        "source_type": project.source_type,
        "llm_provider": project.llm_provider,
        "llm_model": project.llm_model,
    }


@router.get("")
def list_projects_endpoint(db: Session = Depends(get_db)) -> list[dict]:
    from ...core.models import Project

    projects = db.query(Project).order_by(Project.id.desc()).all()
    return [
        {
            "id": project.id,
            "name": project.name,
            "status": project.status,
            "workflow_status": project.workflow_status,
            "source_type": project.source_type,
            "llm_provider": project.llm_provider,
            "llm_model": project.llm_model,
        }
        for project in projects
    ]


@router.post("/{project_id}/files")
async def upload_project_file(
    project_id: int,
    files: list[UploadFile] | None = File(None),
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
) -> dict:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")

    incoming_files = list(files or [])
    if file is not None:
        incoming_files.append(file)
    if not incoming_files:
        raise HTTPException(status_code=400, detail="Upload at least one file.")

    uploaded: list[dict] = []
    for item in incoming_files:
        content = await item.read()
        if not content:
            raise HTTPException(status_code=400, detail=f"Uploaded file is empty: {item.filename or 'unnamed file'}")

        destination = save_project_file(project_id, item.filename or "uploaded.txt", content)
        project_file = add_project_file(
            db,
            project_id=project_id,
            filename=item.filename or destination.name,
            storage_path=str(destination),
            mime_type=item.content_type,
            size_bytes=len(content),
        )
        uploaded.append(
            {
                "file_id": project_file.id,
                "project_id": project_id,
                "filename": project_file.filename,
                "storage_path": project_file.storage_path,
            }
        )

    return {
        "project_id": project_id,
        "files": uploaded,
        "file_count": len(uploaded),
    }


@router.post("/{project_id}/process")
def process_project_endpoint(
    project_id: int,
    payload: ProcessProjectRequest,
    db: Session = Depends(get_db),
) -> dict:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    if not list_project_files(db, project_id):
        raise HTTPException(status_code=400, detail="Upload a file before starting analysis.")

    job = create_job(db, project_id, message="Queued for analysis")
    task = analyze_project_task.delay(
        project_id=project_id,
        job_id=job.id,
        llm_provider=payload.llm_provider or project.llm_provider,
        llm_model=payload.llm_model or project.llm_model,
        debug_trace=payload.debug_trace,
        project_context={
            "project_type": payload.project_type,
            "project_current_status": payload.project_current_status,
        },
    )

    from ...core.services.project_service import update_job

    update_job(
        db,
        job.id,
        task_id=task.id,
        status="queued",
        workflow_stage="queued",
        progress_percent=5,
        message="Queued in Celery",
    )
    return {"project_id": project_id, "job_id": job.id, "task_id": task.id, "status": "queued"}


@router.post("/sample")
def process_sample_project_endpoint(
    payload: ProcessProjectRequest,
    db: Session = Depends(get_db),
) -> dict:
    source_path = "samples/discovery-session.txt"
    document = read_supported_file(source_path)
    project = create_project(
        db,
        name=document["title"],
        llm_provider=payload.llm_provider,
        llm_model=payload.llm_model,
    )
    content = document["raw"].encode("utf-8")
    destination = save_project_file(project.id, document["title"], content)
    add_project_file(
        db,
        project_id=project.id,
        filename=document["title"],
        storage_path=str(destination),
        mime_type="text/plain",
        size_bytes=len(content),
    )

    job = create_job(db, project.id, message="Queued sample for analysis")
    task = analyze_project_task.delay(
        project_id=project.id,
        job_id=job.id,
        llm_provider=payload.llm_provider or project.llm_provider,
        llm_model=payload.llm_model or project.llm_model,
        debug_trace=payload.debug_trace,
        project_context={
            "project_type": payload.project_type,
            "project_current_status": payload.project_current_status,
        },
    )
    from ...core.services.project_service import update_job

    update_job(
        db,
        job.id,
        task_id=task.id,
        status="queued",
        workflow_stage="queued",
        progress_percent=5,
        message="Queued in Celery",
    )
    return {"project_id": project.id, "job_id": job.id, "task_id": task.id, "status": "queued"}


def _queue_review_resume(
    db: Session,
    project_id: int,
    project_name: str,
    review_type: str,
    review_payload: dict,
    llm_provider: str | None,
    llm_model: str | None,
) -> dict:
    # Consume the pending review immediately. This makes review submission idempotent from the
    # user's perspective: a second click/request will no longer see the project as waiting.
    project = get_project(db, project_id)
    if project:
        project.pending_review_type = None
        project.pending_review_payload_json = None
        project.workflow_status = "queued"
        db.add(project)
        db.commit()

    job = create_job(db, project_id, job_type=f"{review_type}_resume", message=f"Queued {review_type} review")
    task = analyze_project_task.delay(
        project_id=project_id,
        job_id=job.id,
        llm_provider=llm_provider,
        llm_model=llm_model,
        review_type=review_type,
        review_payload=review_payload,
    )
    from ...core.services.project_service import update_job

    update_job(
        db,
        job.id,
        task_id=task.id,
        status="queued",
        workflow_stage=f"awaiting_{review_type}_resume",
        progress_percent=5,
        message=f"Queued {review_type} review",
    )
    return {
        "project_id": project_id,
        "project_name": project_name,
        "job_id": job.id,
        "task_id": task.id,
        "status": "queued",
    }


@router.post("/{project_id}/review/discovery")
def submit_discovery_review(
    project_id: int,
    payload: ReviewSubmissionRequest,
    db: Session = Depends(get_db),
) -> dict:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    if project.pending_review_type != "discovery":
        raise HTTPException(status_code=400, detail="Project is not waiting for discovery answers.")

    return _queue_review_resume(
        db,
        project_id,
        project.name,
        "discovery",
        {"answers": payload.answers or [], "notes": payload.notes},
        project.llm_provider,
        project.llm_model,
    )


@router.post("/{project_id}/review/requirements")
def submit_requirements_review(
    project_id: int,
    payload: ReviewSubmissionRequest,
    db: Session = Depends(get_db),
) -> dict:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    if project.pending_review_type != "requirements":
        raise HTTPException(status_code=400, detail="Project is not waiting for requirements approval.")
    if not payload.requirements and not payload.user_stories:
        raise HTTPException(status_code=400, detail="Reviewed requirements or user stories are required.")

    review_payload = {
        "requirements": payload.requirements,
        "userStories": payload.user_stories,
        "notes": payload.notes,
    }
    return _queue_review_resume(
        db,
        project_id,
        project.name,
        "requirements",
        review_payload,
        project.llm_provider,
        project.llm_model,
    )


@router.post("/{project_id}/review/tech-stack")
def submit_tech_stack_review(
    project_id: int,
    payload: TechStackSelectionRequest,
    db: Session = Depends(get_db),
) -> dict:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    if project.pending_review_type != "tech_stack":
        raise HTTPException(status_code=400, detail="Project is not waiting for tech stack selection.")

    selection = payload.selections or {}
    if not selection:
        raise HTTPException(status_code=400, detail="Tech stack selections are required.")

    review_payload = {"selections": selection, "notes": payload.notes}
    return _queue_review_resume(
        db,
        project_id,
        project.name,
        "tech_stack",
        review_payload,
        project.llm_provider,
        project.llm_model,
    )


@router.get("/{project_id}")
def project_detail_endpoint(project_id: int, db: Session = Depends(get_db)) -> dict:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    latest_job = db.query(JobRun).filter_by(project_id=project_id).order_by(JobRun.id.desc()).first()
    return {
        "id": project.id,
        "name": project.name,
        "status": project.status,
        "workflow_status": project.workflow_status,
        "source_type": project.source_type,
        "llm_provider": project.llm_provider,
        "llm_model": project.llm_model,
        "latest_job_id": latest_job.id if latest_job else None,
        "pending_review_type": project.pending_review_type,
    }


@router.get("/{project_id}/results")
def project_results_endpoint(project_id: int, db: Session = Depends(get_db)) -> dict:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    if not project.latest_payload_json:
        if project.pending_review_payload_json:
            import json

            return {
                "projectId": project.id,
                "status": project.status,
                "workflowStatus": project.workflow_status,
                "pendingReviewType": project.pending_review_type,
                "pendingReview": json.loads(project.pending_review_payload_json),
                "graphState": project_graph_state(project),
            }
        raise HTTPException(status_code=404, detail="No analysis results found for this project.")
    import json

    analysis = json.loads(project.latest_payload_json)
    analysis["pendingReviewType"] = project.pending_review_type
    if project.pending_review_payload_json:
        analysis["pendingReview"] = json.loads(project.pending_review_payload_json)
    analysis["workflowStatus"] = project.workflow_status
    analysis["graphState"] = analysis.get("graphState", {}) or project_graph_state(project)
    return analysis


@router.get("/{project_id}/estimation")
def project_estimation_endpoint(project_id: int, db: Session = Depends(get_db)) -> dict:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    if not project.latest_payload_json:
        raise HTTPException(status_code=404, detail="No analysis results found for this project.")

    import json

    analysis = json.loads(project.latest_payload_json)
    payload = build_estimation_editor_payload(analysis)
    payload["projectId"] = project.id
    payload["projectName"] = payload.get("projectName") or project.name
    payload["projectSourceName"] = project.name
    return payload


@router.post("/{project_id}/estimation")
def project_save_estimation_endpoint(
    project_id: int,
    payload: EstimationSaveRequest,
    db: Session = Depends(get_db),
) -> dict:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    if not project.latest_payload_json:
        raise HTTPException(status_code=404, detail="No analysis results found for this project.")

    import json

    analysis = json.loads(project.latest_payload_json)
    updated_analysis = apply_estimation_editor_payload(analysis, payload.model_dump())
    persist_analysis_result(db, project_id, updated_analysis)
    editor_payload = build_estimation_editor_payload(updated_analysis)
    editor_payload["projectId"] = project_id
    editor_payload["projectSourceName"] = project.name
    return {
        "saved": True,
        "projectId": project_id,
        "estimation": editor_payload,
    }


@router.post("/{project_id}/tech-stack")
def project_update_tech_stack_endpoint(
    project_id: int,
    payload: TechStackSelectionRequest,
    db: Session = Depends(get_db),
) -> dict:
    """
    Stores user-selected tech stack preferences and applies deterministic estimate factors.
    This does not call the LLM. It recalculates estimate totals and derived summaries using
    existing analysis artifacts.
    """
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    if not project.latest_payload_json:
        raise HTTPException(status_code=404, detail="No analysis results found for this project.")

    import json

    analysis = json.loads(project.latest_payload_json)
    selection = payload.selections or {}
    role_multipliers = compute_role_multipliers(selection)
    before_hours = float(sum(float(item.get("hours") or 0) for item in (analysis.get("moduleEstimates", []) or [])))

    updated_module_estimates = apply_tech_stack_factors_to_module_estimates(
        analysis.get("moduleEstimates", []) or [],
        role_multipliers=role_multipliers,
    )
    after_hours = float(sum(float(item.get("hours") or 0) for item in updated_module_estimates))
    impact = build_tech_stack_impact(
        before_hours=before_hours,
        after_hours=after_hours,
        role_multipliers=role_multipliers,
        selection=selection,
    )

    updated_analysis = dict(analysis)
    updated_analysis["moduleEstimates"] = updated_module_estimates
    updated_analysis["techStackSelection"] = selection
    updated_analysis["techStackImpact"] = impact
    updated_analysis["recommendedTechStack"] = updated_analysis.get("recommendedTechStack", {}) or {}

    # Recompute derived items deterministically.
    dependency_graph = updated_analysis.get("dependencyGraph", {}) or {}
    timeline = simulate_timeline(updated_module_estimates, dependency_graph)
    updated_analysis["timeline"] = timeline
    updated_analysis["resourcePlan"] = build_resource_plan(updated_module_estimates)

    llm_meta = (updated_analysis.get("llmNotes", {}) or {}).get("extraction", {}) or {}
    risks = merge_llm_risks(
        identify_risks(updated_analysis.get("requirements", []) or [], updated_module_estimates, dependency_graph),
        llm_meta,
    )
    updated_analysis["risks"] = risks
    updated_analysis["confidenceScore"] = confidence_score(updated_analysis.get("requirements", []) or [], risks)

    total_hours = float(sum(float(item.get("hours") or 0) for item in updated_module_estimates))
    updated_analysis["riskAssessment"] = build_risk_assessment(
        project_id=str((updated_analysis.get("inputCollection", {}) or {}).get("projectId") or project_id),
        requirements=updated_analysis.get("requirements", []) or [],
        base_total_hours=total_hours,
        risks=risks,
        input_collection=updated_analysis.get("inputCollection", {}) or {},
        triage=updated_analysis.get("llmNotes", {}).get("triage", {}) or {},
    )

    updated_analysis["detailedEstimation"] = build_detailed_estimation(
        project_id=str((updated_analysis.get("inputCollection", {}) or {}).get("projectId") or project_id),
        module_estimates=updated_module_estimates,
        resource_plan=updated_analysis.get("resourcePlan", []) or [],
        timeline=timeline,
        risk_assessment=updated_analysis["riskAssessment"],
        assumptions=(updated_analysis.get("llmNotes", {}) or {}).get("assumptions", []) or [],
        input_collection=updated_analysis.get("inputCollection", {}) or {},
    )

    updated_analysis["qualityReview"] = build_quality_review(
        project_id=str((updated_analysis.get("inputCollection", {}) or {}).get("projectId") or project_id),
        requirements=updated_analysis.get("requirements", []) or [],
        module_estimates=updated_module_estimates,
        architecture_plan=updated_analysis.get("architecturePlan", {}) or {},
        risk_assessment=updated_analysis["riskAssessment"],
        detailed_estimation=updated_analysis["detailedEstimation"],
        input_collection=updated_analysis.get("inputCollection", {}) or {},
        triage=updated_analysis.get("llmNotes", {}).get("triage", {}) or {},
    )

    updated_analysis["scopeSummary"] = build_scope_summary(updated_analysis)

    persist_analysis_result(db, project_id, updated_analysis)
    editor_payload = build_estimation_editor_payload(updated_analysis)
    editor_payload["projectId"] = project_id
    editor_payload["projectSourceName"] = project.name
    editor_payload["techStackSelection"] = selection
    editor_payload["techStackImpact"] = impact
    return {
        "saved": True,
        "projectId": project_id,
        "techStackSelection": selection,
        "techStackImpact": impact,
        "estimation": editor_payload,
    }


@router.get("/{project_id}/estimate.xlsx")
def project_export_estimate_xlsx_endpoint(project_id: int, db: Session = Depends(get_db)) -> Response:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    if not project.latest_payload_json:
        raise HTTPException(status_code=404, detail="No analysis results found for this project.")

    import json
    from pathlib import Path

    analysis = json.loads(project.latest_payload_json)
    content = build_estimation_workbook(analysis)
    filename = f"{Path(project.name).stem or 'project'}.estimate.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/{project_id}/estimate.feature-listing.xlsx")
def project_export_feature_listing_xlsx_endpoint(project_id: int, db: Session = Depends(get_db)) -> Response:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")
    if not project.latest_payload_json:
        raise HTTPException(status_code=404, detail="No analysis results found for this project.")

    import json
    from pathlib import Path

    analysis = json.loads(project.latest_payload_json)
    content = build_feature_listing_workbook(analysis)
    filename = f"{Path(project.name).stem or 'project'}.feature-listing.xlsx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{project_id}/proposal.md")
async def project_create_proposal_endpoint(
    project_id: int,
    source: str = Form("current"),
    industry: str = Form("General"),
    proposal_type: str = Form("project_based"),
    project_type: str = Form("mvp"),
    project_status: str = Form("not_developed"),
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
) -> Response:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")

    import json
    from pathlib import Path

    xlsx_bytes: bytes
    analysis_context = None
    normalized_source = (source or "current").strip().lower()
    if normalized_source == "upload":
        if not file:
            raise HTTPException(status_code=400, detail="Upload an XLSX file when source is 'upload'.")
        upload_name = str(file.filename or "").lower()
        if not upload_name.endswith(".xlsx"):
            raise HTTPException(status_code=400, detail="Only .xlsx files are supported for proposal upload.")
        xlsx_bytes = await file.read()
        if not xlsx_bytes:
            raise HTTPException(status_code=400, detail="Uploaded XLSX file is empty.")
    else:
        if not project.latest_payload_json:
            raise HTTPException(status_code=404, detail="No analysis results found for this project.")
        analysis = json.loads(project.latest_payload_json)
        analysis_context = analysis
        xlsx_bytes = build_feature_listing_workbook(analysis)

    summary, sample_rows = summarize_estimation_workbook(xlsx_bytes)
    content = build_proposal_markdown(
        project_name=project.name,
        industry=(industry or "General").strip() or "General",
        proposal_type=(proposal_type or "project_based").strip() or "project_based",
        project_type=(project_type or "mvp").strip() or "mvp",
        project_status=(project_status or "not_developed").strip() or "not_developed",
        summary=summary,
        sample_rows=sample_rows,
        analysis_context=analysis_context,
    )
    filename = f"{Path(project.name).stem or 'project'}.proposal.md"
    return Response(
        content=content,
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{project_id}/proposal.docx")
async def project_create_proposal_docx_endpoint(
    project_id: int,
    source: str = Form("current"),
    industry: str = Form("General"),
    proposal_type: str = Form("project_based"),
    project_type: str = Form("mvp"),
    project_status: str = Form("not_developed"),
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
) -> Response:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")

    import json
    from pathlib import Path

    analysis_context = None
    normalized_source = (source or "current").strip().lower()
    if normalized_source == "upload":
        if not file:
            raise HTTPException(status_code=400, detail="Upload an XLSX file when source is 'upload'.")
        upload_name = str(file.filename or "").lower()
        if not upload_name.endswith(".xlsx"):
            raise HTTPException(status_code=400, detail="Only .xlsx files are supported for proposal upload.")
        xlsx_bytes = await file.read()
        if not xlsx_bytes:
            raise HTTPException(status_code=400, detail="Uploaded XLSX file is empty.")
    else:
        if not project.latest_payload_json:
            raise HTTPException(status_code=404, detail="No analysis results found for this project.")
        analysis = json.loads(project.latest_payload_json)
        analysis_context = analysis
        xlsx_bytes = build_feature_listing_workbook(analysis)

    summary, sample_rows = summarize_estimation_workbook(xlsx_bytes)
    content = build_proposal_docx(
        project_name=project.name,
        industry=(industry or "General").strip() or "General",
        proposal_type=(proposal_type or "project_based").strip() or "project_based",
        project_type=(project_type or "mvp").strip() or "mvp",
        project_status=(project_status or "not_developed").strip() or "not_developed",
        summary=summary,
        sample_rows=sample_rows,
        analysis_context=analysis_context,
    )
    filename = f"{Path(project.name).stem or 'project'}.proposal.docx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{project_id}/questionnaire.docx")
async def project_create_questionnaire_docx_endpoint(
    project_id: int,
    payload: dict = Body(...),
    db: Session = Depends(get_db),
) -> Response:
    from pathlib import Path

    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")

    questions = payload.get("questions") or []
    if not isinstance(questions, list) or not questions:
        raise HTTPException(status_code=400, detail="Discovery questions are required.")

    title = _safe_doc_text(payload.get("title")) or project.name or "Project"
    content = _build_questionnaire_docx(title, [item for item in questions if isinstance(item, dict)])
    filename = f"{Path(title).stem or 'project'}.discovery-questionnaire.docx"
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{project_id}/proposal.html")
async def project_create_proposal_html_endpoint(
    project_id: int,
    source: str = Form("current"),
    industry: str = Form("General"),
    proposal_type: str = Form("project_based"),
    project_type: str = Form("mvp"),
    project_status: str = Form("not_developed"),
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
) -> Response:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")

    import json
    from pathlib import Path

    analysis_context = None
    normalized_source = (source or "current").strip().lower()
    if normalized_source == "upload":
        if not file:
            raise HTTPException(status_code=400, detail="Upload an XLSX file when source is 'upload'.")
        upload_name = str(file.filename or "").lower()
        if not upload_name.endswith(".xlsx"):
            raise HTTPException(status_code=400, detail="Only .xlsx files are supported for proposal upload.")
        xlsx_bytes = await file.read()
        if not xlsx_bytes:
            raise HTTPException(status_code=400, detail="Uploaded XLSX file is empty.")
    else:
        if not project.latest_payload_json:
            raise HTTPException(status_code=404, detail="No analysis results found for this project.")
        analysis = json.loads(project.latest_payload_json)
        analysis_context = analysis
        xlsx_bytes = build_feature_listing_workbook(analysis)

    summary, sample_rows = summarize_estimation_workbook(xlsx_bytes)
    content = build_proposal_html(
        project_name=project.name,
        industry=(industry or "General").strip() or "General",
        proposal_type=(proposal_type or "project_based").strip() or "project_based",
        project_type=(project_type or "mvp").strip() or "mvp",
        project_status=(project_status or "not_developed").strip() or "not_developed",
        summary=summary,
        sample_rows=sample_rows,
        analysis_context=analysis_context,
    )
    filename = f"{Path(project.name).stem or 'project'}.proposal.html"
    return Response(
        content=content,
        media_type="text/html; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{project_id}/proposal.pdf")
async def project_create_proposal_pdf_endpoint(
    project_id: int,
    source: str = Form("current"),
    industry: str = Form("General"),
    proposal_type: str = Form("project_based"),
    project_type: str = Form("mvp"),
    project_status: str = Form("not_developed"),
    file: UploadFile | None = File(None),
    db: Session = Depends(get_db),
) -> Response:
    project = get_project(db, project_id)
    if not project:
        raise HTTPException(status_code=404, detail=f"Project not found: {project_id}")

    import json
    from pathlib import Path

    analysis_context = None
    normalized_source = (source or "current").strip().lower()
    if normalized_source == "upload":
        if not file:
            raise HTTPException(status_code=400, detail="Upload an XLSX file when source is 'upload'.")
        upload_name = str(file.filename or "").lower()
        if not upload_name.endswith(".xlsx"):
            raise HTTPException(status_code=400, detail="Only .xlsx files are supported for proposal upload.")
        xlsx_bytes = await file.read()
        if not xlsx_bytes:
            raise HTTPException(status_code=400, detail="Uploaded XLSX file is empty.")
    else:
        if not project.latest_payload_json:
            raise HTTPException(status_code=404, detail="No analysis results found for this project.")
        analysis = json.loads(project.latest_payload_json)
        analysis_context = analysis
        xlsx_bytes = build_feature_listing_workbook(analysis)

    summary, sample_rows = summarize_estimation_workbook(xlsx_bytes)
    content = build_proposal_pdf(
        project_name=project.name,
        industry=(industry or "General").strip() or "General",
        proposal_type=(proposal_type or "project_based").strip() or "project_based",
        project_type=(project_type or "mvp").strip() or "mvp",
        project_status=(project_status or "not_developed").strip() or "not_developed",
        summary=summary,
        sample_rows=sample_rows,
        analysis_context=analysis_context,
    )
    filename = f"{Path(project.name).stem or 'project'}.proposal.pdf"
    return Response(
        content=content,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
