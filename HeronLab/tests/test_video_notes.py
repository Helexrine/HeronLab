"""AI notes for videos: checks, repair, versions and unclear words. No model or network needed."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from backend.modules.video_notes.notes import NotesError, NotesStore, Template, generate_notes
from backend.modules.video_notes.notes.contract import chunk_paragraphs, validate
from backend.modules.video_notes.notes.render import timed_url

PARAGRAPHS = [
    {"id": "p0001", "start": 0.0, "end": 10.0, "text": "今天讲弧度。"},
    {"id": "p0002", "start": 10.0, "end": 70.0, "text": "弧长等于半径乘圆心叫。"},
    {"id": "p0003", "start": 70.0, "end": 80.0, "text": "记得点赞关注。"},
]
TEMPLATE = Template(id="lecture", name="讲课", instructions="Edit the transcript.")


def good() -> dict:
    return {
        "sections": [{"title": "弧度", "blocks": [
            {"refs": ["p0001"], "text": "今天讲弧度。"},
            {"refs": ["p0002"], "text": "弧长等于半径乘圆心叫。"},
        ]}],
        "dropped": [{"refs": ["p0003"], "reason": "求关注"}],
        "unclear": [{"ref": "p0002", "text": "圆心叫", "guess": "圆心角", "reason": "同音"}],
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
    meta = {"title": "弧度制", "url": "https://www.bilibili.com/video/BV1xx?p=2"}
    (tmp_path / "raw/meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (tmp_path / "parsed/transcript.json").write_text(
        json.dumps({"paragraphs": PARAGRAPHS}), encoding="utf-8"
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
    chunks = chunk_paragraphs(PARAGRAPHS, 12)
    assert [[p["id"] for p in c] for c in chunks] == [["p0001"], ["p0002"], ["p0003"]]
    assert len(chunk_paragraphs(PARAGRAPHS, 1000)) == 1


def test_times_come_from_the_transcript(work: Path) -> None:
    notes = run(work, FakeClient(good()), model="local")
    block = notes["sections"][0]["blocks"][1]
    assert (block["start"], block["end"]) == (10.0, 70.0)
    text = (work / "output/lecture/v0001.md").read_text(encoding="utf-8")
    assert "[0:10–1:10](https://www.bilibili.com/video/BV1xx?p=2&t=10)" in text
    assert "可能是“圆心角”" in text and "求关注" in text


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
        return {"sections": [{"title": "弧度", "blocks": [{"refs": [ref], "text": ref}]}]}

    seen: list[float] = []
    template = Template(id="lecture", name="讲课", instructions="", chunk_chars=12)
    client = FakeClient(part("p0001"), part("p0002"), part("p0003"))
    notes = run(work, client, template, progress=lambda _m, f: seen.append(f))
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

    template = Template(id="lecture", name="讲课", instructions="", chunk_chars=12)
    with pytest.raises(RuntimeError, match="quota"):
        run(work, Client(), template)
    assert len(cancelled) == 2


def test_template_check_takes_part_in_the_repair(work: Path) -> None:
    template = Template(id="musing", name="随想", instructions="",
                        check=lambda _source, p: [] if len(p["unclear"]) == 0 else ["too many"])
    fixed = good()
    fixed["unclear"] = []
    client = FakeClient(good(), fixed)
    assert run(work, client, template)["unclear"] == [] and "too many" in client.prompts[1]


def test_versions_are_kept_and_can_be_switched(work: Path) -> None:
    run(work, FakeClient(good()))
    run(work, FakeClient(good()), feedback="更短")
    store = NotesStore(work)
    assert store.load("lecture")["version"] == 2
    store.activate("lecture", 1)
    assert store.load("lecture")["version"] == 1
    assert run(work, FakeClient(good()))["version"] == 3  # never reuses a number
    with pytest.raises(NotesError):
        store.activate("lecture", 9)
    with pytest.raises(NotesError):
        store.load("../raw", 1)


def test_unclear_words_can_be_corrected_once(work: Path) -> None:
    run(work, FakeClient(good()))
    store = NotesStore(work)
    notes = store.resolve("lecture", 1, "u001", "圆心角")
    assert notes["sections"][0]["blocks"][1]["text"] == "弧长等于半径乘圆心角。"
    text = (work / "output/lecture/v0001.md").read_text(encoding="utf-8")
    assert "圆心角。" in text and "待确认" not in text
    with pytest.raises(NotesError, match="already"):
        store.resolve("lecture", 1, "u001")
    transcript = json.loads((work / "parsed/transcript.json").read_text(encoding="utf-8"))
    assert transcript["paragraphs"] == PARAGRAPHS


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
