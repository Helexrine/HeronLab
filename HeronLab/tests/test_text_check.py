"""The shared rules for doubts about a text, and files written before they were shared."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

import pytest

from backend.core import material_items, text_check
from backend.core.text_check import new_doubt, shown, unstated
from backend.modules.textbook.items import build
from backend.modules.video_notes.notes import TEMPLATES, NotesError, NotesStore, view

OLD = Path(__file__).resolve().parent / "fixtures" / "text_check_v1"
"""Written by the program at 8d1aa74, before this module existed. Do not regenerate."""


def _places(*offsets: int, block: str = "b") -> list[dict]:
    return [{"block": block, "at": at} for at in offsets]


# ---- decisions and places ----
@pytest.mark.parametrize("decision, custom, sure, unsure", [
    ("", "", "圆心角", "圆心叫"), ("accept", "", "圆心角", "圆心角"),
    ("keep", "", "圆心叫", "圆心叫"), ("custom", " 圆角 ", "圆角", "圆角"),
])
def test_every_decision_shows_its_words(decision: str, custom: str, sure: str, unsure: str) -> None:
    for confident, expected in ((True, sure), (False, unsure)):
        doubts = [new_doubt("c1", "圆心叫", "圆心角", confident=confident, places=_places(1))]
        text_check.decide(doubts, "c1", decision, custom)
        text, marks = shown("b", "乘圆心叫。", doubts)
        assert text == f"乘{expected}。"
        assert [text[m["from"]:m["to"]] for m in marks] == [expected]
        text_check.decide(doubts, "c1", "")
        assert shown("b", "乘圆心叫。", doubts)[0] == f"乘{'圆心角' if confident else '圆心叫'}。"


def test_all_places_change_together_and_offsets_count_code_points() -> None:
    original = "😀监域，👨‍👩‍👧监域。"
    at = text_check.occurrences("监域", original)
    doubts = [new_doubt("c1", "监域", "大监狱", confident=True, places=_places(*at)),
              new_doubt("c2", "。", "！", places=_places(len(original) - 1))]
    text, marks = shown("b", original, doubts)
    assert text == "😀大监狱，👨‍👩‍👧大监狱。"
    assert [text[m["from"]:m["to"]] for m in marks] == ["大监狱", "大监狱", "。"]
    assert shown("other", original, doubts) == (original, [])


def test_of_overlapping_doubts_the_first_and_longest_counts() -> None:
    short = new_doubt("c1", "NH4", "NH4+", confident=True, places=_places(0, 20))
    long = new_doubt("c2", "NH4 + OH", "NH4+ + OH-", confident=True, places=_places(0))
    inner = new_doubt("c3", "OH", "OH-", confident=True, places=_places(6))
    original = "NH4 + OH gives more NH4"
    assert shown("b", original, [short, long, inner])[0] == "NH4+ + OH- gives more NH4+"
    left = text_check.drop_overlaps([short, long, inner])
    assert [(d["id"], [p["at"] for p in d["places"]]) for d in left] == [("c1", [20]), ("c2", [0])]


def test_what_cannot_be_decided_is_refused() -> None:
    doubts = [new_doubt("c1", "a"), {**new_doubt("c2", "a", "b"), "history": True}]
    for args in (("c1", "accept"), ("c1", "custom", " "), ("c1", "x"), ("c2", "keep")):
        with pytest.raises(ValueError):
            text_check.decide(doubts, *args)
    with pytest.raises(LookupError):
        text_check.decide(doubts, "c9", "keep")


def test_only_certain_suggestions_are_accepted_together() -> None:
    doubts = [new_doubt("c1", "a", "b", confident=True), new_doubt("c2", "a", "b"),
              new_doubt("c3", "a", confident=True), new_doubt("c4", "a", "b", confident=True)]
    text_check.decide(doubts, "c4", "keep")
    assert text_check.pending(doubts) == {"confident": 1, "unsure": 2}
    assert text_check.accept_confident(doubts) == 1
    assert [d["decision"] for d in doubts] == ["accept", "", "", "keep"]


def test_chosen_doubts_are_accepted_kept_and_taken_back_together() -> None:
    doubts = [new_doubt("c1", "a", "b", confident=True), new_doubt("c2", "a", "b"), new_doubt("c3", "a"),
              {**new_doubt("c4", "a", "b"), "history": True, "decision": "keep"}, new_doubt("c5", "a", "b")]
    text_check.decide(doubts, "c2", "custom", "x")
    ids = ["c1", "c2", "c3", "c4"]
    assert text_check.decide_many(doubts, ids, "accept") == 2
    assert [d["decision"] for d in doubts] == ["accept", "accept", "", "keep", ""] and not doubts[1]["custom"]
    assert text_check.decide_many(doubts, ids, "keep") == 1  # the accepted ones stay accepted
    assert [d["decision"] for d in doubts] == ["accept", "accept", "keep", "keep", ""]
    assert text_check.decide_many(doubts, ids, "keep") == 0
    assert text_check.decide_many(doubts, ids, "") == 3
    assert [d["decision"] for d in doubts] == ["", "", "", "keep", ""]
    doubts[0].update(decision="accept", auto=True)
    assert text_check.decide_many(doubts, ["c1"], "keep") == 0
    assert doubts[0]["decision"] == "accept" and doubts[0]["auto"]
    with pytest.raises(LookupError):
        text_check.decide_many(doubts, ["c1", "c9"], "accept")
    with pytest.raises(ValueError):
        text_check.decide_many(doubts, ["c1"], "custom")
    assert doubts[0]["decision"] == "accept"


def test_a_number_is_not_found_inside_another() -> None:
    assert text_check.occurrences("109", "1095 and 109 and 2109") == [9]
    assert text_check.occurrences("109", "1095") == [0]  # nothing better


# ---- facts changed without a word ----
SOURCE = (
    "The rate is 109 s-1 at 25 K; ΔH is 25 kJ mol-1, or between 10 and 20 kJ mol-1. In 1950 200 plants made "
    "20 260 t. NH3, SO42-, $Fe^{3+}$, [Fe(CN)6]4- and NaCl. | Boiling point / K | 239.7 | 1.2 g cm-3, $10^{6}$ m, 5 °C."
)


@pytest.mark.parametrize("text, expected", [
    ("The rate is 10⁹ s⁻¹.", ["10⁹ s⁻¹"]),
    ("The rate is $10^{9}$ s$^{-1}$.", ["$10^{9}$ s$^{-1}$"]),
    ("The rate is 10<sup>9</sup> per second.", ["10<sup>9</sup>"]),
    ("ΔH is 25 kcal mol-1.", ["25 kcal mol-1"]),
    ("1.2 kg cm-3 at 5 °F", ["1.2 kg cm-3", "5 °F"]),
    ("It boils at 293.7 K.", ["293.7 K"]),
    ("PH3, KCl and Fe^{2+} react.", ["PH3", "KCl", "Fe^{2+}"]),
    ("(NH4)2SO4 forms.", ["(NH4)2SO4"]),
    # The same facts, split up, with a subject, or written differently.
    ("Ammonia (NH3) has a ΔH of 10 kJ mol-1.", []),
    ("The boiling point of ammonia is 239.7 K.", []),
    ("ΔH is 25 kJ/mol, that is $25\\,\\mathrm{kJ\\,mol^{-1}}$.", []),
    ("20,260 t in 1950; 200 plants.", []),
    ("$\\mathrm{SO_4^{2-}}$, SO₄²⁻, Fe3+ and $[Fe(CN)_6]^{4-}$", []),
    ("10⁶ m at 5 $^\\circ$C, 1.2 g/cm3", []),
])
def test_changed_numbers_units_and_formulas_are_found(text: str, expected: list[str]) -> None:
    assert [text[a:b] for a, b in unstated(text, SOURCE)] == expected


SECTION = {"key": "0123456789", "code": "15.5", "title": "Hydrides, EH3", "page_start": 7, "page_end": 8,
           "text": "[page 7]\nThe rate is 109 s-1, again 109 s-1. NH4 + OH forms at 25 K.\n[page 8]\nC1 boils."}


def _built(*texts: str, suspects: list[dict] | None = None, **options) -> dict:
    items = [{"kind": "fact", "text": t, "page": 7} for t in texts]
    return build(SECTION, [{"items": items, "suspects": suspects or []}], "ws", 1, **options)


def test_a_repeated_error_is_marked_everywhere() -> None:
    data = _built("The rate is 109 s-1, again 109 s-1.",
                  suspects=[{"from": "109", "to": "10^9", "page": 7, "confident": True}],
                  layer=lambda page: "The rate is 10 9 s-1, again 10 9 s-1." if page == 7 else "")
    (doubt,) = data["corrections"]
    assert len(doubt["places"]) == 2 and doubt["item_ids"] == [data["items"][0]["id"]]
    assert material_items.view(data)[0]["text"] == "The rate is 10^9 s-1, again 10^9 s-1."


def test_words_the_model_already_changed_can_be_refused() -> None:
    suspects = [{"from": "109 s-1", "to": "$10^{9}$ s$^{-1}$", "page": 7, "confident": True},
                {"from": "NH4", "to": "NH4+", "page": 7}, {"from": "NH4 + OH", "to": "NH4+ + OH-", "page": 7}]
    data = _built("The rate is 10⁹ s⁻¹, again 109 s-1.", "NH4+ + OH- forms.", suspects=suspects)
    assert [i["text"] for i in data["items"]] == ["The rate is 109 s-1, again 109 s-1.", "NH4 + OH forms."]
    assert [(d["from"], len(d["places"])) for d in data["corrections"]] == [("109 s-1", 2), ("NH4 + OH", 1)]


def test_unreported_changes_become_doubts_without_a_suggestion() -> None:
    data = _built("The rate is 10⁹ s-1.", "NH3 forms at 25 K.", "EH3 is a hydride.", "Again 10⁹ s-1.")
    assert [(d["from"], d["to"], d["confident"], len(d["item_ids"])) for d in data["corrections"]] == [
        ("10⁹ s-1", "", False, 2), ("NH3", "", False, 1)]
    assert "原文里找不到" in data["corrections"][0]["reason"]
    assert [i["flagged"] for i in material_items.view(data)] == [True, True, False, True]
    assert material_items.pending_count(data) == 2


def test_a_reported_change_is_not_listed_twice() -> None:
    data = _built("It is 10⁹ per second.", suspects=[
        {"from": "109 s-1", "to": "10^9 s-1", "page": 7, "confident": True, "reason": "上标"}])
    (doubt,) = data["corrections"]
    assert doubt["from"] == "10⁹" and "109 s-1" in doubt["reason"] and doubt["places"]


# ---- files from before ----
@pytest.mark.parametrize("name", ["textbook_untouched", "textbook_decided", "textbook_all_confident"])
def test_old_items_read_the_same(name: str, tmp_path: Path) -> None:
    file = tmp_path / "parsed" / "items" / "0123456789.json"
    file.parent.mkdir(parents=True)
    shutil.copy(OLD / name / file.name, file)
    before, expected = file.read_bytes(), json.loads((OLD / name / "view.json").read_text(encoding="utf-8"))
    data = material_items.load(tmp_path, "0123456789")
    assert material_items.view(data) == expected["items"]
    assert material_items.pending_count(data) == expected["pending"]
    assert file.read_bytes() == before
    if name == "textbook_untouched":
        # Decisions made now have the effect they had then.
        for args in (("c1", "keep"), ("c3", "accept"), ("c4", "accept"), ("c5", "keep"), ("c6", "custom", "O–H")):
            data = material_items.decide(tmp_path, "0123456789", *args)
        then = json.loads((OLD / "textbook_decided" / "view.json").read_text(encoding="utf-8"))
        assert material_items.view(data) == then["items"]


def _old_notes(name: str, tmp_path: Path) -> tuple[NotesStore, str, Path]:
    work = tmp_path / "work"
    shutil.copytree(OLD / name, work)
    template = name.split("_")[1]
    return NotesStore(work), template, work / "output" / template


@pytest.mark.parametrize("name", [
    "video_lecture_untouched", "video_lecture_decided", "video_musing_untouched", "video_musing_decided"])
def test_old_notes_read_the_same(name: str, tmp_path: Path) -> None:
    store, template, folder = _old_notes(name, tmp_path)
    files = {p: p.read_bytes() for p in (tmp_path / "work").rglob("*") if p.is_file()}
    old = json.loads((folder / "v0001.json").read_text(encoding="utf-8"))
    notes = store.load(template)
    assert notes["schema_version"] == 2
    assert [b["text"] for s in view(notes)["sections"] for b in s["blocks"]] == [
        b["text"] for s in old["sections"] for b in s["blocks"]]
    meta = json.loads((tmp_path / "work/raw/meta.json").read_text(encoding="utf-8"))
    assert TEMPLATES[template].render(meta, notes) == (folder / "v0001.md").read_text(encoding="utf-8")
    assert files == {p: p.read_bytes() for p in (tmp_path / "work").rglob("*") if p.is_file()}


def test_old_decisions_can_be_taken_back_where_the_place_is_certain(tmp_path: Path) -> None:
    store, template, folder = _old_notes("video_musing_decided", tmp_path)
    before = (folder / "v0001.json").read_bytes()
    doubts = {d["id"]: d for d in store.load(template)["doubts"]}
    assert {i: d["decision"] for i, d in doubts.items() if i[0] == "u"} == {
        "u001": "accept", "u002": "custom", "u003": "keep", "u004": "custom", "u005": "", "u006": ""}
    assert [i for i, d in doubts.items() if d.get("history")] == ["u004", "c003"]
    assert doubts["c001"]["decision"] == "keep"

    text = lambda notes: "".join(b["text"] for s in view(notes)["sections"] for b in s["blocks"])  # noqa: E731
    assert "半圆叫的事情" in text(store.decide(template, 1, "u001", ""))
    assert "圆心叫，" in text(store.decide(template, 1, "u002", ""))
    assert "十一维空间，十一维很抽象" in text(store.decide(template, 1, "c001", ""))
    with pytest.raises(NotesError):
        store.decide(template, 1, "u004", "keep")

    # The file is written in the new form once, with a copy for the earlier program.
    assert (folder / "v0001.v1.json").read_bytes() == before
    assert json.loads((folder / "v0001.json").read_text(encoding="utf-8"))["schema_version"] == 2
    assert [v["version"] for v in store.index()[template]["versions"]] == [1]


def test_a_failed_decision_leaves_an_old_file_alone(tmp_path: Path) -> None:
    store, template, folder = _old_notes("video_musing_decided", tmp_path)
    before = (folder / "v0001.json").read_bytes()
    with pytest.raises(NotesError):
        store.decide(template, 1, "u004", "keep")
    assert (folder / "v0001.json").read_bytes() == before and not (folder / "v0001.v1.json").exists()


def test_each_doubt_carries_the_words_around_it_without_storing_them():
    original = "Intro line\n" + "x" * 80 + " rate is 109 s-1 at $\\mathrm{NH_3}$ surface"
    doubts = [
        text_check.new_doubt("c1", "109 s-1", "10^9 s-1", places=[{"block": "b", "at": original.index("109")}]),
        text_check.new_doubt("c2", "NH_3", places=[{"block": "b", "at": original.index("NH_3")}]),
        text_check.new_doubt("c3", "lost"),
    ]
    first, formula, lost = text_check.in_context(doubts, {"b": original})
    assert first["context"]["word"] == "109 s-1"
    assert first["context"]["before"].startswith("…") and first["context"]["before"].endswith("rate is ")
    assert first["context"]["after"] == " at $\\mathrm{NH_3}$ surface"
    assert formula["context"]["word"] == "$\\mathrm{NH_3}$"  # a formula is not cut apart
    assert "context" not in lost and all("context" not in d for d in doubts)


# Spellings of a book read by OCR, and what a model makes of them.
BOOK_SPELLINGS = (
    "Liquid NH 3 boils at 240 K. (NH 4 ) 2 SO 4 and HSO 4 - are formed, as are [Co(NH 3 ) 6 ] 3+ and N 2 H 4. "
    "The rate is 2 × 10<sup>9</sup> s<sup>-1</sup> and ΔH = − 46 kJ mol -1; E = −0.33 V. CO 2 and NH 4 + remain. "
    "The yield is 10 9 units, between 10-20 °C. It gives PO 4 3-."
)


@pytest.mark.parametrize("text", [
    "NH3 boils at 240 K.", "$\\mathrm{NH_3}$ is a liquid.", "(NH4)2SO4 is formed.", "HSO₄⁻ is formed.",
    "[Co(NH3)6]3+ is formed.", "N₂H₄ is formed.", "The rate is $2 \\times 10^{9}$ s$^{-1}$.",
    "ΔH is −46 kJ/mol.", "E = -0.33 V", "CO2 and NH4+ remain.", "kJ mol−1 gives −46 kJ mol-1.", "Between 10 and 20 °C.",
])
def test_the_same_fact_written_differently_is_not_doubted(text: str) -> None:
    assert unstated(text, BOOK_SPELLINGS) == []


@pytest.mark.parametrize("text, wrong", [
    ("The rate is 2 × 109 s-1.", "109 s-1"),
    ("The yield is 10^8 units.", "10^8"),
    ("The yield is 109 units.", "109"),
    ("HSO₃⁻ is formed.", "HSO₃⁻"),
    ("ΔH is 46 kJ mol-1.", "46 kJ mol-1"),
    ("E = 0.33 V", "0.33 V"),
    ("It boils at −240 K.", "240 K"),
    ("PO4 remains.", "PO4"),
    ("NH2 is a liquid.", "NH2"),
])
def test_a_real_error_is_still_doubted(text: str, wrong: str) -> None:
    assert [text[a:b] for a, b in unstated(text, BOOK_SPELLINGS)] == [wrong]


def test_a_section_extracted_before_is_compared_again(tmp_path: Path) -> None:
    (tmp_path / "parsed").mkdir()
    (tmp_path / "parsed" / "book_full.md").write_text("## 1.1 A\n\nNH 3 boils at 240 K.\n", encoding="utf-8")
    (section,) = material_items.read_sections(tmp_path)
    item = {"id": "i1", "kind": "fact", "text": "NH3 boils at 250 K.", "page": 1}
    doubts = [
        new_doubt("c1", "NH3", places=_places(0, block="i1"), item_ids=["i1"]),
        new_doubt("c2", "250 K", places=_places(13, block="i1"), item_ids=["i1"]),
        {**new_doubt("c3", "boils", places=_places(4, block="i1"), item_ids=["i1"]), "decision": "keep"},
    ]
    material_items.save(tmp_path, {"key": section["key"], "items": [item], "corrections": doubts})
    data = material_items.load(tmp_path, section["key"])
    assert data is not None and [d["id"] for d in data["corrections"]] == ["c2", "c3"]
    assert data["rules"] == material_items.CHECK_RULES
