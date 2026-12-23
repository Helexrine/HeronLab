"""Chapters of a scanned book, taken from its printed contents pages.

Two steps with the user in between: find which PDF pages hold the contents, then
turn the confirmed pages into a chapter table. Only a few pages are recognized,
each of them once. The offset between printed and PDF page numbers comes from the
numbers printed on the first pages after the contents.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from backend.core.llm_client import LLMClient
from backend.core.ocr_providers import run_ocr_with_profile
from backend.core.page_anchors import PAGE_ANCHOR_RE, split_markdown_by_page
from backend.modules.textbook.page_numbers import lines as _lines, margins as _margins, offset_from

SEARCH_LIMIT = 40
"""How many leading pages may hold the start of the contents."""
STEP = 3
"""The first look takes every third page; books' contents are rarely shorter."""
AHEAD = 3
"""How far a run reaches past a contents page to see where the contents end."""
BODY_BATCHES = ((1, 3), (4, 8), (9, 16))
"""Pages after the contents to look at, in turn, until they agree on the offset."""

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

_HEADS = re.compile(r"^(table of contents|contents|目\s*录)\b", re.IGNORECASE)
_NUMBERED_LINE = re.compile(r"\D(\d{1,4})\s*(\||<[^>]*>\s*)*$")


def has_contents_heading(page: str) -> bool:
    return any(_HEADS.match(line.lstrip("#| *")) for line in _lines(page)[:4])


def is_contents_page(page: str) -> bool:
    """Headed "Contents", or many lines ending in page numbers that mostly rise."""
    if has_contents_heading(page):
        return True
    numbers = [int(m.group(1)) for m in (_NUMBERED_LINE.search(line) for line in _lines(page)) if m]
    if len(numbers) < 5:
        return False
    rising = sum(1 for a, b in zip(numbers, numbers[1:]) if b >= a)
    return rising >= 0.7 * (len(numbers) - 1)


def forget(ws_dir: Path) -> None:
    shutil.rmtree(ws_dir / "ocr" / "contents", ignore_errors=True)


class Reader:
    """Recognizes chosen pages of one book and keeps them for the next step."""

    def __init__(self, ws_dir: Path, source: Path, page_count: int, profile: dict[str, Any], report: Any):
        self.ws_dir, self.source, self.page_count = ws_dir, source, page_count
        self.profile, self.report = profile, report
        self.step = ""
        self.cache = ws_dir / "ocr" / "contents" / "pages.json"
        saved = json.loads(self.cache.read_text(encoding="utf-8")) if self.cache.is_file() else {}
        self.pages: dict[int, str] = {int(k): v["text"] for k, v in saved.items()}
        self.margins: dict[int, list[str]] = {int(k): v["margin"] for k, v in saved.items()}

    def say(self, step: str) -> None:
        self.step = step
        self.report(f"{step}...", None, "toc", indeterminate=True)

    async def read(self, numbers: Any) -> None:
        """Recognize those of the PDF pages ``numbers`` that have not been read yet, in one run."""
        wanted = sorted({n for n in numbers if 1 <= n <= self.page_count and n not in self.pages})
        if not wanted:
            return
        import pymupdf

        part = self.cache.parent / f"run-{wanted[0]:05d}-{len(wanted)}"
        shutil.rmtree(part, ignore_errors=True)
        os.makedirs(part, exist_ok=True)
        subset = part / "pages.pdf"
        with pymupdf.open(str(self.source)) as book, pymupdf.open() as out:
            for number in wanted:
                out.insert_pdf(book, from_page=number - 1, to_page=number - 1)
            out.save(str(subset))

        def progress(message: str, progress: float | None = None, stage: str | None = None, **kw: Any) -> None:
            self.report(f"{self.step} · {message}", progress, stage, **kw)

        # Offset 0: the anchors count the pages of the subset, 1 to len(wanted).
        text, _ = await run_ocr_with_profile(self.profile, subset, part, 0, progress)
        found = dict(split_markdown_by_page(text)) if PAGE_ANCHOR_RE.search(text) else {1: text}
        texts = [found.get(at, "") for at in range(1, len(wanted) + 1)]
        if len(wanted) >= 3 and not any(_lines(t) for t in texts):
            raise ValueError("识别结果是空白的，已停下。请检查 OCR 模型和原 PDF。")
        margins = _margins(part, texts)
        for number, page, margin in zip(wanted, texts, margins):
            self.pages[number], self.margins[number] = page, margin
        saved = {n: {"text": t, "margin": self.margins[n]} for n, t in self.pages.items()}
        self.cache.write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")


async def _block_around(reader: Reader, hit: int) -> tuple[int, int]:
    """The stretch of contents pages that contains ``hit``; one odd page inside is allowed."""
    async def holds(number: int) -> bool:
        if not 1 <= number <= reader.page_count:
            return False
        if number not in reader.pages:
            ahead = range(number, number + AHEAD) if number > hit else range(number - STEP + 1, number + 1)
            await reader.read(ahead)
        return is_contents_page(reader.pages[number])

    await reader.read(range(hit - STEP + 1, hit + AHEAD))
    first = last = hit
    while await holds(first - 1):
        first -= 1
    while True:
        if await holds(last + 1):
            last += 1
        elif await holds(last + 2):
            last += 2
        else:
            return first, last


async def _blocks(reader: Reader, looked: list[int]) -> list[tuple[int, int]]:
    blocks: list[tuple[int, int]] = []
    for hit in looked:
        if any(first <= hit <= last for first, last in blocks):
            continue
        if is_contents_page(reader.pages[hit]):
            blocks.append(await _block_around(reader, hit))
    return blocks


async def find_contents(reader: Reader) -> tuple[int, int]:
    """First and last PDF page of the contents, the detailed one when there are two."""
    reader.say("找目录页")
    limit = min(SEARCH_LIMIT, reader.page_count)

    def headed(block: tuple[int, int]) -> bool:
        return any(has_contents_heading(reader.pages.get(n, "")) for n in range(block[0], block[1] + 1))

    looked = list(range(1, limit + 1, STEP))
    await reader.read(looked)
    blocks = await _blocks(reader, looked)
    if not any(headed(b) for b in blocks):
        # A short contents may have fallen between the pages looked at.
        looked = list(range(1, limit + 1))
        await reader.read(looked)
        blocks = await _blocks(reader, looked)
    if not blocks:
        raise ValueError(f"前 {limit} 页里没找到目录页，请填目录在 PDF 的第几页到第几页。")
    return max(blocks, key=lambda b: (headed(b), b[1] - b[0]))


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


async def find_offset(reader: Reader, contents_end: int) -> int | None:
    """The offset of the first body pages; later chapters are checked when recognized."""
    reader.say("对页码")
    looked: list[int] = []
    for first, last in BODY_BATCHES:
        batch = [p for p in range(contents_end + first, contents_end + last + 1) if p <= reader.page_count]
        if not batch:
            break
        await reader.read(batch)
        looked += batch
        offset = offset_from({p: reader.margins.get(p, []) for p in looked})
        if offset is not None:
            return offset
    return None


def _last_listed(chapters: list[dict[str, Any]], back: int | None) -> int:
    pages = [c["start_page"] for c in chapters] + ([back] if back else [])
    for chapter in chapters:
        pages += [int(s["page"]) for s in chapter["sections"] if str(s.get("page", "")).isdigit()]
    return max(pages)


async def read_contents(
    reader: Reader, profile_id: str, pages: tuple[int, int], llm: LLMClient | None = None
) -> dict[str, Any]:
    first, last = pages
    if not 1 <= first <= last <= reader.page_count:
        raise ValueError(f"目录页要在 1 到 {reader.page_count} 之间。")
    reader.say("识别目录页")
    await reader.read(range(first, last + 1))
    text = "\n\n".join(reader.pages[n] for n in range(first, last + 1))
    reader.say("整理目录")
    data = await (llm or LLMClient()).chat_json(
        profile_id=profile_id, system_prompt=CONTENTS_PROMPT, user_prompt=text, temperature=0.1
    )
    chapters, back = chapters_from(data)
    if not chapters:
        raise ValueError("没能从这几页整理出章节，请检查目录页的范围。")
    offset = await find_offset(reader, last)

    notes = []
    if offset is None:
        notes.append("没能从印刷页码对出页码偏移，请对照原书填写。")
    body_end = reader.page_count - (offset or 0)
    # The last entry of a whole contents lies near the end of the book.
    if _last_listed(chapters, back) < 0.75 * body_end:
        notes.append(f"目录只列到第 {_last_listed(chapters, back)} 页，全书约 {body_end} 页，目录页范围可能漏了后半部分。")
    for row, following in zip(chapters, chapters[1:]):
        row["end_page"] = max(row["start_page"], following["start_page"] - 1)
    tail = chapters[-1]
    tail["end_page"] = max(tail["start_page"], min(body_end, back - 1) if back else body_end)
    return {"chapters": chapters, "offset": offset, "note": " ".join(notes), "contents_pages": [first, last]}
