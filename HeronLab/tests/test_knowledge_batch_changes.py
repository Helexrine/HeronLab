"""Tests for atomic batch execution (store.apply_batch_changes) and kg_apply_changes dry-run."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.core.db import HeronDB, reset_db_singleton
from backend.core.module_registry import AgentToolContext
from backend.modules.knowledge import (
    agent_tools as kg_agent_tools,
    store as kg_store,
    workspaces as kg_workspaces,
)


@pytest.fixture
def env(tmp_path: Path):
    kg_store._DELETED_CARDS.clear()
    kg_agent_tools.clear_session_tracking()
    db = HeronDB(db_path=tmp_path / "heron.db")
    data_root = tmp_path / "data"
    db.set_global_setting("data_root", str(data_root))
    reset_db_singleton(db)
    yield db, data_root
    kg_agent_tools.clear_session_tracking()
    kg_store._DELETED_CARDS.clear()
    reset_db_singleton(None)


def _ctx(db: HeronDB, data_root: Path, ws_id: str, basis: dict | None = None) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        workspace_id=ws_id,
        ws_root=data_root,
        session_id="ses-batch",
        truncate=lambda s: s,
        basis=basis,
    )


def test_apply_batch_changes_temp_id_chaining_and_single_approval(env) -> None:
    db, data_root = env
    ws_a = kg_workspaces.create_workspace(db, "Chemistry")
    ws_b = kg_workspaces.create_workspace(db, "Physics")
    root_id = kg_store.create_card(db, "Acids", workspace_id=ws_a["id"])
    ctx = _ctx(db, data_root, ws_a["id"])

    plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "Create child cards and branch",
            "operations": [
                {"op": "create_card", "temp_id": "t_hcl", "title": "HCl", "body_md": "Strong acid."},
                {"op": "create_card", "temp_id": "t_hf", "title": "HF", "body_md": "Weak acid."},
                {"op": "create_branch", "temp_id": "b_ex", "card_id": root_id, "title": "Examples", "kind": "child"},
                {"op": "place_card", "owner_id": root_id, "branch_id": "b_ex", "card_id": "t_hcl"},
                {"op": "place_card", "owner_id": root_id, "branch_id": "b_ex", "card_id": "t_hf"},
                {"op": "move_card_workspace", "card_id": "t_hf", "target_workspace_id": ws_b["id"]},
            ],
        },
        "ask",
    )
    assert plan is not None and plan.action == "approve"
    assert plan.approval is not None
    assert plan.approval.risk_level == "cross_workspace"
    assert len(plan.approval.operations) == 6
    assert len(plan.approval.diffs) == 2

    res = json.loads(
        kg_agent_tools.execute_tool(_ctx(db, data_root, ws_a["id"], basis=plan.basis), "kg_apply_changes", plan.prepared_args)
    )
    assert res["ok"] is True and res["applied_count"] == 6 and res["workspace_mutated"] is True
    hcl_id = res["created_cards"]["t_hcl"]
    hf_id = res["created_cards"]["t_hf"]
    assert kg_workspaces.get_card_workspace_id(db, hf_id) == ws_b["id"]
    assert kg_store.get_card_body(db, hcl_id) == "Strong acid."


def test_apply_batch_changes_rolls_back_merge_move_delete_on_mid_failure(env) -> None:
    db, data_root = env
    ws_a = kg_workspaces.create_workspace(db, "Area A")
    ws_b = kg_workspaces.create_workspace(db, "Area B")
    src = kg_store.create_card(db, "Merge Src", workspace_id=ws_a["id"])
    dst = kg_store.create_card(db, "Merge Dst", workspace_id=ws_a["id"])
    mover = kg_store.create_card(db, "Mover", workspace_id=ws_a["id"])
    victim = kg_store.create_card(db, "Victim", workspace_id=ws_a["id"])
    kg_store.save_card_body(db, src, "Source body.")
    kg_store.save_card_body(db, dst, "Target body.")

    with pytest.raises(LookupError):
        kg_store.apply_batch_changes(
            db,
            [
                {"op": "merge_cards", "source_id": src, "target_id": dst},
                {"op": "move_card_workspace", "card_id": mover, "target_workspace_id": ws_b["id"]},
                {"op": "delete_card", "card_id": victim},
                {"op": "delete_card", "card_id": "non-existent-id"},
            ],
            default_workspace_id=ws_a["id"],
        )

    # Everything must be completely untouched
    assert kg_store.get_card(db, src) is not None
    assert kg_store.get_card(db, dst) is not None
    assert kg_store.get_card_body(db, dst) == "Target body."
    assert kg_workspaces.get_card_workspace_id(db, mover) == ws_a["id"]
    assert kg_store.get_card(db, victim) is not None
    # Undo snapshot must NOT have been registered for the rolled-back delete
    assert len(kg_store._DELETED_CARDS) == 0


def test_dry_run_catches_cycles_duplicates_and_stale_basis(env) -> None:
    db, data_root = env
    ws_a = kg_workspaces.create_workspace(db, "Main")
    a = kg_store.create_card(db, "Node A", workspace_id=ws_a["id"])
    b = kg_store.create_card(db, "Node B", workspace_id=ws_a["id"])
    ctx = _ctx(db, data_root, ws_a["id"])

    # Cycle across two ops in the same batch
    cyc_plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "Make cycle",
            "operations": [
                {"op": "place_card", "owner_id": a, "card_id": b, "branch_title": "Sub", "kind": "child"},
                {"op": "place_card", "owner_id": b, "card_id": a, "branch_title": "Sub", "kind": "child"},
            ],
        },
        "ask",
    )
    assert cyc_plan is not None and cyc_plan.action == "error"

    # Duplicate title in batch
    dup_plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "Duplicate",
            "operations": [
                {"op": "create_card", "title": "Twin"},
                {"op": "create_card", "title": "twin"},
            ],
        },
        "ask",
    )
    assert dup_plan is not None and dup_plan.action == "error"

    # Stale basis rolls back entire batch including delete_card
    plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "Delete and create",
            "operations": [
                {"op": "create_card", "title": "Fresh Card"},
                {"op": "delete_card", "card_id": b},
            ],
        },
        "ask",
    )
    assert plan is not None and plan.action == "approve"
    kg_store.rename_card(db, b, "Node B Modified", [])
    res = json.loads(
        kg_agent_tools.execute_tool(_ctx(db, data_root, ws_a["id"], basis=plan.basis), "kg_apply_changes", plan.prepared_args)
    )
    assert res["ok"] is False and res["error"] == "PLAN_STALE"
    assert kg_store.get_card(db, b) is not None
    assert not any(c["title"] == "Fresh Card" for c in kg_store.get_graph(db)["cards"])


def test_batch_delete_returns_per_card_undo_actions(env) -> None:
    db, data_root = env
    ws_a = kg_workspaces.create_workspace(db, "Main")
    c1 = kg_store.create_card(db, "Del One", workspace_id=ws_a["id"])
    c2 = kg_store.create_card(db, "Del Two", workspace_id=ws_a["id"])
    ctx = _ctx(db, data_root, ws_a["id"])

    plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "Delete two cards",
            "operations": [
                {"op": "delete_card", "card_id": c1},
                {"op": "delete_card", "card_id": c2},
            ],
        },
        "ask",
    )
    assert plan is not None and plan.action == "approve"
    assert any("重启应用前可以撤销" in w for w in plan.approval.warnings)
    res = json.loads(
        kg_agent_tools.execute_tool(_ctx(db, data_root, ws_a["id"], basis=plan.basis), "kg_apply_changes", plan.prepared_args)
    )
    assert res["ok"] is True
    assert len(res["deleted_cards"]) == 2
    assert len(res["undo_actions"]) == 2
    for action in res["undo_actions"]:
        kg_store.restore_card(db, action["body"]["undo_token"])
    assert kg_store.get_card(db, c1) is not None
    assert kg_store.get_card(db, c2) is not None


def test_consecutive_merges_allowed_and_duplicate_body_ops_blocked(env) -> None:
    db, data_root = env
    ws_a = kg_workspaces.create_workspace(db, "MergeArea")
    card_a = kg_store.create_card(db, "Card A", workspace_id=ws_a["id"])
    card_b = kg_store.create_card(db, "Card B", workspace_id=ws_a["id"])
    card_c = kg_store.create_card(db, "Card C", workspace_id=ws_a["id"])
    kg_store.write_text(db, card_a, "Body A.", {"items": [], "hand": []}, before={})
    kg_store.write_text(db, card_b, "Body B.", {"items": [], "hand": []}, before={})
    kg_store.write_text(db, card_c, "Body C.", {"items": [], "hand": []}, before={})
    ctx = _ctx(db, data_root, ws_a["id"])
    rev_c = json.loads(kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": card_c}))["rev"]

    # write + write blocked
    p_ww = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "WW",
            "operations": [
                {"op": "write_card_body", "card_id": card_c, "rev": rev_c, "body_md": "One."},
                {"op": "write_card_body", "card_id": card_c, "rev": rev_c, "body_md": "Two."},
            ],
        },
        "ask",
    )
    assert p_ww is not None and p_ww.action == "error"
    assert json.loads(p_ww.error)["error"] == "DUPLICATE_BODY_OP"

    # write + merge and merge + write blocked
    p_wm = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "WM",
            "operations": [
                {"op": "write_card_body", "card_id": card_c, "rev": rev_c, "body_md": "One."},
                {"op": "merge_cards", "source_id": card_a, "target_id": card_c},
            ],
        },
        "ask",
    )
    assert p_wm is not None and p_wm.action == "error"
    assert json.loads(p_wm.error)["error"] == "DUPLICATE_BODY_OP"

    p_mw = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "MW",
            "operations": [
                {"op": "merge_cards", "source_id": card_a, "target_id": card_c},
                {"op": "write_card_body", "card_id": card_c, "rev": rev_c, "body_md": "Two."},
            ],
        },
        "ask",
    )
    assert p_mw is not None and p_mw.action == "error"
    assert json.loads(p_mw.error)["error"] == "DUPLICATE_BODY_OP"

    # create(with body) + write blocked; create(empty) + write allowed
    p_cw = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "CW",
            "operations": [
                {"op": "create_card", "temp_id": "t1", "title": "NewWithBody", "body_md": "Init."},
                {"op": "write_card_body", "card_id": "t1", "body_md": "Second."},
            ],
        },
        "ask",
    )
    assert p_cw is not None and p_cw.action == "error"
    assert json.loads(p_cw.error)["error"] == "DUPLICATE_BODY_OP"

    p_ew = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "EW",
            "operations": [
                {"op": "create_card", "temp_id": "t2", "title": "NewEmpty"},
                {"op": "write_card_body", "card_id": "t2", "body_md": "First body."},
            ],
        },
        "ask",
    )
    assert p_ew is not None and p_ew.action == "approve"

    # Consecutive merges A -> C and B -> C succeed and keep ALL bodies!
    p_mm = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "MM",
            "operations": [
                {"op": "merge_cards", "source_id": card_a, "target_id": card_c},
                {"op": "merge_cards", "source_id": card_b, "target_id": card_c},
            ],
        },
        "ask",
    )
    assert p_mm is not None and p_mm.action == "approve"
    res_mm = json.loads(
        kg_agent_tools.execute_tool(_ctx(db, data_root, ws_a["id"], basis=p_mm.basis), "kg_apply_changes", p_mm.prepared_args)
    )
    assert res_mm["ok"] is True
    final_c = kg_store.get_card_body(db, card_c) or ""
    assert "Body A." in final_c and "Body B." in final_c and "Body C." in final_c
    assert kg_store.get_card(db, card_a) is None and kg_store.get_card(db, card_b) is None

    # Chained merge X -> Y then Y -> Z succeeds and keeps all three bodies
    card_x = kg_store.create_card(db, "Chain X", workspace_id=ws_a["id"])
    card_y = kg_store.create_card(db, "Chain Y", workspace_id=ws_a["id"])
    card_z = kg_store.create_card(db, "Chain Z", workspace_id=ws_a["id"])
    kg_store.write_text(db, card_x, "Body X.", {"items": [], "hand": []}, before={})
    kg_store.write_text(db, card_y, "Body Y.", {"items": [], "hand": []}, before={})
    kg_store.write_text(db, card_z, "Body Z.", {"items": [], "hand": []}, before={})
    p_chain = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "Chain merge",
            "operations": [
                {"op": "merge_cards", "source_id": card_x, "target_id": card_y},
                {"op": "merge_cards", "source_id": card_y, "target_id": card_z},
            ],
        },
        "ask",
    )
    assert p_chain is not None and p_chain.action == "approve"
    res_chain = json.loads(
        kg_agent_tools.execute_tool(
            _ctx(db, data_root, ws_a["id"], basis=p_chain.basis),
            "kg_apply_changes",
            p_chain.prepared_args,
        )
    )
    assert res_chain["ok"] is True
    final_z = kg_store.get_card_body(db, card_z) or ""
    assert "Body X." in final_z and "Body Y." in final_z and "Body Z." in final_z
    assert kg_store.get_card(db, card_x) is None and kg_store.get_card(db, card_y) is None


def test_batch_new_card_numeric_citation_returns_citation_error(env) -> None:
    db, data_root = env
    ws_a = kg_workspaces.create_workspace(db, "CiteArea")
    ctx = _ctx(db, data_root, ws_a["id"])

    p1 = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {"summary": "NewCite1", "operations": [{"op": "create_card", "title": "New1", "body_md": "Ref [#1]."}]},
        "ask",
    )
    assert p1 is not None and p1.action == "error"
    assert json.loads(p1.error)["error"] == "CITATION_ERROR"

    p2 = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "NewCite2",
            "operations": [
                {"op": "create_card", "temp_id": "t_new", "title": "New2"},
                {"op": "write_card_body", "card_id": "t_new", "body_md": "Ref [#1]."},
            ],
        },
        "ask",
    )
    assert p2 is not None and p2.action == "error"
    assert json.loads(p2.error)["error"] == "CITATION_ERROR"


def test_batch_write_receipt_hard_budget(env, tmp_path: Path) -> None:
    from backend.core import mapping_store, material_items

    db, data_root = env
    ws_a = kg_workspaces.create_workspace(db, "ReceiptArea")
    ws_dir = tmp_path / "HugeBook"
    (ws_dir / "parsed").mkdir(parents=True, exist_ok=True)
    (ws_dir / "parsed" / "book_full.md").write_text(
        '<a id="p0100"></a>\n<!-- pdf_page 1 printed_page 100 -->\n\n## 1 Ch\n\nBody.\n',
        encoding="utf-8",
    )
    book = db.create_workspace(
        module_type="textbook",
        slug="hugebook",
        title="HugeBookLongTitleForReceiptBudgetTest",
        subject="Chem",
        workspace_path=ws_dir,
        output_path=ws_dir / "output",
    )
    section = material_items.read_sections(ws_dir)[0]
    items = [
        {"id": f"long_item_identifier_{i:03d}_payload", "kind": "fact", "text": f"Fact {i}.", "page": 100 + i}
        for i in range(1, 51)
    ]
    material_items.save(
        ws_dir, {"key": section["key"], "rules": material_items.CHECK_RULES, "items": items, "corrections": []}
    )
    ctx = _ctx(db, data_root, ws_a["id"])
    cids = []
    ops = []
    for k in range(3):
        cid = kg_store.create_card(db, f"BatchReceiptCard {k}", workspace_id=ws_a["id"])
        mapping_store.upsert_mappings(
            db,
            [
                {
                    "source_type": "textbook_kp",
                    "source_workspace_id": book["id"],
                    "source_id": it["id"],
                    "target_type": "kg_entry",
                    "target_id": cid,
                    "match_level": "direct",
                    "status": "confirmed",
                    "evidence": {"unit": section["key"]},
                }
                for it in items
            ],
        )
        kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": cid})
        cids.append(cid)
        refs = " ".join(f"[#{i}]" for i in range(1, 51))
        ops.append({"op": "write_card_body", "card_id": cid, "body_md": f"Summary {k}: {refs}"})

    plan = kg_agent_tools.prepare_tool_call(
        ctx, "kg_apply_changes", {"summary": "Write 3 cards x 50 cites", "operations": ops}, "ask"
    )
    assert plan is not None and plan.action == "approve"
    raw_res = kg_agent_tools.execute_tool(
        _ctx(db, data_root, ws_a["id"], basis=plan.basis), "kg_apply_changes", plan.prepared_args
    )
    assert len(raw_res) <= kg_agent_tools.SAFE_TOOL_JSON_CHARS
    res = json.loads(raw_res)
    assert res["ok"] is True and res["truncated"] is True
    assert len(res["results"]) == 3
    for entry in res["results"]:
        assert entry["rev"]
        assert entry["resolved_citation_count"] == 50
        assert entry["resolved_citations_truncated"] is True


def _seed_book_items(db: HeronDB, tmp_path: Path, card_id: str, name: str, item_ids: list[str]) -> tuple[str, str, list[dict]]:
    from backend.core import mapping_store, material_items

    ws_dir = tmp_path / name
    (ws_dir / "parsed").mkdir(parents=True, exist_ok=True)
    (ws_dir / "parsed" / "book_full.md").write_text(
        '<a id="p0100"></a>\n<!-- pdf_page 1 printed_page 100 -->\n\n## 1 Ch\n\nBody.\n',
        encoding="utf-8",
    )
    book = db.create_workspace(
        module_type="textbook",
        slug=name.lower(),
        title=name,
        subject="Chem",
        workspace_path=ws_dir,
        output_path=ws_dir / "output",
    )
    section = material_items.read_sections(ws_dir)[0]
    items = [{"id": iid, "kind": "fact", "text": f"Fact {iid}.", "page": 100} for iid in item_ids]
    material_items.save(
        ws_dir, {"key": section["key"], "rules": material_items.CHECK_RULES, "items": items, "corrections": []}
    )
    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": book["id"],
                "source_id": it["id"],
                "target_type": "kg_entry",
                "target_id": card_id,
                "match_level": "direct",
                "status": "confirmed",
                "evidence": {"unit": section["key"]},
            }
            for it in items
        ],
    )
    return book["id"], section["key"], items


def test_batch_transfer_materials_rollback_temp_id_combo_mutex_and_r5(env, tmp_path: Path) -> None:
    from backend.core import mapping_store
    from backend.modules.knowledge import runs as kg_runs, updates

    db, data_root = env
    ws_a = kg_workspaces.create_workspace(db, "TransferBatch")
    src = kg_store.create_card(db, "BatchSrc", workspace_id=ws_a["id"])
    dst = kg_store.create_card(db, "BatchDst", workspace_id=ws_a["id"])
    book_id, unit_key, items = _seed_book_items(db, tmp_path, src, "BatchBook", ["bk-1", "bk-2", "bk-3"])
    k1, k2, k3 = f"{book_id}/bk-1", f"{book_id}/bk-2", f"{book_id}/bk-3"
    kg_store.write_text(
        db,
        src,
        f"Block 1 [B p. 100](#src/{book_id}/100/bk-1)\n\nBlock 2 [B p. 100](#src/{book_id}/100/bk-2)",
        {"items": [], "hand": []},
        before={},
    )
    kg_store.write_text(db, dst, "Existing dst body.", {"items": [], "hand": []}, before={})

    # Seed a kg_run containing src & bk-1
    run = kg_runs.create_run(db, [{"module": "textbook", "workspace_id": book_id, "key": unit_key}])
    kg_runs.update_run(
        db,
        run["id"],
        lambda r: r.update(
            {
                "items": [
                    {"n": 7, "module": "textbook", "kind": "text_item", "workspace_id": book_id, "key": unit_key, "item_id": items[0]["id"]}
                ],
                "cards": [
                    {
                        "cid": "c_src",
                        "title": "BatchSrc",
                        "aliases": [],
                        "parent": "",
                        "existing_id": src,
                        "existing_title": "BatchSrc",
                        "as_new": False,
                        "covers": "",
                        "ns": [7],
                        "include": True,
                        "card_id": src,
                    }
                ],
                "assignments": {"7": {"cids": ["c_src"], "approved": True, "dropped": False}},
            }
        ),
    )

    # 1. Atomic rollback when transfer_materials(move_blocks) is followed by a failing op
    with pytest.raises(LookupError):
        kg_store.apply_batch_changes(
            db,
            [
                {
                    "op": "transfer_materials",
                    "from_card_id": src,
                    "to_card_id": dst,
                    "keep_keys_on_source": [k2],
                    "target_keys": [k1],
                    "has_body_move": True,
                    "from_body_md": f"Block 2 [B p. 100](#src/{book_id}/100/bk-2)",
                    "from_sources": {"items": [], "hand": []},
                    "from_before": {},
                    "to_body_md": f"Existing dst body.\n\nBlock 1 [B p. 100](#src/{book_id}/100/bk-1)",
                    "to_sources": {"items": [], "hand": []},
                    "to_before": {},
                },
                {"op": "delete_card", "card_id": "missing-card-id"},
            ],
            default_workspace_id=ws_a["id"],
        )
    assert "Block 1" in (kg_store.get_card_body(db, src) or "")
    assert kg_store.get_card_body(db, dst) == "Existing dst body."
    assert len(mapping_store.list_by_target(db, target_type="kg_entry", target_id=src)) == 3
    assert len(mapping_store.list_by_target(db, target_type="kg_entry", target_id=dst)) == 0

    ctx = _ctx(db, data_root, ws_a["id"])
    kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": src})
    src_rev = json.loads(kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": src}))["rev"]
    dst_rev = json.loads(kg_agent_tools.execute_tool(ctx, "kg_read_card", {"card_id": dst}))["rev"]

    # 2. Mutex: move_blocks + write_card_body on same card -> DUPLICATE_BODY_OP
    mutex_write = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "Mutex write",
            "operations": [
                {"op": "transfer_materials", "from_card_id": src, "to_card_id": dst, "move_blocks": [1], "from_rev": src_rev},
                {"op": "write_card_body", "card_id": dst, "rev": dst_rev, "body_md": "Conflict."},
            ],
        },
        "ask",
    )
    assert mutex_write is not None and mutex_write.action == "error"
    assert json.loads(mutex_write.error)["error"] == "DUPLICATE_BODY_OP"

    # 3. Mutex: move_blocks + merge_cards on same card -> DUPLICATE_BODY_OP
    mutex_merge = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "Mutex merge",
            "operations": [
                {"op": "transfer_materials", "from_card_id": src, "to_card_id": dst, "move_blocks": [1], "from_rev": src_rev},
                {"op": "merge_cards", "source_id": src, "target_id": dst},
            ],
        },
        "ask",
    )
    assert mutex_merge is not None and mutex_merge.action == "error"
    assert json.loads(mutex_merge.error)["error"] == "DUPLICATE_BODY_OP"

    # 4. R5: pure transfer_materials + write_card_body citing new material via [#1] rejected
    r5_plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "R5 test",
            "operations": [
                {"op": "transfer_materials", "from_card_id": src, "to_card_id": dst, "mode": "move", "item_keys": [k3]},
                {"op": "write_card_body", "card_id": dst, "rev": dst_rev, "body_md": "Use [#1] now."},
            ],
        },
        "ask",
    )
    assert r5_plan is not None and r5_plan.action == "error"
    r5_msg = json.loads(r5_plan.error)["message"]
    assert "本单搬来的材料提交后才有编号" in r5_msg

    # 5. Pure transfer_materials + write_card_body using explicit #src/... link succeeds via v_card_items
    combo_plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "Pure transfer + explicit src link",
            "operations": [
                {"op": "transfer_materials", "from_card_id": src, "to_card_id": dst, "mode": "move", "item_keys": [k3]},
                {
                    "op": "write_card_body",
                    "card_id": dst,
                    "rev": dst_rev,
                    "body_md": f"Linked [B p. 100](#src/{book_id}/100/bk-3)",
                },
            ],
        },
        "ask",
    )
    assert combo_plan is not None and combo_plan.action == "approve"

    # 6. create_card(temp_id) + transfer_materials(move_blocks) + runs sync
    temp_plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "Move block to temp card",
            "operations": [
                {"op": "create_card", "temp_id": "t_new", "title": "TempTarget"},
                {"op": "transfer_materials", "from_card_id": src, "to_card_id": "t_new", "move_blocks": [1], "from_rev": src_rev},
            ],
        },
        "ask",
    )
    assert temp_plan is not None and temp_plan.action == "approve"
    temp_res = json.loads(
        kg_agent_tools.execute_tool(_ctx(db, data_root, ws_a["id"], basis=temp_plan.basis), "kg_apply_changes", temp_plan.prepared_args)
    )
    assert temp_res["ok"] is True
    new_id = temp_res["created_cards"]["t_new"]
    assert "Block 1" in (kg_store.get_card_body(db, new_id) or "")
    assert "Block 1" not in (kg_store.get_card_body(db, src) or "")

    updated_run = kg_runs.get_run(db, run["id"])
    new_entry = next(c for c in updated_run["cards"] if c["card_id"] == new_id)
    assert updated_run["assignments"]["7"]["cids"] == [new_entry["cid"]]
    assert 7 in new_entry["ns"]
    src_entry = next(c for c in updated_run["cards"] if c["cid"] == "c_src")
    assert 7 not in src_entry["ns"]

    # 7. merge_cards + write_card_body on same target is blocked by PR #93's merge+write mutex
    src_m = kg_store.create_card(db, "MergeR5Src", workspace_id=ws_a["id"])
    dst_m = kg_store.create_card(db, "MergeR5Dst", workspace_id=ws_a["id"])
    _seed_book_items(db, tmp_path, src_m, "MergeR5Book", ["mr-1"])
    r5_merge = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "R5 merge",
            "operations": [
                {"op": "merge_cards", "source_id": src_m, "target_id": dst_m},
                {"op": "write_card_body", "card_id": dst_m, "body_md": "Cite [#1] after merge."},
            ],
        },
        "ask",
    )
    assert r5_merge is not None and r5_merge.action == "error"
    assert json.loads(r5_merge.error)["error"] == "DUPLICATE_BODY_OP"

    # 8. R5 when target already has 1 confirmed material (session-initialized [#1]) and cites transferred [#2]
    src_r5 = kg_store.create_card(db, "R5InitSrc", workspace_id=ws_a["id"])
    dst_r5 = kg_store.create_card(db, "R5InitDst", workspace_id=ws_a["id"])
    b_src_id, _, _ = _seed_book_items(db, tmp_path, src_r5, "R5SrcBook", ["r5-new"])
    _seed_book_items(db, tmp_path, dst_r5, "R5DstBook", ["r5-old"])
    kg_agent_tools.execute_tool(ctx, "kg_get_card_materials", {"card_id": dst_r5})
    r5_init_plan = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_apply_changes",
        {
            "summary": "R5 initialized target",
            "operations": [
                {
                    "op": "transfer_materials",
                    "from_card_id": src_r5,
                    "to_card_id": dst_r5,
                    "mode": "move",
                    "item_keys": [f"{b_src_id}/r5-new"],
                },
                {"op": "write_card_body", "card_id": dst_r5, "body_md": "Old [#1] and new [#2]."},
            ],
        },
        "ask",
    )
    assert r5_init_plan is not None and r5_init_plan.action == "error"
    assert "本单搬来的材料提交后才有编号" in json.loads(r5_init_plan.error)["message"]
    _ = updates  # keep import check quiet if unused


def test_merge_cards_dedup_r2_chained_and_preexisting_untouched(env) -> None:
    db, _ = env
    ws = kg_workspaces.create_workspace(db, "DedupWS")
    parent = kg_store.create_card(db, "Parent", workspace_id=ws["id"])
    a = kg_store.create_card(db, "CardA", workspace_id=ws["id"])
    b = kg_store.create_card(db, "CardB", workspace_id=ws["id"])
    c = kg_store.create_card(db, "CardC", workspace_id=ws["id"])
    shared = kg_store.create_card(db, "SharedKid", workspace_id=ws["id"])
    only_a = kg_store.create_card(db, "OnlyA", workspace_id=ws["id"])
    pre_dup = kg_store.create_card(db, "PreDup", workspace_id=ws["id"])

    # Parent: A is child, B is related -> merging A into B keeps child placement on Parent
    p_child = kg_store.create_branch(db, parent, "PChild", kind="child")
    p_rel = kg_store.create_branch(db, parent, "PRel", kind="related")
    kg_store.place_card(db, parent, card_id=a, branch_id=p_child)
    kg_store.place_card(db, parent, card_id=b, branch_id=p_rel)

    # SharedKid in A's "Emptied" (child) and B's "KeepB" (child) -> A's branch emptied & pruned
    a_empty = kg_store.create_branch(db, a, "Emptied", kind="child")
    kg_store.place_card(db, a, card_id=shared, branch_id=a_empty)
    b_keep = kg_store.create_branch(db, b, "KeepB", kind="child")
    kg_store.place_card(db, b, card_id=shared, branch_id=b_keep)

    # Pre-existing duplicate inside B (two branches on B both hold PreDup) -> untouched
    b_dup2 = kg_store.create_branch(db, b, "DupTwo", kind="related")
    kg_store.place_card(db, b, card_id=pre_dup, branch_id=b_keep)
    kg_store.place_card(db, b, card_id=pre_dup, branch_id=b_dup2)

    # R2: same-title different-kind branch "Same" (A=child with OnlyA, B=related)
    a_same = kg_store.create_branch(db, a, "Same", kind="child")
    kg_store.place_card(db, a, card_id=only_a, branch_id=a_same)
    kg_store.create_branch(db, b, "Same", kind="related")

    res1 = kg_store.merge_cards(db, a, b)
    assert len(res1["deduped_parent_branches"]) == 1
    assert res1["deduped_parent_branches"][0]["removed_branch_title"] == "PRel"
    assert len(res1["deduped_child_items"]) == 1
    assert res1["renamed_branches"][0]["new_title"] == "Same（CardA）"

    graph = kg_store.get_graph(db)
    by_id = {x["id"]: x for x in graph["cards"]}
    parent_brs = {br["title"]: br for br in by_id[parent]["branches"]}
    assert b in parent_brs["PChild"]["card_ids"]
    assert b not in parent_brs["PRel"]["card_ids"]

    b_brs = {br["title"]: br for br in by_id[b]["branches"]}
    assert "Emptied" not in b_brs
    assert "Same" in b_brs and b_brs["Same"]["kind"] == "related"
    assert "Same（CardA）" in b_brs and b_brs["Same（CardA）"]["kind"] == "child"
    assert only_a in b_brs["Same（CardA）"]["card_ids"]
    # Pre-existing duplicate untouched
    assert pre_dup in b_brs["KeepB"]["card_ids"] and pre_dup in b_brs["DupTwo"]["card_ids"]

    # Chained merge B -> C inside one batch
    c_br = kg_store.create_branch(db, c, "CKeep", kind="child")
    kg_store.place_card(db, c, card_id=shared, branch_id=c_br)
    batch = kg_store.apply_batch_changes(
        db,
        [{"op": "merge_cards", "source_id": b, "target_id": c}],
        default_workspace_id=ws["id"],
    )
    assert batch["results"][0]["deduped_child_items"]
    assert kg_store.get_card(db, b) is None
    assert kg_store.get_card(db, c) is not None


def test_r6_sync_runs_on_merge_and_change_homes_writes_to_target(env, tmp_path: Path) -> None:
    from backend.core import mapping_store
    from backend.modules.knowledge import runs as kg_runs

    db, _ = env
    ws = kg_workspaces.create_workspace(db, "MergeRunWS")
    src = kg_store.create_card(db, "RunSrc", workspace_id=ws["id"])
    dst = kg_store.create_card(db, "RunDst", workspace_id=ws["id"])
    chain_final = kg_store.create_card(db, "RunFinal", workspace_id=ws["id"])
    book_id, unit_key, items = _seed_book_items(db, tmp_path, src, "MergeRunBook", ["mrn-1", "mrn-2"])
    k1, k2 = f"{book_id}/mrn-1", f"{book_id}/mrn-2"

    # Run A: source-only
    run_a = kg_runs.create_run(db, [{"module": "textbook", "workspace_id": book_id, "key": unit_key}])
    kg_runs.update_run(
        db,
        run_a["id"],
        lambda r: r.update(
            {
                "items": [
                    {"n": 1, "module": "textbook", "kind": "text_item", "workspace_id": book_id, "key": unit_key, "item_id": items[0]["id"]}
                ],
                "cards": [
                    {
                        "cid": "c_only_src",
                        "title": "RunSrc",
                        "aliases": [],
                        "parent": "",
                        "existing_id": src,
                        "existing_title": "RunSrc",
                        "as_new": False,
                        "covers": "",
                        "ns": [1],
                        "include": True,
                        "card_id": src,
                    }
                ],
                "assignments": {"1": {"cids": ["c_only_src"], "approved": False, "dropped": False}},
            }
        ),
    )

    # Run B: both source and target present
    run_b = kg_runs.create_run(db, [{"module": "textbook", "workspace_id": book_id, "key": unit_key}])
    kg_runs.update_run(
        db,
        run_b["id"],
        lambda r: r.update(
            {
                "items": [
                    {"n": 2, "module": "textbook", "kind": "text_item", "workspace_id": book_id, "key": unit_key, "item_id": items[1]["id"]}
                ],
                "cards": [
                    {
                        "cid": "c_src_b",
                        "title": "RunSrc",
                        "aliases": [],
                        "parent": "",
                        "existing_id": src,
                        "existing_title": "RunSrc",
                        "as_new": False,
                        "covers": "",
                        "ns": [2],
                        "include": True,
                        "card_id": src,
                    },
                    {
                        "cid": "c_dst_b",
                        "title": "RunDst",
                        "aliases": [],
                        "parent": "",
                        "existing_id": dst,
                        "existing_title": "RunDst",
                        "as_new": False,
                        "covers": "",
                        "ns": [],
                        "include": True,
                        "card_id": dst,
                    },
                ],
                "assignments": {"2": {"cids": ["c_src_b"], "approved": False, "dropped": False}},
            }
        ),
    )

    # Merge src -> dst then sync runs
    kg_store.merge_cards(db, src, dst)
    assert kg_runs.sync_runs_on_merge(db, src, dst, "RunDst") == []

    ra = kg_runs.get_run(db, run_a["id"])
    assert ra["cards"][0]["card_id"] == dst
    assert ra["cards"][0]["existing_id"] == dst
    assert ra["cards"][0]["existing_title"] == "RunDst"

    rb = kg_runs.get_run(db, run_b["id"])
    src_b = next(c for c in rb["cards"] if c["cid"] == "c_src_b")
    dst_b = next(c for c in rb["cards"] if c["cid"] == "c_dst_b")
    assert src_b["include"] is False and src_b["card_id"] == ""
    assert rb["assignments"]["2"]["cids"] == ["c_dst_b"]
    assert 2 in dst_b["ns"]

    # Approving assignment via change_homes writes to target dst, NOT deleted src
    kg_runs.change_homes(db, run_b["id"], "approve", [2], [], "")
    k2_targets = [
        m["target_id"]
        for m in mapping_store.list_by_source(db, source_workspace_id=book_id, source_id="mrn-2")
        if m["status"] == "confirmed"
    ]
    assert dst in k2_targets and src not in k2_targets

    # Chained merge dst -> chain_final
    kg_store.merge_cards(db, dst, chain_final)
    assert kg_runs.sync_runs_on_merge(db, dst, chain_final, "RunFinal") == []
    assert kg_runs.get_run(db, run_a["id"])["cards"][0]["card_id"] == chain_final
    rb_after = kg_runs.get_run(db, run_b["id"])
    assert next(c for c in rb_after["cards"] if c["cid"] == "c_dst_b")["card_id"] == chain_final

