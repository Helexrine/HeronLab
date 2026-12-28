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
