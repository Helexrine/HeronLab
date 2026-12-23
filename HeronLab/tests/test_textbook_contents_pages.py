"""A scanned book: find its printed contents, then take chapters and the page offset.

The engine is faked at the level every engine shares: it reads the file it is given
and numbers the pages the way the real assembly does.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from backend.core.ocr_providers import _assemble_pages
from backend.modules.textbook import contents_pages, page_numbers

PAGES = 300
OFFSET = 21
FIRST, LAST = 8, 21


def contents_page(at: int) -> str:
    rows = "\n".join(f"{at}.{i} Topic {10 * at + i}" for i in range(1, 8))
    return f"## Contents\n\n{rows}" if at == 0 else f"{rows}"


def body_of(number: int) -> str:
    if FIRST <= number <= LAST:
        return contents_page(number - FIRST)
    if number == 2:
        return "\n".join(f"Office {n}" for n in (8, 2001, 225, 1801, 2041, 11))
    return f"Prose about page {number} and nothing else."


@pytest.fixture
def engine(monkeypatch):
    """Records which pages of the book each run was given."""
    runs: list[list[int]] = []

    async def fake(profile, src, out_dir, page_offset, report):
        import pymupdf

        with pymupdf.open(str(src)) as doc:
            numbers = [int(page.get_text().split("-")[1]) for page in doc]
        runs.append(numbers)
        layout = {
            str(at): {"blocks": [{"label": "number", "content": str(n - OFFSET)}]}
            for at, n in enumerate(numbers, start=1) if n > OFFSET
        }
        (Path(out_dir) / "paddle_layout.json").write_text(json.dumps(layout))
        return _assemble_pages([body_of(n) for n in numbers], Path(out_dir) / "x.md", page_offset, "fake")

    monkeypatch.setattr(contents_pages, "run_ocr_with_profile", fake)
    return runs


@pytest.fixture
def book(tmp_path: Path) -> Path:
    import pymupdf

    path = tmp_path / "book.pdf"
    with pymupdf.open() as doc:
        for number in range(1, PAGES + 1):
            doc.new_page().insert_text((72, 72), f"pdf-{number}")
        doc.save(str(path))
    return path


def reader(tmp_path: Path, book: Path) -> contents_pages.Reader:
    return contents_pages.Reader(tmp_path / "ws", book, PAGES, {}, lambda *a, **k: None)


class Model:
    def __init__(self, last_page: int = 260):
        self.last_page, self.asked = last_page, ""

    async def chat_json(self, profile_id, system_prompt, user_prompt, **_):
        self.asked = user_prompt
        return {
            "chapters": [
                {"chapter_no": "1", "title": "Origin", "page": 1},
                {"chapter_no": "2", "title": "Periodicity", "page": 20},
            ],
            "back_matter_page": self.last_page,
        }


def test_the_whole_contents_is_found_and_no_page_is_read_twice(tmp_path, book, engine):
    assert asyncio.run(contents_pages.find_contents(reader(tmp_path, book))) == (FIRST, LAST)
    read = [n for run in engine for n in run]
    assert len(read) == len(set(read))
    assert max(n for run in engine[1:] for n in run) <= LAST + 3  # little is read past the end


def test_confirmed_pages_are_reused_and_the_offset_comes_from_page_numbers(tmp_path, book, engine):
    asyncio.run(contents_pages.find_contents(reader(tmp_path, book)))
    before = len(engine)
    model = Model()
    found = asyncio.run(contents_pages.read_contents(reader(tmp_path, book), "m", (FIRST, LAST), model))
    assert "Topic 131" in model.asked  # the last contents page reaches the model
    assert found["offset"] == OFFSET and found["note"] == ""
    assert [(c["start_page"], c["end_page"]) for c in found["chapters"]] == [(1, 19), (20, 259)]
    assert len(engine) <= before + 1
    assert all(n <= LAST + 3 for run in engine[before:] for n in run)  # only the first body pages


def test_a_contents_that_stops_far_from_the_end_is_questioned(tmp_path, book, engine):
    found = asyncio.run(contents_pages.read_contents(reader(tmp_path, book), "m", (FIRST, 12), Model(90)))
    assert "漏了" in found["note"]


def test_a_short_contents_between_the_looked_at_pages_is_still_found(tmp_path, book, engine, monkeypatch):
    monkeypatch.setitem(globals(), "FIRST", 5)
    monkeypatch.setitem(globals(), "LAST", 6)
    assert asyncio.run(contents_pages.find_contents(reader(tmp_path, book))) == (5, 6)


def test_blank_recognition_stops_at_once(tmp_path, book, monkeypatch):
    calls = []

    async def blank(profile, src, out_dir, page_offset, report):
        import pymupdf

        calls.append(1)
        with pymupdf.open(str(src)) as doc:
            return _assemble_pages([""] * len(doc), Path(out_dir) / "x.md", page_offset, "fake")

    monkeypatch.setattr(contents_pages, "run_ocr_with_profile", blank)
    with pytest.raises(ValueError, match="空白"):
        asyncio.run(contents_pages.find_contents(reader(tmp_path, book)))
    assert len(calls) == 1


def test_offset_needs_agreeing_pages():
    assert contents_pages.offset_from({30: ["9"], 60: ["§2.4", "39"], 90: ["69", "Ch. 3"]}) == 21
    assert contents_pages.offset_from({30: ["ix"], 60: ["5"], 90: ["7"]}) is None


def test_the_sampled_scan_of_greenwood_has_no_single_offset():
    """Page numbers as recognized on eight pages of a real 1383-page scan."""
    seen = {173: 152, 324: 303, 476: 454, 627: 601, 778: 746, 930: 893, 1081: 1042, 1232: 1192}
    assert contents_pages.offset_from({pdf: [str(n), "Ch. 6"] for pdf, n in seen.items()}) is None


class Scan:
    """Page numbers by PDF page, standing in for the recognized margins."""

    page_count = 1383

    def __init__(self):
        jumps = {0: 21, 400: 22, 550: 26, 700: 32, 850: 37, 1000: 39, 1150: 40}
        self.margins = {
            n: [str(n - max(o for at, o in jumps.items() if n >= at)), "Ch. 14"] for n in range(22, 1384)
        }
        self.read_pages: set[int] = set()

    async def read(self, numbers):
        self.read_pages.update(numbers)


@pytest.mark.parametrize("printed, expected", [(1, 22), (600, 626), (746, 778), (1192, 1232)])
def test_a_page_is_found_by_its_number_from_the_opening_offset(printed, expected):
    scan = Scan()
    assert asyncio.run(page_numbers.locate(scan, printed, printed + 21)) == expected
    assert len(scan.read_pages) <= 12


def test_page_numbers_follow_the_scan_through_extra_and_missing_leaves():
    shown = {10: ["5"], 11: ["6"], 12: [], 13: ["7"], 14: ["8"], 15: ["10"], 16: ["11"]}
    assert page_numbers.number_pages(10, 16, 5, 11, shown) == {10: 5, 11: 6, 12: 6, 13: 7, 14: 8, 15: 10, 16: 11}
    # One misread number does not move the pages after it.
    shown = {10: ["5"], 11: ["8"], 12: ["7"], 13: ["8"]}
    assert list(page_numbers.number_pages(10, 13, 5, 8, shown).values()) == [5, 6, 7, 8]
