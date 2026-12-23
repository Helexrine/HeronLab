"""A scanned book: chapters come from its printed contents, the offset from the body."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.modules.textbook import contents_pages, on_demand

CONTENTS = """# Contents

Preface xv
1 Hydrogen 1
1.1 Introduction 1
2 Lithium 5
2.1 The element 5
3 Boron 9
Index 13"""
ANSWER = {
    "chapters": [
        {"chapter_no": "1", "title": "Hydrogen", "page": 1, "sections": [{"code": "1.1", "title": "Introduction", "page": 1}]},
        {"chapter_no": "2", "title": "Lithium", "page": 5},
        {"chapter_no": "3", "title": "Boron", "page": 9},
    ],
    "back_matter_page": 13,
}
OFFSET = 6
BOOK = {3: CONTENTS, 7: "# 1 Hydrogen\n\ntext", 11: "CHAPTER 2\n\nLithium\n\ntext", 15: "# Boron\n\ntext"}


class Model:
    def __init__(self):
        self.asked = ""

    async def chat_json(self, profile_id, system_prompt, user_prompt, **_):
        self.asked = user_prompt
        return ANSWER


@pytest.fixture
def scanned(monkeypatch):
    """A 20-page PDF of which the engine reads only what it is given."""
    read: list[tuple[int, int]] = []

    async def read_part(ws_dir, part, source, first, last, offset, profile, report):
        read.append((first, last))
        text = "\n\n".join(
            f'<a id="p{n - first + 1:04d}"></a>\n\n{BOOK.get(n, "body")}' for n in range(first, last + 1)
        )
        return text, {}

    monkeypatch.setattr(on_demand, "read_part", read_part)
    return read


def reader(tmp_path: Path) -> contents_pages.Reader:
    return contents_pages.Reader(tmp_path, tmp_path / "book.pdf", 20, {}, lambda *a, **k: None)


def test_contents_are_found_read_and_the_offset_checked(tmp_path, scanned):
    model = Model()
    found = asyncio.run(contents_pages.read_contents(reader(tmp_path), "m", None, model))
    assert found["contents_pages"] == [3, 3]
    assert "Lithium 5" in model.asked
    assert found["offset"] == OFFSET and found["note"] == ""
    assert [(c["start_page"], c["end_page"]) for c in found["chapters"]] == [(1, 4), (5, 8), (9, 12)]
    assert sum(last - first + 1 for first, last in scanned) < 20 + 3  # pages are not read twice
    assert len({n for a, b in scanned for n in range(a, b + 1)}) == sum(b - a + 1 for a, b in scanned)


def test_a_given_range_is_the_only_search(tmp_path, scanned):
    asyncio.run(contents_pages.read_contents(reader(tmp_path), "m", (3, 3), Model()))
    assert scanned[0] == (3, 3)


def test_a_wrong_second_chapter_is_reported(tmp_path, scanned, monkeypatch):
    monkeypatch.setitem(BOOK, 11, "body")
    found = asyncio.run(contents_pages.read_contents(reader(tmp_path), "m", None, Model()))
    assert found["offset"] == OFFSET and "第 2 章" in found["note"]


def test_correcting_the_offset_renumbers_recognized_pages(tmp_path):
    (tmp_path / "parsed").mkdir()
    on_demand._write_pages(tmp_path, {5: '<a id="p0005"></a>\n<!-- pdf_page 11 printed_page 5 -->\n\nx'})
    on_demand.change_offset(tmp_path, 6, 8)
    assert on_demand.read_pages(tmp_path) == {3: '<a id="p0003"></a>\n<!-- pdf_page 11 printed_page 3 -->\n\nx'}
    (tmp_path / "parsed" / "items").mkdir()
    (tmp_path / "parsed" / "items" / "a.json").write_text("{}")
    with pytest.raises(ValueError):
        on_demand.change_offset(tmp_path, 8, 6)
