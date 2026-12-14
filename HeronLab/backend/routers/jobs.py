"""Background jobs inspection API."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from backend.core.jobs import job_manager

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get("")
def list_jobs(workspace_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
    return job_manager.list_jobs(workspace_id=workspace_id, limit=limit)


@router.get("/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    job = job_manager.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job
