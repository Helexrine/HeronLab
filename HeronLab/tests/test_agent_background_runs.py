"""Tests for AgentRunManager background runs (F3), configurable step limit (F6), generic tool approval, and workspace_mutated passthrough."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.core import agent_harness
from backend.core.agent_run_manager import AgentRunManager, agent_run_manager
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
    agent_run_manager.reset_for_tests()
    app = create_app()
    return TestClient(app), db


def _setup_session(client: TestClient, db: HeronDB) -> tuple[dict, dict, dict]:
    ws = client.post(
        "/api/modules/textbook/workspaces",
        json={"title": "Calc 1", "subject": "Math"},
    ).json()
    prof = db.create_llm_profile(
        {
            "name": "Mock",
            "base_url": "https://example.com/v1",
            "api_key": "sk-mock123456",
            "model": "mock-model",
        }
    )
    ses = db.create_chat_session(
        "textbook", ws["id"], title="Bg Session", model_profile_id=prof["id"]
    )
    return ws, prof, ses


def test_background_run_survives_disconnect_and_replays() -> None:
    tmp = _fresh_dir("bg_run_replay")
    try:
        client, db = _make_client(tmp)
        ws, prof, ses = _setup_session(client, db)
        mgr = AgentRunManager()

        async def fake_stream(**_kwargs):
            yield {"type": "message_start", "message_id": "m-1"}
            await asyncio.sleep(0.03)
            yield {"type": "content_delta", "message_id": "m-1", "delta": "part-1 "}
            await asyncio.sleep(0.05)
            yield {"type": "content_delta", "message_id": "m-1", "delta": "part-2"}
            yield {"type": "done", "session": db.get_chat_session(ses["id"])}

        async def _scenario():
            with patch.object(agent_harness, "run_agent_turn_stream", side_effect=fake_stream):
                run = mgr.start_run(
                    db=db,
                    session_id=ses["id"],
                    user_message="hello",
                    model_profile_id=prof["id"],
                )
                assert run.is_active()

                # First subscriber disconnects after receiving only the first event.
                sub1 = mgr.subscribe(ses["id"], after_seq=0)
                first = await sub1.__anext__()
                assert first["seq"] == 1
                assert first["type"] == "message_start"
                await sub1.aclose()

                # Background run MUST continue and finish cleanly.
                assert run.task is not None
                await asyncio.wait_for(run.task, timeout=2.0)
                assert run.status == "done"

                # Second subscriber replays remaining events after seq=1.
                replayed = [ev async for ev in mgr.subscribe(ses["id"], after_seq=1)]
                assert [e["seq"] for e in replayed] == [2, 3, 4]
                assert [e["type"] for e in replayed] == [
                    "content_delta",
                    "content_delta",
                    "done",
                ]

                active = mgr.list_active_runs(include_recent_seconds=60.0)
                assert len(active) == 1
                assert active[0]["session_id"] == ses["id"]
                assert active[0]["workspace_title"] == ws["title"]
                assert active[0]["status"] == "done"

        asyncio.run(_scenario())
    finally:
        reset_db_singleton(None)


def test_cancel_run_finalizes_streaming_message() -> None:
    tmp = _fresh_dir("bg_run_cancel")
    try:
        client, db = _make_client(tmp)
        _ws, prof, ses = _setup_session(client, db)
        mgr = AgentRunManager()
        started = asyncio.Event() if False else None  # created inside loop

        async def _scenario():
            ev_started = asyncio.Event()

            async def hanging_stream(**_kwargs):
                msg = db.add_chat_message(ses["id"], role="assistant", status="streaming")
                yield {"type": "message_start", "message_id": msg["id"]}
                ev_started.set()
                await asyncio.sleep(30.0)

            with patch.object(agent_harness, "run_agent_turn_stream", side_effect=hanging_stream):
                mgr.start_run(
                    db=db,
                    session_id=ses["id"],
                    user_message="hang",
                    model_profile_id=prof["id"],
                )
                await asyncio.wait_for(ev_started.wait(), timeout=2.0)
                cancelled = await mgr.cancel_run(ses["id"])
                assert cancelled is True

                run = mgr.get_run(ses["id"])
                assert run is not None
                assert run.status == "cancelled"
                msgs = db.list_chat_messages(ses["id"])
                assert all(m["status"] != "streaming" for m in msgs)

        asyncio.run(_scenario())
    finally:
        reset_db_singleton(None)


def test_generic_tool_approval_and_waiting_status() -> None:
    tmp = _fresh_dir("generic_tool_approval")
    try:
        client, db = _make_client(tmp)
        _ws, prof, ses = _setup_session(client, db)

        async def _scenario():
            approved_box: list[bool] = []
            ev_waiting = asyncio.Event()

            async def approval_stream(**_kwargs):
                yield {"type": "message_start", "message_id": "m-apr"}

                async def _ask():
                    return await agent_harness.request_tool_approval(
                        session_id=ses["id"],
                        approval_id="apr-quiz-1",
                        tool_name="quiz_edit_deck",
                        title="确认修改卡组",
                        summary="新增 3 张卡片",
                        details={"added": 3},
                    )

                task = asyncio.create_task(_ask())
                await asyncio.sleep(0.02)
                ev_waiting.set()
                approved = await task
                approved_box.append(approved)
                yield {"type": "done", "session": db.get_chat_session(ses["id"])}

            with patch.object(agent_harness, "run_agent_turn_stream", side_effect=approval_stream):
                run = agent_run_manager.start_run(
                    db=db,
                    session_id=ses["id"],
                    user_message="edit deck",
                    model_profile_id=prof["id"],
                )
                await asyncio.wait_for(ev_waiting.wait(), timeout=2.0)

                active = agent_run_manager.list_active_runs()
                assert len(active) == 1
                assert active[0]["status"] == "waiting_approval"
                assert active[0]["pending_approval"]["tool_name"] == "quiz_edit_deck"
                assert active[0]["pending_approval"]["approval_id"] == "apr-quiz-1"

                # Resolve via API endpoint (backward-compatible approve-command works too!)
                ok = agent_harness.resolve_tool_approval(ses["id"], "apr-quiz-1", True)
                assert ok is True
                assert run.task is not None
                await asyncio.wait_for(run.task, timeout=2.0)
                assert approved_box == [True]
                assert run.status == "done"

        asyncio.run(_scenario())
    finally:
        agent_run_manager.reset_for_tests()
        reset_db_singleton(None)


def test_agent_max_steps_setting_and_unlimited_zero() -> None:
    tmp = _fresh_dir("agent_max_steps_cfg")
    try:
        client, db = _make_client(tmp)
        _ws, prof, ses = _setup_session(client, db)

        # Default is 12
        r0 = client.get("/api/global/agent")
        assert r0.status_code == 200
        assert r0.json() == {"agent_max_steps": 12}

        # Reject negative value
        assert client.put("/api/global/agent", json={"agent_max_steps": -1}).status_code == 422

        # Set explicit limit of 3
        r1 = client.put("/api/global/agent", json={"agent_max_steps": 3})
        assert r1.status_code == 200
        assert r1.json() == {"agent_max_steps": 3}
        assert agent_harness.get_configured_max_steps(db) == 3

        async def _run_with_calls(total_tool_steps: int) -> list[dict]:
            counter = {"n": 0}

            async def fake_create(**_kwargs):
                counter["n"] += 1
                idx = counter["n"]

                async def _gen():
                    if idx <= total_tool_steps:
                        yield SimpleNamespace(
                            choices=[
                                SimpleNamespace(
                                    delta=SimpleNamespace(
                                        content="",
                                        reasoning_content="",
                                        tool_calls=[
                                            SimpleNamespace(
                                                index=0,
                                                id=f"tc-{idx}",
                                                function=SimpleNamespace(
                                                    name="list_files", arguments='{"path": "."}'
                                                ),
                                            )
                                        ],
                                    ),
                                    finish_reason="tool_calls",
                                )
                            ]
                        )
                    else:
                        yield SimpleNamespace(
                            choices=[
                                SimpleNamespace(
                                    delta=SimpleNamespace(content="all done", reasoning_content=""),
                                    finish_reason="stop",
                                )
                            ]
                        )

                return _gen()

            events = []
            with patch("backend.core.agent_harness.AsyncOpenAI") as mock_oai:
                mock_oai.return_value.chat.completions.create = fake_create
                async for ev in agent_harness.run_agent_turn_stream(
                    db=db,
                    session_id=ses["id"],
                    user_message="go",
                    model_profile_id=prof["id"],
                    command_policy="disabled",
                ):
                    events.append(ev)
            return events

        # Limit = 3 stops after 3 tool steps
        evs_limited = asyncio.run(_run_with_calls(total_tool_steps=10))
        done_limited = next(e for e in evs_limited if e["type"] == "done")
        assert done_limited.get("step_limit_reached") is True
        assert done_limited.get("max_steps") == 3

        # Limit = 0 is unlimited and completes all 14 tool steps
        r2 = client.put("/api/global/agent", json={"agent_max_steps": 0})
        assert r2.status_code == 200
        assert agent_harness.get_configured_max_steps(db) == 0

        evs_unlimited = asyncio.run(_run_with_calls(total_tool_steps=14))
        done_unlimited = next(e for e in evs_unlimited if e["type"] == "done")
        assert done_unlimited.get("step_limit_reached") is None
        assert any(e.get("delta") == "all done" for e in evs_unlimited)
    finally:
        agent_run_manager.reset_for_tests()
        reset_db_singleton(None)


def test_http_routes_and_workspace_mutated_passthrough() -> None:
    tmp = _fresh_dir("agent_routes_mutated")
    try:
        client, db = _make_client(tmp)
        ws, prof, ses = _setup_session(client, db)

        calls = {"n": 0}

        async def fake_create(**_kwargs):
            calls["n"] += 1
            idx = calls["n"]

            async def _gen():
                if idx == 1:
                    yield SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(
                                    content="",
                                    reasoning_content="",
                                    tool_calls=[
                                        SimpleNamespace(
                                            index=0,
                                            id="tc-mut",
                                            function=SimpleNamespace(
                                                name="list_files", arguments='{"path": "."}'
                                            ),
                                        )
                                    ],
                                ),
                                finish_reason="tool_calls",
                            )
                        ]
                    )
                else:
                    yield SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                delta=SimpleNamespace(content="mutated ok", reasoning_content=""),
                                finish_reason="stop",
                            )
                        ]
                    )

            return _gen()

        def fake_exec_tool(*_args, **_kwargs):
            return json.dumps({"ok": True, "workspace_mutated": True})

        with patch("backend.core.agent_harness.AsyncOpenAI") as mock_oai, patch(
            "backend.core.agent_harness._execute_agent_tool", side_effect=fake_exec_tool
        ):
            mock_oai.return_value.chat.completions.create = fake_create
            with client.stream(
                "POST",
                f"/api/agent/sessions/{ses['id']}/stream",
                json={
                    "message": "mutate",
                    "model_profile_id": prof["id"],
                    "command_policy": "disabled",
                },
            ) as resp:
                assert resp.status_code == 200
                body = "".join(resp.iter_text())

        events = []
        for block in body.split("\n\n"):
            for line in block.splitlines():
                if line.startswith("data:"):
                    events.append(json.loads(line[5:].strip()))

        assert any(e["type"] == "workspace_mutated" and e["workspace_id"] == ws["id"] for e in events)
        assert any(e["type"] == "done" for e in events)

        # GET /stream replays buffered events
        with client.stream("GET", f"/api/agent/sessions/{ses['id']}/stream?after_seq=0") as r_get:
            assert r_get.status_code == 200
            replay_body = "".join(r_get.iter_text())
        assert "workspace_mutated" in replay_body

        # GET /runs/active includes recently finished run
        runs = client.get("/api/agent/runs/active").json()
        assert any(r["session_id"] == ses["id"] for r in runs)

        # POST /cancel on inactive run returns ok=True, cancelled=False
        cancel_res = client.post(f"/api/agent/sessions/{ses['id']}/cancel")
        assert cancel_res.status_code == 200
        assert cancel_res.json() == {"ok": True, "cancelled": False}
    finally:
        agent_run_manager.reset_for_tests()
        reset_db_singleton(None)
