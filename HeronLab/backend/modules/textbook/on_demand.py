"""Recognize a large book chapter by chapter instead of all at once.

The pages recognized so far live in ``parsed/pages.json`` (printed page number to
Markdown). Each chapter's first and last PDF page are checked against the numbers
printed on them before it is recognized, and kept as ``pdf_start``/``pdf_end``. ``parsed/book_full.md`` is rebuilt from them after every run, so the
rest of the module sees one ordinary book. A break is written wherever a chapter
starts or pages are missing, so that the sections of one chapter, and with them
the items and mappings made from them, do not change when another is added.
"""
from __future__ import annotations

import json
import os
import re
import shutil
from pathlib import Path
from typing import Any

from backend.core.material_items import SECTION_BREAK
from backend.core.ocr_providers import run_ocr_with_profile
from backend.core.page_anchors import PAGE_ANCHOR_RE, split_markdown_by_page
from backend.modules.textbook import contents_pages
from backend.modules.textbook.book_ingestor import load_toc, slice_book_by_toc
from backend.modules.textbook.page_numbers import locate, margins, number_pages

_PDF_COMMENT = re.compile(r"<!--\s*pdf_page\s+-?\d+\s+printed_page\s+-?\d+\s*-->")
_BLOCK_ID = re.compile(r"(<!--\s*blk b)\d+-(\d+)(\s*-->)")


def pdf_page_count(path: Path) -> int:
    import pymupdf

    with pymupdf.open(str(path)) as doc:
        return len(doc)


def read_pages(ws_dir: Path) -> dict[int, str]:
    path = ws_dir / "parsed" / "pages.json"
    if not path.is_file():
        return {}
    return {int(k): v for k, v in json.loads(path.read_text(encoding="utf-8")).items()}


def _write(path: Path, text: str) -> None:
    os.makedirs(path.parent, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    os.replace(temp, path)


def _write_pages(ws_dir: Path, pages: dict[int, str]) -> None:
    _write(ws_dir / "parsed" / "pages.json", json.dumps(pages, ensure_ascii=False))


def save_chapters(ws_dir: Path, chapters: list[dict[str, Any]]) -> None:
    """Keep the chapter table and cut what is recognized so far along it."""
    pages = read_pages(ws_dir)
    if pages:
        rebuild_book(ws_dir, chapters, pages)
    else:
        _write(ws_dir / "parsed" / "toc.json", json.dumps({"chapters": chapters}, ensure_ascii=False, indent=2))


def rebuild_book(ws_dir: Path, chapters: list[dict[str, Any]], pages: dict[int, str]) -> None:
    starts = {int(c["start_page"]) for c in chapters}
    parts: list[str] = []
    previous = None
    for number in sorted(pages):
        if previous is not None and (number != previous + 1 or number in starts):
            parts.append(SECTION_BREAK)
        parts.append(pages[number])
        previous = number
    book = "\n\n".join(parts) + "\n"
    _write(ws_dir / "parsed" / "book_full.md", book)
    slice_book_by_toc(ws_dir, book, chapters)


def adopt_index(ws_dir: Path, source: Path, previous_source: str) -> None:
    """Prepare a workspace for chapter-by-chapter recognition of ``source``.

    What was already recognized from the same file is kept; the text of another
    book is set aside.
    """
    book = ws_dir / "parsed" / "book_full.md"
    same = bool(previous_source) and Path(previous_source) == source
    if same and book.is_file() and not read_pages(ws_dir):
        text = book.read_text(encoding="utf-8")
        if PAGE_ANCHOR_RE.search(text):
            _write_pages(ws_dir, dict(split_markdown_by_page(text)))
    if not same:
        forget(ws_dir)
        shutil.rmtree(ws_dir / "ocr" / "contents", ignore_errors=True)
        if book.is_file():
            os.replace(book, book.with_name("book_full.bak.md"))


def forget(ws_dir: Path) -> None:
    (ws_dir / "parsed" / "pages.json").unlink(missing_ok=True)


def chapter_progress(ws_dir: Path, chapters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    pages = read_pages(ws_dir)
    return [
        {**c, "recognized": all(p in pages for p in range(int(c["start_page"]), int(c["end_page"]) + 1))}
        for c in chapters
    ]


def pending(ws_dir: Path, chosen: list[dict[str, Any]], page_count: int) -> list[dict[str, Any]]:
    """The chosen chapters that are not fully recognized yet, with their numbers checked."""
    waiting = []
    for chapter in chapter_progress(ws_dir, chosen):
        start, end = int(chapter["start_page"]), int(chapter["end_page"])
        label = f"第 {chapter.get('chapter_no')} 章"
        if start < 1 or end < start or start > page_count:
            raise ValueError(f"{label}的页码不对：{start}–{end}。")
        first, last = chapter.get("pdf_start"), chapter.get("pdf_end")
        if first and last and not 1 <= int(first) <= int(last) <= page_count:
            raise ValueError(f"{label}的 PDF 页要在 1 到 {page_count} 之间。")
        if not chapter.pop("recognized"):
            waiting.append(chapter)
    return waiting


def guess_offset(chapters: list[dict[str, Any]], chapter: dict[str, Any], default: int) -> int:
    """The offset at the checked chapter nearest by printed page, else the book's default."""
    start = int(chapter["start_page"])
    near: list[tuple[int, int]] = []
    for other in chapters:
        if not (other.get("pdf_start") and other.get("pdf_end")):
            continue
        if int(other["start_page"]) < start:
            edge, pdf = int(other["end_page"]), int(other["pdf_end"])
        else:
            edge, pdf = int(other["start_page"]), int(other["pdf_start"])
        near.append((abs(start - edge), pdf - edge))
    return min(near)[1] if near else default


async def _find_chapter(
    reader: contents_pages.Reader, chapters: list[dict[str, Any]], chapter: dict[str, Any], default: int
) -> dict[str, int]:
    """``pdf_start`` and ``pdf_end`` as far as the printed page numbers lead to them."""
    start, end = int(chapter["start_page"]), int(chapter["end_page"])
    reader.say(f"核对第 {chapter['chapter_no']} 章的首末页")
    offset = guess_offset(chapters, chapter, default)
    found: dict[str, int] = {}
    first = await locate(reader, start, start + offset)
    if first is not None:
        found["pdf_start"], offset = first, first - start
    last = await locate(reader, end, end + offset, last=True)
    if last is not None:
        found["pdf_end"] = last
    if len(found) == 2:
        # A range far longer or shorter than the chapter means a number was misread.
        length, expected = last - first + 1, end - start + 1
        short_is_fine = last == reader.page_count
        if last < first or length - expected > 10 + expected // 10 or (
            expected - length > 10 + expected // 10 and not short_is_fine
        ):
            del found["pdf_end"]
    return found


def _renumber(chunk: str, pdf_page: int, number: int, extra: int) -> str:
    """One recognized page under its printed number; ``extra`` counts pages sharing it."""
    body = _PDF_COMMENT.sub("", PAGE_ANCHOR_RE.sub("", chunk)).strip()
    body = _BLOCK_ID.sub(lambda m: f"{m[1]}{number:04d}-{int(m[2]) + 1000 * extra}{m[3]}", body)
    anchor = "" if extra else f'<a id="p{number:04d}"></a>\n'
    return f"{anchor}<!-- pdf_page {pdf_page} printed_page {number} -->\n\n{body}"


async def read_part(
    ws_dir: Path, part: Path, source: Path, first: int, last: int,
    profile: dict[str, Any], report: Any,
) -> tuple[str, dict[str, Any]]:
    """Recognize PDF pages ``first``..``last`` in ``part``; its anchors count from 1."""
    import pymupdf

    shutil.rmtree(part, ignore_errors=True)
    os.makedirs(part, exist_ok=True)
    subset = part / "pages.pdf"
    with pymupdf.open(str(source)) as book, pymupdf.open() as out:
        out.insert_pdf(book, from_page=first - 1, to_page=last - 1)
        out.save(str(subset))

    def progress(message: str, progress: float | None = None, stage: str | None = None, **kw: Any) -> None:
        report(f"PDF p.{first}–{last} · {message}", progress, stage, **kw)

    return await run_ocr_with_profile(profile, subset, part, 0, progress)


async def _recognize_chapter(
    ws_dir: Path, source: Path, chapter: dict[str, Any], profile: dict[str, Any], report: Any
) -> None:
    first, last = int(chapter["pdf_start"]), int(chapter["pdf_end"])
    start, end = int(chapter["start_page"]), int(chapter["end_page"])
    part = ws_dir / "ocr" / "parts" / f"p{first:05d}-{last:05d}"
    text, meta = await read_part(ws_dir, part, source, first, last, profile, report)
    found = dict(split_markdown_by_page(text)) if PAGE_ANCHOR_RE.search(text) else {1: text}
    pdf_pages = range(first, last + 1)
    edges = margins(part, [found.get(at, "") for at in range(1, len(pdf_pages) + 1)])
    numbers = number_pages(first, last, start, end, dict(zip(pdf_pages, edges)))
    images = _keep_images(ws_dir, part, meta, text, first)
    if images != text:
        found = dict(split_markdown_by_page(images)) if PAGE_ANCHOR_RE.search(images) else {1: images}
    _merge_layout(ws_dir, part, first)

    new: dict[int, list[str]] = {}
    for at, pdf_page in enumerate(pdf_pages, start=1):
        number = numbers[pdf_page]
        chunks = new.setdefault(number, [])
        chunks.append(_renumber(found.get(at, ""), pdf_page, number, len(chunks)))
    pages = read_pages(ws_dir)
    for number in range(start, end + 1):
        # A page recognized before keeps its text, and so do the items made from it.
        if _PDF_COMMENT.search(pages.get(number, "")):
            continue
        # A page the scan lacks is kept empty, so the chapter counts as recognized.
        pages[number] = "\n\n".join(new.get(number) or [f'<a id="p{number:04d}"></a>'])
    _write_pages(ws_dir, pages)
    rebuild_book(ws_dir, load_toc(ws_dir), pages)


async def recognize(
    ws_dir: Path,
    source: Path,
    chapters: list[dict[str, Any]],
    chosen: list[str],
    offset: int,
    profile: dict[str, Any],
    report: Any,
) -> dict[str, Any]:
    """Recognize the chosen chapters, keeping each as it finishes.

    Returns how many PDF pages were recognized and, under ``unlocated``, the
    chapters whose first or last page could not be told from the page numbers.
    """
    page_count = pdf_page_count(source)
    reader = contents_pages.Reader(ws_dir, source, page_count, profile, report)
    waiting = pending(ws_dir, [c for c in chapters if str(c["chapter_no"]) in chosen], page_count)
    done, unlocated = 0, {}
    for wanted in sorted(waiting, key=lambda c: int(c["start_page"])):
        number = str(wanted["chapter_no"])
        chapter = next(c for c in chapters if str(c["chapter_no"]) == number)
        if not (chapter.get("pdf_start") and chapter.get("pdf_end")):
            found = await _find_chapter(reader, chapters, chapter, offset)
            if len(found) < 2:
                # The printed range says which row of the table this was about.
                unlocated[number] = {**found, "pages": [int(chapter["start_page"]), int(chapter["end_page"])]}
                continue
            chapter.update(found)
            chapter.pop("pdf_source", None)
        save_chapters(ws_dir, chapters)
        await _recognize_chapter(ws_dir, source, chapter, profile, report)
        done += int(chapter["pdf_end"]) - int(chapter["pdf_start"]) + 1
    return {"page_count": done, "unlocated": unlocated}


def _keep_images(ws_dir: Path, part: Path, meta: dict[str, Any], text: str, first: int) -> str:
    """Move a run's pictures beside the others under names no other run uses."""
    folder = Path(str(meta.get("images_dir") or part / "images"))
    if not folder.is_dir():
        return text
    target = ws_dir / "ocr" / "images"
    os.makedirs(target, exist_ok=True)
    for image in folder.iterdir():
        if image.is_file():
            name = f"p{first:05d}_{image.name}"
            shutil.copy2(image, target / name)
            text = text.replace(f"images/{image.name}", f"images/{name}")
    return text


def _merge_layout(ws_dir: Path, part: Path, first: int) -> None:
    """Page boxes for highlighting, renumbered to the whole PDF."""
    found = part / "paddle_layout.json"
    if not found.is_file():
        return
    path = ws_dir / "ocr" / "paddle_layout.json"
    layout = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    for page, info in json.loads(found.read_text(encoding="utf-8")).items():
        layout[str(int(page) + first - 1)] = info
    _write(path, json.dumps(layout, ensure_ascii=False))
