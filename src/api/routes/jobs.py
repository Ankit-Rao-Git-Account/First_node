from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ...core.db import get_db
from ...core.services.project_service import get_job


router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get("/{job_id}")
def job_detail_endpoint(job_id: int, db: Session = Depends(get_db)) -> dict:
    job = get_job(db, job_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Job not found: {job_id}")
    return {
        "id": job.id,
        "project_id": job.project_id,
        "task_id": job.task_id,
        "job_type": job.job_type,
        "status": job.status,
        "workflow_stage": job.workflow_stage,
        "progress_percent": job.progress_percent,
        "message": job.message,
    }
