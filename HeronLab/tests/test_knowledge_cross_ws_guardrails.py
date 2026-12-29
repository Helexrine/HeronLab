"""Tests for knowledge Agent cross-workspace guardrails, clamping, and material tool limits."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.core.db import HeronDB, reset_db_singleton
from backend.core.module_registry import AgentToolContext
from backend.modules.knowledge import (
    agent_tools as kg_agent_tools,
    ai as kg_ai,
    store as kg_store,
    workspaces as kg_workspaces,
)


@pytest.fixture
def env(tmp_path: Path):
    kg_agent_tools.clear_session_tracking()
    db = HeronDB(db_path=tmp_path / "heron.db")
    data_root = tmp_path / "data"
    db.set_global_setting("data_root", str(data_root))
    reset_db_singleton(db)
    yield db, data_root
    kg_agent_tools.clear_session_tracking()
    reset_db_singleton(None)


def _ctx(db: HeronDB, data_root: Path, ws_id: str, turn_state: dict | None = None) -> AgentToolContext:
    return AgentToolContext(
        db=db,
        workspace_id=ws_id,
        ws_root=data_root,
        session_id="ses-guard",
        truncate=lambda s: s,
        turn_state=turn_state if turn_state is not None else {},
    )


def test_agent_guardrails_defaults_and_clamping(env) -> None:
    db, _ = env
    settings = kg_ai.get_settings(db)
    assert settings["agent_guardrails"] == kg_ai.DEFAULT_AGENT_GUARDRAILS

    kg_ai.save_settings(
        db,
        {
            "agent_guardrails": {
                "cross_workspace_search_limit": 999,
                "cross_workspace_read_max_cards": 0,
                "cross_workspace_read_max_chars": 100,
                "cross_workspace_read_mode": "invalid",
                "cross_workspace_write_mode": "auto",
                "material_search_limit": 77,
                "material_read_max_chars": 99999,
                "focus_max_open_cards": 99,
            }
        },
    )
    g = kg_ai.get_agent_guardrails(db)
    assert g["cross_workspace_search_limit"] == 50
    assert g["cross_workspace_read_max_cards"] == 1
    assert g["cross_workspace_read_max_chars"] == 500
    assert g["cross_workspace_read_mode"] == "capped_auto"
    assert g["cross_workspace_write_mode"] == "auto"
    assert g["material_search_limit"] == 50
    assert g["material_read_max_chars"] == 10000
    assert g["focus_max_open_cards"] == 6


def test_cross_workspace_search_toggle_and_limit(env) -> None:
    db, data_root = env
    ws_a = kg_workspaces.create_workspace(db, "A")
    ws_b = kg_workspaces.create_workspace(db, "B")
    for i in range(6):
        kg_store.create_card(db, f"Bonding Topic {i}", workspace_id=ws_b["id"])
    ctx = _ctx(db, data_root, ws_a["id"])

    kg_ai.save_settings(db, {"agent_guardrails": {"cross_workspace_search_enabled": False}})
    blocked = kg_agent_tools.prepare_tool_call(ctx, "kg_search_cards", {"query": "Bonding", "scope": "all"}, "auto")
    assert blocked is not None and blocked.action == "error"

    kg_ai.save_settings(
        db,
        {"agent_guardrails": {"cross_workspace_search_enabled": True, "cross_workspace_search_limit": 3}},
    )
    plan = kg_agent_tools.prepare_tool_call(ctx, "kg_search_cards", {"query": "Bonding", "scope": "all", "limit": 10}, "auto")
    assert plan is not None and plan.action == "run"
    assert plan.prepared_args["limit"] == 3
    res = json.loads(kg_agent_tools.execute_tool(ctx, "kg_search_cards", plan.prepared_args))
    assert res["ok"] is True and len(res["items"]) == 3 and res["truncated"] is True


def test_cross_workspace_read_modes_and_caps(env) -> None:
    db, data_root = env
    ws_a = kg_workspaces.create_workspace(db, "A")
    ws_b = kg_workspaces.create_workspace(db, "B")
    other_cards = []
    for i in range(4):
        cid = kg_store.create_card(db, f"Other {i}", workspace_id=ws_b["id"])
        kg_store.write_text(db, cid, "x" * 200, {"items": [], "hand": []}, before={})
        other_cards.append(cid)

    # disabled
    kg_ai.save_settings(db, {"agent_guardrails": {"cross_workspace_read_mode": "disabled"}})
    p_dis = kg_agent_tools.prepare_tool_call(_ctx(db, data_root, ws_a["id"]), "kg_read_card", {"card_id": other_cards[0]}, "auto")
    assert p_dis is not None and p_dis.action == "error"

    # always_ask
    kg_ai.save_settings(db, {"agent_guardrails": {"cross_workspace_read_mode": "always_ask"}})
    p_ask = kg_agent_tools.prepare_tool_call(_ctx(db, data_root, ws_a["id"]), "kg_read_card", {"card_id": other_cards[0]}, "auto")
    assert p_ask is not None and p_ask.action == "approve" and p_ask.approval.risk_level == "cross_workspace"

    # capped_auto: max 3 cards
    kg_ai.save_settings(
        db,
        {
            "agent_guardrails": {
                "cross_workspace_read_mode": "capped_auto",
                "cross_workspace_read_max_cards": 3,
                "cross_workspace_read_max_chars": 4000,
            }
        },
    )
    ts: dict = {}
    ctx = _ctx(db, data_root, ws_a["id"], turn_state=ts)
    for cid in other_cards[:3]:
        p = kg_agent_tools.prepare_tool_call(ctx, "kg_read_card", {"card_id": cid}, "auto")
        assert p is not None and p.action == "run"
        kg_agent_tools.execute_tool(ctx, "kg_read_card", p.prepared_args)
    p_4th = kg_agent_tools.prepare_tool_call(ctx, "kg_read_card", {"card_id": other_cards[3]}, "auto")
    assert p_4th is not None and p_4th.action == "approve" and p_4th.approval.risk_level == "cross_workspace"

    # capped_auto: char cap exceeded triggers approval
    big = kg_store.create_card(db, "Huge Other", workspace_id=ws_b["id"])
    kg_store.write_text(db, big, "z" * 900, {"items": [], "hand": []}, before={})
    kg_ai.save_settings(db, {"agent_guardrails": {"cross_workspace_read_max_chars": 600}})
    p_big = kg_agent_tools.prepare_tool_call(_ctx(db, data_root, ws_a["id"]), "kg_read_card", {"card_id": big}, "auto")
    assert p_big is not None and p_big.action == "approve" and p_big.approval.risk_level == "cross_workspace"


def test_cross_workspace_write_modes_and_material_caps(env) -> None:
    db, data_root = env
    ws_a = kg_workspaces.create_workspace(db, "A")
    ws_b = kg_workspaces.create_workspace(db, "B")
    card_b = kg_store.create_card(db, "Remote Card", workspace_id=ws_b["id"])
    ctx = _ctx(db, data_root, ws_a["id"])

    # disabled blocks even before approval card
    kg_ai.save_settings(db, {"agent_guardrails": {"cross_workspace_write_mode": "disabled"}})
    p_dis = kg_agent_tools.prepare_tool_call(ctx, "kg_update_card_meta", {"card_id": card_b, "title": "New"}, "auto")
    assert p_dis is not None and p_dis.action == "error"

    # ask upgrades auto policy to approval
    kg_ai.save_settings(db, {"agent_guardrails": {"cross_workspace_write_mode": "ask"}})
    p_ask = kg_agent_tools.prepare_tool_call(ctx, "kg_update_card_meta", {"card_id": card_b, "title": "New"}, "auto")
    assert p_ask is not None and p_ask.action == "approve" and p_ask.approval.risk_level == "cross_workspace"

    # auto allows non-destructive cross-ws write, but destructive STILL forces ask
    kg_ai.save_settings(db, {"agent_guardrails": {"cross_workspace_write_mode": "auto"}})
    p_auto = kg_agent_tools.prepare_tool_call(ctx, "kg_update_card_meta", {"card_id": card_b, "title": "New"}, "auto")
    assert p_auto is not None and p_auto.action == "run"
    p_br_auto = kg_agent_tools.prepare_tool_call(
        ctx,
        "kg_manage_branch",
        {"action": "create_branch", "owner_id": card_b, "title": "Sub", "kind": "child"},
        "auto",
    )
    assert p_br_auto is not None and p_br_auto.action == "run"
    p_del = kg_agent_tools.prepare_tool_call(ctx, "kg_delete_card", {"card_id": card_b}, "auto")
    assert p_del is not None and p_del.action == "approve" and p_del.approval.risk_level == "destructive"

    # shared material search/read limits intercepted by prepare_tool_call
    kg_ai.save_settings(db, {"agent_guardrails": {"material_search_limit": 5, "material_read_max_chars": 900}})
    pm_search = kg_agent_tools.prepare_tool_call(
        ctx,
        "materials_search_items",
        {"query": "x", "module": "textbook", "kind": "kp", "container_id": "c1", "limit": 20},
        "auto",
    )
    assert pm_search is not None and pm_search.prepared_args["limit"] == 5
    pm_read = kg_agent_tools.prepare_tool_call(
        ctx,
        "materials_read_item",
        {"container_id": "c1", "item_id": "i1", "source_type": "textbook_kp", "match_level": "direct", "max_chars": 4000},
        "auto",
    )
    assert pm_read is not None and pm_read.prepared_args["max_chars"] == 900


def test_cross_ws_read_historical_version_and_material_modes(env, tmp_path: Path) -> None:
    from backend.core import mapping_store, material_items

    db, data_root = env
    ws_a = kg_workspaces.create_workspace(db, "LocalWS")
    ws_b = kg_workspaces.create_workspace(db, "RemoteWS")
    cid = kg_store.create_card(db, "Versioned Remote", workspace_id=ws_b["id"])
    kg_store.write_text(db, cid, "V1 " + ("word " * 250), {"items": [], "hand": []}, before={})
    kg_store.write_text(db, cid, "V2 short", {"items": [], "hand": []}, before={})
    ver_id = kg_store.list_versions(db, cid)[0]["id"]

    kg_ai.save_settings(
        db,
        {"agent_guardrails": {"cross_workspace_read_mode": "capped_auto", "cross_workspace_read_max_chars": 500}},
    )
    ctx = _ctx(db, data_root, ws_a["id"], turn_state={})
    p_hist = kg_agent_tools.prepare_tool_call(
        ctx, "kg_read_card", {"card_id": cid, "version_id": ver_id}, "auto"
    )
    assert p_hist is not None and p_hist.action == "approve" and p_hist.approval.risk_level == "cross_workspace"

    # Materials compact vs full under cross-workspace char cap
    ws_dir = tmp_path / "GuardBook"
    (ws_dir / "parsed").mkdir(parents=True, exist_ok=True)
    (ws_dir / "parsed" / "book_full.md").write_text(
        '<a id="p0010"></a>\n<!-- pdf_page 1 printed_page 10 -->\n\n## 1 Ch\n\nBody.\n', encoding="utf-8"
    )
    book = db.create_workspace(
        module_type="textbook",
        slug="guardbook",
        title="GuardBook",
        subject="Chem",
        workspace_path=ws_dir,
        output_path=ws_dir / "output",
    )
    sec = material_items.read_sections(ws_dir)[0]
    items = [{"id": f"g-{i}", "kind": "fact", "text": "L" * 400, "page": 10 + i} for i in range(1, 5)]
    material_items.save(ws_dir, {"key": sec["key"], "rules": material_items.CHECK_RULES, "items": items, "corrections": []})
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
                "evidence": {"unit": sec["key"]},
            }
            for it in items
        ],
    )
    # Full mode exceeds 500 chars -> approval
    p_full = kg_agent_tools.prepare_tool_call(
        ctx, "kg_get_card_materials", {"card_id": cid, "mode": "full"}, "auto"
    )
    assert p_full is not None and p_full.action == "approve" and p_full.approval.risk_level == "cross_workspace"
    # Compact mode with limit=2 fits inside 500 chars -> auto run with max_chars budget
    p_cmp = kg_agent_tools.prepare_tool_call(
        ctx, "kg_get_card_materials", {"card_id": cid, "mode": "compact", "limit": 2}, "auto"
    )
    assert p_cmp is not None and p_cmp.action == "run"
    assert p_cmp.prepared_args["mode"] == "compact" and p_cmp.prepared_args["limit"] == 2
