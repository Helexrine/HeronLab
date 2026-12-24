"""Lightweight async background job tracker for OCR, slicing, sub-agent runs, and mapping."""
from __future__ import annotations

import asyncio
import contextlib
import contextvars
import time
import traceback
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from functools import partial
from typing import Any, Awaitable, Callable, Iterator


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobError(Exception):
    """A failure whose message is written for the user; shown as it is, without a traceback."""


@dataclass
class JobRecord:
    id: str
    kind: str
    workspace_id: str
    title: str
    status: str = "queued"  # queued | running | cancelling | cancelled | done | failed
    progress: float = 0.0
    indeterminate: bool = False
    progress_current: int | None = None
    progress_total: int | None = None
    progress_unit: str = ""
    cancellable: bool = True
    supports_rollback: bool = False
    message: str = ""
    stage: str = ""
    started_at: str = ""
    finished_at: str = ""
    logs: list[str] = field(default_factory=list)
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: str = field(default_factory=_now)
    updated_at: str = field(default_factory=_now)
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event, repr=False)
    rollback_requested: bool = field(default=False, repr=False)
    #: What a job is waiting for while it is ``queued`` again ("ocr", "transcribe").
    wait_reason: str = ""
    # A job can wait several times, so both times are summed up span by span.
    _run_total: float = field(default=0.0, repr=False)
    _wait_total: float = field(default=0.0, repr=False)
    _run_since: float | None = field(default=None, repr=False)
    _wait_since: float | None = field(default_factory=time.monotonic, repr=False)
    _waiting: int = field(default=0, repr=False)

    def _switch_clock(self, running: bool | None) -> None:
        """Close the open span, then time running, waiting, or (``None``) nothing."""
        now = time.monotonic()
        if self._run_since is not None:
            self._run_total += now - self._run_since
        if self._wait_since is not None:
            self._wait_total += now - self._wait_since
        self._run_since = now if running is True else None
        self._wait_since = now if running is False else None

    @property
    def run_seconds(self) -> float:
        open_span = time.monotonic() - self._run_since if self._run_since is not None else 0.0
        return self._run_total + open_span

    @property
    def wait_seconds(self) -> float:
        open_span = time.monotonic() - self._wait_since if self._wait_since is not None else 0.0
        return self._wait_total + open_span

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "kind": self.kind,
            "workspace_id": self.workspace_id,
            "title": self.title,
            "status": self.status,
            "progress": round(self.progress, 3),
            "indeterminate": bool(self.indeterminate),
            "progress_current": self.progress_current,
            "progress_total": self.progress_total,
            "progress_unit": self.progress_unit,
            "cancellable": bool(self.cancellable),
            "supports_rollback": bool(self.supports_rollback),
            "message": self.message,
            "stage": self.stage,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "run_seconds": round(self.run_seconds, 1),
            "wait_seconds": round(self.wait_seconds, 1),
            "wait_reason": self.wait_reason,
            "logs": self.logs[-100:],
            "result": self.result,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


_current_job: contextvars.ContextVar[JobRecord | None] = contextvars.ContextVar(
    "heron_current_job", default=None
)


@contextlib.contextmanager
def waiting(reason: str) -> Iterator[None]:
    """Show the running job as queued while it waits for something another job holds.

    Does nothing outside a job. A job being cancelled stays ``cancelling``.
    """
    rec = _current_job.get()
    if rec is None:
        yield
        return
    rec._waiting += 1
    if rec._waiting == 1 and rec.status == "running":
        rec.status = "queued"
        rec.wait_reason = reason
        rec._switch_clock(running=False)
    try:
        yield
    finally:
        rec._waiting -= 1
        if rec._waiting == 0 and rec.status == "queued":
            rec.status = "running"
            rec.wait_reason = ""
            rec._switch_clock(running=True)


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
        cancellable: bool = True,
        supports_rollback: bool = False,
    ) -> JobRecord:
        job_id = f"job-{uuid.uuid4().hex[:8]}"
        rec = JobRecord(
            id=job_id,
            kind=kind,
            workspace_id=workspace_id,
            title=title,
            cancellable=cancellable,
            supports_rollback=supports_rollback,
        )
        self._jobs[job_id] = rec

        async def _runner() -> None:
            _current_job.set(rec)
            rec.started_at = _now()
            rec.updated_at = rec.started_at
            if rec.cancel_event.is_set():
                rec.status = "cancelled"
                rec._switch_clock(running=None)
                rec.indeterminate = False
                rec.message = "Cancelled before start."
                rec.logs.append(f"[{_now()}] Cancelled before start.")
                rec.finished_at = _now()
                rec.updated_at = rec.finished_at
                self._tasks.pop(job_id, None)
                return

            rec.status = "running"
            rec._switch_clock(running=True)
            rec.logs.append(f"[{_now()}] Started: {title}")
            try:
                res = await coro_factory(rec)
                rec.result = res or {}
                rec.progress = 1.0
                rec.indeterminate = False
                rec.status = "done"
                rec.message = rec.message or "Completed"
                rec.logs.append(f"[{_now()}] Completed successfully.")
            except asyncio.CancelledError:
                rec.status = "cancelled"
                rec.indeterminate = False
                msg_low = (rec.message or "").lower()
                if "rolled back" in msg_low or "kept completed" in msg_low or "cancelled;" in msg_low:
                    pass
                else:
                    rec.message = (
                        "Cancelled (rolled back)." if rec.rollback_requested else "Cancelled."
                    )
                rec.logs.append(
                    f"[{_now()}] Cancelled"
                    + (" (rollback requested)." if rec.rollback_requested else ".")
                )
            except JobError as exc:
                rec.status = "failed"
                rec.indeterminate = False
                rec.error = rec.message = str(exc)
                rec.logs.append(f"[{_now()}] ERROR: {rec.error}")
            except Exception as exc:
                rec.status = "failed"
                rec.indeterminate = False
                rec.error = f"{type(exc).__name__}: {exc}"
                rec.message = rec.error
                rec.logs.append(f"[{_now()}] ERROR: {rec.error}")
                rec.logs.append(traceback.format_exc()[-800:])
            finally:
                rec._switch_clock(running=None)
                rec.wait_reason = ""
                rec.finished_at = _now()
                rec.updated_at = rec.finished_at
                self._tasks.pop(job_id, None)

        self._tasks[job_id] = asyncio.create_task(_runner())
        return rec

    def cancel(self, job_id: str, rollback: bool = False) -> dict[str, Any] | None:
        rec = self._jobs.get(job_id)
        if not rec:
            return None
        if rec.status in ("done", "failed", "cancelled"):
            return rec.to_dict()
        if not rec.cancellable:
            raise ValueError(f"Job '{job_id}' is not cancellable.")
        rec.rollback_requested = bool(rollback)
        rec.cancel_event.set()
        if rec.status in ("queued", "running"):
            rec.status = "cancelling"
            rec.message = (
                "Cancelling & rolling back..." if rollback else "Cancelling..."
            )
            rec.logs.append(
                f"[{_now()}] Cancellation requested"
                + (" (with rollback)." if rollback else ".")
            )
            rec.updated_at = _now()
        task = self._tasks.get(job_id)
        if task is not None and not task.done():
            task.cancel()
        return rec.to_dict()

    def log(
        self,
        rec: JobRecord,
        text: str,
        progress: float | None = None,
        stage: str | None = None,
        indeterminate: bool | None = None,
        current: int | None = None,
        total: int | None = None,
        unit: str | None = None,
    ) -> None:
        rec.logs.append(f"[{_now()}] {text}")
        rec.message = text
        if stage is not None:
            rec.stage = stage
        if current is not None:
            rec.progress_current = int(current)
        if total is not None:
            rec.progress_total = int(total)
        if unit is not None:
            rec.progress_unit = unit
        if progress is not None:
            rec.progress = max(0.0, min(1.0, progress))
            if indeterminate is None:
                rec.indeterminate = False
        elif current is not None and total is not None and total > 0:
            rec.progress = max(0.0, min(1.0, current / total))
            if indeterminate is None:
                rec.indeterminate = False
        if indeterminate is not None:
            rec.indeterminate = bool(indeterminate)
            if indeterminate and current is None and total is None:
                rec.progress_current = None
                rec.progress_total = None
                rec.progress_unit = ""
        rec.updated_at = _now()

    def reporter(self, rec: JobRecord) -> Callable[..., None]:
        """Progress callback for ``rec`` with the signature OCR providers expect."""
        return partial(self.log, rec)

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
