"""Download one sitting, cut it into questions, and optionally transcribe the formulas."""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any, Callable

import pymupdf

from backend.core.db import HeronDB
from backend.core.ocr_providers import run_ocr_with_profile
from backend.core.page_anchors import split_markdown_by_page

from . import source, split, store

Report = Callable[..., None]

# The anchors and block markers OCR results carry; not part of the question.
_MARKER_RE = re.compile(r'<a\s+id=["\']p\d+["\']\s*>\s*</a>|<!--.*?-->', re.S)


def module_dir(db: HeronDB) -> Path:
    return db.get_data_root() / "workspaces" / "past_papers"


def paper_dir(db: HeronDB, paper: dict[str, Any]) -> Path:
    return db.get_data_root() / paper["dir"]


def _catalog_path(db: HeronDB) -> Path:
    return module_dir(db) / f"catalog-{source.SPEC}.json"


def read_catalog(db: HeronDB) -> list[dict[str, Any]]:
    try:
        return json.loads(_catalog_path(db).read_text(encoding="utf-8"))["papers"]
    except (OSError, ValueError, KeyError):
        return []


def refresh_catalog(db: HeronDB) -> list[dict[str, Any]]:
    """Ask the site for the list again. An empty answer keeps the old list."""
    papers = source.parse_documents(source.shared_client.list_documents())
    if not papers:
        raise source.SourceError("官网返回的列表里没有认得出的 9MA0 试卷")
    path = _catalog_path(db)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"papers": papers}, ensure_ascii=False, indent=2), encoding="utf-8")
    return papers


def _fetch(url: str, dest: Path) -> None:
    """Download once; a file already on disk is never requested again."""
    if dest.is_file():
        return
    content = source.shared_client.download_pdf(url)
    part = dest.with_suffix(".part")
    part.write_bytes(content)
    part.replace(dest)


def import_paper(db: HeronDB, entry: dict[str, Any], report: Report) -> str:
    pid = store.paper_id(source.SPEC, entry["series"], entry["paper_code"])
    relative = f"workspaces/past_papers/{source.SPEC}/{entry['series']}-p{entry['paper_code']}"
    folder = db.get_data_root() / relative
    folder.mkdir(parents=True, exist_ok=True)

    report("下载试卷", 0.05)
    _fetch(entry["qp_url"], folder / "paper.pdf")
    if entry.get("ms_url"):
        report("下载评分标准", 0.3)
        _fetch(entry["ms_url"], folder / "ms.pdf")

    report("切题", 0.55)
    split_into_store(
        db,
        {"id": pid, "spec": source.SPEC, "series": entry["series"], "paper_code": entry["paper_code"],
         "dir": relative, "qp_url": entry["qp_url"], "ms_url": entry.get("ms_url", "")},
    )
    return pid


def split_into_store(db: HeronDB, paper: dict[str, Any]) -> None:
    folder = db.get_data_root() / paper["dir"]
    cut = split.split_question_paper(folder / "paper.pdf", folder)
    scheme = None
    if (folder / "ms.pdf").is_file():
        scheme = split.split_mark_scheme(folder / "ms.pdf", folder, len(cut.questions))

    questions = []
    warnings = list(cut.warnings)
    if scheme is None:
        warnings.append("这套卷子还没有公开的评分标准")
    for question in cut.questions:
        data = split.question_as_dict(question)
        if scheme is not None:
            data["warnings"] = data["warnings"] + split.mark_scheme_warnings(question, scheme)
            data["ms_images"] = scheme.images.get(question.number, [])
            data["ms_text"] = scheme.texts.get(question.number, "")
        questions.append(data)

    store.save_paper(db, {**paper, "total_marks": cut.total_marks, "warnings": warnings})
    store.replace_questions(db, paper["id"], questions)


def _ocr_input(folder: Path, images: list[str], out: Path) -> None:
    """One image per page, so page N of the OCR result is question N of the list."""
    doc = pymupdf.open()
    for name in images:
        pixmap = pymupdf.Pixmap(str(folder / name))
        width, height = pixmap.width * 72 / split.RENDER_DPI, pixmap.height * 72 / split.RENDER_DPI
        doc.new_page(width=width, height=height).insert_image(
            pymupdf.Rect(0, 0, width, height), filename=str(folder / name)
        )
    doc.save(str(out))
    doc.close()


def split_pages(markdown: str) -> dict[int, str]:
    return {page: _MARKER_RE.sub("", text).strip() for page, text in split_markdown_by_page(markdown)}


async def recognise_paper(db: HeronDB, pid: str, profile: dict[str, Any], report: Report) -> int:
    """Transcribe the question images with the chosen OCR engine (formulas become LaTeX).

    Questions already marked as checked keep their text.
    """
    paper = store.get_paper(db, pid)
    if not paper:
        raise ValueError("没有这套卷子")
    folder = paper_dir(db, paper)
    questions = store.search_questions(db, series=paper["series"], paper_code=paper["paper_code"])
    details = [store.get_question(db, q["id"]) for q in questions]
    details = [d for d in details if d and not d["reviewed"] and d["image"] and (folder / d["image"]).is_file()]
    if not details:
        return 0
    pages = folder / "ocr-input.pdf"
    await asyncio.to_thread(_ocr_input, folder, [d["image"] for d in details], pages)
    markdown, _meta = await run_ocr_with_profile(profile, pages, folder / "ocr", 0, report)
    by_page = split_pages(markdown)
    done = 0
    for page, detail in enumerate(details, start=1):
        if text := by_page.get(page):
            store.set_markdown(db, detail["id"], text)
            done += 1
    return done
