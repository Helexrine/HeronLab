"""The shared spaced-repetition framework (``backend.core.review``) and the review module."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone, tzinfo
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core import review
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.module_registry import ReviewItem, ReviewSource
from backend.core.review_fsrs import FsrsCardState, fsrs5_next, preview_fsrs5_ratings
from backend.main import create_app
from backend.modules.knowledge import store as knowledge
from backend.modules.quiz.deck_editor import create_deck_item
from backend.modules.quiz.repository import create_deck
from backend.modules.quiz.runtime import change_review

NOW = datetime(2026, 6, 10, 12, 0, tzinfo=timezone.utc)
UTC = timezone.utc


@pytest.fixture
def db(tmp_path: Path):
    database = HeronDB(db_path=tmp_path / "heron.db")
    database.set_global_setting("data_root", str(tmp_path / "data"))
    reset_db_singleton(database)
    yield database
    reset_db_singleton(None)


@pytest.fixture
def client(db: HeronDB):
    return TestClient(create_app(), base_url="http://127.0.0.1")


def _source(known: set[str] | None = None) -> ReviewSource:
    """A module the framework has never heard of; ``g-`` prefixes name the group."""

    def describe(_db: HeronDB, ids: list[str]) -> dict[str, ReviewItem]:
        return {
            i: ReviewItem(title=i, group_id=i[0], group_title=i[0].upper())
            for i in ids
            if known is None or i in known
        }

    return ReviewSource(mode="recall", describe=describe)


def _plan(db: HeronDB, now: datetime = NOW, known: set[str] | None = None, **options):
    options.setdefault("mix", False)
    return review.plan(db, {"a": _source(known)}, review.ReviewOptions(**options), now=now, tz=UTC)


def _ids(plan) -> list[str]:
    return [e.item_id for e in plan.queue]


def _rate(db: HeronDB, item: str, rating: int = 3, now: datetime = NOW, **options):
    return review.rate(db, "a", item, rating, review.ReviewOptions(**options), now=now)


def _log_count(db: HeronDB) -> int:
    with db.connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM review_log").fetchone()[0]


# ---- Joining, rating, undoing ----
def test_join_pause_resume_and_remove(db: HeronDB) -> None:
    assert review.add(db, "a", ["x1", "x2", "x1"]) == {"added": 2, "resumed": 0, "existing": 0}
    _rate(db, "x1")
    before = review.statuses(db, "a", ["x1"])["x1"]
    assert review.add(db, "a", ["x1"]) == {"added": 0, "resumed": 0, "existing": 1}

    assert review.pause(db, "a", ["x1", "nope"]) == ["x1"]
    assert review.pause(db, "a", ["x1"]) == []
    assert _ids(_plan(db)) == ["x2"]
    with pytest.raises(review.ReviewError):
        _rate(db, "x1")

    # Joining a paused item resumes it, and nothing is reset.
    assert review.add(db, "a", ["x1"])["resumed"] == 1
    after = review.statuses(db, "a", ["x1"])["x1"]
    assert {**after, "updated_at": ""} == {**before, "updated_at": ""}

    review.remove(db, "a", ["x1"])
    assert set(review.statuses(db, "a")) == {"x2"} and _log_count(db) == 0


def test_rating_is_guarded_and_can_be_undone(db: HeronDB) -> None:
    review.add(db, "a", ["x1"])
    with pytest.raises(review.ReviewNotFoundError):
        _rate(db, "nope")
    for bad in (0, 4, "3"):
        with pytest.raises(review.ReviewError):
            _rate(db, "x1", bad)

    fresh = review.statuses(db, "a")["x1"]
    rated = review.rate(db, "a", "x1", 3, review.ReviewOptions(), reps=0, now=NOW)
    assert rated["reps"] == 1 and rated["due_at"]
    # A second click still shows the old count and is refused.
    with pytest.raises(review.ReviewConflictError):
        review.rate(db, "a", "x1", 3, review.ReviewOptions(), reps=0, now=NOW)
    assert _log_count(db) == 1

    options = review.ReviewOptions()
    assert review.undo_last(db, ["other"], options, now=NOW, tz=UTC) == []
    assert review.undo_last(db, ["a"], options, now=NOW, tz=UTC) == [("a", "x1")]
    assert {**review.statuses(db, "a")["x1"], "updated_at": ""} == {**fresh, "updated_at": ""}
    assert _log_count(db) == 0
    assert review.undo_last(db, ["a"], options, now=NOW, tz=UTC) == []


def test_undo_can_be_limited_to_one_group(db: HeronDB) -> None:
    review.add(db, "a", ["x1", "y1"])
    options, offered = review.ReviewOptions(), {"a": _source()}
    _rate(db, "x1", now=NOW - timedelta(minutes=2))
    _rate(db, "y1", now=NOW - timedelta(minutes=1))

    def undo(group: str):
        return review.undo_last(db, ["a"], options, group_id=group, offered=offered, now=NOW, tz=UTC)

    # The later rating belongs to another group and stays.
    assert undo("x") == [("a", "x1")]
    assert review.statuses(db, "a")["y1"]["reps"] == 1
    assert undo("x") == []
    assert undo("y") == [("a", "y1")]


def test_one_undo_takes_back_every_rating_of_a_batch(db: HeronDB) -> None:
    review.add(db, "a", ["x1", "x2", "y1"])
    options = review.ReviewOptions()
    fresh = {k: {**v, "updated_at": ""} for k, v in review.statuses(db, "a").items()}
    _rate(db, "y1", now=NOW - timedelta(minutes=2))
    for item, rating in (("x1", 3), ("x2", 1)):
        review.rate(db, "a", item, rating, options, batch="press-1", now=NOW)

    assert sorted(review.undo_last(db, ["a"], options, now=NOW, tz=UTC)) == [("a", "x1"), ("a", "x2")]
    after = {k: {**v, "updated_at": ""} for k, v in review.statuses(db, "a").items()}
    assert (after["x1"], after["x2"]) == (fresh["x1"], fresh["x2"])
    # What was rated on its own before the press is a step of its own.
    assert after["y1"]["reps"] == 1 and _log_count(db) == 1
    assert review.undo_last(db, ["a"], options, now=NOW, tz=UTC) == [("a", "y1")]


def test_undo_only_reaches_back_to_the_start_of_today(db: HeronDB) -> None:
    review.add(db, "a", ["x1"])
    _rate(db, "x1", now=NOW - timedelta(days=1))
    assert review.undo_last(db, ["a"], review.ReviewOptions(), now=NOW, tz=UTC) == []


# ---- The day's queue ----
def test_new_items_are_limited_per_day(db: HeronDB) -> None:
    review.add(db, "a", ["x1", "x2", "x3", "x4"])
    assert _ids(_plan(db, new_per_day=2)) == ["x1", "x2"]
    _rate(db, "x1")
    plan = _plan(db, new_per_day=2)
    assert _ids(plan) == ["x2"] and plan.new_done == 1 and [e.item_id for e in plan.done] == ["x1"]
    _rate(db, "x2")
    assert _ids(_plan(db, new_per_day=2)) == []
    tomorrow = _plan(db, now=NOW + timedelta(days=1), new_per_day=2)
    assert [e.item_id for e in tomorrow.queue if e.row["reps"] == 0] == ["x3", "x4"]


def test_old_items_over_the_limit_are_the_ones_least_likely_forgotten(db: HeronDB) -> None:
    review.add(db, "a", ["x1", "x2", "x3"])
    # The longer ago the rating, the more has been forgotten.
    for item, days in (("x1", 10), ("x2", 40), ("x3", 20)):
        _rate(db, item, now=NOW - timedelta(days=days))
    plan = _plan(db, review_per_day=2)
    assert set(_ids(plan)) == {"x2", "x3"}
    _rate(db, "x2")
    plan = _plan(db, review_per_day=2)
    assert _ids(plan) == ["x3"] and plan.old_done == 1


def test_forgotten_items_return_the_same_day_outside_the_limit(db: HeronDB) -> None:
    review.add(db, "a", ["x1", "x2"])
    _rate(db, "x1", now=NOW - timedelta(days=30))
    _rate(db, "x2", now=NOW - timedelta(days=30))
    _rate(db, "x1", 1)
    plan = _plan(db, review_per_day=1)
    # One old item was done, so no other old one; the forgotten one still comes back.
    assert _ids(plan) == ["x1"] and plan.queue[0].row["state"] == "relearning"
    review.add(db, "a", ["y1"])
    assert _ids(_plan(db, review_per_day=1)) == ["y1", "x1"]
    # Once its short wait is over it comes first.
    assert _ids(_plan(db, now=NOW + timedelta(minutes=6), review_per_day=1)) == ["x1", "y1"]


def test_missing_and_switched_off_sources_keep_their_schedules(db: HeronDB) -> None:
    review.add(db, "a", ["x1", "x2"])
    review.add(db, "gone", ["z1"])
    assert _ids(_plan(db, known={"x2"})) == ["x2"]
    assert _ids(_plan(db, disabled=frozenset({"a"}))) == []
    assert set(review.statuses(db, "a")) == {"x1", "x2"} and set(review.statuses(db, "gone")) == {"z1"}

    def broken(_db: HeronDB, _ids_: list[str]) -> dict[str, ReviewItem]:
        raise RuntimeError("boom")

    offered = {"a": _source(), "gone": ReviewSource(mode="recall", describe=broken)}
    plan = review.plan(db, offered, review.ReviewOptions(mix=False), now=NOW, tz=UTC)
    assert _ids(plan) == ["x1", "x2"]


def test_order_is_by_group_or_mixed_but_stable(db: HeronDB) -> None:
    review.add(db, "a", ["y1", "x1", "y2", "x2", "y3", "x3"])
    assert _ids(_plan(db)) == ["x1", "x2", "x3", "y1", "y2", "y3"]
    mixed = _ids(_plan(db, mix=True))
    assert sorted(mixed) == ["x1", "x2", "x3", "y1", "y2", "y3"]
    assert _ids(_plan(db, now=NOW + timedelta(hours=3), mix=True)) == mixed


def test_forecast_covers_seven_days(db: HeronDB) -> None:
    review.add(db, "a", ["x1", "x2", "x3"])
    _rate(db, "x1", now=NOW - timedelta(days=1))
    plan = _plan(db, new_per_day=1)
    assert len(plan.forecast) == 7 and plan.forecast[0] == ("2026-06-10", len(plan.queue))
    # The second new item waits for tomorrow, and x1 comes back within the week.
    assert plan.forecast[1][1] >= 1 and sum(count for _, count in plan.forecast) == 3


class _London(tzinfo):
    """2026 summer time, without depending on a time zone database."""

    def utcoffset(self, dt):
        return self.dst(dt)

    def dst(self, dt):
        summer = datetime(2026, 3, 29, 1) <= dt.replace(tzinfo=None) < datetime(2026, 10, 25, 1)
        return timedelta(hours=1 if summer else 0)

    def tzname(self, dt):
        return "BST" if self.dst(dt) else "GMT"


@pytest.mark.parametrize(
    ("now", "tz", "start", "hours"),
    [
        # 03:59 still belongs to the day before.
        ("2026-06-10T03:59:00+00:00", UTC, "2026-06-09T04:00:00+00:00", 24),
        ("2026-06-10T04:00:00+00:00", UTC, "2026-06-10T04:00:00+00:00", 24),
        ("2026-06-10T20:00:00+00:00", timezone(timedelta(hours=8)), "2026-06-10T20:00:00+00:00", 24),
        ("2026-06-10T19:59:00+00:00", timezone(timedelta(hours=8)), "2026-06-09T20:00:00+00:00", 24),
        # The night the clocks go forward, and the night they go back.
        ("2026-03-28T12:00:00+00:00", _London(), "2026-03-28T04:00:00+00:00", 23),
        ("2026-10-24T12:00:00+00:00", _London(), "2026-10-24T03:00:00+00:00", 25),
    ],
)
def test_a_day_starts_at_the_chosen_local_hour(now: str, tz, start: str, hours: int) -> None:
    begin, end = review.day_bounds(datetime.fromisoformat(now), 4, tz=tz)
    assert begin == datetime.fromisoformat(start)
    assert end - begin == timedelta(hours=hours)


def test_the_computers_own_clock_is_used_by_default() -> None:
    begin, end = review.day_bounds(NOW, 4)
    assert begin <= NOW < end and begin.astimezone().hour == 4


def test_intervals_respect_the_longest_allowed(db: HeronDB) -> None:
    review.add(db, "a", ["x1"])
    now = NOW
    for _ in range(12):
        row = _rate(db, "x1", now=now, maximum_interval=30)
        due = datetime.fromisoformat(row["due_at"])
        assert due - now <= timedelta(days=30)
        now = due
    assert due - datetime.fromisoformat(row["last_review_at"]) == timedelta(days=30)
    seconds = review.preview(row, review.ReviewOptions(maximum_interval=30), now=now)
    assert list(seconds) == ["1", "2", "3"] and seconds["1"] < seconds["3"] <= 30 * 86400


# ---- Handing over and putting back ----
def test_transfer_keeps_the_targets_schedule_if_it_has_one(db: HeronDB) -> None:
    review.add(db, "a", ["x1", "x2", "x3"])
    _rate(db, "x1")
    review.transfer(db, "a", "x1", "x9")
    assert review.statuses(db, "a")["x9"]["reps"] == 1 and "x1" not in review.statuses(db, "a")
    assert review.snapshot(db, "a", ["x9"])["log"][0]["item_id"] == "x9"

    review.transfer(db, "a", "x9", "x2")
    assert review.statuses(db, "a")["x2"]["reps"] == 0
    assert set(review.statuses(db, "a")) == {"x2", "x3"} and _log_count(db) == 0
    review.transfer(db, "a", "x2", "x2")
    assert "x2" in review.statuses(db, "a")


def test_snapshot_and_restore_round_trip(db: HeronDB) -> None:
    review.add(db, "a", ["x1"])
    _rate(db, "x1")
    saved = review.snapshot(db, "a", ["x1"])
    review.remove(db, "a", ["x1"])
    review.restore(db, saved, id_map={"x1": "x7"})
    again = review.snapshot(db, "a", ["x7"])
    assert again["schedule"][0]["reps"] == 1 and again["log"][0]["item_id"] == "x7"


# ---- The algorithm (moved from the quiz module, numbers unchanged) ----


def test_fsrs5_scheduler_new_review_lapse_and_monotonic_previews() -> None:
    t0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    new_card = FsrsCardState()

    previews = preview_fsrs5_ratings(new_card, now=t0)
    assert set(previews.keys()) == {"again", "hard", "good", "easy"}
    assert previews["again"]["interval_days"] < previews["hard"]["interval_days"]
    assert previews["hard"]["interval_days"] < previews["good"]["interval_days"]
    assert previews["good"]["interval_days"] < previews["easy"]["interval_days"]

    # First Good review graduates to 'review'
    r1 = fsrs5_next(new_card, "good", now=t0)
    assert r1.state == "review"
    assert r1.reps == 1
    assert r1.lapses == 0
    assert r1.stability > 0
    assert 1.0 <= r1.difficulty <= 10.0
    assert r1.interval_days >= 1.0

    # Review again after interval passes -> stability grows
    t1 = t0 + timedelta(days=max(2, round(r1.interval_days)))
    card_after_r1 = FsrsCardState(
        state=r1.state,
        stability=r1.stability,
        difficulty=r1.difficulty,
        reps=r1.reps,
        lapses=r1.lapses,
        last_review_at=r1.last_review_at,
        due_at=r1.due_at,
    )
    r2 = fsrs5_next(card_after_r1, 3, now=t1)
    assert r2.state == "review"
    assert r2.reps == 2
    assert r2.stability > r1.stability
    assert r2.interval_days > r1.interval_days

    # Lapse (Again) on review card -> relearning, lapses += 1, stability drops
    t2 = t1 + timedelta(days=max(2, round(r2.interval_days)))
    card_after_r2 = FsrsCardState(
        state=r2.state,
        stability=r2.stability,
        difficulty=r2.difficulty,
        reps=r2.reps,
        lapses=r2.lapses,
        last_review_at=r2.last_review_at,
        due_at=r2.due_at,
    )
    r3 = fsrs5_next(card_after_r2, "again", now=t2)
    assert r3.state == "relearning"
    assert r3.lapses == 1
    assert r3.stability <= r2.stability
    assert r3.interval_days < 1.0


# ---- Knowledge cards ----
def _card(db: HeronDB, title: str, body: str = "text") -> str:
    card_id = knowledge.create_card(db, title)
    if body:
        knowledge.save_card_body(db, card_id, body)
    return card_id


def test_a_card_is_listed_under_the_card_furthest_above(db: HeronDB) -> None:
    top_b, top_a, middle = _card(db, "B top"), _card(db, "A top"), _card(db, "middle")
    leaf, loose, empty = _card(db, "leaf"), _card(db, "loose"), _card(db, "empty", "")
    for upper, lower in ((top_b, middle), (top_a, middle), (middle, leaf)):
        knowledge.place_card(db, upper, card_id=lower, branch_title="parts")
    knowledge.place_card(db, loose, card_id=leaf, branch_title="see", kind="related")

    items = knowledge.describe_for_review(db, [leaf, loose, empty, top_a, "gone"])
    assert set(items) == {leaf, loose, top_a}
    assert (items[leaf].group_id, items[leaf].group_title, items[leaf].detail) == (top_a, "A top", "middle")
    assert (items[loose].group_id, items[loose].detail) == (loose, "")
    assert items[top_a].group_id == top_a


def test_a_loop_in_bad_data_does_not_hang(db: HeronDB) -> None:
    one, two = _card(db, "one"), _card(db, "two")
    knowledge.place_card(db, one, card_id=two, branch_title="parts")
    with db.connect() as conn:
        conn.execute("INSERT INTO kg_branches (id, card_id, title) VALUES ('loop', ?, 'x')", (two,))
        conn.execute("INSERT INTO kg_branch_items (branch_id, card_id) VALUES ('loop', ?)", (one,))
    assert knowledge.describe_for_review(db, [one])[one].group_id == two


def test_only_a_card_with_text_can_join(db: HeronDB) -> None:
    empty = _card(db, "empty", "")
    with pytest.raises(ValueError):
        knowledge.set_review(db, empty, "add")
    card = _card(db, "full")
    knowledge.set_review(db, card, "add")
    # Emptied later: skipped, and the schedule stays.
    knowledge.save_card_body(db, card, "")
    assert knowledge.describe_for_review(db, [card]) == {}
    assert review.statuses(db, "knowledge")[card]["status"] == "active"


@pytest.mark.parametrize("joined", ["source", "target", "both"])
def test_merging_cards_keeps_one_schedule(db: HeronDB, joined: str) -> None:
    source, target = _card(db, "source"), _card(db, "target")
    for name, card in (("source", source), ("target", target)):
        if joined in (name, "both"):
            knowledge.set_review(db, card, "add")
    if joined != "target":
        review.rate(db, "knowledge", source, 3, review.ReviewOptions())
    if joined == "both":
        review.rate(db, "knowledge", target, 1, review.ReviewOptions())
    expected = review.statuses(db, "knowledge")[source if joined == "source" else target]

    knowledge.merge_cards(db, source, target)

    rows = review.statuses(db, "knowledge")
    assert set(rows) == {target}
    assert (rows[target]["state"], rows[target]["due_at"]) == (expected["state"], expected["due_at"])


def test_deleting_a_card_takes_its_schedule(db: HeronDB) -> None:
    card = _card(db, "gone")
    knowledge.set_review(db, card, "add")
    knowledge.delete_card(db, card)
    assert review.statuses(db, "knowledge") == {}


def test_quiz_items_with_a_picture_are_tiles(db: HeronDB) -> None:
    deck = create_deck(db, title="Molecules")
    plain = create_deck_item(db, deck["id"], prompt="car", answer_canonical="汽车")["id"]
    drawn = create_deck_item(
        db, deck["id"], prompt="Name it", answer_canonical="ethanol", payload={"smiles": "CCO"}
    )["id"]

    found = review.sources(["quiz"])["quiz"].describe(db, [plain, drawn])
    assert (found[plain].listable, found[plain].tile) == (True, False)
    assert (found[drawn].listable, found[drawn].tile) == (True, True)


# ---- The review module's API ----
def test_review_api_over_two_modules(client: TestClient, db: HeronDB) -> None:
    deck = create_deck(db, title="Words")
    word = create_deck_item(db, deck["id"], prompt="car", answer_canonical="汽车")["id"]
    change_review(db, "add", item_ids=[word])
    card = _card(db, "Ammonia")
    graph = client.post(f"/api/knowledge/cards/{card}/review", json={"action": "add"}).json()
    assert [c["review"] for c in graph["cards"]] == ["active"]
    assert client.get(f"/api/knowledge/cards/{card}").json()["body"] == "text"

    base = "/api/modules/review"
    both = {"modules": ["quiz", "knowledge"]}
    home = client.get(f"{base}/overview", params=both).json()
    assert home["total"] == 2 and home["new"] == {"done": 0, "total": 2, "limit": 10}
    assert [(g["module_id"], g["title"], g["mode"], g["new"]) for g in home["groups"]] == [
        ("quiz", "Words", "answer", 1),
        ("knowledge", "Ammonia", "recall", 1),
    ]
    assert {s["module_id"]: (s["items"], s["groups"]) for s in home["sources"]} == {
        "quiz": (1, 1), "knowledge": (1, 1),
    }

    # A module that is switched off is left out.
    only = client.get(f"{base}/queue", params={"modules": ["quiz"]}).json()["items"]
    assert [(i["item_id"], i["listable"], i["reps"]) for i in only] == [(word, True, 0)]
    group = {**both, "module": "knowledge", "group": card}
    assert [i["item_id"] for i in client.get(f"{base}/queue", params=group).json()["items"]] == [card]

    rating = {"module_id": "quiz", "item_id": word, "rating": 3, "reps": 0}
    assert client.post(f"{base}/rate", json=rating).status_code == 200
    assert client.post(f"{base}/rate", json=rating).status_code == 409
    assert client.post(f"{base}/rate", json={**rating, "rating": 4, "reps": 1}).status_code == 422
    after = client.get(f"{base}/queue", params=both).json()
    assert after["done"] == 1 and [i["item_id"] for i in after["items"]] == [card]

    # While one group is reviewed, ratings outside it are not touched.
    elsewhere = {**both, "module": "knowledge", "group": card}
    assert client.post(f"{base}/undo", json=elsewhere).status_code == 404
    assert client.post(f"{base}/undo", json=both).json() == {
        "items": [{"module_id": "quiz", "item_id": word}], "title": "car",
    }
    assert client.post(f"{base}/undo", json=both).status_code == 404

    item = {"module_id": "knowledge", "item_id": card}
    assert client.post(f"{base}/pause", json=item).json() == {"changed": True}
    assert client.get(f"{base}/overview", params=both).json()["total"] == 1
    assert client.post(f"{base}/resume", json=item).json() == {"changed": True}


def test_review_settings_keep_their_defaults_and_bounds(client: TestClient, db: HeronDB) -> None:
    url = "/api/modules/review/settings"
    defaults = client.get(url).json()
    assert defaults == {
        "new_per_day": 10, "review_per_day": 60, "day_start_hour": 4, "retention_percent": 90,
        "maximum_interval": 180, "reminder_enabled": True, "mix": True,
        "show_suggested_scoring": True, "suggest_on_correct": "good", "suggest_on_wrong": "again",
        "disabled_sources": [],
    }
    assert client.put(url, json={**defaults, "new_per_day": 3}).json()["new_per_day"] == 3
    saved = client.put(
        url,
        json={
            **defaults,
            "show_suggested_scoring": False,
            "suggest_on_correct": "hard",
            "suggest_on_wrong": "hard",
        },
    ).json()
    assert (
        saved["show_suggested_scoring"],
        saved["suggest_on_correct"],
        saved["suggest_on_wrong"],
    ) == (False, "hard", "hard")
    assert client.put(url, json={**defaults, "retention_percent": 100}).status_code == 422
    assert client.put(url, json={**defaults, "suggest_on_correct": "again"}).status_code == 422
    assert client.put(url, json={**defaults, "suggest_on_wrong": "good"}).status_code == 422
    db.save_tool_settings(
        "review",
        {
            "new_per_day": "many",
            "review_per_day": 5,
            "suggest_on_correct": "invalid",
            "suggest_on_wrong": "easy",
        },
    )
    assert client.get(url).json() == {**defaults, "review_per_day": 5}


# ---- What existed before ADR-013 ----
def test_old_review_rows_are_never_read_or_written(client: TestClient, db: HeronDB) -> None:
    deck = create_deck(db, title="Old")
    item = create_deck_item(db, deck["id"], prompt="q", answer_canonical="a")["id"]
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO review_cards (id, item_id, deck_id, status, created_at, updated_at)"
            " VALUES ('rc', ?, ?, 'active', 'then', 'then')",
            (item, deck["id"]),
        )

    def old_rows() -> list[tuple]:
        with db.connect() as conn:
            return [tuple(r) for r in conn.execute("SELECT * FROM review_cards")]

    before = old_rows()
    assert client.get("/api/modules/review/overview", params={"modules": ["quiz"]}).json()["total"] == 0
    change_review(db, "add", item_ids=[item])
    archived = client.delete(f"/api/modules/quiz/decks/{deck['id']}").json()["archived_to"]
    assert old_rows() == before

    # An archive made before ADR-013 carries review_cards, which are left out.
    state_file = Path(archived) / ".heron_archive_state.json"
    saved = json.loads(state_file.read_text(encoding="utf-8"))
    state = saved["state"]
    state.pop("review")
    state["review_cards"] = [dict(zip(("id", "item_id", "deck_id"), ("rc2", item, deck["id"])))]
    state_file.write_text(json.dumps(saved), encoding="utf-8")
    res = client.post(
        f"/api/modules-manager/modules/quiz/archives/{Path(archived).name}/restore",
        json={"strategy": "direct"},
    )
    assert res.status_code == 200, res.text
    assert old_rows() == before and review.statuses(db, "quiz") == {}


def test_management_lists_items_and_batch_changes_can_be_undone(
    client: TestClient, db: HeronDB
) -> None:
    deck = create_deck(db, title="Words")
    car = create_deck_item(db, deck["id"], prompt="car", answer_canonical="汽车")["id"]
    bus = create_deck_item(db, deck["id"], prompt="bus", answer_canonical="公交")["id"]
    change_review(db, "add", item_ids=[car, bus])
    base = "/api/modules/review"
    client.post(f"{base}/rate", json={"module_id": "quiz", "item_id": car, "rating": 3, "reps": 0})

    def listed() -> dict[str, dict]:
        rows = client.get(f"{base}/items", params={"modules": ["quiz"]}).json()["items"]
        return {r["item_id"]: r for r in rows}

    def queued() -> list[str]:
        items = client.get(f"{base}/queue", params={"modules": ["quiz"]}).json()["items"]
        return sorted(i["item_id"] for i in items)

    before = listed()
    assert before[car]["due_in"] > 0 and before[car]["reps"] == 1
    assert before[bus]["due_in"] is None and before[bus]["group_title"] == "Words"

    both = [{"module_id": "quiz", "item_id": i} for i in (car, bus)]
    for action, changed in (("pause", 2), ("remove", 2), ("due_today", 1)):
        done = client.post(f"{base}/batch", json={"action": action, "items": both}).json()
        assert done["changed"] == changed, action
        if action == "due_today":
            # Also an item that was rated today comes back.
            assert queued() == sorted([car, bus])
        assert client.post(f"{base}/batch/undo", json=done["undo"]).json() == {"undone": True}
        assert listed() == before, action

    client.post(f"{base}/batch", json={"action": "pause", "items": both})
    done = client.post(f"{base}/batch", json={"action": "resume", "items": both}).json()
    assert done["changed"] == 2 and {r["status"] for r in listed().values()} == {"active"}
