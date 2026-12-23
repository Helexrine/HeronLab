"""Download one sitting, cut it into questions, and transcribe questions and mark schemes."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
from pathlib import Path
from typing import Any, AsyncIterator, Callable
from urllib.parse import urlparse

import pymupdf

from backend.core.db import HeronDB
from backend.core.ocr_providers import run_ocr_with_profile
from backend.core.page_anchors import split_markdown_by_page

from . import source, split, store

Report = Callable[..., None]

# The anchors and block markers OCR results carry; not part of the question.
_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
_HTML_IMAGE_RE = re.compile(r"""<img\b[^>]*?\bsrc=["']([^"']+)["'][^>]*>""", re.I)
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


def runs_locally(profile: dict[str, Any]) -> bool:
    """Engines on this computer (MinerU, PaddleOCR-VL, a command line, a local service) cost nothing to run."""
    kind, config = profile.get("provider_type"), profile.get("config") or {}
    if kind in ("mineru_local", "paddle_vl", "local_cli"):
        return True
    host = urlparse(str(config.get("endpoint_url") or "")).hostname
    return kind == "custom_http" and host in ("127.0.0.1", "localhost", "::1")


def _page_pdf(folder: Path, images: list[str], out: Path) -> None:
    """One image per page, so page N of the OCR result is image N of the list."""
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


def keep_figures(text: str, ocr_dir: Path, folder: Path, prefix: str) -> str:
    """Copy the pictures the OCR engine cut out next to the paper and point the text at them.

    A picture that cannot be found is replaced by a note; it is still on the original page.
    """
    files = {path.name: path for path in ocr_dir.rglob("*") if path.suffix.lower() in (".png", ".jpg", ".jpeg")}

    def keep(reference: str) -> str:
        source_file = files.get(Path(reference.replace("\\", "/")).name)
        if source_file is None:
            return ""
        name = f"fig-{prefix}-{re.sub(r'[^A-Za-z0-9_.-]', '_', source_file.name)}"
        shutil.copyfile(source_file, folder / name)
        return name

    def markdown_image(match: re.Match[str]) -> str:
        name = keep(match.group(2))
        return f"![{match.group(1)}]({name})" if name else "（图见原页）"

    def html_image(match: re.Match[str]) -> str:
        name = keep(match.group(1))
        return f'<img src="{name}" />' if name else "（图见原页）"

    return _HTML_IMAGE_RE.sub(html_image, _MD_IMAGE_RE.sub(markdown_image, text))


async def _transcribe(
    folder: Path, images: list[str], profile: dict[str, Any], report: Report
) -> AsyncIterator[tuple[int, str]]:
    """Yield (index, markdown) for every image.

    All images go to the engine as one document. Engines that do not keep the
    pages apart (some command lines and HTTP services) are then asked one image
    at a time.
    """
    async def run(names: list[str], label: str) -> tuple[str, Path]:
        out = folder / "ocr" / label
        shutil.rmtree(out, ignore_errors=True)
        out.mkdir(parents=True, exist_ok=True)
        pdf = out.with_suffix(".pdf")
        await asyncio.to_thread(_page_pdf, folder, names, pdf)
        markdown, _meta = await run_ocr_with_profile(profile, pdf, out, 0, report)
        return markdown, out

    if len(images) > 1:
        markdown, out = await run(images, "batch")
        pages = split_pages(markdown)
        if sorted(pages) == list(range(1, len(images) + 1)):
            for index, name in enumerate(images):
                yield index, keep_figures(pages[index + 1], out, folder, Path(name).stem)
            return
    for index, name in enumerate(images):
        report(f"转写 {index + 1}/{len(images)}", None, "recognizing", current=index + 1, total=len(images), unit="pages")
        markdown, out = await run([name], Path(name).stem)
        text = "\n\n".join(page for page in split_pages(markdown).values() if page)
        yield index, keep_figures(text, out, folder, Path(name).stem)


async def recognise(
    db: HeronDB, pid: str, profile: dict[str, Any], report: Report, question_id: str = ""
) -> int:
    """Transcribe questions and mark schemes (formulas become LaTeX); returns the questions filled in.

    For a whole paper only what has no text yet is done, so proofreading is kept.
    Naming one question redoes it.
    """
    paper = store.get_paper(db, pid)
    if not paper:
        raise ValueError("没有这套卷子")
    folder = paper_dir(db, paper)
    images: list[str] = []
    targets: list[tuple[str, str, int]] = []  # question, column, number of images
    for qid in [question_id] if question_id else store.question_ids(db, pid):
        question = store.get_question(db, qid)
        if not question or question["paper_id"] != pid:
            continue
        for column, names in (("markdown", [question["image"]]), ("ms_markdown", question["ms_images"])):
            names = [name for name in names if name and (folder / name).is_file()]
            if names and (question_id or not question[column]):
                targets.append((qid, column, len(names)))
                images.extend(names)
    if not images:
        return 0

    owners = [(qid, column) for qid, column, count in targets for _ in range(count)]
    texts: dict[tuple[str, str], list[str]] = {}
    remaining = {(qid, column): count for qid, column, count in targets}
    done: set[str] = set()
    async for index, text in _transcribe(folder, images, profile, report):
        key = owners[index]
        texts.setdefault(key, []).append(text)
        remaining[key] -= 1
        # Stored as soon as it is complete, so stopping half way keeps the finished part.
        if not remaining[key] and (joined := "\n\n".join(t for t in texts[key] if t)):
            store.set_transcript(db, key[0], key[1], joined)
            done.add(key[0])
    if not done:
        raise RuntimeError(f"{profile.get('name', 'OCR')} 没有返回任何文字")
    return len(done)
