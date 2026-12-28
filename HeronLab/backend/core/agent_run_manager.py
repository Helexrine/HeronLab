"""Process-wide manager for background Agent runs with replayable SSE event buffers."""
from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, AsyncIterator

from .chat_engines import DEFAULT_ENGINE_ID, ChatEngine, EngineTurn, get_engine
from .db import HeronDB
from .module_registry import get_module, list_workspace_modules

COMPLETED_RUN_TTL_SECONDS = 600.0
MAX_BUFFERED_EVENTS_PER_RUN = 50000
ACTIVE_STATUSES = ("running", "waiting_approval")


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _resolve_workspace_title(db: HeronDB, module_type: str, workspace_id: str) -> str:
    try:
        for manifest in list_workspace_modules():
            if manifest.id == module_type and manifest.list_workspaces:
                for item in manifest.list_workspaces(db):
                    if item.get("id") == workspace_id:
                        title = str(item.get("title") or "").strip()
                        if title:
                            return title
    except Exception:
        pass
    return workspace_id


@dataclass
class AgentRunState:
    run_id: str
    session_id: str
    module_type: str
    workspace_id: str
    workspace_title: str
    session_title: str
    status: str = "running"  # running | waiting_approval | done | error | cancelled
    started_at: str = field(default_factory=_utc_now)
    finished_at: str | None = None
    finished_monotonic: float | None = None
    pending_approval: dict[str, Any] | None = None
    step_limit_reached: bool = False
    error: str = ""
    last_seq: int = 0
    events: list[dict[str, Any]] = field(default_factory=list)
    subscribers: set[asyncio.Queue[dict[str, Any] | None]] = field(default_factory=set)
    task: asyncio.Task[None] | None = None
    cancelled_by_user: bool = False

    def is_active(self) -> bool:
        if self.task is not None and self.task.done():
            return False
        return self.status in ACTIVE_STATUSES

    def to_summary(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "session_id": self.session_id,
            "module_type": self.module_type,
            "workspace_id": self.workspace_id,
            "workspace_title": self.workspace_title,
            "session_title": self.session_title,
            "status": self.status,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "last_seq": self.last_seq,
            "step_limit_reached": self.step_limit_reached,
            "error": self.error,
            "pending_approval": dict(self.pending_approval) if self.pending_approval else None,
        }


class AgentRunManager:
    """In-process singleton keeping agent turns alive across SSE disconnects."""

    def __init__(self) -> None:
        self._runs: dict[str, AgentRunState] = {}

    def _prune_finished(self) -> None:
        now = time.monotonic()
        stale_ids: list[str] = []
        for sid, run in self._runs.items():
            if run.is_active():
                continue
            if (
                run.finished_monotonic is not None
                and now - run.finished_monotonic > COMPLETED_RUN_TTL_SECONDS
            ):
                stale_ids.append(sid)
        for sid in stale_ids:
            self._runs.pop(sid, None)

    def _emit(self, run: AgentRunState, event: dict[str, Any]) -> dict[str, Any]:
        run.last_seq += 1
        envelope = dict(event)
        envelope["seq"] = run.last_seq
        if len(run.events) < MAX_BUFFERED_EVENTS_PER_RUN:
            run.events.append(envelope)
        else:
            # Keep buffer bounded while preserving replay semantics for tail subscribers.
            run.events.pop(0)
            run.events.append(envelope)
        for queue in list(run.subscribers):
            try:
                queue.put_nowait(dict(envelope))
            except Exception:
                pass
        return envelope

    def _close_subscribers(self, run: AgentRunState) -> None:
        for queue in list(run.subscribers):
            try:
                queue.put_nowait(None)
            except Exception:
                pass
        run.subscribers.clear()

    def _finalize_streaming_messages(
        self,
        db: HeronDB,
        session_id: str,
        *,
        status: str = "done",
        error: str = "",
    ) -> None:
        try:
            for msg in db.list_chat_messages(session_id):
                if msg.get("status") == "streaming":
                    db.update_chat_message(
                        msg["id"],
                        status=status,
                        error=error if error else None,
                    )
        except Exception:
            pass

    def get_run(self, session_id: str) -> AgentRunState | None:
        return self._runs.get(session_id)

    def has_active_run(self, session_id: str) -> bool:
        run = self._runs.get(session_id)
        return bool(run and run.is_active())

    def emit_external_event(self, session_id: str, event: dict[str, Any]) -> bool:
        run = self._runs.get(session_id)
        if not run or not run.is_active():
            return False
        self._apply_event_state(run, event)
        self._emit(run, event)
        return True

    def _normalize_pending_approval(self, info: dict[str, Any]) -> dict[str, Any]:
        return {
            "approval_id": info.get("approval_id") or "",
            "tool_name": info.get("tool_name") or "",
            "title": info.get("title") or "",
            "summary": info.get("summary") or "",
            "details": info.get("details") or {},
            "risk_level": info.get("risk_level") or "normal",
            "warnings": list(info.get("warnings") or []),
            "operations": list(info.get("operations") or []),
            "diffs": list(info.get("diffs") or []),
            "command": info.get("command") or "",
            "cwd": info.get("cwd") or "",
            "message_id": info.get("message_id") or "",
            "tool_call": dict(info["tool_call"]) if isinstance(info.get("tool_call"), dict) else None,
        }

    def set_waiting_approval(self, session_id: str, approval_info: dict[str, Any]) -> None:
        run = self._runs.get(session_id)
        if not run or not run.is_active():
            return
        run.status = "waiting_approval"
        run.pending_approval = self._normalize_pending_approval(approval_info)

    def clear_waiting_approval(self, session_id: str, approval_id: str | None = None) -> None:
        run = self._runs.get(session_id)
        if not run:
            return
        if run.pending_approval and approval_id:
            if run.pending_approval.get("approval_id") != approval_id:
                return
        run.pending_approval = None
        if run.status == "waiting_approval":
            run.status = "running"

    def _apply_event_state(self, run: AgentRunState, ev: dict[str, Any]) -> None:
        ev_type = ev.get("type")
        if ev_type in ("command_approval_required", "tool_approval_required"):
            run.status = "waiting_approval"
            tool_name = (
                ev.get("tool_name")
                or (ev.get("tool_call") or {}).get("name")
                or ("run_command" if ev_type == "command_approval_required" else "")
            )
            run.pending_approval = self._normalize_pending_approval({**ev, "tool_name": tool_name})
        elif ev_type == "tool_result":
            if run.status == "waiting_approval":
                run.status = "running"
                run.pending_approval = None
        elif ev_type == "done":
            sess = ev.get("session")
            if isinstance(sess, dict) and sess.get("title"):
                run.session_title = str(sess["title"])
            if ev.get("step_limit_reached"):
                run.step_limit_reached = True
        elif ev_type == "error":
            err = str(ev.get("error") or "Unknown error")
            run.error = err

    def start_run(
        self,
        *,
        db: HeronDB,
        session_id: str,
        user_message: str,
        model_profile_id: str,
        command_policy: str = "ask",
        preset_goal_id: str | None = None,
        ui_context: dict[str, Any] | None = None,
        server_base_url: str = "",
    ) -> AgentRunState:
        self._prune_finished()
        existing = self._runs.get(session_id)
        if existing and existing.is_active():
            raise RuntimeError(f"Session '{session_id}' already has an active run.")

        session = db.get_chat_session(session_id)
        if not session:
            raise ValueError("Chat session not found")
        if session.get("kind") == "pipeline_trace":
            raise ValueError("Pipeline trace sessions are read-only")
        engine_id = str(session.get("engine_id") or DEFAULT_ENGINE_ID)
        engine = get_engine(engine_id)

        module_type = str(session.get("module_type") or "")
        manifest = get_module(module_type)
        resolved_engine_id = str(getattr(engine, "id", engine_id) or engine_id)
        if manifest is not None and not manifest.supports_chat_engine(resolved_engine_id):
            raise ValueError(
                f"Module '{module_type}' does not support chat engine '{resolved_engine_id}'"
            )
        workspace_id = str(session.get("workspace_id") or "")
        run = AgentRunState(
            run_id=f"run-{uuid.uuid4().hex[:10]}",
            session_id=session_id,
            module_type=module_type,
            workspace_id=workspace_id,
            workspace_title=_resolve_workspace_title(db, module_type, workspace_id),
            session_title=str(session.get("title") or "New Chat"),
        )
        self._runs[session_id] = run
        run.task = asyncio.create_task(
            self._execute_run(
                run=run,
                engine=engine,
                turn=EngineTurn(
                    db=db,
                    session=session,
                    user_message=user_message,
                    model_profile_id=model_profile_id,
                    command_policy=command_policy,
                    preset_goal_id=preset_goal_id,
                    ui_context=dict(ui_context) if isinstance(ui_context, dict) else None,
                    server_base_url=server_base_url,
                ),
            ),
            name=f"agent-run-{session_id}",
        )
        return run

    async def _execute_run(
        self,
        *,
        run: AgentRunState,
        engine: ChatEngine,
        turn: EngineTurn,
    ) -> None:
        from . import agent_harness

        db = turn.db
        try:
            async for ev in engine.run_turn(turn):
                self._apply_event_state(run, ev)
                self._emit(run, ev)
        except asyncio.CancelledError:
            from .agent_mcp_bridge import mcp_bridge_registry

            mcp_bridge_registry.revoke_session(run.session_id)
            agent_harness.cancel_pending_approvals(run.session_id)
            self._finalize_streaming_messages(db, run.session_id, status="done")
            run.status = "cancelled"
            run.pending_approval = None
            run.finished_at = _utc_now()
            run.finished_monotonic = time.monotonic()
            final_session = None
            try:
                final_session = db.get_chat_session(run.session_id)
            except Exception:
                pass
            self._emit(run, {"type": "done", "cancelled": True, "session": final_session})
        except Exception as exc:
            from .agent_mcp_bridge import mcp_bridge_registry

            err_str = f"{type(exc).__name__}: {exc}"
            mcp_bridge_registry.revoke_session(run.session_id)
            agent_harness.cancel_pending_approvals(run.session_id)
            self._finalize_streaming_messages(db, run.session_id, status="error", error=err_str)
            run.status = "error"
            run.error = err_str
            run.pending_approval = None
            run.finished_at = _utc_now()
            run.finished_monotonic = time.monotonic()
            self._emit(run, {"type": "error", "error": err_str})
        else:
            from .agent_mcp_bridge import mcp_bridge_registry

            mcp_bridge_registry.revoke_session(run.session_id)
            agent_harness.cancel_pending_approvals(run.session_id)
            self._finalize_streaming_messages(db, run.session_id, status="done")
            run.pending_approval = None
            run.finished_at = _utc_now()
            run.finished_monotonic = time.monotonic()
            if run.status in ACTIVE_STATUSES:
                run.status = "error" if run.error else "done"
        finally:
            self._close_subscribers(run)

    async def subscribe(self, session_id: str, after_seq: int = 0) -> AsyncIterator[dict[str, Any]]:
        """Replay buffered events after `after_seq`, then stream live events.

        Disconnecting this iterator ONLY unsubscribes its queue; the background
        run continues executing until completion or explicit `cancel_run`.
        """
        run = self._runs.get(session_id)
        if not run:
            return

        queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()
        replay = [dict(ev) for ev in run.events if int(ev.get("seq", 0)) > after_seq]
        active = run.is_active()
        if active:
            run.subscribers.add(queue)

        try:
            for ev in replay:
                yield ev
            if not active:
                return
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield item
        finally:
            run.subscribers.discard(queue)

    async def cancel_run(self, session_id: str) -> bool:
        """Explicitly cancel an active background run for `session_id`."""
        from . import agent_harness
        from .agent_mcp_bridge import mcp_bridge_registry

        run = self._runs.get(session_id)
        if not run or not run.is_active():
            return False
        run.cancelled_by_user = True
        agent_harness.cancel_pending_approvals(session_id)
        mcp_bridge_registry.revoke_session(session_id)
        task = run.task
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        return True

    async def cancel_all(self) -> None:
        """End every active run, used when the app shuts down."""
        for session_id in list(self._runs):
            await self.cancel_run(session_id)

    def list_active_runs(self, include_recent_seconds: float = 120.0) -> list[dict[str, Any]]:
        """Return active (`running`/`waiting_approval`) runs and recently finished summaries."""
        self._prune_finished()
        now = time.monotonic()
        items: list[AgentRunState] = []
        for run in self._runs.values():
            if run.is_active():
                items.append(run)
            elif (
                run.finished_monotonic is not None
                and now - run.finished_monotonic <= include_recent_seconds
            ):
                items.append(run)

        def _sort_key(r: AgentRunState) -> tuple[int, float]:
            if r.status == "waiting_approval":
                return (0, 0.0)
            if r.status == "running":
                return (1, 0.0)
            return (2, -(r.finished_monotonic or 0.0))

        items.sort(key=_sort_key)
        return [r.to_summary() for r in items]

    def reset_for_tests(self) -> None:
        """Clear in-memory run records (used by unit tests)."""
        self._runs.clear()


agent_run_manager = AgentRunManager()
