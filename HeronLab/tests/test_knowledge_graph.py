"""Knowledge cards: shared by reference, unique by name, sample data removable."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core import knowledge_store as store
from backend.core import mapping_store
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.knowledge_sample import SAMPLE_CARDS
from backend.main import create_app


@pytest.fixture
def env(tmp_path: Path):
    db = HeronDB(db_path=tmp_path / "heron.db")
    db.set_global_setting("data_root", str(tmp_path / "data"))
    reset_db_singleton(db)
    yield TestClient(create_app(), base_url="http://127.0.0.1"), db
    reset_db_singleton(None)


def _cards(db: HeronDB) -> dict[str, dict]:
    return {c["title"]: c for c in store.get_graph(db)["cards"]}


def _branch(card: dict, title: str) -> list[str]:
    return next(b["card_ids"] for b in card["branches"] if b["title"] == title)


def test_sample_loads_once_and_shares_one_card(env) -> None:
    client, db = env
    assert client.get("/api/knowledge/graph").json() == {"cards": []}
    assert client.post("/api/knowledge/sample").json() == {"created": len(SAMPLE_CARDS)}
    assert client.post("/api/knowledge/sample").json() == {"created": 0}

    cards = _cards(db)
    shared = cards["PCl₃"]["id"]
    assert shared in _branch(cards["磷"], "经典化合物")
    assert shared in _branch(cards["氯"], "经典化合物")
    assert [b["title"] for b in cards["氮族"]["branches"]] == ["特性", "元素"]
    kinds = {b["title"]: b["kind"] for t in ("氨", "导数", "氮族") for b in cards[t]["branches"]}
    assert kinds == {"相关": "related", "依赖": "related", "联系": "related", "特性": "child", "元素": "child"}
    assert not cards["氮族"]["has_body"] and cards["PCl₃"]["has_body"]


def test_branches_from_before_levels_existed_get_a_kind(env) -> None:
    client, db = env
    client.post("/api/knowledge/sample")
    before = store.get_graph(db)
    with db.connect() as conn:
        conn.execute("ALTER TABLE kg_branches DROP COLUMN kind")
    assert store.get_graph(HeronDB(db_path=db.db_path)) == before


def test_every_name_belongs_to_one_card(env) -> None:
    _, db = env
    store.add_missing_cards(db, [{"title": "PCl₃", "aliases": ["三氯化磷"], "body": "mine"}])
    assert store.add_missing_cards(
        db,
        [
            {"title": "pcl3", "body": "other"},
            {"title": "三氯化磷", "body": "other"},
            {"title": "氯", "branches": {"经典化合物": ["三氯化磷"]}},
        ],
    ) == 1
    cards = _cards(db)
    assert set(cards) == {"PCl₃", "氯"}
    assert _branch(cards["氯"], "经典化合物") == [cards["PCl₃"]["id"]]
    assert store.get_card_body(db, cards["PCl₃"]["id"]) == "mine"


def test_a_bad_reference_adds_nothing(env) -> None:
    _, db = env
    with pytest.raises(ValueError, match="Unknown card"):
        store.add_missing_cards(db, [{"title": "A", "branches": {"b": ["missing"]}}])
    assert _cards(db) == {}


def test_body_edits_are_kept_when_the_sample_is_removed(env) -> None:
    client, db = env
    client.post("/api/knowledge/sample")
    cards = _cards(db)
    edited, untouched, removed = cards["氨"]["id"], cards["硝酸"]["id"], cards["PCl₃"]["id"]
    url = f"/api/knowledge/cards/{edited}/body"
    assert client.put(url, json={"body": "# mine"}).status_code == 200
    assert client.get(url).json() == {"body": "# mine"}
    # Saving without a change does not turn a sample card into a user card.
    same = f"/api/knowledge/cards/{untouched}/body"
    client.put(same, json=client.get(same).json())
    assert client.put("/api/knowledge/cards/nope/body", json={"body": ""}).status_code == 404

    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "w",
                "source_id": f"kp-{target}",
                "target_type": "kg_entry",
                "target_id": target,
                "match_level": "refined",
            }
            for target in (edited, removed)
        ],
    )
    client.delete("/api/knowledge/sample")
    assert set(_cards(db)) == {"氨"}
    assert _branch(_cards(db)["氨"], "相关") == []
    left = mapping_store.list_by_target(db, target_type="kg_entry")
    assert [m["target_id"] for m in left] == [edited]
