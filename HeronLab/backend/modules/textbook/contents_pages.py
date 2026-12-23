"""Chapters of a scanned book, taken from its printed contents pages.

Only a few pages are recognized: the contents, then small windows of the body to
find how far the printed page numbers are from the PDF pages. The result is a
draft that the user checks against the contents page images.
"""
from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

from backend.core.llm_client import LLMClient
from backend.core.page_anchors import PAGE_ANCHOR_RE, split_markdown_by_page
from backend.modules.textbook import on_demand

SEARCH_LIMIT = 40
"""How many leading pages are read while looking for the contents."""
BODY_LIMIT = 60
"""How far past the contents the first chapter is looked for."""
WINDOW = 10

CONTENTS_PROMPT = """You are given the recognized text of the printed table of contents of a textbook.
Return STRICT JSON:
{
  "chapters": [
    {"chapter_no": "1", "title": "Hydrogen", "page": 32,
     "sections": [{"code": "1.1", "title": "Introduction", "page": 32}]}
  ],
  "back_matter_page": 1305
}
Rules:
- "page" is the page number printed beside the entry. Never guess one; copy it.
- Chapters only at the top level. Skip parts, preface and other front matter.
- "back_matter_page" is the page of the first entry after the last chapter (appendices, index), or null.
- Keep the titles as printed. Output ONLY valid JSON."""

_HEADS = re.compile(r"^\W*(table of contents|contents|目\s*录)\b", re.IGNORECASE)
_NUMBERED_LINE = re.compile(r"\D(\d{1,4})\s*(\||<[^>]*>\s*)*$")


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", re.sub(r"<[^>]+>|[$*#]", " ", text)).casefold()
    return "".join(ch for ch in text if ch.isalnum())


def _lines(page: str) -> list[str]:
    text = PAGE_ANCHOR_RE.sub("", re.sub(r"<!--.*?-->", "", page, flags=re.DOTALL))
    return [line.strip() for line in re.sub(r"</tr>", "\n", text).splitlines() if line.strip()]


def is_contents_start(page: str) -> bool:
    return any(_HEADS.match(line.lstrip("# ")) for line in _lines(page)[:4])


def looks_like_contents(page: str) -> bool:
    return sum(1 for line in _lines(page) if _NUMBERED_LINE.search(line)) >= 5


def has_chapter_heading(page: str, chapter_no: str, title: str) -> bool:
    """Whether a chapter opens on this page: its name is a heading or one of the first lines."""
    wanted = {_norm(title), _norm(f"{chapter_no}{title}"), _norm(f"chapter{chapter_no}{title}")}
    wanted.add(_norm(f"chapter{chapter_no}"))
    lines = _lines(page)
    candidates = lines[:3] + [line for line in lines if line.startswith("#")]
    return any(_norm(line) in wanted for line in candidates)


class Reader:
    """Recognizes pages of one book on request and remembers them."""

    def __init__(self, ws_dir: Path, source: Path, page_count: int, profile: dict[str, Any], report: Any):
        self.ws_dir, self.source, self.page_count = ws_dir, source, page_count
        self.profile, self.report = profile, report
        self.pages: dict[int, str] = {}

    async def read(self, first: int, last: int) -> None:
        first, last = max(1, first), min(self.page_count, last)
        while first <= last and first in self.pages:
            first += 1
        while last >= first and last in self.pages:
            last -= 1
        if first > last:
            return
        part = self.ws_dir / "ocr" / "contents" / f"p{first:05d}-{last:05d}"
        text, _ = await on_demand.read_part(
            self.ws_dir, part, self.source, first, last, 0, self.profile, self.report
        )
        found = dict(split_markdown_by_page(text)) if PAGE_ANCHOR_RE.search(text) else {1: text}
        for number in range(first, last + 1):
            self.pages[number] = found.get(number - first + 1, "")


async def find_contents(reader: Reader) -> tuple[int, int]:
    start = 0
    end = 0
    limit = min(SEARCH_LIMIT, reader.page_count)
    for first in range(1, limit + 1, WINDOW):
        await reader.read(first, min(first + WINDOW - 1, limit))
        for number in range(first, min(first + WINDOW, limit + 1)):
            page = reader.pages.get(number, "")
            if not start:
                if is_contents_start(page):
                    start = end = number
            elif looks_like_contents(page):
                end = number
            else:
                return start, end
    if start:
        return start, end
    raise ValueError(f"前 {limit} 页里没找到目录页，请填目录在 PDF 的第几页到第几页。")


def chapters_from(data: Any) -> tuple[list[dict[str, Any]], int | None]:
    """The model's answer as chapter rows; ``end_page`` follows from the next chapter."""
    rows: list[dict[str, Any]] = []
    for index, item in enumerate((data or {}).get("chapters") or [] if isinstance(data, dict) else []):
        try:
            page = int(item["page"])
        except (KeyError, TypeError, ValueError):
            continue
        rows.append(
            {
                "chapter_no": str(item.get("chapter_no") or index + 1).strip(),
                "title": str(item.get("title") or "").strip() or f"Chapter {index + 1}",
                "start_page": page,
                "sections": [s for s in item.get("sections") or [] if isinstance(s, dict)],
            }
        )
    rows.sort(key=lambda r: r["start_page"])
    try:
        back = int((data or {}).get("back_matter_page"))
    except (AttributeError, TypeError, ValueError):
        back = None
    return rows, back


async def find_offset(
    reader: Reader, chapters: list[dict[str, Any]], contents_end: int
) -> tuple[int | None, str]:
    """PDF page minus printed page, with a remark when it could not be confirmed."""
    first = chapters[0]
    start = max(contents_end + 1, first["start_page"])
    limit = min(reader.page_count, start + BODY_LIMIT - 1)
    offset = None
    for low in range(start, limit + 1, WINDOW):
        await reader.read(low, min(low + WINDOW - 1, limit))
        for number in range(low, min(low + WINDOW, limit + 1)):
            if has_chapter_heading(reader.pages.get(number, ""), first["chapter_no"], first["title"]):
                offset = number - first["start_page"]
                break
        if offset is not None:
            break
    if offset is None:
        return None, "没能在正文里找到第一章的开头，请对照原书填写页码偏移。"
    if len(chapters) < 2:
        return offset, "只有一章，没有第二处可以核对页码偏移。"

    check = chapters[max(1, len(chapters) // 2)]
    expected = check["start_page"] + offset
    name = f"第 {check['chapter_no']} 章"
    if expected > reader.page_count:
        return offset, f"{name}的页码超出了 PDF，请检查页码偏移。"
    await reader.read(expected - 1, expected + 1)
    if has_chapter_heading(reader.pages.get(expected, ""), check["chapter_no"], check["title"]):
        return offset, ""
    return offset, f"抽查{name}对不上（应在 PDF 第 {expected} 页），请检查页码偏移。"


async def read_contents(
    reader: Reader, profile_id: str, pages: tuple[int, int] | None, llm: LLMClient | None = None
) -> dict[str, Any]:
    if pages:
        first, last = pages
        if not 1 <= first <= last <= reader.page_count:
            raise ValueError(f"目录页要在 1 到 {reader.page_count} 之间。")
        await reader.read(first, last)
    else:
        first, last = await find_contents(reader)
    text = "\n\n".join(reader.pages.get(n, "") for n in range(first, last + 1))
    data = await (llm or LLMClient()).chat_json(
        profile_id=profile_id, system_prompt=CONTENTS_PROMPT, user_prompt=text, temperature=0.1
    )
    chapters, back = chapters_from(data)
    if not chapters:
        raise ValueError("没能从这几页整理出章节，请检查目录页的范围。")
    offset, note = await find_offset(reader, chapters, last)
    body_end = reader.page_count - (offset or 0)
    for row, following in zip(chapters, chapters[1:]):
        row["end_page"] = max(row["start_page"], following["start_page"] - 1)
    tail = chapters[-1]
    tail["end_page"] = max(tail["start_page"], min(body_end, back - 1) if back else body_end)
    return {"chapters": chapters, "offset": offset, "note": note, "contents_pages": [first, last]}
