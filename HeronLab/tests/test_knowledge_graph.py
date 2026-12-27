"""Knowledge cards: shared by reference, unique by name, sample data removable."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core import mapping_store, review
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.knowledge import store
from backend.modules.knowledge.sample import SAMPLE_CARDS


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
    initial_graph = client.get("/api/knowledge/graph").json()
    assert initial_graph["cards"] == []
    assert initial_graph["positions"] == {}
    assert "workspaces" in initial_graph
    assert client.post("/api/knowledge/sample").json() == {"created": len(SAMPLE_CARDS)}
    assert client.post("/api/knowledge/sample").json() == {"created": 0}

    cards = _cards(db)
    shared = cards["PCl₃"]["id"]
    assert shared in _branch(cards["磷"], "经典化合物")
    assert shared in _branch(cards["氯"], "经典化合物")
    assert [b["title"] for b in cards["氮族"]["branches"]] == ["特性", "元素", "氢化物", "适用规律"]
    kinds = {b["title"]: b["kind"] for t in ("氨", "导数", "氮族") for b in cards[t]["branches"]}
    assert kinds == {
        **dict.fromkeys(("相关", "依赖", "联系", "适用规律"), "related"),
        **dict.fromkeys(("特性", "元素", "氢化物"), "child"),
    }
    assert not cards["氮族"]["has_body"] and cards["PCl₃"]["has_body"]


def test_branches_from_before_levels_existed_get_a_kind(env) -> None:
    client, db = env
    client.post("/api/knowledge/sample")
    with db.connect() as conn:
        # This branch was not part of the sample back then.
        conn.execute("UPDATE kg_branches SET title = '联系' WHERE title = '适用规律'")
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


def _place(client: TestClient, **body: str) -> dict:
    return client.post("/api/knowledge/placements", json=body)


def test_cards_are_created_shared_moved_and_taken_out(env) -> None:
    client, db = env
    client.post("/api/knowledge/sample")
    cards = _cards(db)
    chlorine, phosphorus, shared = (cards[t]["id"] for t in ("氯", "磷", "PCl₃"))
    compounds = next(b["id"] for b in cards["氯"]["branches"] if b["title"] == "经典化合物")

    made = _place(client, owner_id=chlorine, title="HCl", branch_id=compounds).json()
    assert _branch(_cards(db)["氯"], "经典化合物")[-1] == made["card_id"]
    # An existing name, here an alias, is reused instead of making a second card.
    reused = _place(client, owner_id=made["card_id"], title="三氯化磷", branch_title="对比", kind="related")
    assert reused.json()["card_id"] == shared

    _place(client, owner_id=phosphorus, card_id=made["card_id"], branch_title="新分支", from_branch_id=compounds)
    cards = _cards(db)
    assert made["card_id"] not in _branch(cards["氯"], "经典化合物")
    new_branch = cards["磷"]["branches"][-1]
    assert (new_branch["title"], new_branch["kind"]) == ("新分支", "child")
    assert new_branch["card_ids"] == [made["card_id"]]

    client.delete(f"/api/knowledge/branches/{new_branch['id']}/cards/{made['card_id']}")
    assert client.patch(f"/api/knowledge/branches/{new_branch['id']}", json={"title": "特性"}).status_code == 409
    client.patch(f"/api/knowledge/branches/{new_branch['id']}", json={"title": "用途"})
    assert _branch(_cards(db)["磷"], "用途") == []
    client.delete(f"/api/knowledge/branches/{new_branch['id']}")
    cards = _cards(db)
    assert "HCl" in cards and len(cards["磷"]["branches"]) == 2
    # Cards whose branches were changed now belong to the user.
    client.delete("/api/knowledge/sample")
    assert set(_cards(db)) == {"HCl", "氯", "磷"}


def test_a_card_cannot_be_above_itself(env) -> None:
    client, db = env
    client.post("/api/knowledge/sample")
    before = store.get_graph(db)
    cards = _cards(db)
    group, element, shared = (cards[t]["id"] for t in ("氮族", "磷", "PCl₃"))
    assert _place(client, owner_id=shared, card_id=group, branch_title="x").status_code == 400
    assert _place(client, owner_id=shared, card_id=shared, branch_title="x", kind="related").status_code == 400
    assert client.post(f"/api/knowledge/cards/{shared}/merge", json={"into": group}).status_code == 400
    assert _place(client, owner_id="nope", title="y", branch_title="x").status_code == 404
    assert store.get_graph(db) == before
    assert _place(client, owner_id=shared, card_id=element, branch_title="x", kind="related").status_code == 200


def test_names_can_change_but_stay_unique(env) -> None:
    client, db = env
    client.post("/api/knowledge/sample")
    card_id = _cards(db)["PCl₃"]["id"]
    url = f"/api/knowledge/cards/{card_id}"
    assert client.patch(url, json={"title": "PCl5"}).status_code == 409
    assert client.patch(url, json={"title": "  "}).status_code == 400
    client.patch(url, json={"title": "三氯化磷", "aliases": ["PCl₃", "pcl3"]})
    card = _cards(db)["三氯化磷"]
    assert (card["id"], card["aliases"]) == (card_id, ["PCl₃"])
    assert client.post("/api/knowledge/cards", json={"title": "Phosphorus trichloride"}).status_code == 200


def test_merging_keeps_everything_and_deleting_keeps_the_others(env) -> None:
    client, db = env
    store.add_missing_cards(
        db,
        [
            {"title": "A", "body": "a", "branches": {"b": ["X"]}},
            {"title": "B", "aliases": ["B2"], "body": "b", "branches": {"b": ["X", "Y"], "c": ["Y"]}},
            {"title": "X", "related": {"r": ["B"]}},
            {"title": "Y"},
            {"title": "P", "branches": {"b": ["B", "A"]}},
        ],
    )
    ids = {t: c["id"] for t, c in _cards(db).items()}
    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "w",
                "source_id": "kp",
                "target_type": "kg_entry",
                "target_id": ids["B"],
                "match_level": "refined",
            }
        ],
    )
    client.post(f"/api/knowledge/cards/{ids['B']}/merge", json={"into": ids["A"]})
    cards = _cards(db)
    assert set(cards) == {"A", "X", "Y", "P"}
    assert cards["A"]["aliases"] == ["B", "B2"]
    assert _branch(cards["A"], "b") == [ids["X"], ids["Y"]] and _branch(cards["A"], "c") == [ids["Y"]]
    assert _branch(cards["P"], "b") == [ids["A"]] and _branch(cards["X"], "r") == [ids["A"]]
    assert store.get_card_body(db, ids["A"]) == "a\n\n---\n\nb"
    assert [m["target_id"] for m in mapping_store.list_by_target(db, target_type="kg_entry")] == [ids["A"]]

    client.delete(f"/api/knowledge/cards/{ids['A']}")
    cards = _cards(db)
    assert set(cards) == {"X", "Y", "P"} and _branch(cards["P"], "b") == []
    assert mapping_store.list_by_target(db, target_type="kg_entry") == []
    assert client.delete(f"/api/knowledge/cards/{ids['A']}").status_code == 404


def test_dragged_positions_last_until_their_node_is_gone(env) -> None:
    client, db = env
    client.post("/api/knowledge/sample")
    cards = _cards(db)
    group, element = cards["氮族"]["id"], cards["磷"]["id"]
    branch = next(b["id"] for b in cards["氮族"]["branches"] if b["title"] == "元素")
    url = f"/api/knowledge/cards/{group}/positions"
    keys = [f"root/{branch}", f"root/{branch}/{element}", f"root/{branch}/{element}/x"]
    for key in keys:
        assert client.put(url, json={"node_key": key, "dx": 1, "dy": 1, "side": "down"}).status_code == 200
    client.put(url, json={"node_key": keys[0], "dx": -300.5, "dy": 40, "side": "left"})
    assert store.get_graph(db)["positions"][group][keys[0]] == [-300.5, 40, "left"]
    assert client.put(url.replace(group, "nope"), json={"node_key": "root", "dx": 0, "dy": 0, "side": "up"}).status_code == 404

    client.delete(f"/api/knowledge/branches/{branch}/cards/{element}")
    assert list(store.get_graph(db)["positions"][group]) == [keys[0]]
    assert client.delete(url).json()["positions"] == {}
    client.put(url, json={"node_key": keys[0], "dx": 1, "dy": 1, "side": "down"})
    client.delete(f"/api/knowledge/cards/{group}")
    assert store.get_graph(db)["positions"] == {}


def test_reset_positions_keep_sides_preserves_root_branch_sides(env) -> None:
    client, db = env
    client.post("/api/knowledge/sample")
    cards = _cards(db)
    group, element = cards["氮族"]["id"], cards["磷"]["id"]
    branch = next(b["id"] for b in cards["氮族"]["branches"] if b["title"] == "元素")
    url = f"/api/knowledge/cards/{group}/positions"
    root_key = f"root/{branch}"
    child_key = f"root/{branch}/{element}"
    parent_key = f"root/parents/{element}"
    client.put(url, json={"node_key": root_key, "dx": 320, "dy": -40, "side": "right"})
    client.put(url, json={"node_key": child_key, "dx": 100, "dy": 50, "side": "right"})
    client.put(url, json={"node_key": parent_key, "dx": 10, "dy": -80, "side": "up"})

    res = client.delete(f"{url}?keep_sides=1")
    assert res.status_code == 200
    saved = res.json()["positions"][group]
    assert saved == {root_key: [0, 0, "right"]}

    # Root branch pinned to "up" is not kept on keep_sides reset.
    client.put(url, json={"node_key": root_key, "dx": 0, "dy": -120, "side": "up"})
    res2 = client.delete(f"{url}?keep_sides=1")
    assert res2.status_code == 200
    assert group not in res2.json()["positions"]


_CARD_TABLES = (
    "kg_cards", "kg_card_names", "kg_branches", "kg_branch_items", "kg_positions",
    "knowledge_mappings", "review_schedule", "review_log",
)


def _tables(db: HeronDB) -> dict[str, list]:
    """Every row a card can own, without the log's own numbering."""
    with db.connect() as conn:
        return {
            table: sorted(
                tuple(sorted((k, v) for k, v in dict(r).items() if (table, k) != ("review_log", "id")))
                for r in conn.execute(f"SELECT * FROM {table}")
            )
            for table in _CARD_TABLES
        }


def test_a_deleted_card_comes_back_as_it_was(env) -> None:
    client, db = env
    owner, card, first, last = (store.create_card(db, t) for t in ("owner", "card", "first", "last"))
    store.save_card_body(db, card, "text")
    store.rename_card(db, card, "card", ["alias"])
    store.place_card(db, owner, card_id=first, branch_title="parts")
    store.place_card(db, owner, card_id=card, branch_title="parts")
    store.place_card(db, owner, card_id=last, branch_title="parts")
    store.place_card(db, card, card_id=last, branch_title="below")
    store.save_position(db, card, f"x/{card}", 1.0, 2.0, "right")
    store.save_position(db, owner, f"b/{card}", 3.0, 4.0, "left")
    mapping_store.upsert_mappings(
        db,
        [{"source_type": "textbook_kp", "source_workspace_id": "w", "source_id": "kp",
          "target_type": "kg_entry", "target_id": card, "match_level": "refined"}],
    )
    store.set_review(db, card, "add")
    review.rate(db, "knowledge", card, 3, review.ReviewOptions())
    before = _tables(db)

    token = client.delete(f"/api/knowledge/cards/{card}").json()["undo_token"]
    assert card not in {c["id"] for c in store.get_graph(db)["cards"]}
    assert _tables(db)["knowledge_mappings"] == [] and _tables(db)["review_log"] == []

    # Its name is taken in the meantime: nothing comes back.
    other = store.create_card(db, "Alias")
    meanwhile = _tables(db)
    refused = client.post("/api/knowledge/cards/restore", json={"undo_token": token})
    assert (refused.status_code, refused.json()["detail"]) == (409, "name_taken:alias")
    assert _tables(db) == meanwhile
    store.delete_card(db, other)

    assert client.post("/api/knowledge/cards/restore", json={"undo_token": token}).status_code == 200
    assert _tables(db) == before
    assert client.post("/api/knowledge/cards/restore", json={"undo_token": token}).status_code == 404


def test_undoing_a_delete_cannot_make_a_loop(env) -> None:
    _, db = env
    top, middle, low = (store.create_card(db, t) for t in ("top", "middle", "low"))
    store.place_card(db, top, card_id=middle, branch_title="parts")
    store.place_card(db, middle, card_id=low, branch_title="parts")
    token = store.delete_card(db, middle)
    store.place_card(db, low, card_id=top, branch_title="parts")
    before = _tables(db)

    with pytest.raises(store.RestoreBlockedError, match="rearranged"):
        store.restore_card(db, token)
    assert _tables(db) == before


def test_cards_deleted_one_after_another_all_come_back(env) -> None:
    _, db = env
    top, low = store.create_card(db, "top"), store.create_card(db, "low")
    store.place_card(db, top, card_id=low, branch_title="parts")
    before = _tables(db)

    # Undone newest first, whichever of the two ends of a link went first.
    for order in ((top, low), (low, top)):
        tokens = [store.delete_card(db, card_id) for card_id in order]
        for token in reversed(tokens):
            store.restore_card(db, token)
        assert _tables(db) == before


def test_a_branch_goes_into_review_with_everything_below_it(env) -> None:
    client, db = env
    client.post("/api/knowledge/sample")
    nitrogen = _cards(db)["氮族"]
    branch = {b["title"]: b for b in nitrogen["branches"]}

    first = client.post(f"/api/knowledge/branches/{branch['元素']['id']}/review").json()
    in_review = {c["id"] for c in first["graph"]["cards"] if c["review"] == "active"}
    assert set(first["added"]) == in_review
    assert _cards(db)["PCl₃"]["id"] in in_review  # filed below 磷, not in the branch itself
    assert first["without_text"] > 0

    again = client.post(f"/api/knowledge/branches/{branch['元素']['id']}/review").json()
    assert again["added"] == []

    back = client.post("/api/knowledge/review/pause", json={"card_ids": first["added"]}).json()
    assert not [c for c in back["cards"] if c["review"] == "active"]

    # A related branch has no level below it.
    related = client.post(f"/api/knowledge/branches/{branch['适用规律']['id']}/review").json()
    assert set(related["added"]) <= set(branch["适用规律"]["card_ids"])
    assert client.post("/api/knowledge/branches/none/review").status_code == 404


def test_empty_branch_create_update_kind_and_reorder(env) -> None:
    client, db = env
    top = store.create_card(db, "Top")
    mid = store.create_card(db, "Mid")
    low = store.create_card(db, "Low")
    store.place_card(db, top, card_id=mid, branch_title="children")
    store.place_card(db, mid, card_id=low, branch_title="children")

    # Create empty child and related branches
    res_child = client.post(f"/api/knowledge/cards/{low}/branches", json={"title": "Placeholder"})
    assert res_child.status_code == 200
    b_child = res_child.json()["branch_id"]
    res_rel = client.post(f"/api/knowledge/cards/{low}/branches", json={"title": "Refs", "kind": "related"})
    assert res_rel.status_code == 200
    b_rel = res_rel.json()["branch_id"]

    # Reject duplicate, blank, and missing card
    assert client.post(f"/api/knowledge/cards/{low}/branches", json={"title": "Placeholder"}).status_code == 409
    assert client.post(f"/api/knowledge/cards/{low}/branches", json={"title": "  "}).status_code == 400
    assert client.post("/api/knowledge/cards/missing/branches", json={"title": "X"}).status_code == 404

    branches = _cards(db)["Low"]["branches"]
    assert [(b["id"], b["title"], b["kind"], b["card_ids"]) for b in branches] == [
        (b_child, "Placeholder", "child", []),
        (b_rel, "Refs", "related", []),
    ]

    # Empty patch rejected; rename and kind switching work when acyclic
    assert client.patch(f"/api/knowledge/branches/{b_child}", json={}).status_code == 400
    assert client.patch(f"/api/knowledge/branches/{b_child}", json={"title": "Notes"}).status_code == 200
    assert client.patch(f"/api/knowledge/branches/{b_child}", json={"kind": "related"}).status_code == 200
    assert client.patch(f"/api/knowledge/branches/{b_child}", json={"kind": "child"}).status_code == 200

    # Adding direct parent or transitive grandparent to a related branch blocks switch to child
    client.post("/api/knowledge/placements", json={"owner_id": low, "card_id": mid, "branch_id": b_rel})
    assert client.patch(f"/api/knowledge/branches/{b_rel}", json={"kind": "child"}).status_code == 400
    client.delete(f"/api/knowledge/branches/{b_rel}/cards/{mid}")
    client.post("/api/knowledge/placements", json={"owner_id": low, "card_id": top, "branch_id": b_rel})
    assert client.patch(f"/api/knowledge/branches/{b_rel}", json={"kind": "child"}).status_code == 400

    # Reorder branches
    assert client.put(
        f"/api/knowledge/cards/{low}/branches/order", json={"branch_ids": [b_rel, b_child]}
    ).status_code == 200
    assert [b["id"] for b in _cards(db)["Low"]["branches"]] == [b_rel, b_child]

    # Reject mismatched / duplicate IDs and missing card
    assert client.put(
        f"/api/knowledge/cards/{low}/branches/order", json={"branch_ids": [b_rel, b_rel]}
    ).status_code == 400
    assert client.put(
        f"/api/knowledge/cards/{low}/branches/order", json={"branch_ids": [b_rel]}
    ).status_code == 400
    assert client.put(
        "/api/knowledge/cards/missing/branches/order", json={"branch_ids": []}
    ).status_code == 404


def test_reset_positions_keep_sides_direct_related(env) -> None:
    client, db = env
    center = store.create_card(db, "Center")
    rel = store.create_card(db, "Rel")
    branch_id = store.create_branch(db, center, "Child", "child")
    store.place_card(db, center, card_id=rel, branch_title="Related", kind="related")

    store.save_position(db, center, f"root/{branch_id}", 120.0, 40.0, "left")
    store.save_position(db, center, f"root/related/{rel}", 240.0, 80.0, "right")
    store.save_position(db, center, f"root/related/{rel}/nested", 10.0, 10.0, "right")
    store.save_position(db, center, "root/parents/p1", 0.0, -90.0, "up")

    res = client.delete(f"/api/knowledge/cards/{center}/positions?keep_sides=1")
    assert res.status_code == 200
    saved = res.json()["positions"].get(center, {})
    assert saved == {
        f"root/{branch_id}": [0.0, 0.0, "left"],
        f"root/related/{rel}": [0.0, 0.0, "right"],
    }


def test_knowledge_display_settings_validation(env) -> None:
    client, _ = env
    initial = client.get("/api/knowledge/mapping/settings")
    assert initial.status_code == 200
    cfg = initial.json()["settings"]
    assert cfg["related_display_mode"] == "auto"
    assert cfg["related_collapse_threshold"] == 6
    assert cfg["reader_header_style"] == "two-row"

    # Persist valid values and clamp threshold bounds
    res = client.put(
        "/api/knowledge/mapping/settings",
        json={
            "related_display_mode": "direct",
            "related_collapse_threshold": 999,
            "reader_header_style": "single-row",
        },
    )
    assert res.status_code == 200
    updated = res.json()["settings"]
    assert updated["related_display_mode"] == "direct"
    assert updated["related_collapse_threshold"] == 50
    assert updated["reader_header_style"] == "single-row"

    # Invalid enum values are ignored; threshold clamps lower bound to 1
    res2 = client.put(
        "/api/knowledge/mapping/settings",
        json={
            "related_display_mode": "invalid",
            "related_collapse_threshold": 0,
            "reader_header_style": "bogus",
        },
    )
    assert res2.status_code == 200
    kept = res2.json()["settings"]
    assert kept["related_display_mode"] == "direct"
    assert kept["related_collapse_threshold"] == 1
    assert kept["reader_header_style"] == "single-row"


