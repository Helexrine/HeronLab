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
    db = HeronDB(db_path=tmp_path / "heron.db")
    data_root = tmp_path / "data"
    db.set_global_setting("data_root", str(data_root))
    reset_db_singleton(db)
    yield db, data_root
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
