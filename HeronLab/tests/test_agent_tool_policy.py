"""Tests for framework-level Agent tool policy, approvals, ui_context, and current-turn retention."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from backend.core import agent_harness, module_registry
from backend.core.agent_run_manager import agent_run_manager
from backend.core.agent_tool_policy import (
    list_module_ai_tools,
    reset_module_ai_tools,
    resolve_agent_tool_policy,
    resolve_run_command_mode,
    update_module_agent_tool,
)
from backend.core.agent_tools import get_openai_tools
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.module_registry import (
    AgentToolContext,
    AgentToolSpec,
    ModuleAgentCapability,
    ModuleManifest,
    ToolApprovalSpec,
    ToolCallPlan,
    register_module,
)
from backend.main import create_app

TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp_tool_policy"


@pytest.fixture
def env(request: pytest.FixtureRequest):
    tmp = TMP_ROOT / request.node.name
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "data"))
    reset_db_singleton(db)
    client = TestClient(create_app(), base_url="http://127.0.0.1")
    yield client, db, tmp
    agent_run_manager.reset_for_tests()
    reset_db_singleton(None)


def _register_fake_module(monkeypatch: pytest.MonkeyPatch, tmp: Path, **overrides) -> tuple[ModuleManifest, list[str]]:
    monkeypatch.setattr(module_registry, "_MODULES", dict(module_registry._modules()))
    ws_dir = tmp / "ws"
    ws_dir.mkdir(parents=True, exist_ok=True)
    executed: list[str] = []

    def _tool_specs():
        return [
            AgentToolSpec(
                name="fake_read",
                group="module",
                access="read",
                default_enabled=True,
                default_policy="auto",
                min_policy="auto",
                label_zh="测试读取",
                label_en="Fake Read",
            ),
            AgentToolSpec(
                name="fake_danger",
                group="module",
                access="write",
                destructive=True,
                default_enabled=True,
                default_policy="ask",
                min_policy="ask",
                label_zh="测试危险写入",
                label_en="Fake Danger",
            ),
        ]

    def _list_tools():
        return [
            {
                "type": "function",
                "function": {
                    "name": "fake_read",
                    "description": "Read something",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
            {
                "type": "function",
                "function": {
                    "name": "fake_danger",
                    "description": "Dangerous write",
                    "parameters": {"type": "object", "properties": {}},
                },
            },
        ]

    def _prepare(ctx: AgentToolContext, name: str, args: dict, policy: str):
        if name == "fake_danger":
            return ToolCallPlan(
                action="approve",
                approval=ToolApprovalSpec(
                    title="Confirm fake danger",
                    summary="Will delete item",
                    risk_level="destructive",
                    warnings=["Cannot be undone"],
                    operations=[{"action": "delete", "target": "card-1", "risk": "destructive"}],
                    diffs=[{"title": "card-1", "before": "old line\nkeep", "after": "new line\nkeep"}],
                ),
                prepared_args={**args, "_prepared": True},
                basis={"rev": 1},
            )
        return ToolCallPlan(action="run", prepared_args=args)

    def _execute(ctx: AgentToolContext, name: str, args: dict):
        executed.append(name)
        return json.dumps({"ok": True, "tool": name, "args": args, "basis": ctx.basis})

    def _format_ui(_ctx: AgentToolContext, ui_context: dict) -> str:
        return f"[Focus] view={ui_context.get('view', '')}"

    manifest = ModuleManifest(
        id="fake_mod",
        name="Fake",
        description="Test module",
        role="tool",
        api_prefix="/api/fake",
        supports_workspaces=True,
        supports_agent_dock=True,
        resolve_workspace_dir=lambda _db, _wid, _c=False: ws_dir,
        agent=ModuleAgentCapability(
            tool_specs=_tool_specs,
            list_tools=_list_tools,
            execute_tool=_execute,
            prepare_tool_call=_prepare,
            format_ui_context=_format_ui,
            default_shared_tool_overrides=overrides.get("default_shared_tool_overrides", {}),
        ),
    )
    register_module(manifest)
    return manifest, executed


def test_policy_crud_min_policy_and_upgrade_safety(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, tmp = env
    _register_fake_module(monkeypatch, tmp)

    # Upgrade safety: global command_policy='disabled' keeps run_command disabled and excluded
    data = client.get("/api/modules-manager/modules/fake_mod/ai-tools?command_policy=disabled").json()
    assert data["effective_command_policy"] == "disabled"
    names_disabled = {t["function"]["name"] for t in get_openai_tools(module_type="fake_mod", db=db, command_policy="disabled")}
    assert "run_command" not in names_disabled
    assert resolve_run_command_mode(db, "fake_mod", command_policy="disabled") == "disabled"

    # Module explicit override beats global command_policy
    r = client.patch(
        "/api/modules-manager/modules/fake_mod/ai-tools?command_policy=disabled",
        json={"kind": "agent", "name": "run_command", "enabled": True, "policy": "ask"},
    )
    assert r.status_code == 200
    assert r.json()["effective_command_policy"] == "ask"
    assert resolve_run_command_mode(db, "fake_mod", command_policy="disabled") == "ask"

    # Disabling a module tool removes it from OpenAI tool schemas
    r2 = client.patch(
        "/api/modules-manager/modules/fake_mod/ai-tools",
        json={"kind": "agent", "name": "fake_read", "enabled": False},
    )
    assert r2.status_code == 200
    names_after = {t["function"]["name"] for t in get_openai_tools(module_type="fake_mod", db=db, command_policy="ask")}
    assert "fake_read" not in names_after

    # min_policy='ask' cannot be downgraded to 'auto'
    r_bad = client.patch(
        "/api/modules-manager/modules/fake_mod/ai-tools",
        json={"kind": "agent", "name": "fake_danger", "policy": "auto"},
    )
    assert r_bad.status_code == 400
    assert resolve_agent_tool_policy(db, "fake_mod", "fake_danger")[1] == "ask"

    # Reset restores defaults
    r_reset = client.post("/api/modules-manager/modules/fake_mod/ai-tools/reset?command_policy=disabled")
    assert r_reset.status_code == 200
    assert r_reset.json()["effective_command_policy"] == "disabled"
    assert resolve_agent_tool_policy(db, "fake_mod", "fake_read")[0] is True


def test_default_shared_tool_overrides_layer(env, monkeypatch: pytest.MonkeyPatch) -> None:
    _client, db, tmp = env
    _register_fake_module(
        monkeypatch,
        tmp,
        default_shared_tool_overrides={"run_command": {"enabled": False}, "write_file": {"enabled": False}},
    )
    assert resolve_run_command_mode(db, "fake_mod", command_policy="auto") == "disabled"
    assert resolve_agent_tool_policy(db, "fake_mod", "write_file")[0] is False
    # Explicit user override still wins
    update_module_agent_tool(db, "fake_mod", "run_command", enabled=True, policy="ask")
    assert resolve_run_command_mode(db, "fake_mod", command_policy="disabled") == "ask"
    reset_module_ai_tools(db, "fake_mod")
    assert resolve_run_command_mode(db, "fake_mod", command_policy="auto") == "disabled"


def test_disable_tool_while_waiting_approval_blocks_execution(env, monkeypatch: pytest.MonkeyPatch) -> None:
    _client, db, tmp = env
    _manifest, executed = _register_fake_module(monkeypatch, tmp)
    ses = db.create_chat_session("fake_mod", "ws1", title="Test")
    ws_root = tmp / "ws"

    async def _scenario():
        events: list[dict] = []

        async def _consume():
            async for ev in agent_harness.run_tool_invocation_stream(
                db=db,
                session_id=ses["id"],
                module_type="fake_mod",
                workspace_id="ws1",
                ws_root=ws_root,
                tool_name="fake_danger",
                arguments={"id": "card-1"},
                command_policy="ask",
            ):
                events.append(ev)

        task = asyncio.create_task(_consume())
        for _ in range(50):
            if any(e.get("type") == "tool_approval_required" for e in events):
                break
            await asyncio.sleep(0.01)

        approval_ev = next(e for e in events if e.get("type") == "tool_approval_required")
        assert approval_ev["risk_level"] == "destructive"
        assert approval_ev["warnings"] == ["Cannot be undone"]
        assert len(approval_ev["operations"]) == 1
        assert len(approval_ev["diffs"]) == 1

        # Disable tool while approval is pending, then approve it
        update_module_agent_tool(db, "fake_mod", "fake_danger", enabled=False)
        assert agent_harness.resolve_tool_approval(ses["id"], approval_ev["approval_id"], True) is True
        await asyncio.wait_for(task, timeout=2.0)

        result = next(e["result"] for e in events if e.get("type") == "_invocation_result")
        assert result.status == "denied"
        assert "disabled while waiting for approval" in result.output
        assert executed == []

    asyncio.run(_scenario())


def test_deny_with_reason_and_run_manager_persistence(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, tmp = env
    _manifest, executed = _register_fake_module(monkeypatch, tmp)
    ses = db.create_chat_session("fake_mod", "ws1", title="Approval")
    ws_root = tmp / "ws"

    async def _scenario():
        async def _stream(**_kwargs):
            yield {"type": "message_start", "message_id": "m1"}
            async for ev in agent_harness.run_tool_invocation_stream(
                db=db,
                session_id=ses["id"],
                module_type="fake_mod",
                workspace_id="ws1",
                ws_root=ws_root,
                tool_name="fake_danger",
                arguments={"id": "card-1"},
            ):
                if ev.get("type") == "_invocation_result":
                    res = ev["result"]
                    db.add_chat_message(
                        ses["id"],
                        role="tool",
                        content=res.output,
                        tool_call_id="tc-1",
                        tool_name="fake_danger",
                        status=res.status,
                    )
                    yield {"type": "tool_result", "message_id": "m1", "tool_call": {"id": "tc-1", "status": res.status, "output": res.output}}
                else:
                    yield ev
            yield {"type": "done", "session": db.get_chat_session(ses["id"])}

        with patch.object(agent_harness, "run_agent_turn_stream", side_effect=_stream):
            run = agent_run_manager.start_run(
                db=db,
                session_id=ses["id"],
                user_message="delete",
                model_profile_id="p1",
            )
            for _ in range(50):
                if run.status == "waiting_approval":
                    break
                await asyncio.sleep(0.01)

            assert run.status == "waiting_approval"
            pa = run.pending_approval
            assert pa is not None
            assert pa["risk_level"] == "destructive"
            assert pa["warnings"] == ["Cannot be undone"]
            assert pa["operations"] == [{"action": "delete", "target": "card-1", "risk": "destructive"}]
            assert pa["diffs"] == [{"title": "card-1", "before": "old line\nkeep", "after": "new line\nkeep"}]

            active = client.get("/api/agent/runs/active").json()
            assert active[0]["pending_approval"]["risk_level"] == "destructive"
            assert active[0]["pending_approval"]["diffs"] == pa["diffs"]

            # Deny with reason through HTTP route
            resp = client.post(
                f"/api/agent/sessions/{ses['id']}/approve-tool",
                json={"approval_id": pa["approval_id"], "approved": False, "reason": "改用段落补丁"},
            )
            assert resp.status_code == 200
            assert run.task is not None
            await asyncio.wait_for(run.task, timeout=2.0)

        assert executed == []
        tool_msgs = [m for m in db.list_chat_messages(ses["id"]) if m["role"] == "tool"]
        assert len(tool_msgs) == 1
        assert "改用段落补丁" in tool_msgs[0]["content"]
        assert tool_msgs[0]["status"] == "denied"

    asyncio.run(_scenario())


def test_current_turn_tool_output_retention_and_transient_ui_context(env, monkeypatch: pytest.MonkeyPatch) -> None:
    _client, db, tmp = env
    _register_fake_module(monkeypatch, tmp)
    ws_root = tmp / "ws"
    long_old = "A" * 8000
    long_cur = "B" * 8000
    history = [
        {"role": "user", "content": "turn 1"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "t1", "name": "fake_read", "arguments": {}}]},
        {"role": "tool", "tool_call_id": "t1", "content": long_old},
        {"role": "user", "content": "turn 2"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "t2", "name": "fake_read", "arguments": {}}]},
        {"role": "tool", "tool_call_id": "t2", "content": long_cur},
    ]
    outbound = agent_harness.build_llm_messages(
        history,
        ws_root=ws_root,
        module_type="fake_mod",
        workspace_id="ws1",
        ui_context_text="[Focus] view=map",
    )
    sys_content = outbound[0]["content"]
    assert "[Focus]" not in sys_content
    users = [m["content"] for m in outbound if m["role"] == "user"]
    assert "[Focus]" not in users[0]
    assert users[1].endswith("[Focus] view=map")
    tools = [m["content"] for m in outbound if m["role"] == "tool"]
    assert len(tools[0]) < 4200 and "truncated" in tools[0]
    assert tools[1] == long_cur

    # Ensure empty tools list is omitted from request kwargs and ui_context is not stored in SQLite
    prof = db.create_llm_profile({"name": "Mock", "base_url": "http://127.0.0.1:9/v1", "api_key": "k", "model": "m"})
    ses = db.create_chat_session("fake_mod", "ws1", title="EmptyTools", model_profile_id=prof["id"])
    for spec in list_module_ai_tools(db, "fake_mod")["agent_tools"]:
        update_module_agent_tool(db, "fake_mod", spec["name"], enabled=False)

    captured_kwargs: list[dict] = []

    async def fake_create(**kwargs):
        captured_kwargs.append(dict(kwargs))

        async def _gen():
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content="ok", reasoning_content=""),
                        finish_reason="stop",
                    )
                ]
            )

        return _gen()

    async def _run():
        with patch("backend.core.agent_harness.AsyncOpenAI") as mock_oai:
            mock_oai.return_value.chat.completions.create = fake_create
            events = [
                ev
                async for ev in agent_harness.run_agent_turn_stream(
                    db=db,
                    session_id=ses["id"],
                    user_message="hello world",
                    model_profile_id=prof["id"],
                    command_policy="disabled",
                    ui_context={"view": "detail"},
                )
            ]
        assert any(e["type"] == "done" for e in events)

    asyncio.run(_run())
    assert captured_kwargs
    assert "tools" not in captured_kwargs[0]
    assert "[Focus] view=detail" in captured_kwargs[0]["messages"][-1]["content"]
    assert "[Focus]" not in captured_kwargs[0]["messages"][0]["content"]
    stored_users = [m["content"] for m in db.list_chat_messages(ses["id"]) if m["role"] == "user"]
    assert stored_users == ["hello world"]


def test_history_truncation_notice_at_head_and_empty_ui_context_calls_formatter(
    env, monkeypatch: pytest.MonkeyPatch
) -> None:
    _client, db, tmp = env
    _register_fake_module(monkeypatch, tmp)
    ws_root = tmp / "ws"
    long_old = json.dumps({"ok": True, "truncated": False, "payload": "A" * 6000})
    history = [
        {"role": "user", "content": "turn 1"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "t1", "name": "fake_read", "arguments": {}}]},
        {"role": "tool", "tool_call_id": "t1", "content": long_old},
        {"role": "user", "content": "turn 2"},
        {"role": "assistant", "content": "", "tool_calls": [{"id": "t2", "name": "fake_read", "arguments": {}}]},
        {"role": "tool", "tool_call_id": "t2", "content": "C" * 5000},
    ]
    outbound = agent_harness.build_llm_messages(
        history,
        ws_root=ws_root,
        module_type="fake_mod",
        workspace_id="ws1",
    )
    tools = [m["content"] for m in outbound if m["role"] == "tool"]
    assert len(tools[0]) <= agent_harness.MAX_HISTORY_TOOL_CHARS
    assert tools[0].startswith("[Earlier turn tool output truncated")
    assert "next_*" in tools[0]
    assert tools[1] == "C" * 5000

    # Empty ui_context still invokes custom module format_ui_context
    text = asyncio.run(
        agent_harness._format_ui_context_text(
            db=db,
            module_type="fake_mod",
            workspace_id="ws1",
            ws_root=ws_root,
            session_id="ses-empty-ui",
            ui_context={},
            turn_state={},
        )
    )
    assert text == "[Focus] view="
