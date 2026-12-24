"""Free-type matching for the whole-list mode, and undoing an item delete."""
from __future__ import annotations

import pytest

from backend.core import review
from backend.core.db import HeronDB
from backend.modules.quiz.deck_editor import (
    create_deck_item,
    delete_deck_item,
    match_deck_input,
    restore_deck_item,
)
from backend.modules.quiz.repository import create_deck
from backend.modules.quiz.runtime import (
    change_review,
    get_deck_stats_map,
)
from backend.modules.quiz.schema import QuizNotFoundError


@pytest.fixture()
def db(tmp_path, monkeypatch) -> HeronDB:
    monkeypatch.setenv("HERON_DATA_ROOT", str(tmp_path / "data"))
    return HeronDB(tmp_path / "data" / "heron.db")


def _deck(db, *answers, title="Words"):
    deck = create_deck(db, title=title)
    items = [
        create_deck_item(db, deck["id"], prompt=f"q{i}", answer_canonical=a)
        for i, a in enumerate(answers)
    ]
    return deck["id"], [it["id"] for it in items]


def test_typing_fills_every_exact_row_and_waits_for_longer_answers(db):
    deck_id, (car, also_car, carpet) = _deck(db, "car", "Car", "carpet")

    typed = match_deck_input(db, deck_id, "car", exact_only=True)
    assert {m["item_id"] for m in typed["matches"]} == {car, also_car}
    assert typed["has_longer"] is True

    done = match_deck_input(db, deck_id, "carpet", [car, also_car], exact_only=True)
    assert [m["item_id"] for m in done["matches"]] == [carpet]
    assert done["has_longer"] is False


def test_typos_count_only_on_submit(db):
    deck_id, (item,) = _deck(db, "necessary")

    assert match_deck_input(db, deck_id, "necesary", exact_only=True)["matches"] == []
    submitted = match_deck_input(db, deck_id, "necesary")
    assert [m["item_id"] for m in submitted["matches"]] == [item]
    assert submitted["match_type"] == "fuzzy"


def test_matching_follows_the_answer_dimension(db):
    deck = create_deck(db, title="Capitals")
    item = create_deck_item(
        db,
        deck["id"],
        prompt="France",
        answer_canonical="Paris",
        payload={"answer_dimensions": {"zh": {"answer": "巴黎", "aliases": []}}},
    )

    hit = match_deck_input(db, deck["id"], "巴黎", dimension_key="zh", exact_only=True)
    assert hit["item_id"] == item["id"]
    assert hit["answer_canonical"] == "巴黎"
    assert match_deck_input(db, deck["id"], "Paris", dimension_key="zh")["matches"] == []


def test_undoing_a_delete_brings_back_the_item_and_its_review_schedule(db):
    deck_id, (item,) = _deck(db, "answer")
    change_review(db, "add", deck_ids=[deck_id])
    review.rate(db, "quiz", item, 3, review.ReviewOptions())
    change_review(db, "pause", item_ids=[item])

    def saved():
        with db.connect() as conn:
            row = dict(conn.execute("SELECT * FROM quiz_items WHERE id = ?", (item,)).fetchone())
        return row, review.statuses(db, "quiz", [item]), len(review.snapshot(db, "quiz", [item])["log"])

    before = saved()
    token = delete_deck_item(db, deck_id, item)["undo_token"]
    assert review.statuses(db, "quiz", [item]) == {}
    assert get_deck_stats_map(db, [deck_id])[deck_id]["paused_count"] == 0
    restore_deck_item(db, deck_id, token)

    assert saved() == before and before[2] == 1
    with pytest.raises(QuizNotFoundError):
        restore_deck_item(db, deck_id, token)


def test_a_deck_counts_as_visual_when_any_item_has_a_picture(db):
    words, _ = _deck(db, "a")
    pictures, _ = _deck(db, "b", title="Pictures")
    create_deck_item(
        db, pictures, prompt="p", answer_canonical="c", payload={"smiles": "CCO"}
    )

    stats = get_deck_stats_map(db, [words, pictures])
    assert stats[words]["has_visual"] is False
    assert stats[pictures]["has_visual"] is True
