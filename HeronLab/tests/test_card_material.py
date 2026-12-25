"""A second book on cards that already have a text: material, repeats, updates and earlier texts."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_textbook_to_cards import BOOK, Model, extract
from test_textbook_to_cards import book as make_book

from backend.core import mapping_store, material_items
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.knowledge import ai as kg_ai
from backend.modules.knowledge import citations, updates
from backend.modules.knowledge import runs as kg_runs
from backend.modules.knowledge import store as knowledge_store
from backend.modules.knowledge.material import CardText


@pytest.fixture()
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HERON_DATA_ROOT", str(tmp_path))
    monkeypatch.setattr(kg_ai, "model_for", lambda _db, _step: ("model", "model"))
    database = HeronDB(tmp_path / "heron.db")
    reset_db_singleton(database)
    yield database
    reset_db_singleton(None)


@pytest.fixture()
def client(db: HeronDB) -> TestClient:
    return TestClient(create_app())


def book(db: HeronDB, tmp_path: Path, title: str) -> dict[str, Any]:
    """A book that says what the items below say, so that nothing about them is doubtful."""
    workspace = make_book(db, tmp_path, title)
    said = "\n\n".join(i["text"] for i in (*FIRST["items"], *SECOND["items"]))
    text = BOOK.replace("Thermal stability falls", f"{said}\n\nThermal stability falls")
    (Path(workspace["workspace_path"]) / "parsed" / "book_full.md").write_text(text, encoding="utf-8")
    return workspace


def items(*texts: str) -> dict[str, Any]:
    return {"items": [{"kind": "fact", "text": t, "page": 513 + n % 2} for n, t in enumerate(texts)], "suspects": []}


FIRST = items("Ammonia boils at 239.7 K.", "Ammonia is a weak base.", "Ammonia is a colourless gas.")
SECOND = items(
    "Ammonia boils at 240 K.", "Ammonia is a weak base.", "Liquid ammonia dissolves sodium.", "NH3 has no colour.",
)
TEXT = (
    "**Physical.** Ammonia boils at 239.7 K [#1]. It is a colourless gas [#3].\n\n"
    "**Base.** It is a weak base [#2].\n\n| a | b |\n| - | - |\n| 1 | 2 [#1,3] |"
)


def confirm(db: HeronDB, workspace: dict[str, Any], key: str, *answers: Any) -> tuple[str, Model]:
    """A pass that maps a whole section to Ammonia."""
    count = len(material_items.load(Path(workspace["workspace_path"]), key)["items"])  # type: ignore[index]
    run = kg_runs.create_run(db, [{"workspace_id": workspace["id"], "key": key}])["id"]
    model = Model(
        {"cards": [{"title": "Ammonia", "aliases": ["NH3"], "items": []}], "reply": ""},
        {"assignments": [{"item": n, "cards": ["k1"], "confident": True} for n in range(1, count + 1)]},
        *answers,
    )
    asyncio.run(kg_ai.propose_cards(db, model, run))
    kg_runs.confirm_cards(db, run)
    asyncio.run(kg_ai.assign_items(db, model, run))
    return run, model


def write(db: HeronDB, model: Model, run: str, feedback: str = "") -> dict[str, Any]:
    asyncio.run(kg_ai.write_card(db, model, run, "k1", feedback))
    return kg_runs.view(db, run)["cards"][0]["draft"]


def first_book(db: HeronDB, tmp_path: Path) -> tuple[str, str, dict[str, Any], str]:
    greenwood = book(db, tmp_path, "Greenwood")
    key = extract(db, greenwood, FIRST)
    run, model = confirm(db, greenwood, key, {"markdown": TEXT})
    write(db, model, run)
    kg_runs.write_draft(db, run, "k1", "replace")
    return kg_runs.get_run(db, run)["cards"][0]["card_id"], run, greenwood, key


# Old items are 5 to 7 in the second pass.
REPEATS = {"repeats": [
    {"items": [1, 5], "type": "differs", "confident": True, "note": "沸点"},
    {"items": [4, 7], "type": "same", "confident": True, "note": "无色"},
]}
EDITS = {"edits": [
    {"after": 2, "markdown": "**Solvent.** It dissolves sodium [#3]."},
    {"after": 3, "markdown": "**Boiling point.** 239.7 K [#5] or 240 K [#1]."},
]}


def second_book(db: HeronDB, tmp_path: Path, *answers: Any) -> tuple[str, Model, dict[str, Any], str]:
    housecroft = book(db, tmp_path, "Housecroft")
    key = extract(db, housecroft, SECOND)
    run, model = confirm(db, housecroft, key, *answers)
    return run, model, housecroft, key


def states(client: TestClient, card: str) -> dict[str, str]:
    return {i["short"] + " " + i["text"]: i["state"] for i in client.get(f"/api/knowledge/cards/{card}/material").json()["items"]}


def test_a_second_book_joins_the_text(db: HeronDB, tmp_path: Path, client: TestClient) -> None:
    card, first, _, _ = first_book(db, tmp_path)
    written = knowledge_store.get_card_body(db, card) or ""
    # The user adds a paragraph and changes another.
    by_hand = written.replace("**Base.** It is", "**Base.** In water it is") + "\n\nMy own note, with a  double space."
    knowledge_store.save_card_body(db, card, by_hand)

    run, model, _, _ = second_book(db, tmp_path, REPEATS, EDITS)
    assert "OLD:" in model.requests[-1] and "Ammonia is a weak base." in model.requests[-1].split("OLD:")[1]
    assert "Ammonia is a weak base." not in model.requests[-1].split("OLD:")[0]  # the same words need no model
    view = kg_runs.view(db, run)
    assert [i["n"] for i in view["items"]] == [1, 2, 3, 4] and view["missing"] == 0
    assert {i["n"]: i["book"] for i in view["others"]} == dict.fromkeys([5, 6, 7], "Greenwood")
    found = {tuple(d["ns"]): (d["type"], d["status"], d["cross"]) for d in view["duplicates"]}
    assert found == {(2, 6): ("same", "approved", True), (4, 7): ("same", "approved", True), (1, 5): ("differs", "", True)}
    assert set(states(client, card).values()) == {"written", "new"}

    draft = write(db, model, run)
    asked = model.requests[-1]
    assert "[B2, locked]" in asked and "[B4, locked]" in asked and "[B1]" in asked
    assert "=== NEW ITEMS ===\n[1]" in asked and "[2]" not in asked.split("=== NEW ITEMS ===")[1].split("===")[0]
    assert "Differ, show side by side: 1, 5" in asked
    assert knowledge_store.get_card_body(db, card) == by_hand  # a draft changes nothing

    assert draft["kept"] == {"total": len(citations.links(by_hand)), "lost": []}
    assert draft["added"] == {"total": 4, "used": 4} and not draft["unused"] and not draft["unsupported"]
    assert draft["differs"] == {"shown": 1, "missing": []} and not draft["outdated"]
    assert [s["kind"] for s in draft["segments"]] == ["cited", "cited", "added", "same", "added", "same"]
    assert draft["books"] == [
        {"book": "Greenwood", "total": 3, "new": 0, "same": 0}, {"book": "Housecroft", "total": 4, "new": 4, "same": 2},
    ]

    kg_runs.write_draft(db, run, "k1", "replace")
    body = knowledge_store.get_card_body(db, card) or ""
    assert "**Base.** In water it is a weak base [G p. 514]" in body and "[H p. 514]" in body
    assert "\n\nMy own note, with a  double space." in body and "[#" not in body.replace("](#src", "")
    assert not citations.lost(by_hand, body)
    assert set(states(client, card).values()) == {"written"}
    assert client.get("/api/knowledge/material-changes").json() == {}

    # Both earlier texts are there, the one changed by hand too, and come back to the byte.
    versions = client.get(f"/api/knowledge/cards/{card}/versions").json()
    assert [v["body"] for v in versions] == [by_hand, written]
    client.post(f"/api/knowledge/cards/{card}/versions/{versions[0]['id']}/restore")
    assert (knowledge_store.get_card_body(db, card) or "").encode() == by_hand.encode()
    assert "new" in states(client, card).values()
    versions = client.get(f"/api/knowledge/cards/{card}/versions").json()
    assert versions[0]["body"] == body

    # The user's blocks stay the user's in the next update.
    text = kg_runs.material_of(db).text(card)
    assert [b.locked for b in updates.split(text)] == [False, True, False, True]


def test_what_was_written_stays_after_a_pass_is_forgotten(db: HeronDB, tmp_path: Path, client: TestClient) -> None:
    card, first, _, _ = first_book(db, tmp_path)
    run, model, _, _ = second_book(db, tmp_path, REPEATS, EDITS)
    before = states(client, card)
    for forgotten in (first, run):
        client.delete(f"/api/knowledge/mapping/runs/{forgotten}")
    assert states(client, card) == before and len(before) == 7
    assert kg_runs.material_of(db).same_as(next(iter(kg_runs.material_of(db).text(card).cited)))
    assert {r["type"] for r in knowledge_store.kept_repeats(db)} == {"same"}


def forget_new_columns(db: HeronDB) -> None:
    """The data as the version before left it: no kept texts, no units, no items in links."""
    with db.connect() as conn:
        for row in conn.execute("SELECT id, body_md FROM kg_cards").fetchall():
            conn.execute("UPDATE kg_cards SET body_md = ? WHERE id = ?", (citations.plain(row["body_md"]), row["id"]))
        conn.execute("DELETE FROM kg_card_versions")
        conn.execute("UPDATE knowledge_mappings SET evidence_json = json_remove(evidence_json, '$.unit')")


def test_texts_from_before_are_read_from_their_drafts(db: HeronDB, tmp_path: Path, client: TestClient) -> None:
    card, first, greenwood, key = first_book(db, tmp_path)
    forget_new_columns(db)
    body = knowledge_store.get_card_body(db, card)
    with db.connect() as conn:
        mappings = [tuple(r) for r in conn.execute("SELECT * FROM knowledge_mappings")]
    assert set(states(client, card).values()) == {"written"}
    assert client.get("/api/knowledge/material-changes").json() == {}
    assert knowledge_store.get_card_body(db, card) == body
    with db.connect() as conn:
        assert [tuple(r) for r in conn.execute("SELECT * FROM knowledge_mappings")] == mappings
    assert client.get(f"/api/knowledge/cards/{card}/versions").json() == []

    kg_runs.delete_run(db, first)
    assert set(states(client, card).values()) == {"written"}

    # Extracting again gives the items new ids: the card says so, and its text stays.
    extract(db, greenwood, FIRST)
    assert set(states(client, card).values()) == {"gone"}
    assert client.get("/api/knowledge/material-changes").json() == {card: {"changed": 0, "new": 0, "gone": 3}}
    assert knowledge_store.get_card_body(db, card) == body

    # The same words mapped again only move the sources; no model is asked for that.
    run, model = confirm(db, greenwood, key)
    draft = write(db, model, run)
    assert not model.answers and [s["kind"] for s in draft["segments"]] == ["same"] * 3
    kg_runs.write_draft(db, run, "k1", "replace")
    assert citations.plain(knowledge_store.get_card_body(db, card) or "") == body
    assert client.get("/api/knowledge/material-changes").json() == {}


def test_an_edited_item_marks_the_card(
    db: HeronDB, tmp_path: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    card, _, greenwood, key = first_book(db, tmp_path)
    path = Path(greenwood["workspace_path"])
    data = material_items.load(path, key)
    assert data
    data["items"][0]["text"] = "Ammonia boils at 239.8 K."
    material_items.save(path, data)
    assert client.get("/api/knowledge/material-changes").json() == {card: {"changed": 1, "new": 0, "gone": 0}}
    assert states(client, card)["G Ammonia boils at 239.8 K."] == "changed"

    run = kg_runs.create_update(db, card)["id"]
    assert kg_runs.list_runs(db)[0]["update_of"] == "Ammonia"
    fixed = {"edits": [
        {"replace": 1, "markdown": "**Physical.** Ammonia boils at 239.8 K [#1]. It is a colourless gas [#3]."},
    ]}
    draft = write(db, Model(fixed), run)
    assert [i["was"] for i in draft["changed_left"]] == []
    kg_runs.write_draft(db, run, "k1", "replace")
    assert client.get("/api/knowledge/material-changes").json() == {}

    # Or the user finds that nothing has to be done.
    data["items"][0]["text"] = "Ammonia boils at 239.80 K."
    material_items.save(path, data)
    assert client.get("/api/knowledge/material-changes").json()
    body = knowledge_store.get_card_body(db, card)
    client.post(f"/api/knowledge/cards/{card}/material/settle")
    assert client.get("/api/knowledge/material-changes").json() == {}
    assert knowledge_store.get_card_body(db, card) == body


def test_merging_deleting_and_undoing_keep_the_earlier_texts(db: HeronDB, tmp_path: Path, client: TestClient) -> None:
    card, _, _, _ = first_book(db, tmp_path)
    body = knowledge_store.get_card_body(db, card) or ""
    knowledge_store.save_card_body(db, card, body + "\n\nMine.")
    kg_runs.material_of(db).keep_sources(card, always=True)
    versions = knowledge_store.list_versions(db, card)
    assert [v["body"] for v in versions] == [body]
    token = client.delete(f"/api/knowledge/cards/{card}").json()["undo_token"]
    client.post("/api/knowledge/cards/restore", json={"undo_token": token})
    assert knowledge_store.list_versions(db, card) == versions

    into = knowledge_store.create_card(db, "氨")
    knowledge_store.save_card_body(db, into, "手写")
    client.post(f"/api/knowledge/cards/{card}/merge", json={"into": into})
    assert set(states(client, into).values()) == {"written"}
    assert {"手写", body, body + "\n\nMine."} == {v["body"] for v in knowledge_store.list_versions(db, into)}
    text = kg_runs.material_of(db).text(into)
    assert text.hand == ["手写", "---", "Mine."] or text.hand == ["手写", "Mine."]


def test_an_update_may_not_touch_what_is_there(db: HeronDB) -> None:
    text = CardText("One [G p. 1](#src/b/1/i1).\n\nMine.", "One [G p. 1](#src/b/1/i1).\n\nMine.", {}, {"One [G p. 1](#src/b/1)."})
    blocks, numbers = updates.split(text), {"b/i1": 1, "b/i2": 2}
    problem = lambda *edits: updates.check({"edits": list(edits)}, blocks, numbers, required=True)  # noqa: E731
    assert not problem({"replace": 1, "markdown": "One [#1]. Two [#2]."}, {"after": 0, "markdown": "New [#2]."})
    assert "locked" in problem({"replace": 2, "markdown": "Theirs."})
    assert "no longer cites" in problem({"replace": 1, "markdown": "Two [#2]."})
    assert "no item 9" in problem({"after": 1, "markdown": "Nine [#9]."})
    assert "no block" in problem({"after": 3, "markdown": "x"}) and "no block" in problem({"replace": 0, "markdown": "x"})
    assert problem() and problem({"after": 1, "replace": 1, "markdown": "x"})
    new = updates.join(updates.apply([{"after": 0, "markdown": "Top"}, {"after": 2, "markdown": "End"}], blocks))
    assert new == f"Top\n\n{text.body}\n\nEnd"


def test_same_needs_everything_the_new_item_says(db: HeronDB, tmp_path: Path) -> None:
    card, _, _, _ = first_book(db, tmp_path)
    run, _, _, _ = second_book(db, tmp_path, {"repeats": [{"items": [1, 5], "type": "same", "confident": True}]})
    repeat = next(d for d in kg_runs.view(db, run)["duplicates"] if d["ns"] == [1, 5])
    assert not repeat["confident"] and not repeat["status"]  # 240 K is not what the other one says


def test_a_failed_comparison_is_made_up_for(db: HeronDB, tmp_path: Path) -> None:
    first_book(db, tmp_path)
    run, _, _, _ = second_book(db, tmp_path, {"wrong": 1}, {"wrong": 1})
    assert kg_runs.get_run(db, run)["assigned"]
    draft = write(db, Model(REPEATS, EDITS), run)
    assert draft["differs"]["shown"] == 1


def test_short_names_of_books(db: HeronDB, tmp_path: Path, client: TestClient) -> None:
    card, _, greenwood, _ = first_book(db, tmp_path)
    settings = client.get("/api/knowledge/mapping/settings").json()
    assert settings["books"] == [{"id": greenwood["id"], "title": "Greenwood", "short": "G"}]
    other = book(db, tmp_path, "Gray")
    confirm(db, other, extract(db, other, SECOND), REPEATS)
    assert {b["short"] for b in client.get("/api/knowledge/mapping/settings").json()["books"]} == {"Greenwood", "Gray"}
    save = lambda names: client.put("/api/knowledge/mapping/settings", json={"book_names": names})  # noqa: E731
    assert save({greenwood["id"]: "GE", other["id"]: "ge"}).status_code == 400
    assert save({greenwood["id"]: "GE"}).json()["books"][1]["short"] == "GE"
    assert client.get("/api/knowledge/mapping/settings").json()["books"][0]["short"] == "G"
    assert client.put("/api/knowledge/mapping/settings", json={"auto_confirm": "on"}).json()["settings"]["book_names"]
    assert mapping_store.list_by_target(db, target_type="kg_entry")
