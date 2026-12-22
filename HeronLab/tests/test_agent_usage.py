"""Tests for real token usage collection, persistence, SSE events, and message API."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.core.agent_harness import normalize_usage, run_agent_turn_stream
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app


def _fresh_dir(name: str) -> Path:
    root = Path(__file__).resolve().parent / ".test_tmp" / name
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root, exist_ok=True)
    return root


def _make_client(tmp: Path) -> tuple[TestClient, HeronDB]:
    data_root = tmp / "heron_data"
    pointer_dir = tmp / "pointer"
    os.makedirs(data_root, exist_ok=True)
    os.makedirs(pointer_dir, exist_ok=True)
    os.environ["HERON_DATA_ROOT"] = str(data_root)
    os.environ["HERON_POINTER_DIR"] = str(pointer_dir)
    db = HeronDB(db_path=data_root / "heron.db")
    reset_db_singleton(db)
    app = create_app()
    return TestClient(app), db


def _seed_session(client: TestClient, db: HeronDB, *, name: str) -> tuple[str, str]:
    ws = client.post(
        "/api/modules/textbook/workspaces",
        json={"title": name, "subject": "Usage Testing"},
    ).json()
    prof = db.create_llm_profile(
        {
            "name": "Usage Mock",
            "base_url": "https://example.com/v1",
            "api_key": "sk-mock123456",
            "model": "mock-model",
        }
    )
    ses = db.create_chat_session(
        "textbook", ws["id"], title="New Chat", model_profile_id=prof["id"]
    )
    return ses["id"], prof["id"]


def _chunk(
    *,
    content: str = "",
    reasoning: str = "",
    tool_calls: list[Any] | None = None,
    usage: Any = None,
) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                delta=SimpleNamespace(
                    reasoning_content=reasoning,
                    content=content,
                    tool_calls=tool_calls,
                )
            )
        ],
        usage=usage,
    )


def _usage_only_chunk(usage: Any) -> SimpleNamespace:
    return SimpleNamespace(choices=[], usage=usage)


def _collect_events(
    db: HeronDB,
    session_id: str,
    profile_id: str,
    fake_create: Callable[..., Any],
) -> list[dict[str, Any]]:
    async def _run() -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        with patch("backend.core.agent_harness.AsyncOpenAI") as mock_oai:
            mock_oai.return_value.chat.completions.create = fake_create
            async for ev in run_agent_turn_stream(
                db=db,
                session_id=session_id,
                user_message="Please inspect the workspace",
                model_profile_id=profile_id,
                command_policy="disabled",
            ):
                events.append(ev)
        return events

    return asyncio.run(_run())


def test_normalize_usage_parses_provider_variants_and_omits_missing_fields() -> None:
    openai_usage = SimpleNamespace(
        prompt_tokens=1200,
        completion_tokens=300,
        total_tokens=1500,
        prompt_tokens_details=SimpleNamespace(cached_tokens=900),
    )
    assert normalize_usage(openai_usage) == {
        "prompt_tokens": 1200,
        "completion_tokens": 300,
        "total_tokens": 1500,
        "cache_hit_tokens": 900,
        "cache_miss_tokens": 300,
    }

    # DeepSeek reports cache hit/miss explicitly.
    assert normalize_usage(
        {
            "prompt_tokens": 1000,
            "completion_tokens": 200,
            "total_tokens": 1200,
            "prompt_cache_hit_tokens": 600,
            "prompt_cache_miss_tokens": 400,
        }
    ) == {
        "prompt_tokens": 1000,
        "completion_tokens": 200,
        "total_tokens": 1200,
        "cache_hit_tokens": 600,
        "cache_miss_tokens": 400,
    }

    # Nested dict details from proxies: miss is derived from prompt minus hit.
    assert normalize_usage(
        {"prompt_tokens": 200, "prompt_tokens_details": {"cached_tokens": 150}}
    ) == {
        "prompt_tokens": 200,
        "cache_hit_tokens": 150,
        "cache_miss_tokens": 50,
    }

    # Cache counters are omitted (not zero-filled) when the provider does not report them.
    plain = normalize_usage({"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60})
    assert plain == {"prompt_tokens": 50, "completion_tokens": 10, "total_tokens": 60}
    assert "cache_hit_tokens" not in plain
    assert "cache_miss_tokens" not in plain

    # Explicit zeroes are real data and must be preserved.
    zero_cache = normalize_usage(
        {
            "prompt_tokens": 100,
            "completion_tokens": 5,
            "total_tokens": 105,
            "prompt_cache_hit_tokens": 0,
            "prompt_cache_miss_tokens": 100,
        }
    )
    assert zero_cache["cache_hit_tokens"] == 0
    assert zero_cache["cache_miss_tokens"] == 100

    # Missing total is derived only when both prompt and completion are known.
    assert normalize_usage({"prompt_tokens": 40, "completion_tokens": 8}) == {
        "prompt_tokens": 40,
        "completion_tokens": 8,
        "total_tokens": 48,
    }
    assert normalize_usage({"total_tokens": 77}) == {"total_tokens": 77}
    assert normalize_usage(None) == {}
    assert normalize_usage({}) == {}


def test_harness_usage_events_persist_each_assistant_step_and_message_api() -> None:
    tmp = _fresh_dir("usage_harness")
    try:
        client, db = _make_client(tmp)
        ses_id, prof_id = _seed_session(client, db, name="Usage Harness")
        captured_calls: list[dict[str, Any]] = []

        async def fake_create(**kwargs: Any):
            captured_calls.append(kwargs)
            if len(captured_calls) == 1:
                async def _tool_stream():
                    yield _chunk(
                        tool_calls=[
                            SimpleNamespace(
                                index=0,
                                id="tc-1",
                                function=SimpleNamespace(
                                    name="list_files", arguments='{"path": "."}'
                                ),
                            )
                        ]
                    )
                    yield _usage_only_chunk(
                        SimpleNamespace(
                            prompt_tokens=500,
                            completion_tokens=40,
                            total_tokens=540,
                            prompt_tokens_details=SimpleNamespace(cached_tokens=300),
                        )
                    )

                return _tool_stream()

            async def _final_stream():
                yield _chunk(content="All done")
                yield _usage_only_chunk(
                    {
                        "prompt_tokens": 700,
                        "completion_tokens": 60,
                        "total_tokens": 760,
                        "prompt_cache_hit_tokens": 200,
                        "prompt_cache_miss_tokens": 500,
                    }
                )

            return _final_stream()

        events = _collect_events(db, ses_id, prof_id, fake_create)
        assert any(e["type"] == "done" for e in events)
        assert not any(e["type"] == "error" for e in events)
        assert len(captured_calls) == 2
        for call in captured_calls:
            assert call["stream"] is True
            assert call["stream_options"] == {"include_usage": True}

        usage_events = [e for e in events if e["type"] == "usage"]
        expected_usages = [
            {
                "prompt_tokens": 500,
                "completion_tokens": 40,
                "total_tokens": 540,
                "cache_hit_tokens": 300,
                "cache_miss_tokens": 200,
            },
            {
                "prompt_tokens": 700,
                "completion_tokens": 60,
                "total_tokens": 760,
                "cache_hit_tokens": 200,
                "cache_miss_tokens": 500,
            },
        ]
        assert len(usage_events) == 2

        assistant_messages = [
            m for m in db.list_chat_messages(ses_id) if m["role"] == "assistant"
        ]
        assert len(assistant_messages) == 2
        for event, message, expected in zip(usage_events, assistant_messages, expected_usages):
            assert event["message_id"] == message["id"]
            assert event["usage"] == expected
            assert message["usage"] == expected

        # Each step's usage is stored per assistant message and emitted before its tool call.
        event_types = [e["type"] for e in events]
        assert event_types.index("usage") < event_types.index("tool_call")

        with db.connect() as conn:
            rows = conn.execute(
                "SELECT usage_json FROM chat_messages WHERE session_id = ? AND role = 'assistant' "
                "ORDER BY created_at ASC, rowid ASC",
                (ses_id,),
            ).fetchall()
        assert [json.loads(r["usage_json"]) for r in rows] == expected_usages

        # Message API returns parsed usage and hides the raw usage_json column.
        resp = client.get(f"/api/agent/sessions/{ses_id}/messages")
        assert resp.status_code == 200
        api_messages = resp.json()
        api_assistants = [m for m in api_messages if m["role"] == "assistant"]
        assert [m["usage"] for m in api_assistants] == expected_usages
        assert all("usage_json" not in m for m in api_messages)
        assert all(m["usage"] is None for m in api_messages if m["role"] != "assistant")
    finally:
        reset_db_singleton(None)


def test_system_prompt_names_the_model_that_answers_each_turn() -> None:
    tmp = _fresh_dir("prompt_model_name")
    try:
        client, db = _make_client(tmp)
        ses_id, first_id = _seed_session(client, db, name="Model name")
        second = db.create_llm_profile(
            {"name": "Other", "base_url": "https://b.example/v1", "api_key": "sk-other123", "model": "other-model"}
        )
        prompts: list[str] = []

        async def fake_create(**kwargs: Any):
            prompts.append(kwargs["messages"][0]["content"])

            async def _gen():
                yield _chunk(content="ok")

            return _gen()

        for profile_id in (first_id, first_id, second["id"]):
            _collect_events(db, ses_id, profile_id, fake_create)
        assert f"'{db.get_llm_profile(first_id)['model']}'" in prompts[0]
        # Unchanged between turns, so the provider can keep its prompt cache.
        assert prompts[1] == prompts[0]
        assert "'other-model'" in prompts[2]
    finally:
        reset_db_singleton(None)


def test_stream_endpoint_emits_usage_sse_event() -> None:
    tmp = _fresh_dir("usage_sse_http")
    try:
        client, db = _make_client(tmp)
        ses_id, prof_id = _seed_session(client, db, name="SSE Usage")

        async def fake_create(**kwargs: Any):
            async def _gen():
                yield _chunk(content="SSE answer")
                yield _usage_only_chunk(
                    {
                        "prompt_tokens": 30,
                        "completion_tokens": 7,
                        "total_tokens": 37,
                        "prompt_tokens_details": {"cached_tokens": 20},
                    }
                )

            return _gen()

        with patch("backend.core.agent_harness.AsyncOpenAI") as mock_oai:
            mock_oai.return_value.chat.completions.create = fake_create
            with client.stream(
                "POST",
                f"/api/agent/sessions/{ses_id}/stream",
                json={
                    "message": "SSE hello",
                    "model_profile_id": prof_id,
                    "command_policy": "disabled",
                },
            ) as resp:
                assert resp.status_code == 200
                body = "".join(resp.iter_text())

        events = [
            json.loads(line[5:].strip())
            for line in body.splitlines()
            if line.startswith("data:")
        ]
        usage_events = [e for e in events if e["type"] == "usage"]
        assert len(usage_events) == 1
        assert usage_events[0]["usage"] == {
            "prompt_tokens": 30,
            "completion_tokens": 7,
            "total_tokens": 37,
            "cache_hit_tokens": 20,
            "cache_miss_tokens": 10,
        }
        assert usage_events[0]["message_id"]
        assert any(e["type"] == "done" for e in events)

        api_messages = client.get(f"/api/agent/sessions/{ses_id}/messages").json()
        assistants = [m for m in api_messages if m["role"] == "assistant"]
        assert assistants[-1]["usage"] == usage_events[0]["usage"]
    finally:
        reset_db_singleton(None)


def test_harness_without_usage_reports_no_event_or_fabricated_values() -> None:
    tmp = _fresh_dir("usage_missing")
    try:
        client, db = _make_client(tmp)
        ses_id, prof_id = _seed_session(client, db, name="No Usage")

        async def fake_create(**kwargs: Any):
            async def _gen():
                yield _chunk(content="Plain answer")

            return _gen()

        events = _collect_events(db, ses_id, prof_id, fake_create)
        assert any(e["type"] == "done" for e in events)
        assert not any(e["type"] == "error" for e in events)
        assert not any(e["type"] == "usage" for e in events)

        assistant = [m for m in db.list_chat_messages(ses_id) if m["role"] == "assistant"][0]
        assert assistant["usage"] is None
        with db.connect() as conn:
            raw = conn.execute(
                "SELECT usage_json FROM chat_messages WHERE id = ?", (assistant["id"],)
            ).fetchone()["usage_json"]
        assert raw == ""

        api_messages = client.get(f"/api/agent/sessions/{ses_id}/messages").json()
        assert [m["usage"] for m in api_messages if m["role"] == "assistant"] == [None]
    finally:
        reset_db_singleton(None)


class _ProviderBadRequest(Exception):
    """Stand-in for a provider 400/422 rejecting stream_options."""

    status_code = 400


@pytest.mark.parametrize(
    "error_message",
    [
        "unknown parameter: stream_options",
        "400 Bad Request",
    ],
    ids=["message-marker", "bare-400"],
)
def test_harness_retries_once_without_stream_options_when_rejected(error_message: str) -> None:
    tmp = _fresh_dir(f"usage_fallback_{error_message.replace(' ', '_').replace(':', '')}")
    try:
        client, db = _make_client(tmp)
        ses_id, prof_id = _seed_session(client, db, name="Fallback")
        calls: list[dict[str, Any]] = []

        async def fake_create(**kwargs: Any):
            calls.append(kwargs)
            if "stream_options" in kwargs:
                raise _ProviderBadRequest(error_message)

            async def _gen():
                yield _chunk(content="Retry succeeded")

            return _gen()

        events = _collect_events(db, ses_id, prof_id, fake_create)
        assert len(calls) == 2
        assert calls[0]["stream_options"] == {"include_usage": True}
        assert "stream_options" not in calls[1]
        assert any(e["type"] == "done" for e in events)
        assert not any(e["type"] == "error" for e in events)
        assert not any(e["type"] == "usage" for e in events)

        assistants = [m for m in db.list_chat_messages(ses_id) if m["role"] == "assistant"]
        assert len(assistants) == 1
        assert assistants[0]["content"] == "Retry succeeded"
        assert assistants[0]["status"] == "done"
        assert assistants[0]["usage"] is None
    finally:
        reset_db_singleton(None)


def test_harness_reports_error_when_fallback_attempt_also_fails() -> None:
    tmp = _fresh_dir("usage_fallback_error")
    try:
        client, db = _make_client(tmp)
        ses_id, prof_id = _seed_session(client, db, name="Fallback Error")
        calls: list[dict[str, Any]] = []

        async def fake_create(**kwargs: Any):
            calls.append(kwargs)
            raise _ProviderBadRequest("400 Bad Request")

        events = _collect_events(db, ses_id, prof_id, fake_create)
        assert len(calls) == 2
        assert "stream_options" in calls[0]
        assert "stream_options" not in calls[1]
        error_events = [e for e in events if e["type"] == "error"]
        assert len(error_events) == 1
        assert error_events[0]["message_id"]

        assistants = [m for m in db.list_chat_messages(ses_id) if m["role"] == "assistant"]
        assert len(assistants) == 1
        assert assistants[0]["status"] == "error"
        assert assistants[0]["usage"] is None
    finally:
        reset_db_singleton(None)


def test_legacy_chat_messages_schema_migrates_usage_json_idempotently() -> None:
    tmp = _fresh_dir("usage_migration")
    try:
        data_root = tmp / "heron_data"
        pointer_dir = tmp / "pointer"
        os.makedirs(data_root, exist_ok=True)
        os.makedirs(pointer_dir, exist_ok=True)
        os.environ["HERON_DATA_ROOT"] = str(data_root)
        os.environ["HERON_POINTER_DIR"] = str(pointer_dir)
        db_path = data_root / "heron.db"

        conn = sqlite3.connect(db_path)
        conn.executescript(
            """
            CREATE TABLE chat_sessions (
                id TEXT PRIMARY KEY,
                module_type TEXT NOT NULL,
                workspace_id TEXT NOT NULL,
                title TEXT NOT NULL,
                model_profile_id TEXT NOT NULL DEFAULT '',
                archived INTEGER NOT NULL DEFAULT 0,
                kind TEXT NOT NULL DEFAULT 'chat',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE TABLE chat_messages (
                id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                reasoning TEXT NOT NULL DEFAULT '',
                tool_calls_json TEXT NOT NULL DEFAULT '[]',
                tool_call_id TEXT NOT NULL DEFAULT '',
                tool_name TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'done',
                error TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL
            );
            INSERT INTO chat_sessions (id, module_type, workspace_id, title, created_at, updated_at)
            VALUES ('ses-legacy', 'textbook', 'ws-legacy', 'Legacy', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
            INSERT INTO chat_messages (id, session_id, role, content, created_at)
            VALUES ('msg-legacy', 'ses-legacy', 'assistant', 'Old answer', '2026-01-01T00:00:01+00:00');
            """
        )
        conn.commit()
        conn.close()

        db = HeronDB(db_path=db_path)
        reset_db_singleton(db)
        with db.connect() as conn:
            cols = {r["name"] for r in conn.execute("PRAGMA table_info(chat_messages)").fetchall()}
        assert "usage_json" in cols

        legacy = db.list_chat_messages("ses-legacy")
        assert len(legacy) == 1
        assert legacy[0]["usage"] is None

        created = db.add_chat_message(
            "ses-legacy",
            role="assistant",
            content="New answer",
            usage={"prompt_tokens": 12, "completion_tokens": 3, "total_tokens": 15},
        )
        assert created["usage"] == {
            "prompt_tokens": 12,
            "completion_tokens": 3,
            "total_tokens": 15,
        }

        # Omitting usage on update keeps the stored value; passing usage replaces it.
        kept = db.update_chat_message(created["id"], content="New answer v2")
        assert kept is not None
        assert kept["usage"] == created["usage"]
        replaced = db.update_chat_message(
            created["id"],
            usage={"total_tokens": 20, "cache_hit_tokens": 5, "cache_miss_tokens": 15},
        )
        assert replaced is not None
        assert replaced["usage"] == {
            "total_tokens": 20,
            "cache_hit_tokens": 5,
            "cache_miss_tokens": 15,
        }

        # Re-opening the database is idempotent and preserves stored usage.
        db_again = HeronDB(db_path=db_path)
        assert db_again.list_chat_messages("ses-legacy")[1]["usage"] == replaced["usage"]

        # Legacy messages without usage still return usage: null through the API.
        client = TestClient(create_app())
        api_messages = client.get("/api/agent/sessions/ses-legacy/messages").json()
        assert api_messages[0]["usage"] is None
        assert api_messages[1]["usage"] == replaced["usage"]
    finally:
        reset_db_singleton(None)
