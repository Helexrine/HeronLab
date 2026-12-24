"""AI notes for videos: checks, repair, versions and unclear words. No model or network needed."""
from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest

from backend.core.text_check import find_corrections
from backend.modules.video_notes.notes import (
    TEMPLATES, NotesError, NotesStore, Template, generate_notes, view,
)
from backend.modules.video_notes.notes.compare import missing_runs
from backend.modules.video_notes.notes.contract import chunk_paragraphs, validate
from backend.modules.video_notes.notes.render import timed_url

PARAGRAPHS = [
    {"id": "p0001", "start": 0.0, "end": 10.0, "text": "今天讲弧度。"},
    {"id": "p0002", "start": 10.0, "end": 70.0, "text": "弧长等于半径乘圆心叫。"},
    {"id": "p0003", "start": 70.0, "end": 80.0, "text": "记得点赞关注。"},
]
LECTURE, MUSING = TEMPLATES["lecture"], TEMPLATES["musing"]
TEMPLATE = MUSING  # one call per chunk, no summary
SHORT_CHUNKS = replace(MUSING, chunk_size=8, whole_size=8)


def good() -> dict:
    return {
        "sections": [{"title": "弧度", "blocks": [
            {"refs": ["p0001"], "text": "今天讲弧度。"},
            {"refs": ["p0002"], "text": "弧长等于半径乘圆心叫。"},
        ]}],
        "dropped": [{"refs": ["p0003"], "reason": "求关注"}],
        "unclear": [{"ref": "p0002", "text": "圆心叫", "guess": "圆心角", "reason": "同音"}],
    }


def lecture_part() -> dict:
    part = good()
    part["sections"][0]["digest"] = "弧长公式：$l = r\\theta$。"
    part["dropped"][0] |= {"kind": "sponsor", "facts": "赞助商是某课程"}
    part["sections"][0]["blocks"][0]["text"] = "今天学弧度。"
    part["corrections"] = [{"from": "狐度", "to": "弧度"}, "junk"]
    return part


SUMMARY = {
    "thesis": "弧度让弧长公式更简单。",
    "points": [{"section": "s001", "title": "公式", "text": "先换成弧度再代入。"}],
    "quotes": [],
}


class FakeClient:
    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.prompts: list[str] = []

    async def chat_json(self, profile_id, system_prompt, user_prompt, **_):
        self.prompts.append(user_prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.fixture
def work(tmp_path: Path) -> Path:
    (tmp_path / "raw").mkdir()
    (tmp_path / "parsed").mkdir()
    meta = {"title": "弧度制", "url": "https://www.bilibili.com/video/BV1xx?p=2",
            "platform": "bilibili", "duration": 80.0, "published": "20261206"}
    (tmp_path / "raw/meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (tmp_path / "parsed/transcript.json").write_text(
        json.dumps({"paragraphs": PARAGRAPHS, "language": "zh", "source": "asr"}), encoding="utf-8"
    )
    return tmp_path


def run(work: Path, client: FakeClient, template: Template = TEMPLATE, **kwargs) -> dict:
    return asyncio.run(generate_notes(work, template, profile_id="m", client=client, **kwargs))


def _lost(p: dict) -> None:
    p["dropped"] = []


def _unknown(p: dict) -> None:
    p["sections"][0]["blocks"][0]["refs"].append("p0099")


def _both(p: dict) -> None:
    p["dropped"][0]["refs"].append("p0001")


def _swapped(p: dict) -> None:
    p["sections"][0]["blocks"].reverse()


def _invented_time(p: dict) -> None:
    p["sections"][0]["blocks"][0]["text"] = "[00:10] 今天讲弧度。"


def _misquoted(p: dict) -> None:
    p["unclear"][0]["text"] = "半圆"


def _own_mark(p: dict) -> None:
    p["sections"][0]["blocks"][1]["text"] = "弧长等于半径乘==圆心叫==。"


def _twice(p: dict) -> None:
    p["unclear"].append({"ref": "p0002", "text": "圆心"})


def _too_long(p: dict) -> None:
    p["sections"][0]["blocks"][1]["text"] = "叫" * 21
    p["unclear"][0]["text"] = "叫" * 21


def _heading(p: dict) -> None:
    p["sections"][0]["blocks"][0]["text"] = "## 弧度\n今天讲弧度。"


def _no_reason(p: dict) -> None:
    p["dropped"][0]["reason"] = ""


@pytest.mark.parametrize(("spoil", "message"), [
    (_lost, "Neither used nor dropped: p0003"),
    (_unknown, "Unknown paragraph ids: p0099"),
    (_both, "Both used and dropped: p0001"),
    (_swapped, "out of order"),
    (_invented_time, "timestamp"),
    (_misquoted, "Unclear text"),
    (_no_reason, "no reason"),
    (_own_mark, "`==`"),
    (_twice, "listed twice"),
    (_too_long, "longer than 20"),
    (_heading, "heading"),
])
def test_checks_reject_bad_output(spoil, message: str) -> None:
    payload = good()
    assert validate(PARAGRAPHS, payload, TEMPLATE) == []
    spoil(payload)
    assert any(message in e for e in validate(PARAGRAPHS, payload, TEMPLATE))


@pytest.mark.parametrize("payload", [
    None, [], "x", {"sections": "x"}, {"sections": [{"title": 1, "blocks": [{"refs": 5, "text": None}]}]},
    {"sections": [], "unclear": [{"ref": ["p0001"], "text": 3}]}, {"dropped": [{"refs": [{}]}]},
])
def test_malformed_output_is_reported_not_raised(payload) -> None:
    assert validate(PARAGRAPHS, payload, TEMPLATE)


def test_chunks_keep_whole_paragraphs() -> None:
    assert [[p["id"] for p in c] for c in chunk_paragraphs(PARAGRAPHS, SHORT_CHUNKS)] == [
        ["p0001"], ["p0002"], ["p0003"]]
    assert len(chunk_paragraphs(PARAGRAPHS, MUSING)) == 1
    even = [{"id": f"p{i}", "text": "字" * 100} for i in range(31)]
    sizes = [len(c) for c in chunk_paragraphs(even, replace(MUSING, chunk_size=1000, whole_size=1000))]
    assert sum(sizes) == 31 and max(sizes) - min(sizes) <= 1


def test_musing_follows_the_users_layout(work: Path) -> None:
    notes = run(work, FakeClient(good()), model="local")
    block = notes["sections"][0]["blocks"][1]
    assert (block["start"], block["end"]) == (10.0, 70.0)
    assert (work / "output/musing/v0001.md").read_text(encoding="utf-8") == """---
title: "弧度制"
date: "2026-12-06"
duration: "1:20"
platform: "bilibili"
source: "https://www.bilibili.com/video/BV1xx?p=2"
tags: ["随想"]
uncertain: 1
raw: "parsed/transcript.md"
---

# 弧度制

## 弧度 [0:00]

今天讲弧度。

弧长等于半径乘==圆心叫==。
"""


def test_lecture_follows_the_users_layout(work: Path) -> None:
    seen: list[float] = []
    client = FakeClient(lecture_part(), SUMMARY)
    run(work, client, LECTURE, progress=lambda _m, f: seen.append(f))
    text = (work / "output/lecture/v0001.md").read_text(encoding="utf-8")
    headings = [line for line in text.splitlines() if line.startswith("#")]
    assert headings == ["# 弧度制", "# 一、中文摘要", "# 二、教学干货（按原片时间轴）",
                        "## 弧度 [0:00–1:10]", "# 三、附注", "# 四、清洗后的全文"]
    assert "[1:10](https://www.bilibili.com/video/BV1xx?p=2&t=70) 赞助商是某课程" in text
    assert "“圆心叫”，可能是“圆心角”" in text and "今天讲→今天学" in text and "狐度" not in text and "==" not in text
    full = text.split("# 四、")[1]
    assert full.index("**[0:10–1:10]** 弧长") < full.index("*(sponsor segment — removed)*")
    assert "[s001] 弧度" in client.prompts[1] and seen == [0.5, 1.0]

    two = lecture_part()
    two["dropped"].append({"refs": ["p0003"], "kind": "sponsor", "reason": "求订阅", "facts": ""})
    run(work, FakeClient(two, SUMMARY), LECTURE)
    text = (work / "output/lecture/v0002.md").read_text(encoding="utf-8")
    assert text.count("sponsor segment") == 1


def test_lecture_needs_a_digest_and_a_sound_summary(work: Path) -> None:
    bad_summary = {**SUMMARY, "points": [{"section": "s009", "title": "x", "text": "y"}]}
    client = FakeClient(good(), lecture_part(), bad_summary, SUMMARY)
    notes = run(work, client, LECTURE)
    assert "has no `digest`" in client.prompts[1] and "unknown section" in client.prompts[3]
    assert notes["summary"] == SUMMARY


@pytest.mark.parametrize("payload", [None, {}, {"thesis": 1, "points": "x", "quotes": [1]}])
def test_malformed_summary_is_reported_not_raised(payload) -> None:
    assert LECTURE.summary.check({"sections": []}, payload)


def test_length_problem_asks_for_a_repair_then_becomes_a_warning(work: Path) -> None:
    source = [{"id": "p0001", "start": 0.0, "end": 60.0, "text": "字" * 200}]
    (work / "parsed/transcript.json").write_text(json.dumps({"paragraphs": source}), encoding="utf-8")

    def answer(length: int) -> dict:
        return {"sections": [{"title": "话", "blocks": [{"refs": ["p0001"], "text": "字" * length}]}]}

    client = FakeClient(answer(80), answer(170))
    assert run(work, client)["warnings"] == [] and "0.40" in client.prompts[1]
    assert "0.45" in run(work, FakeClient(answer(80), answer(90)))["warnings"][0]
    broken = {"sections": []}  # the repair made it worse: keep the usable first answer
    assert "0.40" in run(work, FakeClient(answer(80), broken))["warnings"][0]


def test_code_in_a_lecture_is_not_mistaken_for_markup() -> None:
    part = lecture_part()
    part["sections"][0]["digest"] = "```python\n# 判断\nif a == b: pass\n```"
    assert validate(PARAGRAPHS, part, LECTURE) == []


def test_two_sections_cannot_share_a_start(work: Path) -> None:
    shared = good()
    blocks = shared["sections"][0]["blocks"]
    blocks[1]["refs"] = ["p0001", "p0002"]
    shared["sections"] = [{"title": "一", "blocks": blocks[:1]}, {"title": "二", "blocks": blocks[1:]}]
    client = FakeClient(shared, good())
    run(work, client)
    assert "same paragraph" in client.prompts[1]


def test_one_repair_sees_the_problems_and_the_source(work: Path) -> None:
    bad = good()
    _lost(bad)
    client = FakeClient(bad, good())
    assert run(work, client, feedback="多留例子")["version"] == 1
    assert "p0003" in client.prompts[1].split("PROBLEMS TO FIX")[1]
    assert PARAGRAPHS[0]["text"] in client.prompts[1] and "多留例子" in client.prompts[1]


def test_unreadable_answer_is_repaired_and_failure_saves_nothing(work: Path) -> None:
    run(work, FakeClient(ValueError("no json"), good()))
    before = {p: p.read_bytes() for p in (work / "output").rglob("*") if p.is_file()}
    bad = good()
    _lost(bad)
    with pytest.raises(NotesError, match="0:00–1:20"):
        run(work, FakeClient(bad, bad))
    assert before == {p: p.read_bytes() for p in (work / "output").rglob("*") if p.is_file()}


def test_long_transcript_is_joined_across_chunks(work: Path) -> None:
    def part(ref: str) -> dict:
        text = next(p["text"] for p in PARAGRAPHS if p["id"] == ref)
        return {"sections": [{"title": "弧度", "blocks": [{"refs": [ref], "text": text}]}]}

    seen: list[float] = []
    client = FakeClient(part("p0001"), part("p0002"), part("p0003"))
    notes = run(work, client, SHORT_CHUNKS, progress=lambda _m, f: seen.append(f))
    assert len(notes["sections"]) == 1
    assert [b["id"] for b in notes["sections"][0]["blocks"]] == ["b0001", "b0002", "b0003"]
    assert seen[-1] == 1.0 and "context only" in client.prompts[1]


def test_failure_in_one_chunk_stops_the_others(work: Path) -> None:
    cancelled: list[str] = []

    class Client:
        async def chat_json(self, profile_id, system_prompt, user_prompt, **_):
            if "[p0001]" in user_prompt:
                raise RuntimeError("quota")
            try:
                await asyncio.sleep(30)
            except asyncio.CancelledError:
                cancelled.append("x")
                raise

    with pytest.raises(RuntimeError, match="quota"):
        run(work, Client(), SHORT_CHUNKS)
    assert len(cancelled) == 2


def test_versions_are_kept_and_can_be_switched(work: Path) -> None:
    run(work, FakeClient(good()))
    run(work, FakeClient(good()), feedback="更短")
    store = NotesStore(work)
    assert store.load("musing")["version"] == 2
    store.activate("musing", 1)
    assert store.load("musing")["version"] == 1
    assert run(work, FakeClient(good()))["version"] == 3  # never reuses a number
    with pytest.raises(NotesError):
        store.activate("musing", 9)
    with pytest.raises(NotesError):
        store.load("../raw", 1)


def _texts(notes: dict) -> list[str]:
    return [b["text"] for s in view(notes)["sections"] for b in s["blocks"]]


def test_unclear_words_can_be_corrected_and_taken_back(work: Path) -> None:
    run(work, FakeClient(good()))
    store = NotesStore(work)
    notes = store.decide("musing", 1, "u001", "accept")
    assert _texts(notes)[1] == "弧长等于半径乘圆心角。"
    text = (work / "output/musing/v0001.md").read_text(encoding="utf-8")
    assert "圆心角。" in text and "==" not in text and "uncertain: 0" in text
    assert _texts(store.decide("musing", 1, "u001", "custom", " 圆心 "))[1] == "弧长等于半径乘圆心。"
    assert _texts(store.decide("musing", 1, "u001", ""))[1] == "弧长等于半径乘圆心叫。"
    assert "==圆心叫==" in (work / "output/musing/v0001.md").read_text(encoding="utf-8")
    transcript = json.loads((work / "parsed/transcript.json").read_text(encoding="utf-8"))
    assert transcript["paragraphs"] == PARAGRAPHS


def test_a_change_inside_an_unclear_passage_is_told_there(work: Path) -> None:
    part = good()
    part["sections"][0]["blocks"][1]["text"] = "弧线长度等于半径乘圆心叫。"
    part["unclear"] = [{"ref": "p0002", "text": "弧线长度等于", "guess": "", "reason": "听不清"}]
    part["corrections"] = [{"from": "弧长", "to": "弧线长度"}]
    doubts = run(work, FakeClient(part))["doubts"]
    assert [(d["id"], d["reason"]) for d in doubts] == [("u001", "听不清；转写稿原文是“弧长”")]


def _corrected(source: str, text: str, *listed: tuple[str, str]) -> list[tuple[str, str, list[int]]]:
    block = {"id": "b0001", "refs": ["p1"], "start": 0.0, "text": text}
    found = find_corrections(list(listed), [block], {"p1": source})
    for c in found:
        assert all(text[p["at"]:].startswith(c["to"]) for p in c["places"])
    return [(c["from"], c["to"], [p["at"] for p in c["places"]]) for c in found]


@pytest.mark.parametrize("source, text, listed, expected", [
    # The word that was already right is not taken for the corrected one.
    ("十一维很难，就是说这个十一位空间", "十一维很难，这个十一维空间", [("十一位", "十一维")],
     [("十一位", "十一维", [8])]),
    # Not listed, or listed with words that were never said.
    ("他进了监域以后", "他进了监狱以后", [("坚果", "监狱")], [("了监域", "了监狱", [2])]),
    ("I use clawed code every day", "I use Claude Code every day", [], [("clawed", "Claude", [6])]),
    # Fillers, stutter and small particles are no corrections.
    ("呃因为因为因为我跑的很快", "因为我跑得很快", [], []),
])
def test_corrections_are_found_in_the_text(source, text, listed, expected) -> None:
    assert _corrected(source, text, *listed) == expected


def test_a_correction_can_be_taken_back_and_redone(work: Path) -> None:
    fixed = good()
    fixed["unclear"] = []
    fixed["sections"][0]["blocks"][1]["text"] = "弧线长度等于半径乘圆心角。"
    fixed["corrections"] = [{"from": "圆心叫", "to": "圆心角"}, {"from": "弧长", "to": "弧线长度"}]
    run(work, FakeClient(fixed))
    store = NotesStore(work)
    ids = {d["to"]: d["id"] for d in store.load("musing")["doubts"]}
    text = lambda decision, to: _texts(store.decide("musing", 1, ids[to], decision))[1]  # noqa: E731
    # The first change moves the second one.
    assert text("keep", "弧线长度") == "弧长等于半径乘圆心角。"
    assert text("keep", "圆心角") == "弧长等于半径乘圆心叫。"
    assert "圆心叫。" in (work / "output/musing/v0001.md").read_text(encoding="utf-8")
    # Accepted without the user at first; once it is taken back, it waits.
    assert text("", "弧线长度") == "弧长等于半径乘圆心叫。"
    assert text("accept", "弧线长度") == "弧线长度等于半径乘圆心叫。"
    assert text("accept", "圆心角") == "弧线长度等于半径乘圆心角。"
    with pytest.raises(NotesError):
        store.decide("musing", 1, "c099", "keep")


def test_damaged_index_is_not_overwritten(work: Path) -> None:
    run(work, FakeClient(good()))
    index = work / "output/notes.json"
    index.write_text("{", encoding="utf-8")
    with pytest.raises(NotesError, match="damaged"):
        run(work, FakeClient(good()))
    assert index.read_text(encoding="utf-8") == "{"


def test_timed_url_replaces_an_old_time() -> None:
    assert timed_url("https://www.youtube.com/watch?v=a&t=3s", 65.9) == (
        "https://www.youtube.com/watch?v=a&t=65"
    )
    assert timed_url("https://www.bilibili.com/video/BV1?p=2", 5).endswith("?p=2&t=5")


SPOKEN = (
    "我们会把一些东西和自己捆绑在一起然后我们在不断的或者是捡对或者是磕怎么还有我们磕着少女的事"
    "执念对我们会慢慢的把自己关在这里面然后呢用spotify这个这第一步已经走完了"
)
EDITED = (
    "我们会把一些东西和自己捆绑在一起，然后不断地……捡对或者是磕，怎么还有我们磕着少女的事，对，执念。"
    "我们会慢慢把自己关在这里面。用 Spotify，第一步已经走完了。"
)


def test_only_real_losses_and_additions_are_reported() -> None:
    assert missing_runs(SPOKEN, EDITED) == [] == missing_runs(EDITED, SPOKEN)
    shorter = EDITED.replace("捡对或者是磕，怎么还有我们磕着少女的事，对，", "")
    assert len(missing_runs(SPOKEN, shorter)) == 1 and "磕着少女的事" in missing_runs(SPOKEN, shorter)[0]
    added = "这说明每个人都应该学会与过去的自己和解"
    assert missing_runs(EDITED + added, SPOKEN) == [added]
    assert missing_runs("好这个就是这个就相当于是这个", "这就像是缩进。") == []  # a tidied stutter
    said = "so um this video is sponsored by Example and they gave me early access to it. Now layer two."
    assert "sponsored by Example" in missing_runs(said, "Now, layer two.")[0]
    assert missing_runs("so so I I think it's, you know, simple", "I think it’s simple.") == []


def test_lost_words_are_named_in_the_repair(work: Path) -> None:
    source = [{"id": "p0001", "start": 0.0, "end": 60.0, "text": SPOKEN}]
    (work / "parsed/transcript.json").write_text(json.dumps({"paragraphs": source}), encoding="utf-8")

    def answer(text: str) -> dict:
        return {"sections": [{"title": "执念", "blocks": [{"refs": ["p0001"], "text": text}]}]}

    client = FakeClient(answer(EDITED.replace("捡对或者是磕，怎么还有我们磕着少女的事，对，", "")), answer(EDITED))
    assert run(work, client)["warnings"] == []
    assert "磕着少女的事" in client.prompts[1].split("PROBLEMS TO FIX")[1]
    assert "word for word" in client.prompts[1]


def test_part_of_a_paragraph_can_be_a_dropped_advert() -> None:
    part = lecture_part()
    part["dropped"].append({"refs": ["p0002"], "kind": "sponsor", "reason": "赞助", "facts": "由某某赞助"})
    assert validate(PARAGRAPHS, part, LECTURE) == []


def test_names_are_agreed_before_a_split_run(work: Path) -> None:
    def part(ref: str) -> dict:
        text = next(p["text"] for p in PARAGRAPHS if p["id"] == ref)
        return {"sections": [{"title": ref, "digest": "要点", "blocks": [{"refs": [ref], "text": text}]}]}

    parts = [part("p0001"), part("p0002"), part("p0003")]
    template = replace(LECTURE, chunk_size=8, whole_size=8)
    names = {"names": [{"name": "圆心角", "heard": ["圆心叫", "没出现过"]}, {"name": "x", "heard": []}]}
    client = FakeClient(names, *parts, SUMMARY)
    run(work, client, template)
    assert all("- 圆心角 (in the transcript: 圆心叫)\n" in p for p in client.prompts[1:4])
    # The list is only a help: the notes are still made without it.
    assert run(work, FakeClient({}, {}, *parts, SUMMARY), template)["version"] == 2
