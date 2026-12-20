"""Tests for the controlled Memory Quiz MCP service, HTTP router, and stdio server."""
from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import subprocess
import sys
import types
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from backend.core.db import HeronDB, reset_db_singleton
from backend.modules.quiz import mcp_router
from backend.modules.quiz.mcp_service import (
    MCP_PROTOCOL_VERSION,
    execute_quiz_mcp_tool,
    get_quiz_mcp_tools,
    get_quiz_openai_tools,
    handle_mcp_jsonrpc,
)
from backend.modules.quiz.schema import (
    MCP_WHITELIST_TOOLS,
    QuizConflictError,
    QuizIntegrityError,
    QuizValidationError,
    ValidationIssue,
)

HERON_LAB_ROOT = Path(__file__).resolve().parents[1]
TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp_mcp"


def _fresh_db(name: str) -> HeronDB:
    tmp = TMP_ROOT / name
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "heron_data"))
    reset_db_singleton(db)
    return db


@pytest.fixture(autouse=True)
def _cleanup_singleton():
    yield
    reset_db_singleton(None)


def _install_fake_backend_modules(
    monkeypatch: pytest.MonkeyPatch,
    *,
    validate_fn: Any = None,
    ingest_fn: Any = None,
    audit_fn: Any = None,
    upsert_card_fn: Any = None,
) -> tuple[types.ModuleType, types.ModuleType]:
    ingestion_mod = types.ModuleType("backend.modules.quiz.ingestion")
    if validate_fn is not None:
        ingestion_mod.validate_payload = validate_fn  # type: ignore[attr-defined]
    if ingest_fn is not None:
        ingestion_mod.ingest_payload = ingest_fn  # type: ignore[attr-defined]
    if audit_fn is not None:
        ingestion_mod.record_import_audit = audit_fn  # type: ignore[attr-defined]

    cards_mod = types.ModuleType("backend.modules.quiz.cards")
    if upsert_card_fn is not None:
        cards_mod.upsert_card = upsert_card_fn  # type: ignore[attr-defined]

    monkeypatch.setitem(sys.modules, "backend.modules.quiz.ingestion", ingestion_mod)
    monkeypatch.setitem(sys.modules, "backend.modules.quiz.cards", cards_mod)
    return ingestion_mod, cards_mod


def test_whitelist_and_openai_tool_schemas() -> None:
    mcp_tools = get_quiz_mcp_tools()
    assert tuple(t["name"] for t in mcp_tools) == MCP_WHITELIST_TOOLS
    assert len(mcp_tools) == 3

    for tool in mcp_tools:
        assert set(tool.keys()) == {"name", "description", "inputSchema"}
        assert tool["description"]
        assert tool["inputSchema"]["type"] == "object"
        assert tool["inputSchema"]["additionalProperties"] is False

    upsert_schema = next(t for t in mcp_tools if t["name"] == "quiz_upsert_deck")["inputSchema"]
    assert upsert_schema["properties"]["mode"]["default"] == "draft"
    assert upsert_schema["properties"]["conflict_policy"]["default"] == "reject"
    assert set(upsert_schema["properties"]["conflict_policy"]["enum"]) == {
        "reject",
        "create_new",
        "new_version",
    }

    openai_tools = get_quiz_openai_tools()
    assert len(openai_tools) == 3
    for o_tool, m_tool in zip(openai_tools, mcp_tools):
        assert o_tool["type"] == "function"
        fn = o_tool["function"]
        assert fn["name"] == m_tool["name"]
        assert fn["description"] == m_tool["description"]
        assert fn["parameters"] == m_tool["inputSchema"]

    # Mutating returned schemas must not affect subsequent calls.
    mcp_tools[0]["description"] = "mutated"
    openai_tools[0]["function"]["parameters"]["properties"]["extra"] = {"type": "string"}
    assert get_quiz_mcp_tools()[0]["description"] != "mutated"
    assert "extra" not in get_quiz_openai_tools()[0]["function"]["parameters"]["properties"]


@pytest.mark.parametrize(
    "forbidden_tool",
    ["run_command", "read_file", "write_file", "quiz_delete_deck", "", "quiz_upsert_deck_v2"],
)
def test_disallowed_tools_rejected(forbidden_tool: str) -> None:
    db = _fresh_db("mcp_reject_tools")
    with pytest.raises(ValueError):
        execute_quiz_mcp_tool(db, forbidden_tool, {})

    resp = handle_mcp_jsonrpc(
        db,
        {
            "jsonrpc": "2.0",
            "id": 99,
            "method": "tools/call",
            "params": {"name": forbidden_tool, "arguments": {}},
        },
    )
    assert resp is not None
    assert resp["id"] == 99
    if forbidden_tool == "":
        assert resp["error"]["code"] == -32602
    else:
        assert resp["error"]["code"] == -32601
        assert resp["error"]["data"]["allowed_tools"] == list(MCP_WHITELIST_TOOLS)


def test_jsonrpc_protocol_lifecycle() -> None:
    db = _fresh_db("mcp_lifecycle")

    init_resp = handle_mcp_jsonrpc(
        db, {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    )
    assert init_resp is not None
    assert init_resp["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
    assert "tools" in init_resp["result"]["capabilities"]
    assert init_resp["result"]["serverInfo"]["name"] == "heron-quiz-mcp"

    notif_resp = handle_mcp_jsonrpc(
        db, {"jsonrpc": "2.0", "method": "notifications/initialized"}
    )
    assert notif_resp is None

    ping_resp = handle_mcp_jsonrpc(db, {"jsonrpc": "2.0", "id": "p1", "method": "ping"})
    assert ping_resp == {"jsonrpc": "2.0", "id": "p1", "result": {}}

    list_resp = handle_mcp_jsonrpc(db, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    assert list_resp is not None
    assert tuple(t["name"] for t in list_resp["result"]["tools"]) == MCP_WHITELIST_TOOLS

    bad_method = handle_mcp_jsonrpc(db, {"jsonrpc": "2.0", "id": 3, "method": "resources/list"})
    assert bad_method is not None
    assert bad_method["error"]["code"] == -32601

    bad_req = handle_mcp_jsonrpc(db, {"id": 4, "method": "ping"})
    assert bad_req is not None
    assert bad_req["error"]["code"] == -32600

    bad_params = handle_mcp_jsonrpc(
        db,
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "quiz_validate_payload", "arguments": ["not-a-dict"]},
        },
    )
    assert bad_params is not None
    assert bad_params["error"]["code"] == -32602


def test_tools_call_delegation_and_best_effort_audit(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("mcp_delegate")
    calls: list[tuple[str, dict[str, Any]]] = []

    def fake_validate(arg_db: HeronDB, payload: dict[str, Any]) -> dict[str, Any]:
        assert arg_db is db
        calls.append(("validate", {"payload": payload}))
        return {"valid": True, "errors": [], "warnings": [], "summary": {"items": len(payload.get("items", []))}}

    def fake_ingest(
        arg_db: HeronDB,
        payload: dict[str, Any],
        *,
        mode: str,
        conflict_policy: str,
        channel: str,
        tool_name: str,
    ) -> dict[str, Any]:
        assert arg_db is db
        calls.append(
            (
                "ingest",
                {
                    "payload": payload,
                    "mode": mode,
                    "conflict_policy": conflict_policy,
                    "channel": channel,
                    "tool_name": tool_name,
                },
            )
        )
        return {"mode": mode, "status": "ok", "slug": "demo", "items_imported": 1}

    def fake_upsert_card(arg_db: HeronDB, card: dict[str, Any]) -> dict[str, Any]:
        assert arg_db is db
        calls.append(("upsert_card", {"card": card}))
        return {"id": "card-123", "card_type": "word", "canonical_name": card["canonical_name"]}

    def fake_audit(arg_db: HeronDB, **kwargs: Any) -> None:
        assert arg_db is db
        calls.append(("audit", kwargs))

    _install_fake_backend_modules(
        monkeypatch,
        validate_fn=fake_validate,
        ingest_fn=fake_ingest,
        audit_fn=fake_audit,
        upsert_card_fn=fake_upsert_card,
    )

    sample_payload = {"deck": {"title": "Demo"}, "items": [{"prompt": "a", "answer_canonical": "b"}]}

    r_val = handle_mcp_jsonrpc(
        db,
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {"name": "quiz_validate_payload", "arguments": {"payload": sample_payload}},
        },
        channel="mcp_http",
    )
    assert r_val is not None
    assert r_val["result"]["isError"] is False
    assert r_val["result"]["structuredContent"]["valid"] is True

    # Default mode='draft' and conflict_policy='reject'
    r_def = handle_mcp_jsonrpc(
        db,
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {"name": "quiz_upsert_deck", "arguments": {"payload": sample_payload}},
        },
        channel="mcp_stdio",
    )
    assert r_def is not None
    assert r_def["result"]["isError"] is False
    assert calls[1][1]["mode"] == "draft"
    assert calls[1][1]["conflict_policy"] == "reject"
    assert calls[1][1]["channel"] == "mcp_stdio"
    assert calls[1][1]["tool_name"] == "quiz_upsert_deck"

    # Explicit commit + new_version
    r_exp = handle_mcp_jsonrpc(
        db,
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {
                "name": "quiz_upsert_deck",
                "arguments": {
                    "payload": sample_payload,
                    "mode": "commit",
                    "conflict_policy": "new_version",
                },
            },
        },
        channel="agent_dock",
    )
    assert r_exp is not None
    assert r_exp["result"]["isError"] is False
    assert calls[2][1]["mode"] == "commit"
    assert calls[2][1]["conflict_policy"] == "new_version"
    assert calls[2][1]["channel"] == "agent_dock"

    # Card upsert + audit
    r_card = handle_mcp_jsonrpc(
        db,
        {
            "jsonrpc": "2.0",
            "id": 13,
            "method": "tools/call",
            "params": {
                "name": "quiz_card_upsert",
                "arguments": {"card": {"canonical_name": "apple", "card_type": "word"}},
            },
        },
        channel="mcp_http",
    )
    assert r_card is not None
    assert r_card["result"]["isError"] is False
    assert r_card["result"]["structuredContent"]["id"] == "card-123"
    assert calls[3][0] == "upsert_card"
    assert calls[4][0] == "audit"
    assert calls[4][1]["tool_name"] == "quiz_card_upsert"
    assert calls[4][1]["channel"] == "mcp_http"
    assert calls[4][1]["result"] == "ok"


def test_card_upsert_survives_audit_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("mcp_audit_fail")

    def fake_upsert_card(_db: HeronDB, card: dict[str, Any]) -> dict[str, Any]:
        return {"id": "card-ok", "canonical_name": card["canonical_name"]}

    def failing_audit(_db: HeronDB, **_kwargs: Any) -> None:
        raise RuntimeError("audit storage unavailable")

    _install_fake_backend_modules(
        monkeypatch,
        upsert_card_fn=fake_upsert_card,
        audit_fn=failing_audit,
    )

    result = execute_quiz_mcp_tool(db, "quiz_card_upsert", {"card": {"canonical_name": "pear"}})
    assert result["id"] == "card-ok"


def test_domain_errors_mapped_to_is_error(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("mcp_domain_errors")

    def raise_conflict(_db: HeronDB, _payload: dict[str, Any], **_kwargs: Any) -> None:
        raise QuizConflictError(
            "Deck slug already exists",
            existing_deck_id="deck-1",
            slug="europe",
            conflict_policy="reject",
        )

    def raise_validation(_db: HeronDB, _payload: dict[str, Any]) -> None:
        raise QuizValidationError(
            "Missing items",
            issues=[ValidationIssue(path="items", code="REQUIRED", message="items cannot be empty")],
        )

    def raise_integrity(_db: HeronDB, _card: dict[str, Any]) -> None:
        raise QuizIntegrityError(
            "Illegal asset path",
            issues=[ValidationIssue(path="asset_ref", code="PATH_TRAVERSAL", message="blocked")],
        )

    _install_fake_backend_modules(
        monkeypatch,
        validate_fn=raise_validation,
        ingest_fn=raise_conflict,
        upsert_card_fn=raise_integrity,
    )

    r_conflict = handle_mcp_jsonrpc(
        db,
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "quiz_upsert_deck", "arguments": {"payload": {}}},
        },
    )
    assert r_conflict is not None
    assert r_conflict["result"]["isError"] is True
    assert r_conflict["result"]["structuredContent"]["error"] == "DECK_CONFLICT"
    assert r_conflict["result"]["structuredContent"]["details"]["slug"] == "europe"
    parsed_text = json.loads(r_conflict["result"]["content"][0]["text"])
    assert parsed_text["error"] == "DECK_CONFLICT"

    r_val = handle_mcp_jsonrpc(
        db,
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "quiz_validate_payload", "arguments": {"payload": {}}},
        },
    )
    assert r_val is not None
    assert r_val["result"]["isError"] is True
    assert r_val["result"]["structuredContent"]["error"] == "VALIDATION_ERROR"
    assert len(r_val["result"]["structuredContent"]["details"]["issues"]) == 1

    r_int = handle_mcp_jsonrpc(
        db,
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "quiz_card_upsert", "arguments": {"card": {}}},
        },
    )
    assert r_int is not None
    assert r_int["result"]["isError"] is True
    assert r_int["result"]["structuredContent"]["error"] == "INTEGRITY_ERROR"

    # Invalid mode / conflict_policy / missing required dict args
    r_bad_mode = handle_mcp_jsonrpc(
        db,
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "quiz_upsert_deck",
                "arguments": {"payload": {}, "mode": "overwrite"},
            },
        },
    )
    assert r_bad_mode is not None
    assert r_bad_mode["result"]["isError"] is True
    assert r_bad_mode["result"]["structuredContent"]["error"] == "VALIDATION_ERROR"


def test_http_mcp_router_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    _fresh_db("mcp_http_router")

    def fake_ingest(
        _db: HeronDB,
        payload: dict[str, Any],
        *,
        mode: str,
        conflict_policy: str,
        channel: str,
        tool_name: str,
    ) -> dict[str, Any]:
        return {
            "mode": mode,
            "conflict_policy": conflict_policy,
            "channel": channel,
            "tool_name": tool_name,
            "title": payload.get("deck", {}).get("title", ""),
        }

    _install_fake_backend_modules(monkeypatch, ingest_fn=fake_ingest)

    app = FastAPI()
    app.include_router(mcp_router.router)

    async def _run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            r_tools = await c.get("/api/mcp/quiz/tools")
            assert r_tools.status_code == 200
            tools = r_tools.json()["tools"]
            assert tuple(t["name"] for t in tools) == MCP_WHITELIST_TOOLS

            r_init = await c.post(
                "/api/mcp/quiz",
                json={"jsonrpc": "2.0", "id": 1, "method": "initialize"},
            )
            assert r_init.status_code == 200
            assert r_init.json()["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION

            r_notif = await c.post(
                "/api/mcp/quiz",
                json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            )
            assert r_notif.status_code == 204

            r_call = await c.post(
                "/api/mcp/quiz",
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {
                        "name": "quiz_upsert_deck",
                        "arguments": {"payload": {"deck": {"title": "HTTP Deck"}}},
                    },
                },
            )
            assert r_call.status_code == 200
            sc = r_call.json()["result"]["structuredContent"]
            assert sc["channel"] == "mcp_http"
            assert sc["mode"] == "draft"
            assert sc["conflict_policy"] == "reject"
            assert sc["title"] == "HTTP Deck"

            r_deny = await c.post(
                "/api/mcp/quiz",
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "run_command", "arguments": {"command": "whoami"}},
                },
            )
            assert r_deny.status_code == 200
            assert r_deny.json()["error"]["code"] == -32601

            r_parse = await c.post(
                "/api/mcp/quiz",
                content="{not-json",
                headers={"content-type": "application/json"},
            )
            assert r_parse.status_code == 200
            assert r_parse.json()["error"]["code"] == -32700

    asyncio.run(_run())


def test_stdio_server_loop_and_pointer_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    tmp = TMP_ROOT / "mcp_stdio_pointer"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    pointer_dir = tmp / "pointer"
    data_root = tmp / "pointed_heron_data"
    os.makedirs(pointer_dir, exist_ok=True)
    (pointer_dir / "data_root_pointer.json").write_text(
        json.dumps({"data_root": str(data_root)}), encoding="utf-8"
    )

    monkeypatch.delenv("HERON_DATA_ROOT", raising=False)
    monkeypatch.setenv("HERON_POINTER_DIR", str(pointer_dir))

    scripts_dir = str(HERON_LAB_ROOT / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import heron_quiz_mcp_stdio as stdio_srv

    db = stdio_srv.open_quiz_db()
    assert db.db_path == data_root / "heron.db"
    assert db.db_path.is_file()
    with db.connect() as conn:
        journal_mode = str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
    assert journal_mode == "wal"

    _install_fake_backend_modules(
        monkeypatch,
        validate_fn=lambda _db, p: {"valid": True, "echo_title": p.get("deck", {}).get("title", "")},
    )

    stdin_lines = "\n".join(
        [
            "",
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {
                        "name": "quiz_validate_payload",
                        "arguments": {"payload": {"deck": {"title": "Stdio Deck"}}},
                    },
                }
            ),
            json.dumps(
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "write_file", "arguments": {"path": "../x", "content": "no"}},
                }
            ),
            "{bad-json",
            "",
        ]
    ) + "\n"

    stdout_buf = io.StringIO()
    stderr_buf = io.StringIO()
    rc = stdio_srv.run_stdio_loop(
        db,
        stdin=io.StringIO(stdin_lines),
        stdout=stdout_buf,
        stderr=stderr_buf,
    )
    assert rc == 0
    assert stderr_buf.getvalue() == ""

    out_lines = [ln for ln in stdout_buf.getvalue().splitlines() if ln]
    # 6 responses (initialize, ping, tools/list, tools/call ok, tools/call denied, parse error)
    assert len(out_lines) == 6
    parsed = [json.loads(ln) for ln in out_lines]
    assert parsed[0]["id"] == 1 and parsed[0]["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
    assert parsed[1]["id"] == 2 and parsed[1]["result"] == {}
    assert parsed[2]["id"] == 3 and tuple(t["name"] for t in parsed[2]["result"]["tools"]) == MCP_WHITELIST_TOOLS
    assert parsed[3]["id"] == 4 and parsed[3]["result"]["structuredContent"]["echo_title"] == "Stdio Deck"
    assert parsed[4]["id"] == 5 and parsed[4]["error"]["code"] == -32601
    assert parsed[5]["id"] is None and parsed[5]["error"]["code"] == -32700


def test_stdio_script_subprocess_smoke() -> None:
    tmp = TMP_ROOT / "mcp_stdio_subproc"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    pointer_dir = tmp / "pointer"
    data_root = tmp / "subproc_heron_data"
    os.makedirs(pointer_dir, exist_ok=True)
    (pointer_dir / "data_root_pointer.json").write_text(
        json.dumps({"data_root": str(data_root)}), encoding="utf-8"
    )

    env = os.environ.copy()
    env.pop("HERON_DATA_ROOT", None)
    env["HERON_POINTER_DIR"] = str(pointer_dir)
    env["PYTHONIOENCODING"] = "utf-8"

    script_path = HERON_LAB_ROOT / "scripts" / "heron_quiz_mcp_stdio.py"
    stdin_payload = "\n".join(
        [
            json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize"}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/list"}),
        ]
    ) + "\n"

    proc = subprocess.run(
        [sys.executable, str(script_path)],
        input=stdin_payload,
        text=True,
        encoding="utf-8",
        capture_output=True,
        env=env,
        timeout=20,
    )
    assert proc.returncode == 0, proc.stderr
    assert "[heron-quiz-mcp] ready" in proc.stderr
    assert (data_root / "heron.db").is_file()

    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert len(lines) == 3
    msgs = [json.loads(ln) for ln in lines]
    assert msgs[0]["id"] == 1
    assert msgs[1]["id"] == 2
    assert msgs[2]["id"] == 3
    assert tuple(t["name"] for t in msgs[2]["result"]["tools"]) == MCP_WHITELIST_TOOLS
