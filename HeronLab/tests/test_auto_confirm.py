"""What is confirmed without the user: each rule both ways, taking back, asking again, rolling back."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_syllabus_mapping_review import (  # noqa: F401  (fixtures)
    A, B, ONE, answering, client, db, empty, homes, load, number, open_all, point, row, table, unit,
)
from test_textbook_to_cards import ITEMS, Model, add_pdf, book, extract

from backend.core import llm_client, mapping_store, material_items, text_check
from backend.core.db import HeronDB
from backend.core.text_check import is_certain, new_doubt
from backend.modules.knowledge import ai as kg_ai
from backend.modules.knowledge import runs as kg_runs
from backend.modules.syllabus import mapper
from backend.modules.syllabus.settings import save_syllabus_settings
from backend.modules.video_notes.notes import NotesStore


# ---- texts: the rule ----
@pytest.mark.parametrize("old, new, layer, certain", [
    # Ordinary words, also next to numbers that stay as they are.
    ("gadgct", "gadget", "", True),
    ("监域", "监狱", "", True),
    ("teh 10 mol", "the 10 mol", "", True),
    ("it's", "its", "", True),
    # Numbers, also in words.
    ("25 K", "26 K", "", False),
    ("25 K", "26 K", "at 26 K", True),
    ("25 K", "26 K", "at 25 K and 26 K", False),  # both are there, so either may be right
    ("1,5", "1.5", "", False),
    ("1 .5 g", "1.5 g", "", False),
    ("fifteen", "fifty", "", False),
    ("一百", "二百", "", False),
    # Signs, units, formulas and variables.
    ("x 3", "x - 3", "y = x - 3", True),
    ("x 3", "x - 3", "y = x 3", False),
    ("kg", "mg", "", False),
    ("NaCl", "NaCI", "", False),
    ("CO", "Co", "", False),
    ("NH4 +", "NH3 +", "with NH3 + water", True),
    ("Na", "Na+", "", False),
    ("x", "y", "x y", False),
    ("$\\sin x$", "$\\cos x$", "", False),
    # Super- and subscripts, however they are written.
    ("109 s-1", "10^9 s^-1", "of 10 9 s -1", True),
    ("109 s-1", "10^9 s^-1", "of 109 s-1", False),
    ("10<sup>9</sup>", "109", "", False),
    ("10 9", "109", "", False),
    ("$x²$", "$x^{2}$", "", True),
    ("s⁻¹", "s^{-1}", "", True),
    ("SO₄²⁻", "SO_4^{2-}", "", True),
    ("10⁻⁵", "$10^{-5}$", "", True),
    ("107°", "107^\\circ", "", True),
    ("107°", "107\\degree", "", True),
    ("10\u201020", "10-20", "", True),
    ("decom-\nposes", "decomposes", "", True),
    ("Na-\nCl", "NaCl", "", False),
    ("109 s-1", "10^9 s^-1", "", False),
    ("NH3", "NH_3", "", False),
    # A picture is not text.
    ("![a](fig-1.png)", "![a](fig-2.png)", "fig-2.png", False),
])
def test_only_words_or_what_the_pdf_says_is_certain(old: str, new: str, layer: str, certain: bool) -> None:
    assert is_certain(old, new, layer) is certain


def test_words_inside_a_formula_are_not_ordinary() -> None:
    assert is_certain("sin", "tan") and not is_certain("sin", "tan", in_formula=True)
    assert text_check.in_formula("a $sin x$ b", [(3, 6)]) and not text_check.in_formula("sin $x$", [(0, 3)])


# ---- texts: the decisions ----
def _doubts() -> list[dict[str, Any]]:
    place = [{"block": "b", "at": 0}]
    return [
        new_doubt("c1", "teh", "the", confident=True, places=place),
        new_doubt("c2", "teh", "ten", places=place),
        new_doubt("c3", "teh", "tea", confident=True),  # its place is not known
    ]


def test_certain_changes_are_accepted_and_marked() -> None:
    doubts = _doubts()
    assert text_check.accept_certain(doubts) == 1
    assert [(d["decision"], d.get("auto")) for d in doubts] == [("accept", True), ("", None), ("", None)]


@pytest.mark.parametrize("together", [False, True])
def test_a_change_taken_back_waits_and_is_not_accepted_again(together: bool) -> None:
    doubts = _doubts()
    text_check.accept_certain(doubts)
    if together:
        assert text_check.decide_many(doubts, ["c1"], "") == 1
    else:
        text_check.decide(doubts, "c1", "")
    assert text_check.value(doubts[0]) == "teh" and text_check.pending(doubts)["unsure"] == 2
    again = _doubts()
    assert text_check.accept_certain(again, text_check.turned_down(doubts)) == 0
    assert text_check.value(again[0]) == "teh" and "auto" not in again[0]


def test_accepting_an_automatic_change_makes_it_the_users() -> None:
    doubts = _doubts()
    text_check.accept_certain(doubts)
    assert text_check.decide_many(doubts, ["c1"], "accept") == 1
    assert doubts[0]["decision"] == "accept" and "auto" not in doubts[0]
    assert text_check.turned_down(doubts) == set()


def test_doubts_from_before_are_the_users() -> None:
    old = {**_doubts()[0], "decision": "accept"}
    text_check.decide([old], "c1", "")
    assert old["confident"] and "no_auto" not in old  # taken back as it always was


# ---- texts: the modules ----
@pytest.mark.parametrize("pdf", ["text", "scan", "none"])
def test_a_scan_proves_nothing(empty: HeronDB, tmp_path: Path, pdf: str) -> None:  # noqa: F811
    workspace = book(empty, tmp_path, "Housecroft")
    folder = Path(workspace["workspace_path"])
    if pdf == "scan":
        add_pdf(folder, scanned=True)
    elif pdf == "none":
        (folder / "book.pdf").unlink()
    data = material_items.load(folder, extract(empty, workspace))
    power, charge = data["corrections"]
    assert (power["decision"], power["confident"]) == (("accept", True) if pdf == "text" else ("", False))
    assert (text_check.UNPROVEN in power["reason"]) is (pdf != "text")
    assert (charge["decision"], charge["reason"]) == ("", "电荷")  # the model was not sure either


def test_extracting_again_remembers_what_was_taken_back(empty: HeronDB, tmp_path: Path) -> None:  # noqa: F811
    workspace = book(empty, tmp_path, "Housecroft")
    folder = Path(workspace["workspace_path"])
    key = extract(empty, workspace)
    material_items.decide(folder, key, "c1", "")
    extract(empty, workspace)
    again = material_items.load(folder, key)
    assert again["version"] == 2 and again["corrections"][0]["decision"] == ""
    assert "109 s-1" in material_items.view(again)[1]["text"]


def test_a_new_version_of_notes_remembers_what_was_taken_back(tmp_path: Path) -> None:
    def notes() -> dict[str, Any]:
        block = {"id": "b0001", "text": "teh cat", "refs": [], "start": 0, "end": 1}
        return {
            "sections": [{"id": "s001", "title": "", "blocks": [block], "start": 0, "end": 1}], "dropped": [],
            "doubts": [new_doubt("c001", "teh", "the", confident=True, places=[{"block": "b0001", "at": 0}], start=0)],
            "model": "m", "feedback": "", "transcript_hash": "",
        }

    store = NotesStore(tmp_path)
    assert store.add("musing", notes())["doubts"][0]["auto"]
    assert store.add("musing", notes())["doubts"][0]["auto"]
    store.decide("musing", 2, "c001", "keep")
    assert store.add("musing", notes())["doubts"][0]["decision"] == ""


# ---- mappings kept in the table ----
UNITS = [unit("chapter_point", B, "4")]
SURE, UNSURE = f"tbkp-{B}-4-KP-B-4.1", f"tbkp-{B}-4-KP-B-4.2"
LABEL = "Refine Map (Physical Chemistry Ch.4)"


@pytest.fixture()
def fresh(empty: HeronDB, tmp_path: Path) -> HeronDB:  # noqa: F811
    load(empty, tmp_path, mappings=False)
    return empty


def _answer(note: str = "yes") -> dict[str, Any]:
    return {LABEL: {"alignments": [
        {"point_id": point("P2:3.1"), "kp_id": "KP-B-4.1", "confident": True, "note": note},
        {"point_id": point("P1:1.1"), "kp_id": "KP-B-4.2", "confident": False},
    ]}}


def _map(database: HeronDB, monkeypatch: pytest.MonkeyPatch, answer: dict[str, Any] | None = None, **options: Any) -> dict:
    answering(monkeypatch, answer or _answer())
    return asyncio.run(mapper.run_mappings_for_syllabus(ONE, [], db=database, **{"units": UNITS, **options}))


def _state(database: HeronDB, source: str = SURE, key: str = "P2:3.1") -> tuple[str, Any]:
    found = row(database, source, point(key))
    return found["status"], found["evidence"].get("confirmed_by")


def test_certain_mappings_are_confirmed_and_counted(fresh: HeronDB, monkeypatch: pytest.MonkeyPatch) -> None:
    said: list[str] = []
    result = _map(fresh, monkeypatch, on_progress=lambda message, *_a, **_k: said.append(message))
    assert _state(fresh) == ("confirmed", "auto")
    assert _state(fresh, UNSURE, "P1:1.1") == ("suggested", None)
    assert (result["auto_confirmed"], result["to_review"]) == (1, 1) and said[-1] == "自动确认 1 条，待审 1 条"


def test_the_switch_turns_it_off(fresh: HeronDB, monkeypatch: pytest.MonkeyPatch) -> None:
    save_syllabus_settings({"auto_confirm": "off"}, fresh)
    assert _map(fresh, monkeypatch)["auto_confirmed"] == 0 and _state(fresh) == ("suggested", None)


def test_a_match_with_a_whole_chapter_is_left_to_the_user(fresh: HeronDB, monkeypatch: pytest.MonkeyPatch) -> None:
    answer = {"Coarse Map (Physical Chemistry)": {
        "matches": [{"point_id": point("P2:3.1"), "chapter_no": "4", "confident": True}],
    }}
    _map(fresh, monkeypatch, answer, units=[unit("chapter", B, "toc")])
    assert _state(fresh, f"tbtoc-{B}-4") == ("suggested", None)


def test_material_that_changed_meanwhile_is_left_to_the_user(
    fresh: HeronDB, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "Physical Chemistry" / "parsed" / "kp" / "ch04.json"

    async def refined_again(_self: Any, **_kwargs: Any) -> Any:
        path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), "version": 9}), encoding="utf-8")
        return _answer()[LABEL]

    monkeypatch.setattr(llm_client.LLMClient, "chat_json", refined_again)
    asyncio.run(mapper.run_mappings_for_syllabus(ONE, [], units=UNITS, db=fresh))
    assert _state(fresh) == ("suggested", None)


@pytest.mark.parametrize("way", ["review", "point"])
def test_a_mapping_taken_back_is_not_confirmed_again(
    fresh: HeronDB, monkeypatch: pytest.MonkeyPatch, way: str
) -> None:
    client = TestClient(_app(), base_url="http://127.0.0.1")
    _map(fresh, monkeypatch)
    if way == "review":
        view = open_all(client)
        assert view["assignments"][str(number(view, SURE))]["auto_cids"] == [point("P2:3.1")]
        homes(client, "reopen", [number(view, SURE)], cid=point("P2:3.1"))
    else:
        _set(client, fresh, "suggested")
    assert _state(fresh) == ("suggested", None)
    _map(fresh, monkeypatch, _answer("again"), units=UNITS)
    assert _state(fresh) == ("suggested", None)
    assert row(fresh, SURE, point("P2:3.1"))["evidence"]["note"] == "again"
    assert client.post(f"/api/modules/syllabus/{ONE}/mapping/review/confirm-by-rule").json()["by_rule"] == 0
    assert _state(fresh) == ("suggested", None)


def test_a_rejected_mapping_is_not_confirmed_even_after_it_was_restored(
    fresh: HeronDB, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = TestClient(_app(), base_url="http://127.0.0.1")
    _map(fresh, monkeypatch)
    _set(client, fresh, "rejected")
    _map(fresh, monkeypatch)
    assert _state(fresh) == ("rejected", None)
    _set(client, fresh, "suggested")
    _map(fresh, monkeypatch)
    assert _state(fresh) == ("suggested", None)


@pytest.mark.parametrize("way", ["review", "point"])
def test_confirming_makes_it_the_users_and_asking_again_keeps_it(
    fresh: HeronDB, monkeypatch: pytest.MonkeyPatch, way: str
) -> None:
    client = TestClient(_app(), base_url="http://127.0.0.1")
    _map(fresh, monkeypatch)
    if way == "review":
        homes(client, "approve", [number(open_all(client), SURE)], cid=point("P2:3.1"))
    else:
        _set(client, fresh, "confirmed")
    before = row(fresh, SURE, point("P2:3.1"))
    assert _state(fresh) == ("confirmed", None)
    _map(fresh, monkeypatch, _answer("again"))
    assert row(fresh, SURE, point("P2:3.1")) == before


def test_asking_again_renews_what_was_automatic(fresh: HeronDB, monkeypatch: pytest.MonkeyPatch) -> None:
    _map(fresh, monkeypatch)
    _map(fresh, monkeypatch, _answer("again"))
    found = row(fresh, SURE, point("P2:3.1"))
    assert _state(fresh) == ("confirmed", "auto") and found["evidence"]["note"] == "again"
    unsure = _answer()
    unsure[LABEL]["alignments"][0]["confident"] = False
    _map(fresh, monkeypatch, unsure)
    assert _state(fresh) == ("suggested", None)


@pytest.mark.parametrize("mapped_before", [False, True])
def test_rolling_back_takes_automatic_ones_back(
    fresh: HeronDB, monkeypatch: pytest.MonkeyPatch, mapped_before: bool
) -> None:
    if mapped_before:
        _map(fresh, monkeypatch)
    before = table(fresh)

    async def one_then_stop(_self: Any, **kwargs: Any) -> Any:
        if kwargs["label"] == LABEL:
            return _answer("again")[LABEL]
        assert _state(fresh) == ("confirmed", "auto")
        raise asyncio.CancelledError()

    monkeypatch.setattr(llm_client.LLMClient, "chat_json", one_then_stop)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(mapper.run_mappings_for_syllabus(
            ONE, [], units=[*UNITS, unit("chapter_point", A, "1")], db=fresh, should_rollback=lambda: True,
        ))
    strip = lambda rows: [{k: v for k, v in r.items() if k != "updated_at"} for r in rows]  # noqa: E731
    assert strip(table(fresh)) == strip(before)


def test_new_material_makes_automatic_ones_stale(fresh: HeronDB, monkeypatch: pytest.MonkeyPatch) -> None:
    _map(fresh, monkeypatch)
    assert mapping_store.mark_chapter_mappings_stale(fresh, B, "4", current_version="v9") == 2
    assert _state(fresh)[0] == "stale"


def test_mappings_from_before_are_the_users_and_wait_for_a_click(
    db: HeronDB, client: TestClient  # noqa: F811
) -> None:
    before = table(db)
    view = open_all(client)
    assert all(not h["auto_cids"] for h in view["assignments"].values()) and view["by_rule"] == 0
    # One of them was called certain by the model, and nobody has looked at it.
    waiting = row(db, "tbkp-a-1-1", point("P2:3.1"))
    mapping_store.update_status(db, waiting["id"], "suggested", evidence_patch={"confident": True})
    assert open_all(client)["by_rule"] == 1
    after = client.post(f"/api/modules/syllabus/{ONE}/mapping/review/confirm-by-rule").json()
    assert after["by_rule"] == 0 and after["assignments"][str(number(after, "tbkp-a-1-1"))]["auto_cids"] == [point("P2:3.1")]
    changed = {r["id"] for r, old in zip(table(db), before) if r != old}
    assert changed == {waiting["id"]}


def test_merging_targets_keeps_whose_confirmation_it_was(fresh: HeronDB) -> None:
    def add(target: str, status: str, **evidence: Any) -> None:
        mapping_store.upsert_mappings(fresh, [{
            "source_type": "textbook_kp", "source_workspace_id": B, "source_id": "s", "target_type": "kg_entry",
            "target_id": target, "match_level": "direct", "status": status, "evidence": evidence,
        }])

    add("a", "confirmed", confirmed_by="auto")
    add("b", "suggested")
    mapping_store.migrate_target(fresh, "kg_entry", "a", "b")
    (left,) = mapping_store.list_by_target(fresh, target_type="kg_entry")
    assert mapping_store.is_auto(left)
    add("c", "confirmed")
    mapping_store.migrate_target(fresh, "kg_entry", "c", "b")
    (left,) = mapping_store.list_by_target(fresh, target_type="kg_entry")
    assert left["status"] == "confirmed" and not mapping_store.is_auto(left)


# ---- homes kept in the review ----
def _app() -> Any:
    from backend.main import create_app

    return create_app()


def _set(client: TestClient, database: HeronDB, status: str) -> None:  # noqa: F811
    mapping = row(database, SURE, point("P2:3.1"))["id"]
    assert client.patch(f"/api/modules/syllabus/{ONE}/mappings/{mapping}", json={"status": status}).status_code == 200


@pytest.fixture()
def cards(empty: HeronDB, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> HeronDB:  # noqa: F811
    monkeypatch.setattr(kg_ai, "model_for", lambda _db, _step: ("model", "model"))
    return empty


def _run(database: HeronDB, workspace: dict[str, Any], key: str) -> tuple[str, str]:
    """A review whose items 1 and 2 are certain, 3 has an unsettled doubt; and what the job said."""
    run_id = kg_runs.create_run(database, [{"workspace_id": workspace["id"], "key": key}])["id"]
    model = Model(
        {"cards": [{"title": "Ammonia", "items": [1, 2, 3]}], "reply": ""},
        {"assignments": [{"item": n, "cards": ["k1"], "confident": True} for n in (1, 2, 3)],
         "duplicates": [{"items": [1, 2], "type": "same", "confident": True}]},
    )
    asyncio.run(kg_ai.propose_cards(database, model, run_id))
    kg_runs.confirm_cards(database, run_id)
    return run_id, asyncio.run(kg_ai.assign_items(database, model, run_id))


def _homes(database: HeronDB, run_id: str) -> list[tuple[bool, bool]]:
    found = kg_runs.get_run(database, run_id)["assignments"]
    return [(found[n]["approved"], bool(found[n].get("auto"))) for n in "123"]


def test_certain_items_are_approved_and_carried_to_the_table(cards: HeronDB, tmp_path: Path) -> None:
    workspace = book(cards, tmp_path, "Housecroft")
    key = extract(cards, workspace)
    run_id, said = _run(cards, workspace, key)
    assert _homes(cards, run_id) == [(True, True), (True, True), (False, False)]
    assert said == "自动确认 2 条，待审 1 条；重复：自动确认 1 组，待审 0 组"
    rows = mapping_store.list_by_target(cards, target_type="kg_entry")
    assert len(rows) == 2 and all(mapping_store.is_auto(r) for r in rows)
    # Once the text of the third is settled the rule applies to it too, but only when asked.
    material_items.decide(Path(workspace["workspace_path"]), key, "c2", "accept")
    assert kg_runs.view(cards, run_id)["by_rule"] == 1 and _homes(cards, run_id)[2] == (False, False)
    kg_runs.confirm_by_rule(cards, run_id)
    assert _homes(cards, run_id)[2] == (True, True)


def test_items_taken_back_are_left_alone_in_later_reviews(cards: HeronDB, tmp_path: Path) -> None:
    workspace = book(cards, tmp_path, "Housecroft")
    key = extract(cards, workspace)
    run_id, _ = _run(cards, workspace, key)
    kg_runs.change_homes(cards, run_id, "reopen", [1], [])
    kg_runs.change_homes(cards, run_id, "approve", [2], [])
    assert _homes(cards, run_id) == [(False, False), (True, False), (False, False)]
    assert kg_runs.view(cards, run_id)["by_rule"] == 0
    kg_runs.change_homes(cards, run_id, "remove", [3], [], "k1")  # turned down before it was approved
    material_items.decide(Path(workspace["workspace_path"]), key, "c2", "accept")

    second, _ = _run(cards, workspace, key)
    assert _homes(cards, second) == [(False, False), (True, True), (False, False)]
    by_user = [r for r in mapping_store.list_by_target(cards, target_type="kg_entry") if r["status"] == "confirmed"]
    assert len(by_user) == 1 and not mapping_store.is_auto(by_user[0])  # the user's word is not weakened


@pytest.mark.parametrize("kind, confident, expected", [
    ("same", True, "approved"), ("same", False, ""), ("differs", True, ""),
])
def test_only_certain_repeats_of_the_same_are_approved(
    cards: HeronDB, tmp_path: Path, kind: str, confident: bool, expected: str
) -> None:
    workspace = book(cards, tmp_path, "Housecroft")
    run_id, _ = _run(cards, workspace, extract(cards, workspace))
    answer = {"duplicates": [{"items": [1, 2], "type": kind, "confident": confident}]}
    kg_runs.store_proposal(cards, run_id, answer, auto_confirm=True)
    (group,) = kg_runs.get_run(cards, run_id)["duplicates"]
    assert group["status"] == expected and bool(group.get("auto")) is bool(expected)
    if expected:
        kg_runs.change_duplicates(cards, run_id, ["d1"], "reopen")
        assert kg_runs.view(cards, run_id)["by_rule"] == 0
        (group,) = kg_runs.get_run(cards, run_id)["duplicates"]
        assert group["status"] == "" and "auto" not in group


def test_the_switch_of_the_cards_turns_it_off(cards: HeronDB, tmp_path: Path) -> None:
    kg_ai.save_settings(cards, {"auto_confirm": "off"})
    workspace = book(cards, tmp_path, "Housecroft")
    run_id, said = _run(cards, workspace, extract(cards, workspace, ITEMS))
    assert _homes(cards, run_id) == [(False, False)] * 3 and said.startswith("自动确认 0 条，待审 3 条")


def test_review_unsure_duplicates_setting_defaults_false(cards: HeronDB) -> None:
    assert kg_ai.get_settings(cards)["review_unsure_duplicates"] is False
    kg_ai.save_settings(cards, {"review_unsure_duplicates": True})
    assert kg_ai.get_settings(cards)["review_unsure_duplicates"] is True
    kg_ai.save_settings(cards, {"review_unsure_duplicates": False})
    assert kg_ai.get_settings(cards)["review_unsure_duplicates"] is False
    kg_ai.save_settings(cards, {"review_unsure_duplicates": "on"})
    assert kg_ai.get_settings(cards)["review_unsure_duplicates"] is True
    kg_ai.save_settings(cards, {"review_unsure_duplicates": "off"})
    assert kg_ai.get_settings(cards)["review_unsure_duplicates"] is False
