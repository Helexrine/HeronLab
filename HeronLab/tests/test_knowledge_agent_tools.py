"""Unit tests for the 16 knowledge graph Agent tools, citations, locked overrides, PLAN_STALE, and engine limits."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core import agent_tool_policy, mapping_store, material_items, review
from backend.core.agent_tools import execute_tool, get_openai_tools
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.module_registry import AgentToolContext
from backend.main import create_app
from backend.modules.knowledge import (
    agent_tools as kg_agent_tools,
    runs as kg_runs,
    store as kg_store,
    updates,
    workspaces as kg_workspaces,
)


@pytest.fixture
def env(tmp_path: Path):
    db = HeronDB(db_path=tmp_path / "heron.db")
    data_root = tmp_path / "data"
    db.set_global_setting("data_root", str(data_root))
    reset_db_singleton(db)
    yield TestClient(create_app(), base_url="http://127.0.0.1"), db, data_root, tmp_path
    reset_db_singleton(None)


def _seed_mapped_card(
    db: HeronDB,
    tmp_path: Path,
    *,
    title: str = "Ammonia",
    book_title: str = "Greenwood",
    items: list[dict] | None = None,
) -> tuple[str, str, str, list[dict]]:
    ws_dir = tmp_path / book_title
    (ws_dir / "parsed").mkdir(parents=True, exist_ok=True)
    (ws_dir / "parsed" / "book_full.md").write_text(
        '<a id="p0513"></a>\n<!-- pdf_page 12 printed_page 513 -->\n\n'
        "## 15.5 Hydrides\n\n"
        "Ammonia boils at 239.7 K.\n\n"
        "Ammonia is a weak base.\n",
        encoding="utf-8",
    )
    ws = db.create_workspace(
        module_type="textbook",
        slug=book_title.lower(),
        title=book_title,
        subject="Chemistry",
        workspace_path=ws_dir,
        output_path=ws_dir / "output",
    )
    section = material_items.read_sections(ws_dir)[0]
    chosen = items or [
        {"id": "it-1", "kind": "fact", "text": "Ammonia boils at 239.7 K.", "page": 513},
        {"id": "it-2", "kind": "fact", "text": "Ammonia is a weak base.", "page": 513},
    ]
    material_items.save(
        ws_dir,
        {
            "key": section["key"],
            "rules": material_items.CHECK_RULES,
            "items": chosen,
            "corrections": [],
        },
    )
    card_id = kg_store.create_card(db, title)
    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": ws["id"],
                "source_id": it["id"],
                "target_type": "kg_entry",
                "target_id": card_id,
                "match_level": "direct",
                "status": "confirmed",
                "evidence": {"unit": section["key"]},
            }
            for it in chosen
        ],
    )
    return card_id, ws["id"], section["key"], chosen


def _make_ctx(
    db: HeronDB,
    ws_root: Path,
    workspace_id: str | None = None,
    turn_state: dict | None = None,
    basis: dict | None = None,
) -> AgentToolContext:
    ws_id = workspace_id or kg_workspaces.DEFAULT_WORKSPACE_ID
    return AgentToolContext(
        db=db,
        workspace_id=ws_id,
        ws_root=ws_root,
        session_id="ses-kg-test",
        truncate=lambda s: s,
        turn_state=turn_state if turn_state is not None else {},
        basis=basis,
    )


def test_tool_registry_specs_and_defaults(env) -> None:
    _, db, _, _ = env
    specs = kg_agent_tools.get_tool_specs()
    schemas = kg_agent_tools.list_tools()
    assert len(specs) == 16
    assert len(schemas) == 16
    assert {s.name for s in specs} == {t["function"]["name"] for t in schemas}

    # Shared file write/edit/run_command default disabled for knowledge
    active_names = {t["function"]["name"] for t in get_openai_tools(module_type="knowledge", db=db)}
    assert "write_file" not in active_names
    assert "edit_file" not in active_names
    assert "run_command" not in active_names
    assert "read_file" in active_names
    assert "materials_list_sources" in active_names
    assert "materials_search_items" in active_names
    assert "materials_read_item" in active_names
    assert {s.name for s in specs} <= active_names

    # Destructive & ask-locked tools cannot downgrade to auto
    for locked in (
        "kg_move_card_workspace",
        "kg_write_card_body",
        "kg_apply_changes",
        "kg_split_card",
        "kg_delete_card",
        "kg_delete_branch",
        "kg_merge_cards",
    ):
        with pytest.raises(ValueError, match="min_policy='ask'"):
            agent_tool_policy.update_module_agent_tool(db, "knowledge", locked, policy="auto")


def test_read_tools_pagination_and_unread_overwrite_blocked(env) -> None:
    _, db, data_root, tmp_path = env
    card_id, _, _, _ = _seed_mapped_card(db, tmp_path, title="Long Card")
    body = "\n\n".join(
        [
            f"Paragraph {i}: " + ("chemistry details " * 12)
            for i in range(1, 5)
        ]
    )
    kg_store.write_text(db, card_id, body, {"items": [], "hand": []}, before={})

    turn_state: dict = {}
    ctx = _make_ctx(db, data_root, turn_state=turn_state)

    # First page reads only a subset of blocks
    res1 = json.loads(
        kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id, "from_block": 1, "max_chars": 300})
    )
    assert res1["ok"] is True
    assert res1["truncated"] is True
    assert res1["total_blocks"] == 4
    assert res1["next_from_block"] is not None

    # Full overwrite rejected because card has unread blocks
    plan = kg_agent_tools.prepare_tool_call(
        ctx, "kg_write_card_body", {"card_id": card_id, "body_md": "Short replacement."}, "ask"
    )
    assert plan is not None and plan.action == "error"
    assert "UNREAD_CARD_OVERWRITE" in plan.error

    # Read remaining pages
    cursor = res1["next_from_block"]
    while cursor is not None:
        nxt = json.loads(
            kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id, "from_block": cursor, "max_chars": 300})
        )
        assert nxt["ok"] is True
        cursor = nxt["next_from_block"]

    # Now full overwrite passes validation and asks approval
    plan2 = kg_agent_tools.prepare_tool_call(
        ctx, "kg_write_card_body", {"card_id": card_id, "body_md": "Clean summary."}, "ask"
    )
    assert plan2 is not None and plan2.action == "approve"
    assert plan2.approval is not None and len(plan2.approval.diffs) == 1

    # Also test search + neighborhood + list_workspaces + list_versions
    ws_res = json.loads(kg_agent_tools.execute_tool(ctx, "kg_list_workspaces", {}))
    assert ws_res["ok"] is True and any(w["is_current"] for w in ws_res["workspaces"])
    search_res = json.loads(kg_agent_tools.execute_tool(ctx, "kg_search_cards", {"query": "Paragraph 2"}))
    assert search_res["ok"] is True and search_res["items"][0]["id"] == card_id
    assert "body_md" not in search_res["items"][0]
    nb_res = json.loads(kg_agent_tools.execute_tool(ctx, "kg_get_card_neighborhood", {"card_id": card_id}))
    assert nb_res["ok"] is True and nb_res["has_body"] is True
    ver_res = json.loads(kg_agent_tools.execute_tool(ctx, "kg_list_card_versions", {"card_id": card_id}))
    assert ver_res["ok"] is True


def test_citations_drop_citations_and_preresolved_marks(env) -> None:
    _, db, data_root, tmp_path = env
    card_id, ws_id, section_key, items = _seed_mapped_card(db, tmp_path, title="NH3")
    turn_state: dict = {}
    ctx = _make_ctx(db, data_root, turn_state=turn_state)

    mats = json.loads(kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": card_id}))
    assert mats["ok"] is True and len(mats["items"]) == 2
    first_key = mats["items"][0]["key"]
    second_key = mats["items"][1]["key"]

    # Unknown citation rejected
    bad_plan = kg_agent_tools.prepare_tool_call(
        ctx, "kg_write_card_body", {"card_id": card_id, "body_md": "Bad ref [#99]."}, "ask"
    )
    assert bad_plan is not None and bad_plan.action == "error"

    # Non-existent explicit #src key rejected
    bad_src = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "body_md": "Fake [G p. 1](#src/fake/1/nope)."},
        "ask",
    )
    assert bad_src is not None and bad_src.action == "error"

    # Valid write citing [#1] and [#2] — resolved at prepare time to canonical #src/...
    plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "body_md": "Boils at 239.7 K [#1].\n\nWeak base [#2]."},
        "ask",
    )
    assert plan is not None and plan.action == "approve"
    assert plan.prepared_args is not None
    assert "[#1]" not in plan.prepared_args["body_md"]
    assert "#src/" in plan.prepared_args["body_md"]

    # Swap order of items in the material file? Even if cached numbers existed, prepared_args
    # already holds canonical keys — re-execute using the prepared plan still cites exact item.
    ctx_exec = _make_ctx(db, data_root, turn_state=turn_state, basis=plan.basis)
    out = json.loads(kg_agent_tools.execute_tool(ctx_exec, "kg_write_card_body", plan.prepared_args))
    assert out["ok"] is True and out["workspace_mutated"] is True
    saved_body = kg_store.get_card_body(db, card_id) or ""
    assert "it-1" in saved_body and "it-2" in saved_body

    # Read all blocks so full overwrite is allowed
    kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id})

    # Dropping citation without drop_citations rejected
    drop_fail = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "body_md": "Only boilers [#1].\n\nNo base note."},
        "ask",
    )
    assert drop_fail is not None and drop_fail.action == "error"

    # Dropping citation WITH explicit drop_citations allowed and warned
    drop_ok = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {
            "card_id": card_id,
            "body_md": "Only boilers [#1].\n\nNo base note.",
            "drop_citations": [second_key],
        },
        "ask",
    )
    assert drop_ok is not None and drop_ok.action == "approve"
    assert any(second_key in w for w in drop_ok.approval.warnings)
    assert first_key in drop_ok.prepared_args["body_md"] or "it-1" in drop_ok.prepared_args["body_md"]


def test_locked_block_override_stays_locked_and_new_blocks_stay_unlocked(env) -> None:
    _, db, data_root, _ = env
    card_id = kg_store.create_card(db, "Locked Card")
    kg_store.write_text(
        db,
        card_id,
        "User handwritten note.\n\nAI generated note.",
        {"items": [], "hand": ["User handwritten note."]},
        before={},
    )
    ctx = _make_ctx(db, data_root)
    kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id})

    plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {
            "card_id": card_id,
            "edits": [
                {"replace": 1, "markdown": "Refined handwritten note."},
                {"after": 2, "markdown": "Brand new AI paragraph."},
            ],
        },
        "ask",
    )
    assert plan is not None and plan.action == "approve"
    assert plan.approval is not None and plan.approval.risk_level == "locked_override"
    assert any("锁定" in w for w in plan.approval.warnings)

    ctx_exec = _make_ctx(db, data_root, basis=plan.basis)
    out = json.loads(kg_agent_tools.execute_tool(ctx_exec, "kg_write_card_body", plan.prepared_args))
    assert out["ok"] is True

    blocks = updates.split(kg_runs.material_of(db).text(card_id))
    assert blocks[0].locked is True and "Refined handwritten note." in blocks[0].markdown
    assert blocks[2].locked is False and "Brand new AI paragraph." in blocks[2].markdown
    assert len(kg_store.list_versions(db, card_id)) >= 1


def test_plan_stale_on_concurrent_edit_for_ask_and_auto(env) -> None:
    _, db, data_root, _ = env
    card_id = kg_store.create_card(db, "Stale Target")
    kg_store.write_text(db, card_id, "Original text.", {"items": [], "hand": []}, before={})
    ctx = _make_ctx(db, data_root)
    kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id})

    # 1. ask tool (kg_write_card_body)
    plan = kg_agent_tools.prepare_tool_call(
        ctx, "kg_write_card_body", {"card_id": card_id, "body_md": "AI update."}, "ask"
    )
    assert plan is not None and plan.action == "approve"
    # Concurrent human edit
    kg_store.save_card_body(db, card_id, "Human concurrent edit.")
    ctx_exec = _make_ctx(db, data_root, basis=plan.basis)
    res = json.loads(kg_agent_tools.execute_tool(ctx_exec, "kg_write_card_body", plan.prepared_args))
    assert res["ok"] is False and res["error"] == "PLAN_STALE" and res["workspace_mutated"] is False
    assert kg_store.get_card_body(db, card_id) == "Human concurrent edit."

    # 2. auto tool (kg_update_card_meta)
    meta_plan = kg_agent_tools.prepare_tool_call(
        ctx, "kg_update_card_meta", {"card_id": card_id, "title": "Renamed By AI"}, "auto"
    )
    assert meta_plan is not None and meta_plan.action == "run"
    kg_store.rename_card(db, card_id, "Renamed By User", [])
    ctx_meta = _make_ctx(db, data_root, basis=meta_plan.basis)
    res_meta = json.loads(kg_agent_tools.execute_tool(ctx_meta, "kg_update_card_meta", meta_plan.prepared_args))
    assert res_meta["ok"] is False and res_meta["error"] == "PLAN_STALE"
    assert kg_store.get_card(db, card_id)["title"] == "Renamed By User"


def test_kg_split_card_and_destructive_undo_wording(env) -> None:
    _, db, data_root, tmp_path = env
    parent_id, _, _, _ = _seed_mapped_card(db, tmp_path, title="Big Topic")
    kg_store.write_text(
        db,
        parent_id,
        "Intro paragraph.\n\nBoiling point 239.7 K.\n\nBasicity note.",
        {"items": [], "hand": ["Intro paragraph."]},
        before={},
    )
    ctx = _make_ctx(db, data_root)
    kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": parent_id})

    # Split card
    split_plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_split_card",
        {
            "card_id": parent_id,
            "parent_summary": "Intro paragraph.",
            "parent_items": [],
            "children": [
                {"title": "NH3 Boiling", "body": "Boiling point 239.7 K. [#1]", "items": [1]},
                {"title": "NH3 Basicity", "body": "Basicity note. [#2]", "items": [2]},
            ],
            "branch_title": "Details",
        },
        "ask",
    )
    assert split_plan is not None and split_plan.action == "approve"
    split_res = json.loads(
        kg_agent_tools.execute_tool(
            _make_ctx(db, data_root, basis=split_plan.basis), "kg_split_card", split_plan.prepared_args
        )
    )
    assert split_res["ok"] is True and len(split_res["children"]) == 2
    child_a, child_b = split_res["children"][0]["id"], split_res["children"][1]["id"]
    assert "#src/" in (kg_store.get_card_body(db, child_a) or "")

    # Delete branch — non-undo wording
    br_id = kg_store.create_branch(db, parent_id, "Temp Branch", "related")
    db_plan = kg_agent_tools.prepare_tool_call(ctx, "kg_delete_branch", {"branch_id": br_id}, "ask")
    assert db_plan is not None and db_plan.approval.risk_level == "destructive"
    assert "不能撤销" in db_plan.approval.summary

    # Merge cards — non-undo wording + keep_sources saves both old texts in versions
    mg_plan = kg_agent_tools.prepare_tool_call(
        ctx, "kg_merge_cards", {"source_id": child_b, "target_id": child_a}, "ask"
    )
    assert mg_plan is not None and mg_plan.approval.risk_level == "destructive"
    assert "不能撤销" in mg_plan.approval.summary
    mg_res = json.loads(
        kg_agent_tools.execute_tool(
            _make_ctx(db, data_root, basis=mg_plan.basis), "kg_merge_cards", mg_plan.prepared_args
        )
    )
    assert mg_res["ok"] is True
    versions = kg_store.list_versions(db, child_a)
    assert any("Basicity note." in v["body"] for v in versions)
    assert any("Boiling point" in v["body"] for v in versions)

    # Delete card — undo wording + undo_actions + restore works
    del_plan = kg_agent_tools.prepare_tool_call(ctx, "kg_delete_card", {"card_id": child_a}, "ask")
    assert del_plan is not None and del_plan.approval.risk_level == "destructive"
    assert "重启应用前可以撤销" in del_plan.approval.summary
    del_res = json.loads(
        kg_agent_tools.execute_tool(
            _make_ctx(db, data_root, basis=del_plan.basis), "kg_delete_card", del_plan.prepared_args
        )
    )
    assert del_res["ok"] is True and del_res["undo_token"]
    assert del_res["undo_actions"][0]["endpoint"] == "/api/knowledge/cards/restore"
    assert kg_store.get_card(db, child_a) is None
    kg_store.restore_card(db, del_res["undo_token"])
    assert kg_store.get_card(db, child_a) is not None


def test_format_ui_context_cap_and_no_id_truncation(env) -> None:
    _, db, data_root, _ = env
    ws = kg_workspaces.create_workspace(db, "Organic Chemistry Extended Workspace Name")
    center_id = kg_store.create_card(db, "A Very Long Center Card Title For Testing Context Truncation", workspace_id=ws["id"])
    for idx in range(6):
        kg_store.create_branch(db, center_id, f"Branch Name Number {idx + 1}", "child")
    open_ids = [
        kg_store.create_card(db, f"Open Card Title Extra Long Text {i}", workspace_id=ws["id"])
        for i in range(6)
    ]
    ctx = _make_ctx(db, data_root, workspace_id=ws["id"])
    text = kg_agent_tools.format_ui_context(
        ctx,
        {"view": "map", "center_card_id": center_id, "open_card_ids": open_ids},
    )
    assert len(text) <= 300
    assert center_id in text
    assert "另有" in text


def test_knowledge_sessions_accept_claude_code_and_body_conflict_409(env) -> None:
    client, db, _, _ = env
    ws_id = kg_workspaces.DEFAULT_WORKSPACE_ID

    # Accept claude_code on create
    r_cc = client.post(
        "/api/agent/sessions",
        json={"module_type": "knowledge", "workspace_id": ws_id, "engine_id": "claude_code"},
    )
    assert r_cc.status_code == 200
    assert r_cc.json()["engine_id"] == "claude_code"

    # Allow api on create and switching to claude_code on PATCH before any messages
    r_ok = client.post(
        "/api/agent/sessions",
        json={"module_type": "knowledge", "workspace_id": ws_id, "engine_id": "api"},
    )
    assert r_ok.status_code == 200
    sid = r_ok.json()["id"]
    r_patch = client.patch(f"/api/agent/sessions/{sid}", json={"engine_id": "claude_code"})
    assert r_patch.status_code == 200
    assert r_patch.json()["engine_id"] == "claude_code"

    # PUT /cards/{card_id}/body expected_body conflict returns 409 BODY_CONFLICT
    card_id = kg_store.create_card(db, "Conflict Card")
    kg_store.save_card_body(db, card_id, "Server version")
    r_conflict = client.put(
        f"/api/knowledge/cards/{card_id}/body",
        json={"body": "Client draft", "expected_body": "Stale version"},
    )
    assert r_conflict.status_code == 409
    assert r_conflict.json()["detail"] == "BODY_CONFLICT"
    assert kg_store.get_card_body(db, card_id) == "Server version"

    r_save = client.put(
        f"/api/knowledge/cards/{card_id}/body",
        json={"body": "Clean save", "expected_body": "Server version"},
    )
    assert r_save.status_code == 200
    assert kg_store.get_card_body(db, card_id) == "Clean save"
