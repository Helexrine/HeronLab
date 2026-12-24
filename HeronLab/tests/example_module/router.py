"""One route that starts a background job; the page then follows it through ``/api/jobs/{id}``."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel

from backend.core.jobs import JobRecord, job_manager

router = APIRouter(prefix="/api/modules/example", tags=["example"])


class CountRequest(BaseModel):
    text: str


@router.post("/count")
async def api_count(payload: CountRequest) -> dict[str, Any]:
    async def _run(_job: JobRecord) -> dict[str, Any]:
        return {"words": len(payload.text.split())}

    return job_manager.submit("example_count", "", "Count words", _run).to_dict()
