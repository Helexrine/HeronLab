"""Recognize a large book chapter by chapter instead of all at once.

The pages recognized so far live in ``parsed/pages.json`` (printed page number to
Markdown). ``parsed/book_full.md`` is rebuilt from them after every run, so the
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
from backend.modules.textbook.book_ingestor import load_toc, slice_book_by_toc

_PDF_PAGE = re.compile(r"<!--\s*pdf_page\s+(\d+)\s+printed_page")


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


def missing_pages(ws_dir: Path, chapters: list[dict[str, Any]], offset: int, page_count: int) -> list[int]:
    """PDF pages of the chosen chapters that have not been recognized yet."""
    done = read_pages(ws_dir)
    wanted: set[int] = set()
    for chapter in chapters:
        start, end = int(chapter["start_page"]), int(chapter["end_page"])
        label = f"第 {chapter.get('chapter_no')} 章"
        if start < 1 or end < start:
            raise ValueError(f"{label}的页码不对：{start}–{end}。")
        if start + offset < 1 or end + offset > page_count:
            raise ValueError(f"{label}超出了 PDF 的页数（{page_count} 页），请检查页码和页码偏移。")
        wanted.update(p + offset for p in range(start, end + 1) if p not in done)
    return sorted(wanted)


def _runs(numbers: list[int], starts: set[int]) -> list[tuple[int, int]]:
    """Contiguous stretches, cut at chapter starts so each chapter is kept as soon as it is done."""
    runs: list[tuple[int, int]] = []
    for number in numbers:
        if runs and number == runs[-1][1] + 1 and number not in starts:
            runs[-1] = (runs[-1][0], number)
        else:
            runs.append((number, number))
    return runs


async def read_part(
    ws_dir: Path, part: Path, source: Path, first: int, last: int, offset: int,
    profile: dict[str, Any], report: Any,
) -> tuple[str, dict[str, Any]]:
    """Recognize PDF pages ``first``..``last`` in ``part``; page comments give the book's PDF pages."""
    import pymupdf

    shutil.rmtree(part, ignore_errors=True)
    os.makedirs(part, exist_ok=True)
    subset = part / "pages.pdf"
    with pymupdf.open(str(source)) as book, pymupdf.open() as out:
        out.insert_pdf(book, from_page=first - 1, to_page=last - 1)
        out.save(str(subset))

    def progress(message: str, progress: float | None = None, stage: str | None = None, **kw: Any) -> None:
        report(f"PDF p.{first}–{last} · {message}", progress, stage, **kw)

    # The subset starts at page 1, so the offset moves by the pages cut off before it.
    text, meta = await run_ocr_with_profile(profile, subset, part, offset - (first - 1), progress)
    return _PDF_PAGE.sub(lambda m: f"<!-- pdf_page {int(m.group(1)) + first - 1} printed_page", text), meta


async def recognize(
    ws_dir: Path,
    source: Path,
    pdf_pages: list[int],
    offset: int,
    profile: dict[str, Any],
    report: Any,
) -> int:
    """Recognize the given PDF pages, keeping each contiguous run as it finishes."""
    done = 0
    starts = {int(c["start_page"]) + offset for c in load_toc(ws_dir)}
    for first, last in _runs(pdf_pages, starts):
        part = ws_dir / "ocr" / "parts" / f"p{first:05d}-{last:05d}"
        text, meta = await read_part(ws_dir, part, source, first, last, offset, profile, report)
        text = _keep_images(ws_dir, part, meta, text, first)
        _merge_layout(ws_dir, part, first)

        if PAGE_ANCHOR_RE.search(text):
            found = dict(split_markdown_by_page(text))
        else:
            found = {first - offset: f'<a id="p{first - offset:04d}"></a>\n\n{text.strip()}'}
        pages = read_pages(ws_dir)
        for pdf_page in range(first, last + 1):
            number = pdf_page - offset
            pages[number] = found.get(number) or f'<a id="p{number:04d}"></a>'
        _write_pages(ws_dir, pages)
        rebuild_book(ws_dir, load_toc(ws_dir), pages)
        done += last - first + 1
    return done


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


def change_offset(ws_dir: Path, old: int, new: int) -> None:
    """Renumber what is already recognized after the page offset was corrected."""
    pages = read_pages(ws_dir)
    if old == new or not pages:
        return
    if any((ws_dir / "parsed" / "items").glob("*.json")):
        raise ValueError("这本书已经提取过条目，不能再改页码偏移。")
    moved: dict[int, str] = {}
    for number, text in pages.items():
        shifted = number + old - new
        text = PAGE_ANCHOR_RE.sub(f'<a id="p{max(shifted, 0):04d}"></a>', text)
        moved[shifted] = re.sub(r"printed_page\s+-?\d+", f"printed_page {shifted}", text)
    _write_pages(ws_dir, moved)
