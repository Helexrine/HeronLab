"""Unit tests for the 17 knowledge graph Agent tools, citations, locked overrides, PLAN_STALE, and engine limits."""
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
    kg_agent_tools.clear_session_tracking()
    db = HeronDB(db_path=tmp_path / "heron.db")
    data_root = tmp_path / "data"
    db.set_global_setting("data_root", str(data_root))
    reset_db_singleton(db)
    yield TestClient(create_app(), base_url="http://127.0.0.1"), db, data_root, tmp_path
    kg_agent_tools.clear_session_tracking()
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
    assert len(specs) == 17
    assert len(schemas) == 17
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
        "kg_transfer_materials",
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
    rev1 = res1["rev"]
    plan = kg_agent_tools.prepare_tool_call(
        ctx, "kg_write_card_body", {"card_id": card_id, "rev": rev1, "body_md": "Short replacement."}, "ask"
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
        ctx, "kg_write_card_body", {"card_id": card_id, "rev": rev1, "body_md": "Clean summary."}, "ask"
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
    read_after = json.loads(kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id}))
    rev_after = read_after["rev"]

    # Dropping citation without drop_citations rejected
    drop_fail = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": rev_after, "body_md": "Only boilers [#1].\n\nNo base note."},
        "ask",
    )
    assert drop_fail is not None and drop_fail.action == "error"

    # Dropping citation WITH explicit drop_citations allowed and warned
    drop_ok = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {
            "card_id": card_id,
            "rev": rev_after,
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
    read_res = json.loads(kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id}))

    plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {
            "card_id": card_id,
            "rev": read_res["rev"],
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
    read_res = json.loads(kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id}))

    # 1. ask tool (kg_write_card_body)
    plan = kg_agent_tools.prepare_tool_call(
        ctx, "kg_write_card_body", {"card_id": card_id, "rev": read_res["rev"], "body_md": "AI update."}, "ask"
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
    kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": parent_id})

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


def test_whitespace_only_bodies_and_store_snapshot_helpers(env) -> None:
    from backend.modules.knowledge import branch_review

    _, db, data_root, _ = env
    ws_card = kg_store.create_card(db, "Whitespace Only")
    kg_store.save_card_body(db, ws_card, " \t\r\n ")
    real_card = kg_store.create_card(db, "Real Body")
    kg_store.write_text(db, real_card, "Real paragraph.", {"items": [], "hand": []}, before={})
    br_id = kg_store.create_branch(db, real_card, "Sub", "child")
    kg_store.place_card(db, real_card, card_id=ws_card, branch_id=br_id)

    graph = kg_store.get_graph(db)
    by_id = {c["id"]: c for c in graph["cards"]}
    assert by_id[ws_card]["has_body"] is False
    assert by_id[real_card]["has_body"] is True
    assert ws_card not in kg_store.list_bodies(db)
    assert real_card in kg_store.list_bodies(db)
    described = kg_store.describe_for_review(db, [ws_card, real_card])
    assert ws_card not in described and real_card in described
    br_res = branch_review.add(db, br_id)
    assert ws_card not in br_res["added"] and br_res["without_text"] == 1

    # get_version and list_card_snapshots
    kg_store.write_text(db, real_card, "Second body.", {"items": [], "hand": []}, before={})
    versions = kg_store.list_versions(db, real_card)
    assert versions
    ver = kg_store.get_version(db, real_card, versions[0]["id"])
    assert ver is not None and ver["body"] == "Real paragraph."
    assert kg_store.get_version(db, ws_card, versions[0]["id"]) is None
    snaps = kg_store.list_card_snapshots(db, [real_card, ws_card, "missing-id", real_card])
    assert set(snaps.keys()) == {real_card, ws_card}


def test_read_card_hard_budget_char_offset_continuity_and_mid_rev_change(env) -> None:
    _, db, data_root, _ = env
    card_id = kg_store.create_card(db, "Giant Block")
    giant_block = "X" * 20_000
    kg_store.write_text(db, card_id, f"{giant_block}\n\nTail block.", {"items": [], "hand": []}, before={})
    ctx = _make_ctx(db, data_root, turn_state={})

    # char_offset without from_block rejected
    bad_no_from = json.loads(
        kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id, "char_offset": 100})
    )
    assert bad_no_from["ok"] is False and bad_no_from["error"] == "VALIDATION_ERROR"

    # Negative / out-of-bounds char_offset rejected
    bad_oob = json.loads(
        kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id, "from_block": 1, "char_offset": 99999})
    )
    assert bad_oob["ok"] is False and bad_oob["error"] == "VALIDATION_ERROR"

    # First chunk fits SAFE_TOOL_JSON_CHARS and has no formatted_text
    raw1 = kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id, "from_block": 1})
    assert len(raw1) <= kg_agent_tools.SAFE_TOOL_JSON_CHARS
    p1 = json.loads(raw1)
    assert "formatted_text" not in p1
    assert p1["block_truncated"] is True and p1["truncated"] is True
    assert p1["next_from_block"] == 1 and p1["next_char_offset"] > 0
    rev = p1["rev"]

    # Skipping straight to the end does NOT mark block 1 read
    p_skip = json.loads(
        kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id, "from_block": 1, "char_offset": 19_900})
    )
    assert p_skip["ok"] is True
    reject_skip = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": rev, "edits": [{"replace": 1, "markdown": "Replaced."}]},
        "ask",
    )
    assert reject_skip is not None and reject_skip.action == "error"
    err_skip = json.loads(reject_skip.error)
    assert err_skip["error"] == "UNREAD_CARD_OVERWRITE" and 1 in err_skip["missing_blocks"]

    # Contiguous read from next_char_offset finishes block 1 and marks it read
    offset = p1["next_char_offset"]
    while offset is not None:
        raw_n = kg_agent_tools.execute_tool(
            ctx, "kg_read_card", {"card_id": card_id, "from_block": 1, "char_offset": offset}
        )
        assert len(raw_n) <= kg_agent_tools.SAFE_TOOL_JSON_CHARS
        pn = json.loads(raw_n)
        offset = pn.get("next_char_offset")
    ok_edit = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": rev, "edits": [{"replace": 1, "markdown": "Short block."}]},
        "ask",
    )
    assert ok_edit is not None and ok_edit.action == "approve"

    # Mid-pagination rev change clears read set and returns rev_changed + notice
    kg_store.save_card_body(db, card_id, "Changed block 1.\n\nChanged block 2.")
    p_mid = json.loads(
        kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id, "from_block": 2})
    )
    assert p_mid["rev_changed"] is True
    assert p_mid["notice"]
    assert p_mid["rev"] != rev


def test_read_historical_merged_version_preserves_separator_and_locks(env) -> None:
    _, db, data_root, tmp_path = env
    card_a, ws_id, _, _ = _seed_mapped_card(db, tmp_path, title="MergeHistA", book_title="BookA")
    card_b = kg_store.create_card(db, "MergeHistB")
    legacy_link = f"[A p. 513](#src/{ws_id}/513)"
    marked_link = f"[A p. 513](#src/{ws_id}/513/it-1)"
    kg_store.write_text(
        db,
        card_a,
        f"Handwritten locked A. {legacy_link}",
        {"items": [], "hand": [f"Handwritten locked A. {legacy_link}"], "marked": f"Handwritten locked A. {marked_link}"},
        before={},
    )
    kg_store.write_text(db, card_b, "Body B paragraph.", {"items": [], "hand": []}, before={})
    kg_store.merge_cards(db, card_b, card_a)
    merged_body = kg_store.get_card_body(db, card_a) or ""
    assert "\n\n---\n\n" in merged_body
    live_blocks = updates.split(kg_runs.material_of(db).text(card_a))
    assert len(live_blocks) == 3

    # Mutate current body so the merged version appears in kg_list_card_versions
    kg_store.write_text(db, card_a, "Latest rewritten body.", {"items": [], "hand": []}, before={})
    ctx = _make_ctx(db, data_root, turn_state={})
    cur_read = json.loads(kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_a}))
    cur_rev = cur_read["rev"]

    ver_list = json.loads(kg_agent_tools.execute_tool(ctx, "kg_list_card_versions", {"card_id": card_a}))
    assert ver_list["ok"] is True and ver_list["total_versions"] >= 1
    merged_ver_meta = next(v for v in ver_list["versions"] if v["kind"] == "merged")
    assert merged_ver_meta["block_count"] == 3  # block A, '---', block B
    assert merged_ver_meta["locked_block_count"] == sum(1 for b in live_blocks if b.locked and b.markdown.strip())
    assert merged_ver_meta["char_count"] == len(merged_body)

    # Read historical merged version: preserves '---', patches legacy link id from marked, keeps lock, omits rev
    raw_hist = kg_agent_tools.execute_tool(
        ctx, "kg_read_card", {"card_id": card_a, "version_id": merged_ver_meta["version_id"]}
    )
    assert len(raw_hist) <= kg_agent_tools.SAFE_TOOL_JSON_CHARS
    hist = json.loads(raw_hist)
    assert hist["is_historical_version"] is True
    assert "rev" not in hist
    assert hist["total_blocks"] == 3
    assert [b["markdown"] for b in hist["blocks"]][1] == "---"
    assert [b["locked"] for b in hist["blocks"]] == [b.locked for b in live_blocks]
    assert hist["blocks"][0]["locked"] is True
    assert "[#1]" in hist["blocks"][0]["markdown"] or "it-1" in hist["blocks"][0]["markdown"]
    assert hist["blocks"][2]["locked"] is False
    assert hist["blocks"][2]["markdown"] == "Body B paragraph."

    # Paginate versions list with from_index (before external edit adds another earlier text)
    page2 = json.loads(kg_agent_tools.execute_tool(ctx, "kg_list_card_versions", {"card_id": card_a, "from_index": 2}))
    assert page2["ok"] is True and page2["from_index"] == 2
    assert page2["total_versions"] == ver_list["total_versions"]

    # Reading historical version did not overwrite current snapshot or read set
    kg_store.save_card_body(db, card_a, "External edit after hist read.")
    focus = kg_agent_tools.format_ui_context(ctx, {})
    assert "外部变更" in focus and card_a in focus
    assert cur_rev != ""


def test_materials_pagination_compact_state_and_oversized_item(env) -> None:
    _, db, data_root, tmp_path = env
    many_items = [
        {
            "id": f"it-{i}",
            "kind": "fact",
            "text": f"Line one of item {i}.\n" + ("detailed fact " * 18),
            "page": 100 + i,
        }
        for i in range(1, 106)
    ]
    many_items[0]["text"] = "Huge head.\n" + ("Z" * 15_000)
    card_id, _, _, _ = _seed_mapped_card(db, tmp_path, title="ManyMats", book_title="BigBook", items=many_items)
    ctx = _make_ctx(db, data_root, turn_state={})

    # Oversized first item in full mode is safely truncated inside valid JSON
    raw_full = kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": card_id, "mode": "full"})
    assert len(raw_full) <= kg_agent_tools.SAFE_TOOL_JSON_CHARS
    assert raw_full.index('"counts"') < raw_full.index('"items"')
    full = json.loads(raw_full)
    assert full["total_items"] == 105
    assert full["truncated"] is True and full["next_from_item"] == 2
    assert full["items"][0]["text_truncated"] is True
    assert full["items"][0]["total_text_chars"] == len(many_items[0]["text"])
    assert "materials_read_item" in full["items"][0]["hint"]

    # Compact mode + limit + from_item + state filter
    raw_cmp = kg_agent_tools.execute_tool(
        ctx,
        "kg_get_card_materials",
        {"card_id": card_id, "mode": "compact", "from_item": 10, "limit": 5, "state": "unused"},
    )
    assert len(raw_cmp) <= kg_agent_tools.SAFE_TOOL_JSON_CHARS
    cmp_res = json.loads(raw_cmp)
    assert cmp_res["matched_items"] == 105
    assert cmp_res["from_item"] == 10 and cmp_res["to_item"] == 14
    assert len(cmp_res["items"]) == 5
    assert "preview" in cmp_res["items"][0] and "text" not in cmp_res["items"][0]
    assert len(cmp_res["items"][0]["preview"]) <= 100
    assert cmp_res["truncated"] is True and cmp_res["next_from_item"] == 15

    # Filtering to empty state returns 0 matched items
    none_res = json.loads(
        kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": card_id, "state": "gone"})
    )
    assert none_res["matched_items"] == 0 and none_res["items"] == [] and none_res["truncated"] is False


def test_search_and_neighborhood_hard_budget_and_live_stats(env) -> None:
    _, db, data_root, tmp_path = env
    center_id, _, _, _ = _seed_mapped_card(db, tmp_path, title="HubCard 0", book_title="StatBook")
    kg_store.write_text(db, center_id, "Hub para one.\n\nHub para two.", {"items": [], "hand": []}, before={})

    # Seed 55 matching cards with long aliases & bodies
    child_ids: list[str] = []
    for i in range(1, 56):
        title = (f"HubCard {i:02d} " + ("NeighborhoodLongTitleSegment " * 4)).strip()
        cid = kg_store.create_card(db, title)
        kg_store.rename_card(db, cid, title, [f"HubAliasLongNameValue_{i}_" + ("A" * 160)])
        kg_store.write_text(
            db,
            cid,
            f"Paragraph alpha about HubCard {i} " + ("detail " * 25) + f"\n\nSecond paragraph {i}.",
            {"items": [], "hand": []},
            before={},
        )
        child_ids.append(cid)

    br1 = kg_store.create_branch(db, center_id, "ChildrenOne", "child")
    br2 = kg_store.create_branch(db, center_id, "RelatedOne", "related")
    for cid in child_ids[:30]:
        kg_store.place_card(db, center_id, card_id=cid, branch_id=br1)
    for cid in child_ids[30:50]:
        kg_store.place_card(db, center_id, card_id=cid, branch_id=br2)
    for cid in child_ids[50:55]:
        pbr = kg_store.create_branch(db, cid, "BackLink", "related")
        kg_store.place_card(db, cid, card_id=center_id, branch_id=pbr)

    ctx = _make_ctx(db, data_root, turn_state={})

    # Search 50 results must stay strictly <= 11_200 and carry live stats
    raw_search = kg_agent_tools.execute_tool(ctx, "kg_search_cards", {"query": "HubCard", "limit": 50})
    assert len(raw_search) <= kg_agent_tools.SAFE_TOOL_JSON_CHARS
    sr = json.loads(raw_search)
    assert sr["ok"] is True and sr["truncated"] is True and sr["budget_truncated"] is True
    assert sr["returned_count"] == len(sr["items"]) < 50
    first_item = sr["items"][0]
    assert "block_count" in first_item and "material_count" in first_item and "updated_at" in first_item

    # Neighborhood with 55 neighbors must stay strictly <= 11_200 with omitted counters
    raw_nb = kg_agent_tools.execute_tool(ctx, "kg_get_card_neighborhood", {"card_id": center_id})
    assert len(raw_nb) <= kg_agent_tools.SAFE_TOOL_JSON_CHARS
    nb = json.loads(raw_nb)
    assert nb["ok"] is True and nb["truncated"] is True
    assert nb["block_count"] == 2 and nb["material_count"] == 2 and nb["updated_at"]
    assert (nb["omitted_branch_cards"] + nb["omitted_incoming_related"] + nb["omitted_branches"]) > 0


def test_write_receipt_block_number_map_and_whole_body_post_write_check(env) -> None:
    _, db, data_root, tmp_path = env
    card_id, _, _, _ = _seed_mapped_card(db, tmp_path, title="ReceiptCard", book_title="RecBook")
    kg_store.write_text(
        db,
        card_id,
        "First locked.\n\nSecond normal.\n\nThird normal.",
        {"items": [], "hand": ["First locked."]},
        before={},
    )
    ctx = _make_ctx(db, data_root, turn_state={})
    kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": card_id})
    r0 = json.loads(kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id}))
    old_rev = r0["rev"]

    # Insert two paragraphs after block 1 -> blocks 2 and 3 shift by +2
    plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {
            "card_id": card_id,
            "rev": old_rev,
            "edits": [{"after": 1, "markdown": "Inserted A [#1].\n\nInserted B [#2]."}],
        },
        "ask",
    )
    assert plan is not None and plan.action == "approve"
    out = json.loads(
        kg_agent_tools.execute_tool(
            _make_ctx(db, data_root, turn_state=ctx.turn_state, basis=plan.basis),
            "kg_write_card_body",
            plan.prepared_args,
        )
    )
    assert out["ok"] is True and out["rev"] != old_rev
    assert out["total_blocks"] == 5 and out["locked_blocks"] == [1]
    assert out["version_saved"] is True
    assert out["resolved_citation_count"] == 2
    assert out["block_number_map"] == [{"old_n": 2, "new_n": 4}, {"old_n": 3, "new_n": 5}]

    # Old rev rejected immediately
    stale = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": old_rev, "edits": [{"replace": 4, "markdown": "Nope."}]},
        "ask",
    )
    assert stale is not None and stale.action == "error"
    assert json.loads(stale.error)["error"] == "STALE_BLOCK_NUMBERS"

    # Replacing one block with two paragraphs preserves block_number_map for shifted blocks and keeps read state
    plan_split = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": out["rev"], "edits": [{"replace": 4, "markdown": "SplitA.\n\nSplitB."}]},
        "ask",
    )
    assert plan_split is not None and plan_split.action == "approve"
    out_split = json.loads(
        kg_agent_tools.execute_tool(
            _make_ctx(db, data_root, turn_state=ctx.turn_state, basis=plan_split.basis),
            "kg_write_card_body",
            plan_split.prepared_args,
        )
    )
    assert out_split["ok"] is True and out_split["total_blocks"] == 6
    assert out_split["block_number_map"] == [{"old_n": 5, "new_n": 6}]
    keep_read = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": out_split["rev"], "edits": [{"replace": 6, "markdown": "Check read."}]},
        "ask",
    )
    assert keep_read is not None and keep_read.action == "approve"

    # Adjustment #7: simulate concurrent external edit with EXACT SAME block count right after commit (edits mode)
    new_rev = out_split["rev"]
    plan2 = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": new_rev, "edits": [{"replace": 4, "markdown": "Updated 4."}]},
        "ask",
    )
    assert plan2 is not None and plan2.action == "approve"
    real_apply = kg_store.apply_batch_changes

    def _race_apply(*a, **kw):
        res = real_apply(*a, **kw)
        # External user edits block 6 simultaneously (same 6 total blocks!)
        cur = kg_store.get_card_body(db, card_id) or ""
        kg_store.save_card_body(db, card_id, cur.replace("Third normal.", "EXTERNAL EDIT SAME COUNT."))
        return res

    from unittest.mock import patch

    with patch.object(kg_store, "apply_batch_changes", side_effect=_race_apply):
        out2 = json.loads(
            kg_agent_tools.execute_tool(
                _make_ctx(db, data_root, turn_state=ctx.turn_state, basis=plan2.basis),
                "kg_write_card_body",
                plan2.prepared_args,
            )
        )
    assert out2["ok"] is True
    # Read set MUST have been cleared despite identical total_blocks (6 == 6)
    after_race = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": out2["rev"], "edits": [{"replace": 6, "markdown": "Blind overwrite."}]},
        "ask",
    )
    assert after_race is not None and after_race.action == "error"
    assert json.loads(after_race.error)["error"] == "UNREAD_CARD_OVERWRITE"
    # And Focus must report the external change next turn
    focus = kg_agent_tools.format_ui_context(ctx, {})
    assert "外部变更" in focus and card_id in focus

    # Same whole-body post-write check applies to body_md mode with identical block count
    r_bm = json.loads(kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id}))
    bm_body = "First locked.\n\nInserted A [#1].\n\nInserted B [#2].\n\nBM 4.\n\nBM 5.\n\nBM 6."
    plan_bm = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": r_bm["rev"], "body_md": bm_body},
        "ask",
    )
    assert plan_bm is not None and plan_bm.action == "approve"

    def _race_apply_bm(*a, **kw):
        res = real_apply(*a, **kw)
        cur = kg_store.get_card_body(db, card_id) or ""
        kg_store.save_card_body(db, card_id, cur.replace("BM 6.", "BM 6 EXTERNAL SAME COUNT."))
        return res

    with patch.object(kg_store, "apply_batch_changes", side_effect=_race_apply_bm):
        out_bm = json.loads(
            kg_agent_tools.execute_tool(
                _make_ctx(db, data_root, turn_state=ctx.turn_state, basis=plan_bm.basis),
                "kg_write_card_body",
                plan_bm.prepared_args,
            )
        )
    assert out_bm["ok"] is True
    after_bm_race = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": out_bm["rev"], "edits": [{"replace": 6, "markdown": "Blind overwrite BM."}]},
        "ask",
    )
    assert after_bm_race is not None and after_bm_race.action == "error"
    assert json.loads(after_bm_race.error)["error"] == "UNREAD_CARD_OVERWRITE"
    focus_bm = kg_agent_tools.format_ui_context(ctx, {})
    assert "外部变更" in focus_bm and card_id in focus_bm


def test_external_change_not_swallowed_by_metadata_reads_and_focus_limits(env) -> None:
    _, db, data_root, tmp_path = env
    card_id, _, _, _ = _seed_mapped_card(db, tmp_path, title="TrackedCard", book_title="TrackBook")
    kg_store.write_text(db, card_id, "Initial body.", {"items": [], "hand": []}, before={})
    br_id = kg_store.create_branch(db, card_id, "TempBr", "related")
    ctx = _make_ctx(db, data_root, turn_state={})

    # 1. Read body -> snapshot initialized
    kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id})
    # Self delete_branch must NOT trigger false external-change warning
    del_br_plan = kg_agent_tools.prepare_tool_call(ctx, "kg_delete_branch", {"branch_id": br_id}, "ask")
    assert del_br_plan is not None and del_br_plan.action == "approve"
    kg_agent_tools.execute_tool(
        _make_ctx(db, data_root, basis=del_br_plan.basis), "kg_delete_branch", del_br_plan.prepared_args
    )
    assert kg_agent_tools.format_ui_context(ctx, {}) == ""

    # 2. External body edit -> neighborhood/materials/versions MUST NOT swallow it!
    kg_store.save_card_body(db, card_id, "Externally changed body.")
    kg_agent_tools.execute_tool(ctx, "kg_get_card_neighborhood", {"card_id": card_id})
    kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": card_id})
    kg_agent_tools.execute_tool(ctx, "kg_list_card_versions", {"card_id": card_id})

    # Empty ui_context still emits [Focus] 外部变更:...
    focus = kg_agent_tools.format_ui_context(ctx, {})
    assert focus.startswith("[Focus] 外部变更:") and card_id in focus
    # Second call after emitting has cleared it
    assert kg_agent_tools.format_ui_context(ctx, {}) == ""

    # 3. Overflow leaves unemitted cards for next turn and never truncates IDs
    extras = []
    for i in range(12):
        cid = kg_store.create_card(db, f"ExtraTrackedLongTitle_{i}")
        kg_store.save_card_body(db, cid, f"Body {i}")
        kg_agent_tools.execute_tool(ctx, "kg_get_card_neighborhood", {"card_id": cid})
        kg_store.save_card_body(db, cid, f"Changed Body {i}")
        extras.append(cid)

    ui = {"center_card_id": card_id, "open_card_ids": [card_id]}
    f1 = kg_agent_tools.format_ui_context(ctx, ui)
    assert len(f1) <= 300 and "外部变更:" in f1 and "另有" in f1
    assert card_id in f1
    # Next turn emits remaining unemitted cards
    f2 = kg_agent_tools.format_ui_context(ctx, {})
    assert len(f2) <= 300 and "外部变更:" in f2


def test_fixed_material_numbers_new_card_citations_and_structured_errors(env) -> None:
    _, db, data_root, tmp_path = env
    card_id, ws_id, section_key, items = _seed_mapped_card(db, tmp_path, title="FixNums", book_title="NumBook")
    kg_store.write_text(db, card_id, "Intro paragraph.", {"items": [], "hand": []}, before={})
    ctx = _make_ctx(db, data_root, turn_state={})

    # Adjustment #6: creating a new card with [#1] returns CITATION_ERROR, not STALE_ITEM_NUMBERS
    new_cite = kg_agent_tools.prepare_tool_call(
        ctx, "kg_create_card", {"title": "BrandNewWithRef", "body_md": "Fact [#1]."}, "auto"
    )
    assert new_cite is not None and new_cite.action == "error"
    err_new = json.loads(new_cite.error)
    assert err_new["error"] == "CITATION_ERROR" and err_new["is_new_card"] is True

    # Missing entity returns structured NOT_FOUND with entity_type/entity_id/hint
    missing = json.loads(kg_agent_tools.execute_tool(ctx, "kg_get_card_neighborhood", {"card_id": "kg-nope"}))
    assert missing["error"] == "NOT_FOUND" and missing["entity_type"] == "card" and missing["entity_id"] == "kg-nope"
    assert missing["hint"]

    # Calling write citing [#1] before reading material numbers returns STALE_ITEM_NUMBERS without mentioning item_keys
    r_init = json.loads(kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id}))
    kg_agent_tools.clear_session_tracking()
    r_after_clear = json.loads(kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_id}))
    # Simulate no material table (e.g. direct call without init)
    with kg_agent_tools._SESSION_TRACK_LOCK:
        kg_agent_tools._SESSION_TRACKED_CARDS["ses-kg-test"].cards[card_id].material_initialized = False
    no_mat = kg_agent_tools.prepare_tool_call(
        ctx, "kg_write_card_body", {"card_id": card_id, "rev": r_after_clear["rev"], "body_md": "Use [#1]."}, "ask"
    )
    assert no_mat is not None and no_mat.action == "error"
    err_no_mat = json.loads(no_mat.error)
    assert err_no_mat["error"] == "STALE_ITEM_NUMBERS"
    assert "item_keys" not in err_no_mat["message"]

    # Initialize numbering, remove it-1, add it-3: [#1] retired forever, it-3 gets #3
    mats1 = json.loads(kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": card_id}))
    assert [m["n"] for m in mats1["items"]] == [1, 2]
    mapping_store.delete_by_source(db, source_workspace_id=ws_id, source_id="it-1", target_type="kg_entry")
    ws_dir = tmp_path / "NumBook"
    material_items.save(
        ws_dir,
        {
            "key": section_key,
            "rules": material_items.CHECK_RULES,
            "items": [
                {"id": "it-2", "kind": "fact", "text": "Ammonia is a weak base.", "page": 513},
                {"id": "it-3", "kind": "fact", "text": "Third fact.", "page": 514},
            ],
            "corrections": [],
        },
    )
    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": ws_id,
                "source_id": "it-3",
                "target_type": "kg_entry",
                "target_id": card_id,
                "match_level": "direct",
                "status": "confirmed",
                "evidence": {"unit": section_key},
            }
        ],
    )
    mats2 = json.loads(kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": card_id}))
    nums_by_id = {m["id"]: m["n"] for m in mats2["items"]}
    assert nums_by_id["it-2"] == 2 and nums_by_id["it-3"] == 3

    retired = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": r_after_clear["rev"], "edits": [{"after": 1, "markdown": "Old [#1]."}]},
        "ask",
    )
    assert retired is not None and retired.action == "error"
    err_ret = json.loads(retired.error)
    assert err_ret["error"] == "STALE_ITEM_NUMBERS"
    assert "item_keys" not in err_ret["message"]

    retired_drop = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_write_card_body",
        {
            "card_id": card_id,
            "rev": r_after_clear["rev"],
            "body_md": "Updated without old ref.",
            "drop_citations": ["1"],
        },
        "ask",
    )
    assert retired_drop is not None and retired_drop.action == "error"
    err_drop = json.loads(retired_drop.error)
    assert err_drop["error"] == "STALE_ITEM_NUMBERS"
    assert "item_keys" not in err_drop["message"]

    retired_split = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_split_card",
        {
            "card_id": card_id,
            "parent_summary": "Overview [#1].",
            "children": [{"title": "RetiredSplitChild", "body": "Child body."}],
        },
        "ask",
    )
    assert retired_split is not None and retired_split.action == "error"
    err_split = json.loads(retired_split.error)
    assert err_split["error"] == "STALE_ITEM_NUMBERS"
    assert "item_keys" not in err_split["message"]

    # Cross-turn edits allowed with fresh turn_state, while full body_md overwrite requires current-turn read
    new_turn_ctx = _make_ctx(db, data_root, turn_state={})
    edit_ok = kg_agent_tools.prepare_tool_call(
        new_turn_ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": r_after_clear["rev"], "edits": [{"after": 1, "markdown": "Cross-turn [#3]."}]},
        "ask",
    )
    assert edit_ok is not None and edit_ok.action == "approve"
    overwrite_fail = kg_agent_tools.prepare_tool_call(
        new_turn_ctx,
        "kg_write_card_body",
        {"card_id": card_id, "rev": r_after_clear["rev"], "body_md": "Full overwrite."},
        "ask",
    )
    assert overwrite_fail is not None and overwrite_fail.action == "error"
    assert json.loads(overwrite_fail.error)["error"] == "UNREAD_CARD_OVERWRITE"


def test_kg_split_card_blocks_matrix_unread_r4_r7_and_budget(env) -> None:
    _, db, data_root, tmp_path = env
    items = [
        {"id": f"sp-{i:03d}", "kind": "fact", "text": f"Split fact {i}.", "page": 513}
        for i in range(1, 35)
    ]
    parent_id, ws_id, _, _ = _seed_mapped_card(db, tmp_path, title="MatrixParent", items=items)
    k1 = f"{ws_id}/sp-001"
    k2 = f"{ws_id}/sp-002"
    b1 = "Locked intro paragraph."
    b2 = f"Table block.\n| A | B |\n| - | - |\n| 1 | 2 | [G p. 513](#src/{ws_id}/513/sp-001)"
    b3 = f"Detail block. [G p. 513](#src/{ws_id}/513/sp-002)"
    b4 = "Locked trailing note."
    # b1 and b4 are handwritten/locked
    kg_store.write_text(db, parent_id, f"{b2}\n\n{b3}", {"items": [], "hand": []}, before={})
    kg_store.save_card_body(db, parent_id, f"{b1}\n\n{b2}\n\n{b3}\n\n{b4}")
    kg_store.create_branch(db, parent_id, "RelatedConflict", kind="related")

    ctx = _make_ctx(db, data_root, turn_state={})
    kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": parent_id})

    # Unread parent blocks rejected with UNREAD_CARD_SPLIT
    r_raw = kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": parent_id, "from_block": 1, "max_chars": 40})
    r_part = json.loads(r_raw)
    rev = r_part["rev"]
    unread_p = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_split_card",
        {
            "card_id": parent_id,
            "rev": rev,
            "parent_blocks": [1],
            "children": [{"title": "ChildUnr", "blocks": [2, 3]}],
            "drop_blocks": [4],
        },
        "ask",
    )
    assert unread_p is not None and unread_p.action == "error"
    assert json.loads(unread_p.error)["error"] == "UNREAD_CARD_SPLIT"

    # Read remaining blocks in session (simulates finishing reading in turn 1)
    kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": parent_id, "from_block": 2})

    # Missing/stale rev rejected with STALE_BLOCK_NUMBERS
    stale_p = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_split_card",
        {"card_id": parent_id, "parent_blocks": [1], "children": [{"title": "CRev", "blocks": [2, 3]}], "drop_blocks": [4]},
        "ask",
    )
    assert stale_p is not None and stale_p.action == "error"
    assert json.loads(stale_p.error)["error"] == "STALE_BLOCK_NUMBERS"

    # branch_title conflict with existing related branch -> NAME_CONFLICT
    br_conflict = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_split_card",
        {
            "card_id": parent_id,
            "rev": rev,
            "branch_title": "RelatedConflict",
            "parent_blocks": [1],
            "children": [{"title": "CBr", "blocks": [2, 3]}],
            "drop_blocks": [4],
        },
        "ask",
    )
    assert br_conflict is not None and br_conflict.action == "error"
    assert json.loads(br_conflict.error)["error"] == "NAME_CONFLICT"

    # Reject empty child and reject both blocks + body / body_md
    empty_child = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_split_card",
        {"card_id": parent_id, "rev": rev, "parent_blocks": [1], "children": [{"title": "EmptyC"}], "drop_blocks": [2, 3, 4]},
        "ask",
    )
    assert empty_child is not None and empty_child.action == "error"
    assert json.loads(empty_child.error)["error"] == "VALIDATION_ERROR"

    both_child = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_split_card",
        {
            "card_id": parent_id,
            "rev": rev,
            "parent_blocks": [1],
            "children": [{"title": "BothC", "blocks": [2], "body_md": "conflict text"}],
            "drop_blocks": [3, 4],
        },
        "ask",
    )
    assert both_child is not None and both_child.action == "error"
    assert json.loads(both_child.error)["error"] == "VALIDATION_ERROR"

    # R4: UNASSIGNED_BLOCKS when B4 omitted, and overlap error when B1 both kept and dropped
    unassigned = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_split_card",
        {"card_id": parent_id, "rev": rev, "parent_blocks": [1], "children": [{"title": "UnassC", "blocks": [2, 3]}]},
        "ask",
    )
    assert unassigned is not None and unassigned.action == "error"
    unass_err = json.loads(unassigned.error)
    assert unass_err["error"] == "UNASSIGNED_BLOCKS"
    assert unass_err["unassigned_blocks"] == [4]

    overlap_p = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_split_card",
        {
            "card_id": parent_id,
            "rev": rev,
            "parent_blocks": [1],
            "children": [{"title": "OverC", "blocks": [2, 3]}],
            "drop_blocks": [1, 4],
        },
        "ask",
    )
    assert overlap_p is not None and overlap_p.action == "error"
    assert json.loads(overlap_p.error)["error"] == "VALIDATION_ERROR"

    # Two-tier UNREAD_CARD_SPLIT: fresh turn (session read complete, turn read empty)
    ctx_turn2 = _make_ctx(db, data_root, turn_state={})
    # parent_summary triggers turn-level requirement -> UNREAD_CARD_SPLIT
    turn2_summary = kg_agent_tools.prepare_tool_call(
        ctx_turn2,
        "kg_split_card",
        {
            "card_id": parent_id,
            "rev": rev,
            "parent_summary": "Rewritten overview.",
            "children": [{"title": "Turn2Body", "blocks": [2, 3]}],
            "drop_blocks": [1, 4],
        },
        "ask",
    )
    assert turn2_summary is not None and turn2_summary.action == "error"
    assert json.loads(turn2_summary.error)["error"] == "UNREAD_CARD_SPLIT"

    # Pure block split succeeds in turn 2 using session read; dropping locked B4 triggers locked_override naming B4,
    # approval warnings list drop_blocks text & R7 non-undoable wording
    all_keys = [f"{ws_id}/sp-{i:03d}" for i in range(1, 35)]
    pure_plan = kg_agent_tools.prepare_tool_call(
        ctx_turn2,
        "kg_split_card",
        {
            "card_id": parent_id,
            "rev": rev,
            "parent_blocks": [1],
            "parent_item_keys": [k1],
            "children": [
                {"title": "SplitOne", "blocks": [2, 3], "item_keys": [k1, k2, *all_keys[2:]]},
            ],
            "drop_blocks": [4],
        },
        "ask",
    )
    assert pure_plan is not None and pure_plan.action == "approve"
    assert pure_plan.approval is not None
    assert pure_plan.approval.risk_level == "locked_override"
    joined_warns = "\n".join(pure_plan.approval.warnings)
    assert "B4" in joined_warns
    assert "Locked trailing note." in joined_warns
    assert "不能一键撤销" in joined_warns

    raw_exec = kg_agent_tools.execute_tool(
        _make_ctx(db, data_root, turn_state=ctx_turn2.turn_state, basis=pure_plan.basis),
        "kg_split_card",
        pure_plan.prepared_args,
    )
    assert len(raw_exec) <= kg_agent_tools.SAFE_TOOL_JSON_CHARS
    exec_res = json.loads(raw_exec)
    assert exec_res["ok"] is True
    assert exec_res["parent"]["locked_blocks"] == [1]
    child_entry = exec_res["children"][0]
    assert any(m["key"] == k1 and m["old_n"] == 1 and m["new_n"] >= 1 for m in child_entry["item_number_map"])

    # R3: cross-turn block split did NOT mark parent/child read in turn 2 -> body_md overwrite returns UNREAD_CARD_OVERWRITE
    ow_parent = kg_agent_tools.prepare_tool_call(
        ctx_turn2,
        "kg_write_card_body",
        {"card_id": parent_id, "rev": exec_res["parent"]["rev"], "body_md": "Overwrite parent."},
        "ask",
    )
    assert ow_parent is not None and ow_parent.action == "error"
    assert json.loads(ow_parent.error)["error"] == "UNREAD_CARD_OVERWRITE"

    ow_child = kg_agent_tools.prepare_tool_call(
        ctx_turn2,
        "kg_write_card_body",
        {"card_id": child_entry["id"], "rev": child_entry["rev"], "body_md": "Overwrite child."},
        "ask",
    )
    assert ow_child is not None and ow_child.action == "error"
    assert json.loads(ow_child.error)["error"] == "UNREAD_CARD_OVERWRITE"


def test_kg_transfer_materials_full_matrix_and_r3_read_remapping(env) -> None:
    _, db, data_root, tmp_path = env
    items = [
        {"id": f"tm-{i:03d}", "kind": "fact", "text": f"Transfer fact {i}.", "page": 513}
        for i in range(1, 5)
    ]
    src_id, ws_id, unit_key, _ = _seed_mapped_card(db, tmp_path, title="TransferSrc", items=items)
    dst_id = kg_store.create_card(db, "TransferDst")

    k1 = f"{ws_id}/tm-001"
    k2 = f"{ws_id}/tm-002"
    k3 = f"{ws_id}/tm-003"
    k4 = f"{ws_id}/tm-004"
    gone_key = f"{ws_id}/legacy-gone"

    src_b1 = f"Source stays referencing k1 [G p. 513](#src/{ws_id}/513/tm-001)"
    src_b2 = (
        f"Moved locked block referencing k1, k2, gone and legacy "
        f"[G p. 513](#src/{ws_id}/513/tm-001,tm-002,legacy-gone) [G p. 513](#src/{ws_id}/513)"
    )
    src_b3 = f"Source keeps k3 [G p. 513](#src/{ws_id}/513/tm-003)"
    kg_store.write_text(
        db,
        src_id,
        f"{src_b1}\n\n{src_b2}\n\n{src_b3}",
        {
            "items": [
                {"key": gone_key, "book": "Greenwood", "item_kind": "fact", "page": 513, "text": "Old gone fact", "cited": True},
                {"key": k4, "book": "Greenwood", "item_kind": "fact", "page": 513, "text": "Legacy page fact", "cited": True},
            ],
            "hand": [src_b2],
        },
        before={},
    )
    # Lock src_b2 properly as plain text
    kg_store.write_text(
        db,
        src_id,
        f"{src_b1}\n\n{src_b2}\n\n{src_b3}",
        {
            "items": [
                {"key": gone_key, "book": "Greenwood", "item_kind": "fact", "page": 513, "text": "Old gone fact", "cited": True},
                {"key": k4, "book": "Greenwood", "item_kind": "fact", "page": 513, "text": "Legacy page fact", "cited": True},
            ],
            "hand": [kg_agent_tools.citations.plain(src_b2)],
        },
        before={},
    )
    dst_b1 = "Unread target paragraph 1."
    dst_b2 = "Unread target paragraph 2."
    kg_store.write_text(db, dst_id, f"{dst_b1}\n\n{dst_b2}", {"items": [], "hand": []}, before={})

    # Session turn 1 reads source only; target stays completely unread
    ctx_t1 = _make_ctx(db, data_root, turn_state={})
    kg_agent_tools.execute_tool(ctx_t1, "kg_get_card_materials", {"card_id": src_id})

    # UNREAD_CARD_TRANSFER before reading source
    src_rev = json.loads(kg_agent_tools.execute_tool(ctx_t1, "kg_read_card", {"card_id": src_id, "max_chars": 80}))["rev"]
    unread_t = kg_agent_tools.prepare_tool_call(
        ctx_t1,
        "kg_transfer_materials",
        {"from_card_id": src_id, "to_card_id": dst_id, "move_blocks": [2], "from_rev": src_rev},
        "ask",
    )
    assert unread_t is not None and unread_t.action == "error"
    assert json.loads(unread_t.error)["error"] == "UNREAD_CARD_TRANSFER"

    # Finish reading source in turn 1
    kg_agent_tools.execute_tool(ctx_t1, "kg_read_card", {"card_id": src_id, "from_block": 2})
    # Peek target rev without reading body
    dst_blocks = updates.split(kg_runs.material_of(db).text(dst_id))
    dst_rev = kg_agent_tools._compute_card_rev(kg_runs.material_of(db).text(dst_id), dst_blocks)

    # Stale from_rev / to_rev rejected
    stale_from = kg_agent_tools.prepare_tool_call(
        ctx_t1,
        "kg_transfer_materials",
        {"from_card_id": src_id, "to_card_id": dst_id, "move_blocks": [2], "from_rev": "bad"},
        "ask",
    )
    assert stale_from is not None and json.loads(stale_from.error)["error"] == "STALE_BLOCK_NUMBERS"
    stale_to = kg_agent_tools.prepare_tool_call(
        ctx_t1,
        "kg_transfer_materials",
        {"from_card_id": src_id, "to_card_id": dst_id, "move_blocks": [2], "from_rev": src_rev, "insert_after": 1, "to_rev": "bad"},
        "ask",
    )
    assert stale_to is not None and json.loads(stale_to.error)["error"] == "STALE_BLOCK_NUMBERS"

    # Explicit mode="move" on k3 (still cited in remaining src_b3) emits warning;
    # Issue 18 auto-includes k1 (copy, still in src_b1) and k2 (move, only in moved src_b2)
    ctx_t2 = _make_ctx(db, data_root, turn_state={})
    t_plan = kg_agent_tools.prepare_tool_call(
        ctx_t2,
        "kg_transfer_materials",
        {
            "from_card_id": src_id,
            "to_card_id": dst_id,
            "mode": "move",
            "item_keys": [k3],
            "move_blocks": [2],
            "insert_after": 1,
            "from_rev": src_rev,
            "to_rev": dst_rev,
        },
        "ask",
    )
    assert t_plan is not None and t_plan.action == "approve"
    assert t_plan.approval is not None
    assert t_plan.approval.risk_level == "locked_override"
    warn_text = "\n".join(t_plan.approval.warnings)
    assert "B2" in warn_text
    assert k3 in warn_text and "mode=\"copy\"" in warn_text
    assert "不能一键撤销" in warn_text
    assert "自动随行" in warn_text

    raw_t = kg_agent_tools.execute_tool(
        _make_ctx(db, data_root, turn_state=ctx_t2.turn_state, basis=t_plan.basis),
        "kg_transfer_materials",
        t_plan.prepared_args,
    )
    assert len(raw_t) <= kg_agent_tools.SAFE_TOOL_JSON_CHARS
    res_t = json.loads(raw_t)
    assert res_t["ok"] is True
    assert set(res_t["auto_included_keys"]) >= {k1, k2}
    assert res_t["moved_blocks_count"] == 1
    assert res_t["to_locked_blocks"] == [2]  # inserted after B1 -> B2

    # Check kind="transfer" versions saved on both cards
    latest_map = kg_store.latest_versions(db)
    assert latest_map[src_id]["kind"] == "transfer"
    assert latest_map[dst_id]["kind"] == "transfer"

    # Check target kept gone & legacy page-only sources.items
    dst_latest = kg_store.latest_versions(db)[dst_id]
    dst_src_keys = {it["key"] for it in dst_latest["sources"]["items"]}
    assert gone_key in dst_src_keys
    assert k4 in dst_src_keys

    # R3: target unread blocks (B1, B3) stay unread; moved block (B2) was read in turn 1 only, NOT turn 2
    ow_dst = kg_agent_tools.prepare_tool_call(
        ctx_t2,
        "kg_write_card_body",
        {"card_id": dst_id, "rev": res_t["to_rev"], "body_md": "Overwrite target."},
        "ask",
    )
    assert ow_dst is not None and ow_dst.action == "error"
    assert json.loads(ow_dst.error)["error"] == "UNREAD_CARD_OVERWRITE"
    # Session read on dst has only block 2 (moved from read source), NOT 1 or 3
    assert kg_agent_tools._get_session_read_blocks(ctx_t2, dst_id, res_t["to_rev"]) == {2}
    assert kg_agent_tools._get_turn_read_blocks(ctx_t2, dst_id, res_t["to_rev"]) == set()

    # Pure mode="copy" test & receipt budget check
    copy_plan = kg_agent_tools.prepare_tool_call(
        ctx_t2,
        "kg_transfer_materials",
        {"from_card_id": dst_id, "to_card_id": src_id, "mode": "copy", "item_keys": [k2]},
        "ask",
    )
    assert copy_plan is not None and copy_plan.action == "approve"
    copy_res = json.loads(
        kg_agent_tools.execute_tool(_make_ctx(db, data_root, basis=copy_plan.basis), "kg_transfer_materials", copy_plan.prepared_args)
    )
    assert copy_res["ok"] is True and copy_res["copied_count"] == 1
    assert len(json.dumps(copy_res, ensure_ascii=False)) <= kg_agent_tools.SAFE_TOOL_JSON_CHARS

    # Post-commit body mismatch clears read state in _finalize_body_write
    tampered_meta = {
        "mode": "blocks",
        "old_rev": res_t["to_rev"],
        "expected_body": "WRONG BODY",
        "expected_block_count": 99,
        "block_provenance": [["self", 1]],
    }
    kg_agent_tools._finalize_body_write(ctx_t2, dst_id, tampered_meta)
    dst_text_now = kg_runs.material_of(db).text(dst_id)
    new_rev = kg_agent_tools._compute_card_rev(dst_text_now, updates.split(dst_text_now))
    assert kg_agent_tools._get_session_read_blocks(ctx_t2, dst_id, new_rev) == set()
    assert kg_agent_tools._get_turn_read_blocks(ctx_t2, dst_id, new_rev) == set()


def test_kg_merge_cards_preview_matches_receipt_and_place_card_duplicate_warning(env) -> None:
    _, db, data_root, tmp_path = env
    parent_id = kg_store.create_card(db, "TopParent")
    src_id, ws_id, _, _ = _seed_mapped_card(db, tmp_path, title="SrcMerge")
    dst_id = kg_store.create_card(db, "DstMerge")
    shared_child = kg_store.create_card(db, "SharedChild")
    src_only_child = kg_store.create_card(db, "SrcOnlyChild")

    p_child_br = kg_store.create_branch(db, parent_id, "Children", kind="child")
    p_rel_br = kg_store.create_branch(db, parent_id, "Links", kind="related")
    kg_store.place_card(db, parent_id, card_id=src_id, branch_id=p_child_br)
    kg_store.place_card(db, parent_id, card_id=dst_id, branch_id=p_rel_br)

    # Same-title different-kind branches ("Extra") + shared child
    s_br = kg_store.create_branch(db, src_id, "Extra", kind="child")
    d_br = kg_store.create_branch(db, dst_id, "Extra", kind="related")
    kg_store.place_card(db, src_id, card_id=src_only_child, branch_id=s_br)
    kg_store.place_card(db, src_id, card_id=shared_child, branch_id=s_br)
    kg_store.place_card(db, dst_id, card_id=shared_child, branch_id=d_br)

    ctx = _make_ctx(db, data_root)
    kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": src_id})

    m_plan = kg_agent_tools.prepare_tool_call(
        ctx, "kg_merge_cards", {"source_id": src_id, "target_id": dst_id}, "ask"
    )
    assert m_plan is not None and m_plan.action == "approve"
    warns = "\n".join(m_plan.approval.warnings)
    assert "TopParent" in warns and "Links" in warns
    assert "SharedChild" in warns
    assert "Extra（SrcMerge）" in warns

    m_res = json.loads(
        kg_agent_tools.execute_tool(_make_ctx(db, data_root, basis=m_plan.basis), "kg_merge_cards", m_plan.prepared_args)
    )
    assert m_res["ok"] is True
    mr = m_res["results"][0]
    assert len(mr["deduped_parent_branches"]) == 1
    assert len(mr["deduped_child_items"]) == 1
    assert mr["renamed_branches"][0]["new_title"] == "Extra（SrcMerge）"
    assert mr["target_total_materials"] == 2
    assert len(mr["item_number_map"]) == 2
    assert all(m["old_n"] in (1, 2) and m["new_n"] in (1, 2) for m in mr["item_number_map"])

    # place_card duplicate parent placement warning + receipt
    second_br = kg_store.create_branch(db, parent_id, "Another", kind="related")
    pl_plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "Dup place",
            "operations": [{"op": "place_card", "owner_id": parent_id, "branch_id": second_br, "card_id": dst_id}],
        },
        "ask",
    )
    assert pl_plan is not None and pl_plan.action == "approve"
    assert any("已在" in w or "另一分支" in w for w in pl_plan.approval.warnings)
    pl_res = json.loads(
        kg_agent_tools.execute_tool(_make_ctx(db, data_root, basis=pl_plan.basis), "kg_apply_changes", pl_plan.prepared_args)
    )
    assert pl_res["results"][0].get("duplicate_parent_placements")

