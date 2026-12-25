"""Chat sessions and messages mixin for HeronDB."""
from __future__ import annotations

import json
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from .schema import utc_now

class ChatMixin:
    @staticmethod
    def _session_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["archived"] = bool(item.get("archived", 0))
        return item

    @staticmethod
    def _message_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        raw_tc = item.pop("tool_calls_json", "[]")
        try:
            item["tool_calls"] = json.loads(raw_tc or "[]")
        except json.JSONDecodeError:
            item["tool_calls"] = []
        raw_usage = item.pop("usage_json", "")
        usage: Any = None
        if raw_usage:
            try:
                parsed_usage = json.loads(raw_usage)
            except (json.JSONDecodeError, TypeError):
                parsed_usage = None
            if isinstance(parsed_usage, dict) and parsed_usage:
                usage = parsed_usage
        item["usage"] = usage
        return item

    def list_chat_sessions(
        self, module_type: str, workspace_id: str, include_archived: bool = False
    ) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if include_archived:
                rows = conn.execute(
                    "SELECT * FROM chat_sessions WHERE module_type = ? AND workspace_id = ? ORDER BY updated_at DESC",
                    (module_type, workspace_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM chat_sessions WHERE module_type = ? AND workspace_id = ? AND archived = 0 ORDER BY updated_at DESC",
                    (module_type, workspace_id),
                ).fetchall()
        return [self._session_row(r) for r in rows]

    def list_all_chat_sessions(
        self, module_type: str | None = None, include_archived: bool = False
    ) -> list[dict[str, Any]]:
        with self.connect() as conn:
            clauses: list[str] = []
            params: list[Any] = []
            if module_type:
                clauses.append("module_type = ?")
                params.append(module_type)
            if not include_archived:
                clauses.append("archived = 0")
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"SELECT * FROM chat_sessions {where} ORDER BY updated_at DESC",
                tuple(params),
            ).fetchall()
        return [self._session_row(r) for r in rows]

    def list_chat_sessions_with_counts(
        self, module_type: str, workspace_id: str, include_archived: bool = True
    ) -> list[dict[str, Any]]:
        """List sessions for a workspace with each session's message count."""
        with self.connect() as conn:
            archived_clause = "" if include_archived else " AND s.archived = 0"
            rows = conn.execute(
                f"""
                SELECT s.*,
                       (SELECT COUNT(*) FROM chat_messages m WHERE m.session_id = s.id) AS message_count
                FROM chat_sessions s
                WHERE s.module_type = ? AND s.workspace_id = ?{archived_clause}
                ORDER BY s.updated_at DESC
                """,
                (module_type, workspace_id),
            ).fetchall()
        items = [self._session_row(r) for r in rows]
        for item in items:
            item["message_count"] = int(item.get("message_count") or 0)
        return items

    def count_chat_sessions_for_workspace(self, module_type: str, workspace_id: str) -> int:
        """Count all sessions (including archived) attached to a module workspace."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM chat_sessions WHERE module_type = ? AND workspace_id = ?",
                (module_type, workspace_id),
            ).fetchone()
        return int(row[0]) if row else 0

    def delete_chat_sessions_by_workspace(self, module_type: str, workspace_id: str) -> int:
        """Delete all sessions and messages for a module workspace in one transaction."""
        with self.connect() as conn:
            conn.execute(
                """
                DELETE FROM chat_messages
                WHERE session_id IN (
                    SELECT id FROM chat_sessions WHERE module_type = ? AND workspace_id = ?
                )
                """,
                (module_type, workspace_id),
            )
            cur = conn.execute(
                "DELETE FROM chat_sessions WHERE module_type = ? AND workspace_id = ?",
                (module_type, workspace_id),
            )
            return int(cur.rowcount or 0)

    def get_chat_session(self, session_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM chat_sessions WHERE id = ?", (session_id,)
            ).fetchone()
        return self._session_row(row) if row else None

    def create_chat_session(
        self,
        module_type: str,
        workspace_id: str,
        title: str = "New Chat",
        model_profile_id: str = "",
        kind: str = "chat",
        engine_id: str = "api",
        reasoning_effort: str = "",
    ) -> dict[str, Any]:
        sid = f"ses-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO chat_sessions (id, module_type, workspace_id, title, model_profile_id, archived, kind, engine_id, reasoning_effort, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    module_type,
                    workspace_id,
                    (title or "New Chat").strip(),
                    model_profile_id or "",
                    kind or "chat",
                    engine_id or "api",
                    reasoning_effort or "",
                    now,
                    now,
                ),
            )
        return self.get_chat_session(sid) or {}

    def update_chat_session(
        self,
        session_id: str,
        title: str | None = None,
        archived: bool | None = None,
        model_profile_id: str | None = None,
        engine_id: str | None = None,
        engine_session_id: str | None = None,
        engine_model: str | None = None,
        reasoning_effort: str | None = None,
    ) -> dict[str, Any] | None:
        """Change a session's properties. Only messages move `updated_at`, which orders the lists."""
        existing = self.get_chat_session(session_id)
        if not existing:
            return None
        new_title = title.strip() if title is not None else existing["title"]
        new_archived = (
            (1 if archived else 0)
            if archived is not None
            else (1 if existing["archived"] else 0)
        )
        new_profile = (
            model_profile_id if model_profile_id is not None else existing["model_profile_id"]
        )
        engine = {
            "engine_id": engine_id,
            "engine_session_id": engine_session_id,
            "engine_model": engine_model,
            "reasoning_effort": reasoning_effort,
        }
        new_engine = [existing[k] if v is None else v for k, v in engine.items()]
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE chat_sessions
                SET title=?, archived=?, model_profile_id=?,
                    engine_id=?, engine_session_id=?, engine_model=?, reasoning_effort=?, updated_at=?
                WHERE id=?
                """,
                (new_title, new_archived, new_profile, *new_engine, existing["updated_at"], session_id),
            )
        return self.get_chat_session(session_id)

    def delete_chat_session(self, session_id: str) -> bool:
        with self.connect() as conn:
            conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,))
            cur = conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))
            return cur.rowcount > 0

    def list_chat_messages(self, session_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM chat_messages WHERE session_id = ? ORDER BY created_at ASC, rowid ASC",
                (session_id,),
            ).fetchall()
        return [self._message_row(r) for r in rows]

    def get_chat_message(self, message_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM chat_messages WHERE id = ?", (message_id,)
            ).fetchone()
        return self._message_row(row) if row else None

    def add_chat_message(
        self,
        session_id: str,
        role: str,
        content: str = "",
        reasoning: str = "",
        tool_calls: list[dict[str, Any]] | None = None,
        tool_call_id: str = "",
        tool_name: str = "",
        status: str = "done",
        error: str = "",
        usage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        mid = f"msg-{uuid.uuid4().hex[:10]}"
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO chat_messages (id, session_id, role, content, reasoning, tool_calls_json, tool_call_id, tool_name, status, error, usage_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    session_id,
                    role,
                    content,
                    reasoning,
                    json.dumps(tool_calls or [], ensure_ascii=False),
                    tool_call_id,
                    tool_name,
                    status,
                    error,
                    json.dumps(usage, ensure_ascii=False) if usage else "",
                    now,
                ),
            )
            conn.execute(
                "UPDATE chat_sessions SET updated_at = ? WHERE id = ?",
                (now, session_id),
            )
        return self.get_chat_message(mid) or {}

    def update_chat_message(
        self,
        message_id: str,
        content: str | None = None,
        reasoning: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        status: str | None = None,
        error: str | None = None,
        usage: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        existing = self.get_chat_message(message_id)
        if not existing:
            return None
        new_content = content if content is not None else existing["content"]
        new_reasoning = reasoning if reasoning is not None else existing["reasoning"]
        new_tc = tool_calls if tool_calls is not None else existing["tool_calls"]
        new_status = status if status is not None else existing["status"]
        new_error = error if error is not None else existing["error"]
        new_usage = usage if usage is not None else existing.get("usage")
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE chat_messages
                SET content=?, reasoning=?, tool_calls_json=?, status=?, error=?, usage_json=?
                WHERE id=?
                """,
                (
                    new_content,
                    new_reasoning,
                    json.dumps(new_tc, ensure_ascii=False),
                    new_status,
                    new_error,
                    json.dumps(new_usage, ensure_ascii=False) if new_usage else "",
                    message_id,
                ),
            )
            conn.execute(
                "UPDATE chat_sessions SET updated_at = ? WHERE id = ?",
                (utc_now(), existing["session_id"]),
            )
        return self.get_chat_message(message_id)

