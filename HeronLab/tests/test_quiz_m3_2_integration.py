"""M3-2 real end-to-end integration tests (zero mocks).

Verifies:
- FastAPI mounted routes (/api/modules/quiz/* and /api/mcp/quiz)
- HTTP MCP tools/call pushing decks, conflict protection (reject / new_version),
  rollback, audit logging, and cross-deck card auto-linking + polysemy warnings
- Real subprocess scripts/heron_quiz_mcp_stdio.py via data_root_pointer.json
- AgentDock tool injection (module_type == "quiz") and execute_tool dispatch
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from backend.core.agent_tools import execute_tool, get_openai_tools
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.quiz.ingestion import list_import_audits
from backend.modules.quiz.repository import list_decks

REPO_HERON_ROOT = Path(__file__).resolve().parents[1]
STDIO_SCRIPT = REPO_HERON_ROOT / "scripts" / "heron_quiz_mcp_stdio.py"
TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp_m3_2_e2e"


def _fresh_db(name: str) -> tuple[HeronDB, Path]:
    tmp = TMP_ROOT / name
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    data_root = tmp / "heron_data"
    db = HeronDB(db_path=data_root / "heron.db")
    db.set_global_setting("data_root", str(data_root))
    reset_db_singleton(db)
    return db, tmp


@pytest.fixture(autouse=True)
def _reset_singleton():
    yield
    reset_db_singleton(None)


def _sample_payload(slug: str = "vocab-e2e", title: str = "Vocab E2E") -> dict:
    return {
        "schema_version": 1,
        "deck": {
            "title": title,
            "slug": slug,
            "description": "Integration test deck",
            "question_type": "text_recall",
            "source_type": "mcp",
            "source_ref": f"mcp://{slug}",
            "tags": ["e2e", "vocab"],
        },
        "items": [
            {
                "section_title": "Unit 1",
                "section_order": 0,
                "item_order": 0,
                "prompt": "Lasting for a very short time",
                "answer_canonical": "ephemeral",
                "aliases": ["short-lived"],
                "card_ref": "ephemeral",
                "card_type": "word",
            },
            {
                "section_title": "Unit 1",
                "section_order": 0,
                "item_order": 1,
                "prompt": "Country in the Caucasus",
                "answer_canonical": "Georgia",
                "card_ref": "Georgia",
            },
        ],
    }


def test_http_mcp_and_rest_routes_end_to_end() -> None:
    db, _tmp = _fresh_db("http_mcp_e2e")
    app = create_app()

    async def _run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Tool discovery
            resp = await client.get("/api/mcp/quiz/tools")
            assert resp.status_code == 200
            tool_names = [t["name"] for t in resp.json()["tools"]]
            assert tool_names == [
                "quiz_validate_payload",
                "quiz_upsert_deck",
                "quiz_card_upsert",
            ]

            # 2. Upsert 3 private cards via HTTP MCP (1 unambiguous word + 2 polysemous Georgia)
            for idx, card in enumerate(
                [
                    {
                        "card_type": "word",
                        "canonical_name": "ephemeral",
                        "aliases": ["short-lived"],
                        "structured": {"senses": [{"pos": "adj", "meaning": "short-lived"}]},
                        "body_md": "From Greek *ephemeros*.",
                    },
                    {
                        "card_type": "country",
                        "canonical_name": "Georgia",
                        "disambiguation_hint": "Caucasus country",
                        "structured": {"iso2": "GE"},
                    },
                    {
                        "card_type": "generic",
                        "canonical_name": "Georgia",
                        "disambiguation_hint": "US state",
                    },
                ],
                start=1,
            ):
                r = await client.post(
                    "/api/mcp/quiz",
                    json={
                        "jsonrpc": "2.0",
                        "id": idx,
                        "method": "tools/call",
                        "params": {"name": "quiz_card_upsert", "arguments": {"card": card}},
                    },
                )
                assert r.status_code == 200
                body = r.json()
                assert body["result"]["isError"] is False

            # 3. Verify mounted /api/modules/quiz/cards/resolve
            r_res = await client.get("/api/modules/quiz/cards/resolve", params={"alias": "Georgia"})
            assert r_res.status_code == 200
            res_data = r_res.json()
            assert res_data["ambiguous"] is True
            assert res_data["matched_card_id"] is None
            assert len(res_data["candidates"]) == 2

            # 4. Commit deck via HTTP MCP
            payload = _sample_payload()
            r_commit = await client.post(
                "/api/mcp/quiz",
                json={
                    "jsonrpc": "2.0",
                    "id": 10,
                    "method": "tools/call",
                    "params": {
                        "name": "quiz_upsert_deck",
                        "arguments": {
                            "payload": payload,
                            "mode": "commit",
                            "conflict_policy": "reject",
                        },
                    },
                },
            )
            assert r_commit.status_code == 200
            commit_res = r_commit.json()["result"]
            assert commit_res["isError"] is False
            commit_data = json.loads(commit_res["content"][0]["text"])
            assert commit_data["status"] == "committed"
            assert commit_data["items_imported"] == 2
            assert commit_data["cards_linked"] == 1  # ephemeral linked, Georgia ambiguous -> not mislinked
            assert any(w["code"] == "AMBIGUOUS_CARD_ALIAS" for w in commit_data["warnings"])

            # 5. Re-push same deck with conflict_policy=reject -> must fail with DECK_CONFLICT
            r_dup = await client.post(
                "/api/mcp/quiz",
                json={
                    "jsonrpc": "2.0",
                    "id": 11,
                    "method": "tools/call",
                    "params": {
                        "name": "quiz_upsert_deck",
                        "arguments": {
                            "payload": payload,
                            "mode": "commit",
                            "conflict_policy": "reject",
                        },
                    },
                },
            )
            assert r_dup.status_code == 200
            dup_res = r_dup.json()["result"]
            assert dup_res["isError"] is True
            dup_err = json.loads(dup_res["content"][0]["text"])
            assert dup_err["error"] == "DECK_CONFLICT"

            # 6. Push with conflict_policy=new_version -> creates v2 cleanly
            r_v2 = await client.post(
                "/api/mcp/quiz",
                json={
                    "jsonrpc": "2.0",
                    "id": 12,
                    "method": "tools/call",
                    "params": {
                        "name": "quiz_upsert_deck",
                        "arguments": {
                            "payload": payload,
                            "mode": "commit",
                            "conflict_policy": "new_version",
                        },
                    },
                },
            )
            assert r_v2.status_code == 200
            v2_data = json.loads(r_v2.json()["result"]["content"][0]["text"])
            assert v2_data["version"] == 2
            assert v2_data["slug"] != commit_data["slug"]

            # 7. Verify audits endpoint
            r_audits = await client.get("/api/modules/quiz/audits")
            assert r_audits.status_code == 200
            results = [a["result"] for a in r_audits.json()["audits"]]
            assert "committed" in results
            assert "rejected" in results

    asyncio.run(_run())
    assert len(list_decks(db)) == 2


def test_stdio_mcp_subprocess_end_to_end_via_pointer_file() -> None:
    db, tmp = _fresh_db("stdio_mcp_e2e")
    data_root = tmp / "heron_data"
    pointer_dir = tmp / "pointer"
    pointer_dir.mkdir(parents=True, exist_ok=True)
    (pointer_dir / "data_root_pointer.json").write_text(
        json.dumps({"data_root": str(data_root)}),
        encoding="utf-8",
    )

    payload = _sample_payload(slug="stdio-deck", title="Stdio Push Deck")
    bad_payload = _sample_payload(slug="stdio-bad", title="Bad Card Ref Deck")
    bad_payload["items"][0]["card_id"] = "card-does-not-exist"

    requests = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "quiz_upsert_deck",
                "arguments": {
                    "payload": payload,
                    "mode": "commit",
                    "conflict_policy": "reject",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "quiz_upsert_deck",
                "arguments": {
                    "payload": payload,
                    "mode": "commit",
                    "conflict_policy": "reject",
                },
            },
        },
        {
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {
                "name": "quiz_upsert_deck",
                "arguments": {
                    "payload": bad_payload,
                    "mode": "commit",
                    "conflict_policy": "reject",
                },
            },
        },
    ]

    env = dict(os.environ)
    env.pop("HERON_DATA_ROOT", None)
    env["HERON_POINTER_DIR"] = str(pointer_dir)
    env["PYTHONPATH"] = str(REPO_HERON_ROOT)

    proc = subprocess.run(
        [sys.executable, str(STDIO_SCRIPT)],
        input="\n".join(json.dumps(req) for req in requests) + "\n",
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr}"

    lines = [json.loads(line) for line in proc.stdout.strip().splitlines() if line.strip()]
    assert len(lines) == 5  # notification produces no response
    by_id = {msg["id"]: msg for msg in lines}

    assert by_id[1]["result"]["serverInfo"]["name"] == "heron-quiz-mcp"
    assert len(by_id[2]["result"]["tools"]) == 3

    # Commit #3 succeeded
    assert by_id[3]["result"]["isError"] is False
    res3 = json.loads(by_id[3]["result"]["content"][0]["text"])
    assert res3["status"] == "committed"

    # Duplicate #4 rejected (no silent overwrite)
    assert by_id[4]["result"]["isError"] is True
    err4 = json.loads(by_id[4]["result"]["content"][0]["text"])
    assert err4["error"] == "DECK_CONFLICT"

    # Integrity error #5 rejected and rolled back (no deck created)
    assert by_id[5]["result"]["isError"] is True
    err5 = json.loads(by_id[5]["result"]["content"][0]["text"])
    assert err5["error"] in ("INTEGRITY_ERROR", "VALIDATION_ERROR")

    # Verify DB state directly
    decks = list_decks(db)
    assert len(decks) == 1
    assert decks[0]["slug"] == "stdio-deck"
    assert not (data_root / "workspaces" / "quiz" / "stdio-bad").exists()

    audits = list_import_audits(db, limit=20)
    assert any(a["channel"] == "mcp_stdio" and a["result"] == "committed" for a in audits)
    assert any(a["channel"] == "mcp_stdio" and a["result"] == "rejected" for a in audits)
    assert any(a["channel"] == "mcp_stdio" and a["result"] == "failed" for a in audits)


def test_agent_dock_quiz_tool_injection_and_dispatch() -> None:
    db, tmp = _fresh_db("agent_dock_quiz_e2e")

    textbook_tools = [t["function"]["name"] for t in get_openai_tools(module_type="textbook")]
    quiz_tools = [t["function"]["name"] for t in get_openai_tools(module_type="quiz")]

    assert "quiz_upsert_deck" not in textbook_tools
    assert {"quiz_validate_payload", "quiz_upsert_deck", "quiz_card_upsert"} <= set(quiz_tools)

    ws_root = tmp / "heron_data" / "workspaces" / "quiz" / "dock-ws"
    ws_root.mkdir(parents=True, exist_ok=True)

    # Execute quiz_upsert_deck via AgentDock execute_tool
    out = execute_tool(
        "quiz_upsert_deck",
        {
            "payload": _sample_payload(slug="dock-deck", title="AgentDock Deck"),
            "mode": "commit",
            "conflict_policy": "reject",
        },
        db=db,
        module_type="quiz",
        workspace_id="",
        ws_root=ws_root,
    )
    parsed = json.loads(out)
    assert parsed["status"] == "committed"
    deck_id = parsed["deck_id"]

    # Verify get_workspace_summary supports module_type == "quiz"
    summary_raw = execute_tool(
        "get_workspace_summary",
        {},
        db=db,
        module_type="quiz",
        workspace_id=deck_id,
        ws_root=Path(list_decks(db)[0]["workspace_path"]),
    )
    summary = json.loads(summary_raw)
    assert summary["module_type"] == "quiz"
    assert summary["title"] == "AgentDock Deck"
    assert summary["item_count"] == 2
