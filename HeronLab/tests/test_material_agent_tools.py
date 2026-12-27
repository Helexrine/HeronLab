"""Tests for shared 3-step progressive read-only material retrieval tools."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from backend.core import module_registry
from backend.core.agent_tools import execute_tool, get_openai_tools
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.materials import Container, MaterialItem, MaterialSource, Unit
from backend.core.module_registry import ModuleManifest, register_module

TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp_mat_tools"


@pytest.fixture
def mat_env(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch):
    tmp = TMP_ROOT / request.node.name
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "data"))
    reset_db_singleton(db)
    monkeypatch.setattr(module_registry, "_MODULES", dict(module_registry._modules()))

    load_calls: list[tuple[str, tuple[str, ...]]] = []

    items_by_unit = {
        "u1": [
            MaterialItem(
                id="it-1",
                container_id="book-1",
                container_title="Physics 1",
                unit_key="u1",
                item_kind="definition",
                text="Conservation of momentum holds in an isolated system. " + ("Extra detail. " * 20),
                page=12,
                version="v1",
                chapter_no="1",
                details={"title": "Momentum Conservation"},
            ),
            MaterialItem(
                id="it-2",
                container_id="book-1",
                container_title="Physics 1",
                unit_key="u1",
                item_kind="example",
                text="Elastic collision between two carts.",
                page=15,
                version="v1",
                chapter_no="1",
                details={"title": "Cart Collision"},
            ),
        ],
        "u2": [
            MaterialItem(
                id="it-3",
                container_id="book-1",
                container_title="Physics 1",
                unit_key="u2",
                item_kind="law",
                text="Newton second law F = ma and momentum rate of change.",
                page=22,
                version="v1",
                chapter_no="2",
                details={"title": "Second Law"},
            ),
        ],
    }

    def _list_containers(_db):
        return [Container(id="book-1", title="Physics 1", folder_id="f1")]

    def _list_units(_db, container_id: str):
        if container_id != "book-1":
            return []
        return [
            Unit(
                key="ch1",
                label="Chapter 1",
                page=1,
                state="ready",
                item_count=0,
                children=[
                    Unit(key="u1", label="1.1 Momentum", page=10, state="ready", item_count=2),
                    Unit(key="u2", label="1.2 Force", page=20, state="ready", item_count=1),
                ],
            ),
            Unit(key="u3", label="1.3 Draft", page=30, state="not_prepared", item_count=0),
        ]

    def _load_items(_db, container_id: str, unit_keys: list[str]):
        load_calls.append((container_id, tuple(unit_keys)))
        out: list[MaterialItem] = []
        for k in unit_keys:
            out.extend(items_by_unit.get(k, []))
        return out

    def _item_detail(item: MaterialItem):
        return [
            ("core", f"CORE:{item.text}" * 10),
            ("derivation", "DERIV:" + ("x" * 1200)),
        ]

    src = MaterialSource(
        kind="fake_text_item",
        mapping_source_type="fake_book",
        match_level="direct",
        list_containers=_list_containers,
        list_units=_list_units,
        load_items=_load_items,
        item_detail=_item_detail,
        label=("假教材条目", "Fake Text Items"),
    )
    register_module(
        ModuleManifest(
            id="fake_src",
            name="Fake Src",
            description="",
            role="source",
            api_prefix="",
            supports_workspaces=False,
            supports_agent_dock=False,
            supports_directory_sidebar=False,
            materials=(src,),
        )
    )
    yield db, tmp, load_calls
    reset_db_singleton(None)


def test_material_tools_auto_attached_only_for_mapping_targets(mat_env) -> None:
    db, _tmp, _calls = mat_env
    expected = {"materials_list_sources", "materials_search_items", "materials_read_item"}
    kg_tools = {t["function"]["name"] for t in get_openai_tools(module_type="knowledge", db=db)}
    syl_tools = {t["function"]["name"] for t in get_openai_tools(module_type="syllabus", db=db)}
    tb_tools = {t["function"]["name"] for t in get_openai_tools(module_type="textbook", db=db)}
    quiz_tools = {t["function"]["name"] for t in get_openai_tools(module_type="quiz", db=db)}

    assert expected <= kg_tools
    assert expected <= syl_tools
    assert expected.isdisjoint(tb_tools)
    assert expected.isdisjoint(quiz_tools)


def test_three_step_progressive_lookup_and_turn_cache(mat_env) -> None:
    db, tmp, load_calls = mat_env
    common = {"db": db, "module_type": "knowledge", "workspace_id": "w1", "ws_root": tmp}
    turn_state: dict = {}

    # Step 1a: list sources & containers
    s1 = json.loads(
        execute_tool("materials_list_sources", {"module": "fake_src"}, turn_state=turn_state, **common)
    )
    assert s1["ok"] is True
    assert s1["sources"][0]["kind"] == "fake_text_item"
    assert s1["sources"][0]["containers"][0]["container_id"] == "book-1"

    # Step 1b: container_id without module/kind is rejected
    s1_err = json.loads(
        execute_tool("materials_list_sources", {"container_id": "book-1"}, turn_state=turn_state, **common)
    )
    assert s1_err["ok"] is False and s1_err["error"] == "SOURCE_REQUIRED"

    # Step 1c: full unit tree
    tree = json.loads(
        execute_tool(
            "materials_list_sources",
            {"module": "fake_src", "kind": "fake_text_item", "container_id": "book-1"},
            turn_state=turn_state,
            **common,
        )
    )
    assert tree["ok"] is True
    assert tree["units"][0]["unit_key"] == "ch1"
    assert len(tree["units"][0]["children"]) == 2

    # Step 2a: search without specifying book/container is rejected
    s2_err = json.loads(
        execute_tool("materials_search_items", {"query": "momentum"}, turn_state=turn_state, **common)
    )
    assert s2_err["ok"] is False and s2_err["error"] == "CONTAINER_REQUIRED"

    # Step 2b: search with book returns compact snippets and caches loaded items within the turn
    s2 = json.loads(
        execute_tool(
            "materials_search_items",
            {
                "query": "momentum",
                "module": "fake_src",
                "kind": "fake_text_item",
                "container_id": "book-1",
                "limit": 10,
            },
            turn_state=turn_state,
            **common,
        )
    )
    assert s2["ok"] is True
    assert s2["total_matched"] == 2
    assert len(s2["items"]) == 2
    assert len(s2["items"][0]["snippet"]) <= 160
    assert len(load_calls) == 1

    # Second search on same container reuses turn_state cache
    s2_again = json.loads(
        execute_tool(
            "materials_search_items",
            {
                "query": "collision",
                "module": "fake_src",
                "kind": "fake_text_item",
                "container_id": "book-1",
            },
            turn_state=turn_state,
            **common,
        )
    )
    assert s2_again["ok"] is True and s2_again["total_matched"] == 1
    assert len(load_calls) == 1

    # Step 3: read single item detail truncated cleanly to max_chars
    hit = s2["items"][0]
    s3 = json.loads(
        execute_tool(
            "materials_read_item",
            {
                "container_id": hit["container_id"],
                "item_id": hit["item_id"],
                "source_type": hit["source_type"],
                "match_level": hit["match_level"],
                "max_chars": 600,
            },
            turn_state=turn_state,
            **common,
        )
    )
    assert s3["ok"] is True
    assert s3["truncated"] is True
    assert sum(len(sec["markdown"]) for sec in s3["sections"]) <= 600
