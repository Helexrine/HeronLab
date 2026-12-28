"""End-to-end tests for the ephemeral loopback HTTP MCP bridge wired into ClaudeCodeEngine.

Runs a real loopback ``uvicorn.Server`` on the same asyncio event loop as ``agent_run_manager``
and drives a scripted Python stand-in for Claude Code (zero real LLM / subscription quota).
"""
from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import textwrap
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, AsyncIterator

import httpx
import pytest
import uvicorn

from backend.core import agent_harness, agent_mcp_bridge, agent_tool_policy
from backend.core.agent_mcp_bridge import (
    MCP_BRIDGE_PATH,
    MCP_SERVER_NAME,
    MCP_TOOL_PREFIX,
    MCP_TOOL_TIMEOUT_MS,
    SHARED_FILE_TOOL_NAMES,
    mcp_bridge_registry,
)
from backend.core.agent_run_manager import agent_run_manager
from backend.core.chat_engines import claude_code
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.knowledge import (
    agent_tools as kg_agent_tools,
    ai as kg_ai,
    store as kg_store,
    workspaces as kg_workspaces,
)

# Scripted stand-in for Claude Code speaking real Streamable HTTP MCP over loopback.
FAKE_CLAUDE_MCP = textwrap.dedent(
    """
    import http.client
    import json
    import os
    import sys
    import time
    from urllib.parse import urlsplit

    here = os.path.dirname(os.path.abspath(__file__))
    args = sys.argv[1:]
    if args == ["--version"]:
        print(os.environ["FAKE_VERSION"] + " (Claude Code)")
        sys.exit(0)
    if args == ["auth", "status"]:
        print(json.dumps({"loggedIn": True, "email": "me@example.com", "subscriptionType": "pro"}))
        sys.exit(0)

    def save_record(rec):
        path = os.path.join(here, "record.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(rec, fh, ensure_ascii=False)
        os.replace(tmp, path)

    rules_path = args[args.index("--append-system-prompt-file") + 1]
    rules = open(rules_path, encoding="utf-8").read()
    mcp_path = args[args.index("--mcp-config") + 1] if "--mcp-config" in args else ""
    mcp_config = json.load(open(mcp_path, encoding="utf-8")) if mcp_path else None
    server_cfg = (mcp_config or {}).get("mcpServers", {}).get("heron", {})
    url = server_cfg.get("url", "")
    auth = (server_cfg.get("headers") or {}).get("Authorization", "")
    token = auth.split(" ", 1)[1] if auth.startswith("Bearer ") else ""

    record = {
        "args": args,
        "cwd": os.getcwd(),
        "rules": rules,
        "rules_path": rules_path,
        "mcp_path": mcp_path,
        "mcp_config": mcp_config,
        "token": token,
        "pid": os.getpid(),
        "prompt": sys.stdin.buffer.read().decode("utf-8"),
        "env": {
            k: v for k, v in os.environ.items()
            if k.startswith(("ANTHROPIC", "CLAUDE", "MCP_"))
        },
        "steps": [],
    }
    save_record(record)

    def emit(obj):
        sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\\n")
        sys.stdout.flush()

    def http_req(method, body=None, headers=None, accept="application/json"):
        parts = urlsplit(url)
        conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=20)
        hdrs = {"Accept": accept}
        if auth:
            hdrs["Authorization"] = auth
        if body is not None:
            raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        else:
            raw = None
        if headers:
            hdrs.update(headers)
        conn.request(method, parts.path, body=raw, headers=hdrs)
        resp = conn.getresponse()
        ctype = (resp.getheader("Content-Type") or "").lower()
        keepalives = 0
        if "text/event-stream" in ctype:
            events = []
            while True:
                line = resp.readline()
                if not line:
                    break
                text = line.decode("utf-8", "replace").rstrip("\\r\\n")
                if text.startswith(": keepalive"):
                    keepalives += 1
                elif text.startswith("data: "):
                    events.append(json.loads(text[6:]))
            payload = events[-1] if events else None
            status = resp.status
        else:
            data = resp.read().decode("utf-8", "replace")
            status = resp.status
            payload = json.loads(data) if data.strip() else None
        conn.close()
        return status, keepalives, payload

    script = json.load(open(os.path.join(here, "script.json"), encoding="utf-8"))
    emit({"type": "system", "subtype": "init", "session_id": script.get("session_id", "cc-mcp-1"), "model": "claude-x"})

    rpc_counter = 0
    last_rev = ""
    for step in script.get("steps", []):
        op = step["op"]
        if op == "initialize":
            rpc_counter += 1
            st, _, payload = http_req("POST", {
                "jsonrpc": "2.0",
                "id": rpc_counter,
                "method": "initialize",
                "params": {"protocolVersion": step.get("protocol_version", "2025-03-26")},
            })
            st_notif, _, notif_payload = http_req("POST", {
                "jsonrpc": "2.0",
                "method": "notifications/initialized",
            })
            record["steps"].append({
                "op": op, "status": st, "payload": payload,
                "notif_status": st_notif, "notif_payload": notif_payload,
            })
            save_record(record)
        elif op == "list_tools":
            rpc_counter += 1
            st, _, payload = http_req("POST", {
                "jsonrpc": "2.0",
                "id": rpc_counter,
                "method": "tools/list",
                "params": {},
            })
            record["steps"].append({"op": op, "status": st, "payload": payload})
            save_record(record)
        elif op == "call_tool":
            rpc_counter += 1
            call_id = step.get("id", f"tu-{rpc_counter}")
            tool_name = step["name"]
            wire_name = tool_name if step.get("raw_name") else f"mcp__heron__{tool_name}"
            arguments = dict(step.get("arguments") or {})
            if arguments.get("rev") == "$last_rev":
                arguments["rev"] = last_rev
            emit_tu = step.get("emit_tool_use", True)
            if emit_tu:
                emit({
                    "type": "assistant",
                    "message": {
                        "id": f"msg-{rpc_counter}",
                        "model": "claude-x",
                        "content": [{
                            "type": "tool_use",
                            "id": call_id,
                            "name": wire_name,
                            "input": arguments,
                        }],
                        "usage": {"input_tokens": 5, "output_tokens": 2},
                    },
                })
            st, keepalives, payload = http_req(
                "POST",
                {
                    "jsonrpc": "2.0",
                    "id": rpc_counter,
                    "method": "tools/call",
                    "params": {"name": tool_name, "arguments": arguments},
                },
                accept=step.get("accept", "application/json"),
            )
            record["steps"].append({
                "op": op, "name": tool_name, "id": call_id,
                "status": st, "keepalives": keepalives, "payload": payload,
            })
            save_record(record)
            if isinstance(payload, dict) and "result" in payload:
                for content_item in payload["result"].get("content", []):
                    if content_item.get("type") == "text":
                        try:
                            parsed_txt = json.loads(content_item.get("text", ""))
                            if isinstance(parsed_txt, dict) and isinstance(parsed_txt.get("rev"), str):
                                last_rev = parsed_txt["rev"]
                        except Exception:
                            pass
            if emit_tu and isinstance(payload, dict) and "result" in payload:
                res = payload["result"]
                emit({
                    "type": "user",
                    "message": {
                        "content": [{
                            "type": "tool_result",
                            "tool_use_id": call_id,
                            "content": res.get("content", []),
                            "is_error": bool(res.get("isError")),
                        }]
                    },
                })
        elif op == "direct_http":
            st, _, payload = http_req(
                step.get("method", "GET"),
                body=step.get("body"),
                headers=step.get("headers"),
            )
            record["steps"].append({"op": op, "label": step.get("label", ""), "status": st, "payload": payload})
            save_record(record)
        elif op == "sleep":
            time.sleep(float(step.get("seconds", 0.1)))
        elif op == "hang":
            time.sleep(60)
        elif op == "reply":
            emit({
                "type": "assistant",
                "message": {
                    "id": "msg-final",
                    "model": "claude-x",
                    "content": [{"type": "text", "text": step.get("text", "完成")}],
                    "usage": {"input_tokens": 3, "output_tokens": 4},
                },
            })
            emit({"type": "result", "subtype": "success", "is_error": False, "result": step.get("text", "完成")})
    """
)


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        import subprocess

        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True)
        return str(pid) in out.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


class McpEnv:
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.dir = tmp_path
        self.monkeypatch = monkeypatch
        fake = tmp_path / "fake_claude_mcp.py"
        fake.write_text(FAKE_CLAUDE_MCP, encoding="utf-8")
        data_root = tmp_path / "data"
        data_root.mkdir()
        monkeypatch.setenv("HERON_DATA_ROOT", str(data_root))
        monkeypatch.setenv("HERON_POINTER_DIR", str(tmp_path / "pointer"))
        monkeypatch.setenv("FAKE_VERSION", "2.1.355")

        self.db = HeronDB(db_path=data_root / "heron.db")
        reset_db_singleton(self.db)
        agent_run_manager.reset_for_tests()
        mcp_bridge_registry.reset_for_tests()
        agent_mcp_bridge.set_server_base_url("", None)

        self.app = create_app()
        monkeypatch.setattr(claude_code, "find_executable", lambda: fake)
        monkeypatch.setattr(claude_code, "config_dir", lambda: tmp_path / "cc_profile")
        real_spawn = claude_code.process_tree.spawn
        monkeypatch.setattr(
            claude_code.process_tree,
            "spawn",
            lambda cmd, env, **kw: real_spawn([sys.executable, *cmd], env, **kw),
        )
        claude_code_engine = claude_code.ClaudeCodeEngine
        from backend.core.chat_engines import get_engine

        eng = get_engine("claude_code")
        eng._status = None
        eng._versions.clear()
        self.ws_id = kg_workspaces.DEFAULT_WORKSPACE_ID
        _ = claude_code_engine

    def script(self, *steps: dict[str, Any], session_id: str = "cc-mcp-1") -> None:
        payload = {"session_id": session_id, "steps": list(steps)}
        (self.dir / "script.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )

    @property
    def record(self) -> dict[str, Any]:
        return json.loads((self.dir / "record.json").read_text(encoding="utf-8"))

    @asynccontextmanager
    async def server_client(self) -> AsyncIterator[httpx.AsyncClient]:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", 0))
        sock.listen(128)
        port = sock.getsockname()[1]
        config = uvicorn.Config(
            self.app,
            host="127.0.0.1",
            port=port,
            log_level="warning",
            access_log=False,
        )
        server = uvicorn.Server(config)
        task = asyncio.create_task(server.serve(sockets=[sock]))
        while not server.started:
            if task.done():
                await task
            await asyncio.sleep(0.01)
        try:
            async with httpx.AsyncClient(
                base_url=f"http://127.0.0.1:{port}",
                timeout=httpx.Timeout(20.0),
            ) as client:
                yield client
        finally:
            server.should_exit = True
            await task
            sock.close()

    async def create_session(
        self, client: httpx.AsyncClient, *, workspace_id: str | None = None
    ) -> dict[str, Any]:
        res = await client.post(
            "/api/agent/sessions",
            json={
                "module_type": "knowledge",
                "workspace_id": workspace_id or self.ws_id,
                "engine_id": "claude_code",
            },
        )
        assert res.status_code == 200, res.text
        return res.json()


async def _wait_for_approval(client: httpx.AsyncClient, session_id: str, timeout: float = 10.0) -> dict[str, Any]:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        res = await client.get("/api/agent/runs/active")
        assert res.status_code == 200
        for run in res.json():
            if run["session_id"] == session_id and run["status"] == "waiting_approval":
                if run.get("pending_approval"):
                    return run["pending_approval"]
        await asyncio.sleep(0.02)
    raise AssertionError(f"Timed out waiting for approval on session {session_id}")


async def _read_sse(client: httpx.AsyncClient, url: str, json_body: dict[str, Any]) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    async with client.stream("POST", url, json=json_body) as resp:
        assert resp.status_code == 200, await resp.aread()
        async for line in resp.aiter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    kg_store._DELETED_CARDS.clear()
    kg_agent_tools.clear_session_tracking()
    mcp_env = McpEnv(tmp_path, monkeypatch)
    yield mcp_env
    mcp_bridge_registry.reset_for_tests()
    agent_run_manager.reset_for_tests()
    agent_harness._pending_approvals.clear()
    agent_mcp_bridge.set_server_base_url("", None)
    kg_agent_tools.clear_session_tracking()
    kg_store._DELETED_CARDS.clear()
    reset_db_singleton(None)


def test_knowledge_claude_code_cli_flags_ui_context_and_cleanup(env: McpEnv) -> None:
    card_id = kg_store.create_card(env.db, "Ammonia")
    kg_store.save_card_body(env.db, card_id, "Ammonia is a weak base.")
    env.script(
        {"op": "initialize"},
        {"op": "list_tools"},
        {"op": "call_tool", "id": "tu-search", "name": "kg_search_cards", "arguments": {"query": "Ammonia"}},
        {"op": "reply", "text": "已检索"},
    )

    async def scenario() -> None:
        async with env.server_client() as client:
            ses = await env.create_session(client)
            events = await _read_sse(
                client,
                f"/api/agent/sessions/{ses['id']}/stream",
                {
                    "message": "帮我查一下氨",
                    "ui_context": {"view": "map", "center_card_id": card_id, "open_card_ids": [card_id]},
                },
            )
            rec = env.record
            args = rec["args"]

            # Sandboxing and MCP CLI flags
            assert "--restricted" in args
            assert "--strict-mcp-config" in args
            assert "--mcp-config" in args
            assert args[args.index("--tools") + 1] == "Read,Glob,Grep"
            assert args[args.index("--permission-mode") + 1] == "dontAsk"
            allowed = args[args.index("--allowedTools") + 1].split(",")
            assert f"{MCP_TOOL_PREFIX}kg_search_cards" in allowed
            assert f"{MCP_TOOL_PREFIX}materials_search_items" in allowed
            for shared_name in SHARED_FILE_TOOL_NAMES:
                assert f"{MCP_TOOL_PREFIX}{shared_name}" not in allowed

            # Temp MCP config schema
            server_cfg = rec["mcp_config"]["mcpServers"][MCP_SERVER_NAME]
            assert server_cfg["type"] == "http"
            assert server_cfg["url"].endswith(MCP_BRIDGE_PATH)
            assert server_cfg["alwaysLoad"] is True
            assert server_cfg["discoveryCache"] is False
            assert server_cfg["timeout"] == MCP_TOOL_TIMEOUT_MS
            assert server_cfg["headers"]["Authorization"].startswith("Bearer ")

            # Env vars only enabled when MCP tools are mounted
            assert rec["env"]["CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT"] == "0"
            assert rec["env"]["MCP_TOOL_TIMEOUT"] == str(MCP_TOOL_TIMEOUT_MS)
            assert rec["env"]["MCP_DISCOVERY_CACHE"] == "0"
            assert rec["env"]["MCP_CONNECTION_NONBLOCKING"] == "0"

            # Transient ui_context is only appended to stdin prompt, not SQLite or rules file
            assert rec["prompt"].startswith("帮我查一下氨\n\n")
            assert card_id in rec["prompt"]
            assert card_id not in rec["rules"]
            msgs = (await client.get(f"/api/agent/sessions/{ses['id']}/messages")).json()
            assert msgs[0]["role"] == "user"
            assert msgs[0]["content"] == "帮我查一下氨"

            # MCP handshake & prefix stripping
            init_step, list_step, call_step = rec["steps"][:3]
            assert init_step["status"] == 200
            assert init_step["payload"]["result"]["protocolVersion"] == "2025-03-26"
            assert init_step["notif_status"] == 202
            listed_names = {t["name"] for t in list_step["payload"]["result"]["tools"]}
            assert "kg_search_cards" in listed_names
            assert not (listed_names & SHARED_FILE_TOOL_NAMES)
            assert call_step["payload"]["result"]["isError"] is False

            tc_event = next(e for e in events if e["type"] == "tool_call")
            tr_event = next(e for e in events if e["type"] == "tool_result")
            assert tc_event["tool_call"]["name"] == "kg_search_cards"
            assert tr_event["tool_call"]["name"] == "kg_search_cards"
            assert tr_event["tool_call"]["status"] == "done"
            tool_msg = next(m for m in msgs if m["role"] == "tool")
            assert tool_msg["tool_name"] == "kg_search_cards"
            assert card_id in tool_msg["content"]

            # Temp files deleted and token revoked immediately on finish
            assert not Path(rec["rules_path"]).exists()
            assert not Path(rec["mcp_path"]).exists()
            revoked = await client.post(
                MCP_BRIDGE_PATH,
                headers={"Authorization": f"Bearer {rec['token']}"},
                json={"jsonrpc": "2.0", "id": 99, "method": "ping"},
            )
            assert revoked.status_code == 401

    asyncio.run(scenario())


def test_approval_flow_workspace_mutated_and_undo_actions(env: McpEnv) -> None:
    card_id = kg_store.create_card(env.db, "Benzene")
    kg_store.save_card_body(env.db, card_id, "Original benzene text.")
    env.script(
        {"op": "initialize"},
        {"op": "call_tool", "id": "tu-read", "name": "kg_read_card", "arguments": {"card_id": card_id}},
        {
            "op": "call_tool",
            "id": "tu-write",
            "name": "kg_write_card_body",
            "arguments": {"card_id": card_id, "rev": "$last_rev", "body_md": "Updated benzene text."},
        },
        {"op": "call_tool", "id": "tu-del", "name": "kg_delete_card", "arguments": {"card_id": card_id}},
        {"op": "reply", "text": "已执行"},
    )

    async def scenario() -> None:
        async with env.server_client() as client:
            ses = await env.create_session(client)
            stream_task = asyncio.create_task(
                _read_sse(client, f"/api/agent/sessions/{ses['id']}/stream", {"message": "更新并删除"})
            )

            # First approval: kg_write_card_body
            apr_write = await _wait_for_approval(client, ses["id"])
            assert apr_write["tool_name"] == "kg_write_card_body"
            assert apr_write["tool_call"]["id"] == "tu-write"
            assert apr_write["diffs"]
            r_ok = await client.post(
                f"/api/agent/sessions/{ses['id']}/approve-tool",
                json={"approval_id": apr_write["approval_id"], "approved": True},
            )
            assert r_ok.status_code == 200

            # Second approval: kg_delete_card
            deadline = asyncio.get_running_loop().time() + 10.0
            while asyncio.get_running_loop().time() < deadline:
                apr_del = await _wait_for_approval(client, ses["id"])
                if apr_del["tool_name"] == "kg_delete_card":
                    break
                await asyncio.sleep(0.02)
            assert apr_del["tool_call"]["id"] == "tu-del"
            assert apr_del["risk_level"] == "destructive"
            r_ok2 = await client.post(
                f"/api/agent/sessions/{ses['id']}/approve-tool",
                json={"approval_id": apr_del["approval_id"], "approved": True},
            )
            assert r_ok2.status_code == 200

            events = await stream_task
            assert any(
                e["type"] == "workspace_mutated" and e["module_type"] == "knowledge"
                for e in events
            )
            # Correlated message_id matches the live tool_call
            tc_write = next(e for e in events if e["type"] == "tool_call" and e["tool_call"]["id"] == "tu-write")
            ev_apr_write = next(
                e for e in events if e["type"] == "tool_approval_required" and e["tool_name"] == "kg_write_card_body"
            )
            assert ev_apr_write["message_id"] == tc_write["message_id"]

            # kg_delete_card output is raw JSON text (not double-encoded) carrying undo_actions
            tr_del = next(e for e in events if e["type"] == "tool_result" and e["tool_call"]["id"] == "tu-del")
            assert tr_del["tool_call"]["status"] == "done"
            parsed_del = json.loads(tr_del["tool_call"]["output"])
            assert parsed_del["ok"] is True
            assert parsed_del["undo_token"]
            assert parsed_del["undo_actions"][0]["endpoint"] == "/api/knowledge/cards/restore"

    asyncio.run(scenario())


def test_denial_with_reason_marks_denied_status(env: McpEnv) -> None:
    card_id = kg_store.create_card(env.db, "Ethanol")
    kg_store.save_card_body(env.db, card_id, "Keep this body.")
    env.script(
        {"op": "initialize"},
        {"op": "call_tool", "id": "tu-read", "name": "kg_read_card", "arguments": {"card_id": card_id}},
        {
            "op": "call_tool",
            "id": "tu-deny",
            "name": "kg_write_card_body",
            "arguments": {"card_id": card_id, "rev": "$last_rev", "body_md": "Should not apply."},
        },
        {"op": "reply", "text": "已按意见保留"},
    )

    async def scenario() -> None:
        async with env.server_client() as client:
            ses = await env.create_session(client)
            stream_task = asyncio.create_task(
                _read_sse(client, f"/api/agent/sessions/{ses['id']}/stream", {"message": "改写乙醇"})
            )
            apr = await _wait_for_approval(client, ses["id"])
            res = await client.post(
                f"/api/agent/sessions/{ses['id']}/approve-tool",
                json={"approval_id": apr["approval_id"], "approved": False, "reason": "先别改这段"},
            )
            assert res.status_code == 200
            events = await stream_task
            tr = next(e for e in events if e["type"] == "tool_result" and e["tool_call"]["id"] == "tu-deny")
            assert tr["tool_call"]["status"] == "denied"
            assert "先别改这段" in tr["tool_call"]["output"]
            assert kg_store.get_card_body(env.db, card_id) == "Keep this body."
            msgs = (await client.get(f"/api/agent/sessions/{ses['id']}/messages")).json()
            denied_msg = next(m for m in msgs if m.get("tool_call_id") == "tu-deny")
            assert denied_msg["status"] == "denied"

    asyncio.run(scenario())


def test_disabled_tool_before_run_and_while_awaiting_approval(env: McpEnv) -> None:
    card_id = kg_store.create_card(env.db, "Methane")
    kg_store.save_card_body(env.db, card_id, "Original methane.")
    # Part A: disable kg_delete_card before run
    agent_tool_policy.update_module_agent_tool(env.db, "knowledge", "kg_delete_card", enabled=False)
    env.script(
        {"op": "initialize"},
        {"op": "list_tools"},
        {
            "op": "call_tool",
            "id": "tu-dis-del",
            "name": "kg_delete_card",
            "arguments": {"card_id": card_id},
        },
        {
            "op": "call_tool",
            "id": "tu-dis-wf",
            "name": "write_file",
            "arguments": {"path": "x.md", "content": "nope"},
            "raw_name": True,
        },
        {"op": "call_tool", "id": "tu-read", "name": "kg_read_card", "arguments": {"card_id": card_id}},
        {
            "op": "call_tool",
            "id": "tu-race",
            "name": "kg_write_card_body",
            "arguments": {"card_id": card_id, "rev": "$last_rev", "body_md": "Late write."},
        },
        {"op": "reply", "text": "完成"},
    )

    async def scenario() -> None:
        async with env.server_client() as client:
            ses = await env.create_session(client)
            stream_task = asyncio.create_task(
                _read_sse(client, f"/api/agent/sessions/{ses['id']}/stream", {"message": "测试禁用"})
            )
            # Part B: disable kg_write_card_body while awaiting approval, then approve
            apr = await _wait_for_approval(client, ses["id"])
            assert apr["tool_name"] == "kg_write_card_body"
            agent_tool_policy.update_module_agent_tool(env.db, "knowledge", "kg_write_card_body", enabled=False)
            await client.post(
                f"/api/agent/sessions/{ses['id']}/approve-tool",
                json={"approval_id": apr["approval_id"], "approved": True},
            )
            events = await stream_task
            rec = env.record
            allowed = rec["args"][rec["args"].index("--allowedTools") + 1].split(",")
            assert f"{MCP_TOOL_PREFIX}kg_delete_card" not in allowed
            list_step = next(s for s in rec["steps"] if s["op"] == "list_tools")
            assert "kg_delete_card" not in {t["name"] for t in list_step["payload"]["result"]["tools"]}

            del_step = next(s for s in rec["steps"] if s.get("id") == "tu-dis-del")
            assert del_step["payload"]["result"]["isError"] is True
            wf_step = next(s for s in rec["steps"] if s.get("id") == "tu-dis-wf")
            assert wf_step["payload"]["result"]["isError"] is True

            tr_race = next(e for e in events if e["type"] == "tool_result" and e["tool_call"]["id"] == "tu-race")
            assert tr_race["tool_call"]["status"] == "denied"
            assert "disabled while waiting for approval" in tr_race["tool_call"]["output"]
            assert kg_store.get_card_body(env.db, card_id) == "Original methane."

    asyncio.run(scenario())


def test_cross_workspace_guardrails_and_unauthorized_access(env: McpEnv) -> None:
    async def scenario() -> None:
        async with env.server_client() as client:
            r_ws = await client.post("/api/knowledge/workspaces", json={"title": "Other WS"})
            assert r_ws.status_code == 200, r_ws.text
            ws2_id = r_ws.json()["id"]
            c2_id = kg_store.create_card(env.db, "Foreign Card", workspace_id=ws2_id)
            kg_store.save_card_body(env.db, c2_id, "Foreign original.")

            # Case 1: cross_workspace_write_mode = disabled -> rejected without approval
            kg_ai.save_settings(env.db, {"agent_guardrails": {"cross_workspace_write_mode": "disabled"}})
            env.script(
                {"op": "initialize"},
                {"op": "call_tool", "id": "tu-r", "name": "kg_read_card", "arguments": {"card_id": c2_id}},
                {
                    "op": "call_tool",
                    "id": "tu-cw-block",
                    "name": "kg_write_card_body",
                    "arguments": {"card_id": c2_id, "rev": "$last_rev", "body_md": "Blocked write."},
                },
                {
                    "op": "call_tool",
                    "id": "tu-other-mod",
                    "name": "quiz_get_deck",
                    "arguments": {"deck_id": "nope"},
                    "raw_name": True,
                },
                {"op": "reply", "text": "完成"},
            )
            ses1 = await env.create_session(client)
            events1 = await _read_sse(client, f"/api/agent/sessions/{ses1['id']}/stream", {"message": "跨区写"})
            assert not any(e["type"] == "tool_approval_required" for e in events1)
            rec1 = env.record
            cw_step = next(s for s in rec1["steps"] if s.get("id") == "tu-cw-block")
            assert cw_step["payload"]["result"]["isError"] is True
            other_mod = next(s for s in rec1["steps"] if s.get("id") == "tu-other-mod")
            assert other_mod["payload"]["result"]["isError"] is True
            assert "not available in module" in other_mod["payload"]["result"]["content"][0]["text"]
            assert kg_store.get_card_body(env.db, c2_id) == "Foreign original."

            # Case 2: cross_workspace_write_mode = ask -> triggers cross-workspace approval
            kg_ai.save_settings(env.db, {"agent_guardrails": {"cross_workspace_write_mode": "ask"}})
            env.script(
                {"op": "initialize"},
                {"op": "call_tool", "id": "tu-r2", "name": "kg_read_card", "arguments": {"card_id": c2_id}},
                {
                    "op": "call_tool",
                    "id": "tu-cw-ask",
                    "name": "kg_write_card_body",
                    "arguments": {"card_id": c2_id, "rev": "$last_rev", "body_md": "Needs approval."},
                },
                {"op": "reply", "text": "完成"},
            )
            ses2 = await env.create_session(client)
            task2 = asyncio.create_task(
                _read_sse(client, f"/api/agent/sessions/{ses2['id']}/stream", {"message": "再次跨区写"})
            )
            apr = await _wait_for_approval(client, ses2["id"])
            assert apr["details"].get("cross_workspace") or apr["warnings"]
            await client.post(
                f"/api/agent/sessions/{ses2['id']}/approve-tool",
                json={"approval_id": apr["approval_id"], "approved": False, "reason": "不许跨区改"},
            )
            await task2
            assert kg_store.get_card_body(env.db, c2_id) == "Foreign original."

    asyncio.run(scenario())


def test_token_security_invalid_expired_revoked_and_local_access(env: McpEnv) -> None:
    async def scenario() -> None:
        async with env.server_client() as client:
            # Missing / wrong token -> 401
            assert (await client.post(MCP_BRIDGE_PATH, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})).status_code == 401
            assert (
                await client.post(
                    MCP_BRIDGE_PATH,
                    headers={"Authorization": "Bearer wrong-token"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                )
            ).status_code == 401
            assert (await client.get(MCP_BRIDGE_PATH)).status_code == 401
            assert (await client.delete(MCP_BRIDGE_PATH)).status_code == 401

            # Foreign Origin / bad Host -> 403 (LocalAccessMiddleware)
            assert (
                await client.post(
                    MCP_BRIDGE_PATH,
                    headers={"Origin": "https://evil.example"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                )
            ).status_code == 403
            assert (
                await client.post(
                    MCP_BRIDGE_PATH,
                    headers={"Host": "evil.example"},
                    json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                )
            ).status_code == 403

            # Valid token: GET -> 405, DELETE -> 204, then revoke -> 401
            ws_root = env.dir / "ws"
            ws_root.mkdir(exist_ok=True)
            binding = mcp_bridge_registry.register(
                db=env.db,
                session_id="ses-sec",
                module_type="knowledge",
                workspace_id=env.ws_id,
                ws_root=ws_root,
                allowed_tool_names=frozenset({"kg_list_workspaces"}),
            )
            auth = {"Authorization": f"Bearer {binding.token}"}
            assert (await client.get(MCP_BRIDGE_PATH, headers=auth)).status_code == 405
            assert (await client.delete(MCP_BRIDGE_PATH, headers=auth)).status_code == 204
            mcp_bridge_registry.revoke(binding.token)
            assert (
                await client.post(MCP_BRIDGE_PATH, headers=auth, json={"jsonrpc": "2.0", "id": 1, "method": "ping"})
            ).status_code == 401

            # Short TTL expiry -> 401
            env.monkeypatch.setattr(agent_mcp_bridge, "DEFAULT_TOKEN_TTL_SECONDS", 0.05)
            short_binding = mcp_bridge_registry.register(
                db=env.db,
                session_id="ses-ttl",
                module_type="knowledge",
                workspace_id=env.ws_id,
                ws_root=ws_root,
                allowed_tool_names=frozenset({"kg_list_workspaces"}),
            )
            await asyncio.sleep(0.08)
            r_exp = await client.post(
                MCP_BRIDGE_PATH,
                headers={"Authorization": f"Bearer {short_binding.token}"},
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            )
            assert r_exp.status_code == 401
            assert "expired" in r_exp.json()["detail"].lower()

    asyncio.run(scenario())


def test_cancel_while_awaiting_approval_cleans_up_everything(env: McpEnv) -> None:
    card_id = kg_store.create_card(env.db, "Propane")
    kg_store.save_card_body(env.db, card_id, "Original propane.")
    env.script(
        {"op": "initialize"},
        {"op": "call_tool", "id": "tu-r", "name": "kg_read_card", "arguments": {"card_id": card_id}},
        {
            "op": "call_tool",
            "id": "tu-block",
            "name": "kg_write_card_body",
            "arguments": {"card_id": card_id, "rev": "$last_rev", "body_md": "Cancelled edit."},
        },
        {"op": "hang"},
    )

    async def scenario() -> None:
        async with env.server_client() as client:
            ses = await env.create_session(client)
            stream_task = asyncio.create_task(
                _read_sse(client, f"/api/agent/sessions/{ses['id']}/stream", {"message": "改写丙烷"})
            )
            await _wait_for_approval(client, ses["id"])
            rec = env.record
            r_cancel = await client.post(f"/api/agent/sessions/{ses['id']}/cancel")
            assert r_cancel.status_code == 200
            assert r_cancel.json()["cancelled"] is True
            events = await stream_task
            assert any(e.get("cancelled") is True for e in events)
            assert agent_run_manager.get_run(ses["id"]).status == "cancelled"
            assert not agent_harness._pending_approvals
            assert not _alive(rec["pid"])
            assert not Path(rec["mcp_path"]).exists()
            assert not Path(rec["rules_path"]).exists()
            r_tok = await client.post(
                MCP_BRIDGE_PATH,
                headers={"Authorization": f"Bearer {rec['token']}"},
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            )
            assert r_tok.status_code == 401
            assert kg_store.get_card_body(env.db, card_id) == "Original propane."

    asyncio.run(scenario())


def test_sse_keepalive_and_approval_timeout(env: McpEnv) -> None:
    card_id = kg_store.create_card(env.db, "Butane")
    kg_store.save_card_body(env.db, card_id, "Original butane.")

    async def scenario() -> None:
        async with env.server_client() as client:
            # Subtest A: SSE keepalive comments stream while awaiting approval
            env.monkeypatch.setattr(agent_mcp_bridge, "DEFAULT_SSE_KEEPALIVE_SECONDS", 0.05)
            env.monkeypatch.setattr(agent_mcp_bridge, "DEFAULT_APPROVAL_TIMEOUT_SECONDS", None)
            env.script(
                {"op": "initialize"},
                {"op": "call_tool", "id": "tu-r", "name": "kg_read_card", "arguments": {"card_id": card_id}},
                {
                    "op": "call_tool",
                    "id": "tu-sse",
                    "name": "kg_write_card_body",
                    "arguments": {"card_id": card_id, "rev": "$last_rev", "body_md": "Approved after keepalive."},
                    "accept": "application/json, text/event-stream",
                },
                {"op": "reply", "text": "完成"},
            )
            ses1 = await env.create_session(client)
            task1 = asyncio.create_task(
                _read_sse(client, f"/api/agent/sessions/{ses1['id']}/stream", {"message": "SSE保活"})
            )
            apr1 = await _wait_for_approval(client, ses1["id"])
            await asyncio.sleep(0.18)
            await client.post(
                f"/api/agent/sessions/{ses1['id']}/approve-tool",
                json={"approval_id": apr1["approval_id"], "approved": True},
            )
            await task1
            sse_step = next(s for s in env.record["steps"] if s.get("id") == "tu-sse")
            assert sse_step["status"] == 200
            assert sse_step["keepalives"] >= 2
            assert sse_step["payload"]["result"]["isError"] is False
            assert kg_store.get_card_body(env.db, card_id) == "Approved after keepalive."

            # Subtest B: approval timeout releases MCP call cleanly without hanging
            env.monkeypatch.setattr(agent_mcp_bridge, "DEFAULT_APPROVAL_TIMEOUT_SECONDS", 0.15)
            env.script(
                {"op": "initialize"},
                {"op": "call_tool", "id": "tu-r2", "name": "kg_read_card", "arguments": {"card_id": card_id}},
                {
                    "op": "call_tool",
                    "id": "tu-to",
                    "name": "kg_write_card_body",
                    "arguments": {"card_id": card_id, "rev": "$last_rev", "body_md": "Should time out."},
                    "accept": "application/json, text/event-stream",
                },
                {"op": "reply", "text": "超时已处理"},
            )
            ses2 = await env.create_session(client)
            events2 = await _read_sse(client, f"/api/agent/sessions/{ses2['id']}/stream", {"message": "测试超时"})
            tr_to = next(e for e in events2 if e["type"] == "tool_result" and e["tool_call"]["id"] == "tu-to")
            assert tr_to["tool_call"]["status"] == "denied"
            assert kg_store.get_card_body(env.db, card_id) == "Approved after keepalive."

    asyncio.run(scenario())


def test_resume_turn_rebinds_fresh_token_and_tools_still_work(env: McpEnv) -> None:
    kg_store.create_card(env.db, "Toluene")

    async def scenario() -> None:
        async with env.server_client() as client:
            ses = await env.create_session(client)

            env.script(
                {"op": "initialize"},
                {"op": "call_tool", "id": "tu-1", "name": "kg_search_cards", "arguments": {"query": "Toluene"}},
                {"op": "reply", "text": "第一轮完成"},
                session_id="cc-resume-99",
            )
            await _read_sse(client, f"/api/agent/sessions/{ses['id']}/stream", {"message": "第一轮"})
            rec1 = env.record
            tok1 = rec1["token"]

            env.script(
                {"op": "initialize"},
                {"op": "call_tool", "id": "tu-2", "name": "kg_search_cards", "arguments": {"query": "Toluene"}},
                {"op": "reply", "text": "第二轮完成"},
                session_id="cc-resume-99",
            )
            events2 = await _read_sse(client, f"/api/agent/sessions/{ses['id']}/stream", {"message": "继续"})
            rec2 = env.record
            tok2 = rec2["token"]

            assert rec2["args"][rec2["args"].index("--resume") + 1] == "cc-resume-99"
            assert tok2 != tok1
            # Old token from turn 1 stays revoked
            r_old = await client.post(
                MCP_BRIDGE_PATH,
                headers={"Authorization": f"Bearer {tok1}"},
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            )
            assert r_old.status_code == 401
            # Turn 2 tool call succeeded
            tr2 = next(e for e in events2 if e["type"] == "tool_result" and e["tool_call"]["id"] == "tu-2")
            assert tr2["tool_call"]["status"] == "done"
            assert "Toluene" in tr2["tool_call"]["output"]

    asyncio.run(scenario())


def test_resume_turn_preserves_rev_session_reads_and_material_numbers(env: McpEnv) -> None:
    card_id = kg_store.create_card(env.db, "ResumedCard")
    kg_store.write_text(env.db, card_id, "Block one.\n\nBlock two.", {"items": [], "hand": []}, before={})

    async def scenario() -> None:
        async with env.server_client() as client:
            ses = await env.create_session(client)

            # Turn 1 reads the card and captures its rev
            env.script(
                {"op": "initialize"},
                {"op": "call_tool", "id": "tu-r1", "name": "kg_read_card", "arguments": {"card_id": card_id}},
                {"op": "reply", "text": "已读"},
                session_id="cc-resume-rev",
            )
            events1 = await _read_sse(client, f"/api/agent/sessions/{ses['id']}/stream", {"message": "读取"})
            tr1 = next(e for e in events1 if e["type"] == "tool_result" and e["tool_call"]["id"] == "tu-r1")
            rev1 = json.loads(tr1["tool_call"]["output"])["rev"]

            # Turn 2 (--resume) submits block edits using rev1 WITHOUT re-reading -> succeeds!
            env.script(
                {"op": "initialize"},
                {
                    "op": "call_tool",
                    "id": "tu-e2",
                    "name": "kg_write_card_body",
                    "arguments": {
                        "card_id": card_id,
                        "rev": rev1,
                        "edits": [{"replace": 2, "markdown": "Block two updated on resume."}],
                    },
                },
                {"op": "reply", "text": "已改"},
                session_id="cc-resume-rev",
            )
            task2 = asyncio.create_task(
                _read_sse(client, f"/api/agent/sessions/{ses['id']}/stream", {"message": "改第二段"})
            )
            apr = await _wait_for_approval(client, ses["id"])
            assert apr["tool_name"] == "kg_write_card_body"
            await client.post(
                f"/api/agent/sessions/{ses['id']}/approve-tool",
                json={"approval_id": apr["approval_id"], "approved": True},
            )
            events2 = await task2
            tr2 = next(e for e in events2 if e["type"] == "tool_result" and e["tool_call"]["id"] == "tu-e2")
            res2 = json.loads(tr2["tool_call"]["output"])
            assert res2["ok"] is True and res2["rev"] != rev1
            assert "Block two updated on resume." in (kg_store.get_card_body(env.db, card_id) or "")

    asyncio.run(scenario())
