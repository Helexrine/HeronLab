"""Tests for MCP per-tool enable/disable filtering across HTTP and stdio channels."""
from __future__ import annotations

import io
import json
import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core.agent_tool_policy import reset_module_ai_tools, update_module_mcp_tool
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.mcp import METHOD_NOT_FOUND, run_stdio_loop
from backend.core.module_registry import get_module
from backend.main import create_app

TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp_mcp_policy"


@pytest.fixture
def env(request: pytest.FixtureRequest):
    tmp = TMP_ROOT / request.node.name
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "data"))
    reset_db_singleton(db)
    yield TestClient(create_app(), base_url="http://127.0.0.1"), db
    reset_db_singleton(None)


def _stdio_call(module_id: str, db: HeronDB, msg: dict) -> dict:
    manifest = get_module(module_id)
    assert manifest is not None and manifest.mcp is not None
    declared = manifest.mcp()
    out = io.StringIO()
    run_stdio_loop(
        declared.server.name,
        lambda req: declared.handle(db, req),
        stdin=io.StringIO(json.dumps(msg) + "\n"),
        stdout=out,
        stderr=io.StringIO(),
    )
    return json.loads(out.getvalue().strip())


@pytest.mark.parametrize(
    ("module_id", "http_prefix", "disabled_tool", "kept_tool"),
    [
        ("quiz", "/api/mcp/quiz", "quiz_upsert_deck", "quiz_validate_payload"),
        ("past_papers", "/api/mcp/questions", "question_add_set", "question_validate"),
    ],
)
def test_mcp_tool_policy_http_and_stdio(
    env,
    module_id: str,
    http_prefix: str,
    disabled_tool: str,
    kept_tool: str,
) -> None:
    client, db = env

    # Disable via Module Manager API
    r_patch = client.patch(
        f"/api/modules-manager/modules/{module_id}/ai-tools",
        json={"kind": "mcp", "name": disabled_tool, "enabled": False},
    )
    assert r_patch.status_code == 200
    mcp_rows = {t["name"]: t for t in r_patch.json()["mcp_tools"]}
    assert mcp_rows[disabled_tool]["enabled"] is False
    assert mcp_rows[kept_tool]["enabled"] is True

    # HTTP GET /tools hides disabled tool
    http_tools = [t["name"] for t in client.get(f"{http_prefix}/tools").json()["tools"]]
    assert disabled_tool not in http_tools
    assert kept_tool in http_tools

    # HTTP tools/list hides disabled tool
    list_res = client.post(
        http_prefix,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    ).json()
    listed = [t["name"] for t in list_res["result"]["tools"]]
    assert disabled_tool not in listed and kept_tool in listed

    # HTTP tools/call returns TOOL_DISABLED (not -32601)
    call_res = client.post(
        http_prefix,
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": disabled_tool, "arguments": {}},
        },
    ).json()
    assert call_res["result"]["isError"] is True
    assert call_res["result"]["structuredContent"]["error"] == "TOOL_DISABLED"

    # Unknown tool still returns JSON-RPC -32601
    unknown_res = client.post(
        http_prefix,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "no_such_tool", "arguments": {}},
        },
    ).json()
    assert unknown_res["error"]["code"] == METHOD_NOT_FOUND
    assert disabled_tool not in unknown_res["error"]["data"]["allowed_tools"]

    # Stdio channel enforces identical filtering
    stdio_list = _stdio_call(
        module_id, db, {"jsonrpc": "2.0", "id": 4, "method": "tools/list", "params": {}}
    )
    stdio_names = [t["name"] for t in stdio_list["result"]["tools"]]
    assert disabled_tool not in stdio_names and kept_tool in stdio_names

    stdio_call = _stdio_call(
        module_id,
        db,
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": disabled_tool, "arguments": {}},
        },
    )
    assert stdio_call["result"]["isError"] is True
    assert stdio_call["result"]["structuredContent"]["error"] == "TOOL_DISABLED"

    # Re-enable / reset restores visibility immediately
    update_module_mcp_tool(db, module_id, disabled_tool, enabled=True)
    restored = [t["name"] for t in client.get(f"{http_prefix}/tools").json()["tools"]]
    assert disabled_tool in restored

    update_module_mcp_tool(db, module_id, disabled_tool, enabled=False)
    reset_module_ai_tools(db, module_id)
    reset_tools = [t["name"] for t in client.get(f"{http_prefix}/tools").json()["tools"]]
    assert disabled_tool in reset_tools
