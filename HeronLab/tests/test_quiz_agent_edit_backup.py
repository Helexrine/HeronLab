"""Tests for N5 AgentDock quiz read, approval-gated edit, auto-backup, and restore tools."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from backend.core import agent_harness
from backend.core.agent_run_manager import AgentRunState, agent_run_manager
from backend.core.agent_tools import execute_tool, get_openai_tools
from backend.core.db import HeronDB, reset_db_singleton
from backend.modules.quiz.deck_backup import list_deck_backups
from backend.modules.quiz.ingestion import ingest_payload
from backend.modules.quiz.mcp_service import (
    AGENT_DOCK_QUIZ_TOOLS,
    _resolve_session_and_loop,
    execute_quiz_mcp_tool,
    get_quiz_mcp_tools,
    get_quiz_openai_tools,
    handle_mcp_jsonrpc,
)
from backend.modules.quiz.repository import get_deck
from backend.modules.quiz.runtime import enqueue_review_items, list_deck_items, rate_review_item
from backend.modules.quiz.schema import MCP_WHITELIST_TOOLS
from backend.modules.quiz.storage import read_deck_manifest, resolve_deck_dir


def _fresh_db(name: str) -> tuple[HeronDB, Path]:
    tmp = Path(__file__).resolve().parent / ".test_tmp" / name
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    data_root = tmp / "heron_data"
    pointer_dir = tmp / "pointer"
    os.makedirs(data_root, exist_ok=True)
    os.makedirs(pointer_dir, exist_ok=True)
    os.environ["HERON_DATA_ROOT"] = str(data_root)
    os.environ["HERON_POINTER_DIR"] = str(pointer_dir)
    db = HeronDB(db_path=data_root / "heron.db")
    reset_db_singleton(db)
    agent_run_manager.reset_for_tests()
    return db, tmp


def _seed_deck(db: HeronDB, *, slug: str = "euro-capitals", title: str = "European Capitals") -> tuple[str, Path, list[dict]]:
    payload = {
        "schema_version": 1,
        "deck": {
            "title": title,
            "slug": slug,
            "description": "Original description",
            "question_type": "text_recall",
            "tags": ["geo", "europe"],
            "meta": {
                "existing_flag": True,
                "dimensions": [{"key": "en", "label": "English"}],
            },
        },
        "items": [
            {
                "section_title": "Western Europe",
                "section_order": 0,
                "item_order": 0,
                "prompt": "France",
                "answer_canonical": "Paris",
                "aliases": ["巴黎"],
                "payload": {
                    "item_key": "fr",
                    "answer_dimensions": {
                        "en": {"answer": "Paris", "label": "English", "aliases": ["City of Light"]}
                    },
                },
            },
            {
                "section_title": "Western Europe",
                "section_order": 0,
                "item_order": 1,
                "prompt": "Germany",
                "answer_canonical": "Berlin",
                "aliases": ["柏林"],
                "payload": {"item_key": "de"},
            },
            {
                "section_title": "Southern Europe",
                "section_order": 1,
                "item_order": 2,
                "prompt": "Italy",
                "answer_canonical": "Rome",
                "aliases": ["罗马"],
                "payload": {"item_key": "it"},
            },
        ],
    }
    res = ingest_payload(db, payload, mode="commit", conflict_policy="reject", channel="test")
    deck_id = res.deck_id
    deck_dir = resolve_deck_dir(db, deck_id, create=True)
    assert deck_dir is not None
    items = list_deck_items(db, deck_id)
    return deck_id, deck_dir, items


def test_external_mcp_whitelist_unpolluted_and_agent_dock_injection() -> None:
    db, _tmp = _fresh_db("quiz_agent_whitelist")
    try:
        # External MCP channels MUST still expose strictly the 3 whitelisted tools
        assert tuple(t["name"] for t in get_quiz_mcp_tools()) == MCP_WHITELIST_TOOLS
        assert tuple(t["function"]["name"] for t in get_quiz_openai_tools()) == MCP_WHITELIST_TOOLS

        list_resp = handle_mcp_jsonrpc(
            db, {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        )
        assert list_resp is not None
        assert tuple(t["name"] for t in list_resp["result"]["tools"]) == MCP_WHITELIST_TOOLS

        for dock_tool in AGENT_DOCK_QUIZ_TOOLS:
            with pytest.raises(ValueError):
                execute_quiz_mcp_tool(db, dock_tool, {})
            rpc_resp = handle_mcp_jsonrpc(
                db,
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": dock_tool, "arguments": {}},
                },
            )
            assert rpc_resp is not None
            assert rpc_resp["error"]["code"] == -32601

        # AgentDock quiz tools are injected ONLY when module_type == "quiz"
        quiz_tool_names = {t["function"]["name"] for t in get_openai_tools(module_type="quiz")}
        textbook_tool_names = {t["function"]["name"] for t in get_openai_tools(module_type="textbook")}

        assert set(MCP_WHITELIST_TOOLS) <= quiz_tool_names
        assert set(AGENT_DOCK_QUIZ_TOOLS) <= quiz_tool_names
        assert not (set(AGENT_DOCK_QUIZ_TOOLS) & textbook_tool_names)
    finally:
        reset_db_singleton(None)


def test_quiz_get_current_deck_and_backup_deck() -> None:
    db, _tmp = _fresh_db("quiz_agent_read_backup")
    try:
        deck_id, deck_dir, items = _seed_deck(db)

        raw_p1 = execute_tool(
            "quiz_get_current_deck",
            {"include_items": True, "offset": 0, "limit": 2},
            db=db,
            module_type="quiz",
            workspace_id=deck_id,
            ws_root=deck_dir,
        )
        p1 = json.loads(raw_p1)
        assert p1["ok"] is True
        assert p1["deck"]["id"] == deck_id
        assert p1["deck"]["title"] == "European Capitals"
        assert p1["deck"]["dimensions"] == [{"key": "en", "label": "English"}]
        assert p1["total_items"] == 3
        assert len(p1["items"]) == 2
        assert p1["items"][0]["id"] == items[0]["id"]
        assert p1["items"][0]["section_name"] == "Western Europe"
        assert p1["items"][0]["answer_canonical"] == "Paris"
        assert p1["backups"] == []

        raw_p2 = execute_tool(
            "quiz_get_current_deck",
            {"include_items": True, "offset": 2, "limit": 2},
            db=db,
            module_type="quiz",
            workspace_id=deck_id,
            ws_root=deck_dir,
        )
        p2 = json.loads(raw_p2)
        assert len(p2["items"]) == 1
        assert p2["items"][0]["prompt"] == "Italy"

        # Create manual snapshot backup
        raw_bk = execute_tool(
            "quiz_backup_deck",
            {"reason": "before_tune"},
            db=db,
            module_type="quiz",
            workspace_id=deck_id,
            ws_root=deck_dir,
        )
        bk = json.loads(raw_bk)
        assert bk["ok"] is True
        assert bk["deck_id"] == deck_id
        assert bk["backup"]["reason"] == "before_tune"
        assert (deck_dir / bk["backup"]["relative_path"]).is_file()

        # Subsequent quiz_get_current_deck lists the backup
        after = json.loads(
            execute_tool(
                "quiz_get_current_deck",
                {"include_items": False},
                db=db,
                module_type="quiz",
                workspace_id=deck_id,
                ws_root=deck_dir,
            )
        )
        assert after["items"] == []
        assert after["total_items"] == 3
        assert len(after["backups"]) == 1
        assert after["backups"][0]["filename"] == bk["backup"]["filename"]
    finally:
        reset_db_singleton(None)


def test_quiz_edit_deck_validation_and_rejection_leave_zero_changes() -> None:
    db, _tmp = _fresh_db("quiz_agent_edit_reject")
    try:
        deck_id, deck_dir, items = _seed_deck(db)

        mock_approve = AsyncMock(return_value=False)
        with patch.object(agent_harness, "request_tool_approval", mock_approve):
            # Invalid arguments should fail BEFORE requesting approval
            bad1 = json.loads(
                execute_tool(
                    "quiz_edit_deck",
                    {"summary": "", "deck_patch": {"title": "New"}},
                    db=db,
                    module_type="quiz",
                    workspace_id=deck_id,
                    ws_root=deck_dir,
                    session_id="ses-1",
                )
            )
            assert bad1["ok"] is False
            assert mock_approve.await_count == 0

            bad2 = json.loads(
                execute_tool(
                    "quiz_edit_deck",
                    {"summary": "Bad item", "items_upsert": [{"id": "item-nonexistent", "prompt": "X"}]},
                    db=db,
                    module_type="quiz",
                    workspace_id=deck_id,
                    ws_root=deck_dir,
                    session_id="ses-1",
                )
            )
            assert bad2["ok"] is False
            assert bad2["error"] == "ITEM_NOT_FOUND"
            assert mock_approve.await_count == 0

            # Valid edit but user rejects approval -> zero writes & zero backups
            denied = json.loads(
                execute_tool(
                    "quiz_edit_deck",
                    {
                        "summary": "Rename deck and update France",
                        "deck_patch": {"title": "Should Not Apply"},
                        "items_upsert": [{"id": items[0]["id"], "answer_canonical": "Lyon"}],
                    },
                    db=db,
                    module_type="quiz",
                    workspace_id=deck_id,
                    ws_root=deck_dir,
                    session_id="ses-1",
                )
            )
            assert denied["ok"] is False
            assert denied["rejected"] is True
            assert mock_approve.await_count == 1

        # Verify zero mutations occurred
        deck = get_deck(db, deck_id)
        assert deck is not None and deck["title"] == "European Capitals"
        cur_items = list_deck_items(db, deck_id)
        assert len(cur_items) == 3
        assert cur_items[0]["answer_canonical"] == "Paris"
        assert list_deck_backups(db, deck_id) == []
    finally:
        reset_db_singleton(None)


def test_quiz_edit_deck_approved_auto_backup_partial_payload_and_fsrs_preserved() -> None:
    db, _tmp = _fresh_db("quiz_agent_edit_approve")
    try:
        deck_id, deck_dir, items = _seed_deck(db)
        france_id = items[0]["id"]
        italy_id = items[2]["id"]

        # Enroll and review France so it has an active FSRS-5 review_card
        enqueue_review_items(db, deck_id, item_ids=[france_id])
        rev_res = rate_review_item(db, france_id, rating=3)
        card_before = rev_res["review_card"]
        assert card_before["reps"] == 1
        assert card_before["stability"] > 0

        mock_approve = AsyncMock(return_value=True)
        with patch.object(agent_harness, "request_tool_approval", mock_approve):
            res = json.loads(
                execute_tool(
                    "quiz_edit_deck",
                    {
                        "summary": "补充法语维度、新增西班牙并移除意大利",
                        "deck_patch": {
                            "title": "European Capitals (Bilingual)",
                            "meta": {
                                "dimensions": [
                                    {"key": "en", "label": "English"},
                                    {"key": "zh", "label": "中文首都"},
                                ]
                            },
                        },
                        "items_upsert": [
                            {
                                "id": france_id,
                                "payload": {
                                    "answer_dimensions": {
                                        "zh": {"answer": "巴黎", "label": "中文首都"}
                                    }
                                },
                            },
                            {
                                "section_name": "Southern Europe",
                                "section_order": 1,
                                "prompt": "Spain",
                                "answer_canonical": "Madrid",
                                "aliases": ["马德里"],
                            },
                        ],
                        "items_delete_ids": [italy_id],
                    },
                    db=db,
                    module_type="quiz",
                    workspace_id=deck_id,
                    ws_root=deck_dir,
                    session_id="ses-edit",
                )
            )

        assert res["ok"] is True
        assert res["workspace_mutated"] is True
        assert res["deck_id"] == deck_id
        assert res["updated_count"] == 1
        assert res["inserted_count"] == 1
        assert res["deleted_count"] == 1
        assert res["backup"]["reason"] == "pre_agent_edit"
        assert (deck_dir / res["backup"]["relative_path"]).is_file()

        # Verify approval card metadata passed to request_tool_approval
        call_kwargs = mock_approve.await_args.kwargs
        assert call_kwargs["session_id"] == "ses-edit"
        assert call_kwargs["tool_name"] == "quiz_edit_deck"
        assert call_kwargs["title"] == "确认编辑当前 Quiz"
        assert call_kwargs["details"]["updated_count"] == 1
        assert call_kwargs["details"]["inserted_count"] == 1
        assert call_kwargs["details"]["deleted_count"] == 1

        # Verify deck metadata and deck.json updated while preserving existing meta keys
        deck = get_deck(db, deck_id)
        assert deck is not None
        assert deck["title"] == "European Capitals (Bilingual)"
        assert deck["meta"]["existing_flag"] is True
        assert len(deck["meta"]["dimensions"]) == 2
        manifest = read_deck_manifest(deck_dir)
        assert manifest is not None and manifest["title"] == "European Capitals (Bilingual)"

        # Verify France kept its item_id, merged payload (item_key + en + zh), AND preserved FSRS review_card!
        after_items = {it["id"]: it for it in list_deck_items(db, deck_id)}
        assert len(after_items) == 3
        assert italy_id not in after_items
        fr = after_items[france_id]
        assert fr["payload"]["item_key"] == "fr"
        assert fr["payload"]["answer_dimensions"]["en"]["answer"] == "Paris"
        assert fr["payload"]["answer_dimensions"]["zh"]["answer"] == "巴黎"
        assert fr["review_card"] is not None
        assert fr["review_card"]["reps"] == card_before["reps"]
        assert fr["review_card"]["stability"] == card_before["stability"]
        assert fr["review_card"]["due_at"] == card_before["due_at"]
    finally:
        reset_db_singleton(None)


def test_quiz_restore_backup_approval_and_rollback() -> None:
    db, _tmp = _fresh_db("quiz_agent_restore")
    try:
        deck_id, deck_dir, items = _seed_deck(db)
        france_id = items[0]["id"]
        enqueue_review_items(db, deck_id, item_ids=[france_id])
        rev_res = rate_review_item(db, france_id, rating=4)
        card_before = rev_res["review_card"]

        # Edit once (auto-creates pre_agent_edit backup)
        with patch.object(agent_harness, "request_tool_approval", AsyncMock(return_value=True)):
            edit_res = json.loads(
                execute_tool(
                    "quiz_edit_deck",
                    {
                        "summary": "Mutate title and France answer",
                        "deck_patch": {"title": "Mutated Title"},
                        "items_upsert": [{"id": france_id, "answer_canonical": "Marseille"}],
                    },
                    db=db,
                    module_type="quiz",
                    workspace_id=deck_id,
                    ws_root=deck_dir,
                    session_id="ses-r",
                )
            )
        backup_filename = edit_res["backup"]["filename"]

        # Missing backup fails before approval
        mock_reject = AsyncMock(return_value=False)
        with patch.object(agent_harness, "request_tool_approval", mock_reject):
            missing = json.loads(
                execute_tool(
                    "quiz_restore_backup",
                    {"backup_filename": "does_not_exist.json"},
                    db=db,
                    module_type="quiz",
                    workspace_id=deck_id,
                    ws_root=deck_dir,
                    session_id="ses-r",
                )
            )
            assert missing["ok"] is False
            assert mock_reject.await_count == 0

            # Denied restore leaves mutated state intact
            denied = json.loads(
                execute_tool(
                    "quiz_restore_backup",
                    {"backup_filename": backup_filename},
                    db=db,
                    module_type="quiz",
                    workspace_id=deck_id,
                    ws_root=deck_dir,
                    session_id="ses-r",
                )
            )
            assert denied["ok"] is False
            assert denied["rejected"] is True
            assert mock_reject.await_count == 1
            assert get_deck(db, deck_id)["title"] == "Mutated Title"

        # Approved restore rolls back to original state and preserves FSRS card
        with patch.object(agent_harness, "request_tool_approval", AsyncMock(return_value=True)):
            restored = json.loads(
                execute_tool(
                    "quiz_restore_backup",
                    {"backup_filename": backup_filename, "summary": "回滚到编辑前快照"},
                    db=db,
                    module_type="quiz",
                    workspace_id=deck_id,
                    ws_root=deck_dir,
                    session_id="ses-r",
                )
            )
        assert restored["ok"] is True
        assert restored["workspace_mutated"] is True
        assert restored["restored"] is True
        assert restored["pre_restore_backup"]["reason"] == "pre_restore"

        deck_after = get_deck(db, deck_id)
        assert deck_after is not None and deck_after["title"] == "European Capitals"
        items_after = {it["id"]: it for it in list_deck_items(db, deck_id)}
        assert items_after[france_id]["answer_canonical"] == "Paris"
        assert items_after[france_id]["review_card"]["stability"] == card_before["stability"]
    finally:
        reset_db_singleton(None)


def test_end_to_end_agent_run_manager_approval_and_workspace_mutated_sse() -> None:
    """Verify full agent_run_manager -> asyncio.to_thread -> execute_tool -> approval -> workspace_mutated SSE flow."""
    db, _tmp = _fresh_db("quiz_agent_e2e_sse")
    try:
        deck_id, _deck_dir, items = _seed_deck(db)
        prof = db.create_llm_profile(
            {
                "name": "Mock",
                "base_url": "https://example.com/v1",
                "api_key": "sk-mock123456",
                "model": "mock-model",
            }
        )
        ses = db.create_chat_session("quiz", deck_id, title="Quiz Edit Session", model_profile_id=prof["id"])

        async def _scenario() -> None:
            call_count = {"n": 0}

            async def fake_create(**_kwargs):
                call_count["n"] += 1
                step = call_count["n"]

                async def _gen():
                    if step == 1:
                        args_json = json.dumps(
                            {
                                "summary": "把法国首都别名补充完整",
                                "items_upsert": [
                                    {"id": items[0]["id"], "aliases": ["巴黎", "Paris FR"]}
                                ],
                            },
                            ensure_ascii=False,
                        )
                        yield SimpleNamespace(
                            choices=[
                                SimpleNamespace(
                                    delta=SimpleNamespace(
                                        content="",
                                        reasoning_content="",
                                        tool_calls=[
                                            SimpleNamespace(
                                                index=0,
                                                id="tc-quiz-edit-1",
                                                function=SimpleNamespace(
                                                    name="quiz_edit_deck",
                                                    arguments=args_json,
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
                                    delta=SimpleNamespace(
                                        content="已完成编辑并自动备份。",
                                        reasoning_content="",
                                        tool_calls=None,
                                    ),
                                    finish_reason="stop",
                                )
                            ]
                        )

                return _gen()

            with patch.object(
                agent_harness,
                "AsyncOpenAI",
                return_value=SimpleNamespace(
                    chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))
                ),
            ):
                # Another session is already running on the same deck; the approval card must
                # still go to the session that requested the edit.
                other_run = AgentRunState(
                    run_id="run-other",
                    session_id="ses-other",
                    module_type="quiz",
                    workspace_id=deck_id,
                    workspace_title="",
                    session_title="",
                )
                agent_run_manager._runs[other_run.session_id] = other_run

                run = agent_run_manager.start_run(
                    db=db,
                    session_id=ses["id"],
                    user_message="帮我给法国这道题加个别名",
                    model_profile_id=prof["id"],
                )

                # Wait until the worker-thread tool call pauses on waiting_approval
                approval_id = ""
                for _ in range(100):
                    await asyncio.sleep(0.02)
                    if run.status == "waiting_approval" and run.pending_approval:
                        approval_id = run.pending_approval["approval_id"]
                        assert run.pending_approval["tool_name"] == "quiz_edit_deck"
                        break
                assert approval_id, "Expected run to enter waiting_approval for quiz_edit_deck"

                # User approves the edit
                assert agent_harness.resolve_tool_approval(ses["id"], approval_id, True) is True

                assert run.task is not None
                await asyncio.wait_for(run.task, timeout=5.0)
                assert run.status == "done"

                assert other_run.events == [] and other_run.pending_approval is None

                event_types = [ev.get("type") for ev in run.events]
                assert "tool_approval_required" in event_types
                assert "workspace_mutated" in event_types
                mutated_ev = next(ev for ev in run.events if ev.get("type") == "workspace_mutated")
                assert mutated_ev["module_type"] == "quiz"
                assert mutated_ev["workspace_id"] == deck_id
                assert mutated_ev["tool_name"] == "quiz_edit_deck"

        asyncio.run(_scenario())

        updated_items = {it["id"]: it for it in list_deck_items(db, deck_id)}
        assert updated_items[items[0]["id"]]["aliases"] == ["巴黎", "Paris FR"]
        backups = list_deck_backups(db, deck_id)
        assert len(backups) == 1 and backups[0]["reason"] == "pre_agent_edit"
    finally:
        agent_run_manager.reset_for_tests()
        reset_db_singleton(None)


def test_approval_session_fallback_refuses_to_guess_between_sessions() -> None:
    def _add_run(session_id: str) -> None:
        agent_run_manager._runs[session_id] = AgentRunState(
            run_id=f"run-{session_id}",
            session_id=session_id,
            module_type="quiz",
            workspace_id="deck-1",
            workspace_title="",
            session_title="",
        )

    def _resolve() -> str:
        return _resolve_session_and_loop(
            session_id=None, module_type="quiz", workspace_id="deck-1"
        )[0]

    agent_run_manager.reset_for_tests()
    try:
        assert _resolve() == ""
        _add_run("ses-a")
        assert _resolve() == "ses-a"
        _add_run("ses-b")
        assert _resolve() == ""
    finally:
        agent_run_manager.reset_for_tests()
