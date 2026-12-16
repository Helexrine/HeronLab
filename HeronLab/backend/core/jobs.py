"""Lightweight async background job tracker for OCR, slicing, sub-agent runs, and mapping."""
from __future__ import annotations

import asyncio
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class JobRecord:
    id: str
    kind: str
    workspace_id: str
    title: str
    status: str = "queued"  # queued | running | done | failed
    progress: float = 0.0
    message: str = ""
    stage: str = ""
    started_at: str = ""
    finished_at: str = ""
    logs: list[str] = field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "workspace_id": self.workspace_id,
            "title": self.title,
            "status": self.status,
            "progress": round(self.progress, 3),
            "message": self.message,
            "stage": self.stage,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "logs": self.logs[-100:],
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


class JobManager:
    def __init__(self) -> None:
        self._jobs: dict[str, JobRecord] = {}
        self._tasks: dict[str, asyncio.Task[Any]] = {}

    def submit(
        self,
        kind: str,
        workspace_id: str,
        title: str,
        coro_factory: Callable[[JobRecord], Awaitable[dict[str, Any] | None]],
    ) -> JobRecord:
        job_id = f"job-{uuid.uuid4().hex[:8]}"
        rec = JobRecord(id=job_id, kind=kind, workspace_id=workspace_id, title=title)
        self._jobs[job_id] = rec

        async def _runner() -> None:
            rec.status = "running"
            rec.started_at = _now()
            rec.updated_at = rec.started_at
            rec.logs.append(f"[{_now()}] Started: {title}")
            try:
                res = await coro_factory(rec)
                rec.result = res or {}
                rec.progress = 1.0
                rec.status = "done"
                rec.message = rec.message or "Completed"
                rec.logs.append(f"[{_now()}] Completed successfully.")
            except Exception as exc:
                rec.status = "failed"
                rec.error = f"{type(exc).__name__}: {exc}"
                rec.message = rec.error
                rec.logs.append(f"[{_now()}] ERROR: {rec.error}")
                rec.logs.append(traceback.format_exc()[-800:])
            finally:
                rec.finished_at = _now()
                rec.updated_at = rec.finished_at

        self._tasks[job_id] = asyncio.create_task(_runner())
        return rec

    def log(
        self,
        rec: JobRecord,
        text: str,
        progress: float | None = None,
        stage: str | None = None,
    ) -> None:
        rec.logs.append(f"[{_now()}] {text}")
        rec.message = text
        if stage is not None:
            rec.stage = stage
        if progress is not None:
            rec.progress = max(0.0, min(1.0, progress))
        rec.updated_at = _now()

    def get(self, job_id: str) -> dict[str, Any] | None:
        rec = self._jobs.get(job_id)
        return rec.to_dict() if rec else None

    def list_jobs(self, workspace_id: str | None = None, limit: int = 30) -> list[dict[str, Any]]:
        items = list(self._jobs.values())
        if workspace_id:
            items = [j for j in items if j.workspace_id == workspace_id]
        items.sort(key=lambda x: x.created_at, reverse=True)
        return [j.to_dict() for j in items[:limit]]


job_manager = JobManager()
