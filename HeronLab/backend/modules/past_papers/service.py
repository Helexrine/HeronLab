"""Import one paper through its importer, and transcribe questions and mark schemes."""
from __future__ import annotations

import asyncio
import json
import re
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pymupdf

from backend.core.db import HeronDB
from backend.core.ocr_providers import run_ocr_with_profile
from backend.core.page_anchors import split_markdown_by_page

from . import ingestion, store
from .importers.base import Entry, QuestionImporter, Report, SourceUnavailable
from .payload import relative_dir

PAGE_DPI = 150
"""Resolution at which importers save page images."""

# The anchors and block markers OCR results carry; not part of the question.
_MD_IMAGE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)\)")
_HTML_IMAGE_RE = re.compile(r"""<img\b[^>]*?\bsrc=["']([^"']+)["'][^>]*>""", re.I)
_MARKER_RE = re.compile(r'<a\s+id=["\']p\d+["\']\s*>\s*</a>|<!--.*?-->', re.S)
# A table that says no more than this is only the head of a mark scheme.
_HEAD_WORDS = frozenset(
    "question number no part answer answers scheme mark marks guidance notes additional ao aos element and".split()
)
# A dotted answer line, which an engine may repeat thousands of times.
_DOT = r"(?:\.|…|·|\\[cl]?dots?(?![a-z]))"
_DOTS_RE = re.compile(rf"{_DOT}(?:[ \t]*{_DOT}){{2}}(?:\s*{_DOT}){{3,}}")
# The mark scheme of a choice question in the PDF's own text: number, letter, one mark.
_CHOICE_RE = re.compile(r"\s*(\d+)\s*\n\s*([A-D])\s*\n\s*1\s*(?:\n(.*))?", re.S)
_CHOICE_EXTRA_RE = re.compile(r"(?:(?:AO)?\s*\d\.\d[a-z]?|Total(?:\s*\d+)?|1|\s)*", re.I)


def module_dir(db: HeronDB) -> Path:
    return db.get_data_root() / "workspaces" / "past_papers"


def paper_dir(db: HeronDB, paper: dict[str, Any]) -> Path:
    return db.get_data_root() / paper["dir"]


def _catalog_path(db: HeronDB, collection_id: str) -> Path:
    return module_dir(db) / f"catalog-{collection_id}.json"


def read_catalog(db: HeronDB, collection_id: str) -> list[Entry]:
    try:
        return json.loads(_catalog_path(db, collection_id).read_text(encoding="utf-8"))["papers"]
    except (OSError, ValueError, KeyError):
        return []


def refresh_catalog(db: HeronDB, importer: QuestionImporter, collection_id: str) -> list[Entry]:
    """Ask the site for the list again. A failure keeps the old list."""
    papers = importer.list_entries(collection_id)
    path = _catalog_path(db, collection_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"papers": papers}, ensure_ascii=False, indent=2), encoding="utf-8")
    return papers


def import_paper(
    db: HeronDB, importer: QuestionImporter, collection_id: str, entry: Entry, report: Report
) -> str:
    folder = db.get_data_root() / relative_dir(collection_id, entry["series"], entry["paper_code"])
    folder.mkdir(parents=True, exist_ok=True)
    importer.fetch(entry, folder, report)
    report("切题", 0.55)
    return ingestion.ingest(db, importer.produce(collection_id, entry, folder), importer.source_type)


async def import_papers(
    db: HeronDB, importer: QuestionImporter, collection_id: str, entries: list[Entry],
    profile: dict[str, Any] | None, report: Report,
) -> dict[str, Any]:
    """Download and cut every paper, then transcribe them one by one if there is a ``profile``.

    One that fails does not keep the others from coming in; ``note`` names what did not work.
    """
    def named(entry: Entry) -> str:
        return f"{entry['series']} {entry['paper_name']}"

    stored: list[tuple[str, Entry]] = []
    problems: list[str] = []
    for index, entry in enumerate(entries):
        def step(message: str, progress: float | None = None, *_args: Any, _index: int = index, **_kwargs: Any) -> None:
            place = f"第 {_index + 1}/{len(entries)} 套 {named(entries[_index])} · " if len(entries) > 1 else ""
            report(place + message, None if progress is None else (_index + progress) / len(entries))

        work = asyncio.ensure_future(asyncio.to_thread(import_paper, db, importer, collection_id, entry, step))
        try:
            stored.append((await asyncio.shield(work), entry))
        except asyncio.CancelledError:
            # A thread cannot be stopped; the paper in hand is finished, so the job ends when its work does.
            await asyncio.wait([work])
            raise
        except SourceUnavailable as exc:
            left = len(entries) - index - 1
            problems.append(f"{named(entry)}：{exc}" + (f"（后面 {left} 套没有下载）" if left else ""))
            break
        except Exception as exc:
            problems.append(f"{named(entry)}：{exc}")
    if not stored:
        raise RuntimeError("；".join(problems))

    last_error = ""
    for index, (pid, entry) in enumerate(stored if profile else []):
        def transcribing(message: str, *args: Any, _index: int = index, **kwargs: Any) -> None:
            place = f"第 {_index + 1}/{len(stored)} 套 {named(stored[_index][1])} · " if len(stored) > 1 else ""
            report(place + message, *args, **kwargs)

        try:
            if note := (await recognise(db, pid, profile, transcribing))["note"]:
                problems.append(f"{named(entry)}：{note}")
        except Exception as exc:  # the questions are already usable as images
            if str(exc) == last_error:  # the engine itself does not work
                problems.append("其余的没有再转写")
                break
            last_error = str(exc)
            problems.append(f"{named(entry)} 转写没有完成：{exc}")
    return {"paper_ids": [pid for pid, _ in stored], "note": "；".join(problems)}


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
        width, height = pixmap.width * 72 / PAGE_DPI, pixmap.height * 72 / PAGE_DPI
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


def _crop_figures(folder: Path, name: str, out: Path, page: int) -> str:
    """Markdown for the pictures PaddleOCR-VL found but left out of its text."""
    try:
        layout = json.loads((out / "paddle_layout.json").read_text(encoding="utf-8"))[str(page)]
    except (OSError, ValueError, KeyError):
        return ""
    boxes = [b["bbox"] for b in layout["blocks"] if b.get("label") in ("image", "chart")]
    if not boxes:
        return ""
    pixels = pymupdf.Pixmap(str(folder / name)).width
    links = []
    with pymupdf.open(str(folder / name)) as doc:
        sheet = doc[0]
        to_points = sheet.rect.width / layout["width"]
        for index, box in enumerate(boxes, 1):
            clip = pymupdf.Rect(*(value * to_points for value in box))
            figure = f"fig-{Path(name).stem}-{index}.png"
            scale = pixels / sheet.rect.width
            sheet.get_pixmap(matrix=pymupdf.Matrix(scale, scale), clip=clip).save(str(folder / figure))
            links.append(f"![]({figure})")
    return "\n\n".join(links)


def _page_text(text: str, out: Path, folder: Path, name: str, page: int) -> str:
    """One image's transcription, with its pictures; empty when the engine returned only a table head."""
    text = _DOTS_RE.sub("...", keep_figures(text, out, folder, Path(name).stem))
    figures = _crop_figures(folder, name, out, page)
    lines = [line for line in text.splitlines() if line.strip()]
    if not figures and all(line.startswith("|") for line in lines) and _HEAD_WORDS.issuperset(
        re.findall(r"\w+", text.lower())
    ):
        return ""
    return "\n\n".join(part for part in (text, figures) if part)


async def _transcribe(folder: Path, images: list[str], profile: dict[str, Any], report: Report) -> list[str]:
    """Markdown for every image of one question.

    The images go to the engine as one document. Engines that do not keep the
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
            return [_page_text(pages[n], out, folder, name, n) for n, name in enumerate(images, 1)]
    texts = []
    for name in images:
        markdown, out = await run([name], Path(name).stem)
        text = "\n\n".join(page for page in split_pages(markdown).values() if page)
        texts.append(_page_text(text, out, folder, name, 1))
    return texts


def _missing_sides(folder: Path, question: dict[str, Any], redo: bool) -> list[tuple[str, list[str]]]:
    """(column, images) for the sides of a question that need transcribing."""
    sides = []
    for column, names in (("markdown", [question["image"]]), ("ms_markdown", question["ms_images"])):
        names = [name for name in names if name and (folder / name).is_file()]
        if names and (redo or not question[column]):
            sides.append((column, names))
    return sides


def choice_scheme(question: dict[str, Any]) -> str:
    """The mark scheme of a choice question from the PDF's own text; empty when it says more than the letter.

    Such a scheme is one short table row, which needs no OCR engine. Guidance may
    hold formulas, which the PDF's text loses, so that is left to the engine.
    """
    match = _CHOICE_RE.fullmatch(question["ms_text"] or "")
    if not match or int(match.group(1)) != question["number"] or not _CHOICE_EXTRA_RE.fullmatch(match.group(3) or ""):
        return ""
    return f"| Question | Answer | Marks |\n| --- | --- | --- |\n| {question['label']} | {match.group(2)} | 1 |"


def _name_lost(lost: dict[str, list[str]]) -> str:
    sides = (("markdown", "题目"), ("ms_markdown", "评分标准"))
    return "，".join(f"第 {'、'.join(lost[column])} 题的{name}" for column, name in sides if lost[column])


async def recognise(
    db: HeronDB, pid: str, profile: dict[str, Any], report: Report, question_id: str = ""
) -> dict[str, Any]:
    """Transcribe questions and mark schemes (formulas become LaTeX).

    Returns how many questions were filled in, and a ``note`` naming those the
    engine gave no text for. One question is sent and stored at a time, so
    stopping half way keeps the finished ones. For a whole paper only what has
    no text yet is done, so proofreading is kept. Naming one question redoes it.
    """
    paper = store.get_paper(db, pid)
    if not paper:
        raise ValueError("没有这套卷子")
    folder = paper_dir(db, paper)
    todo: list[tuple[dict[str, Any], list[tuple[str, list[str]]]]] = []
    filled: set[str] = set()
    for qid in [question_id] if question_id else store.question_ids(db, pid):
        question = store.get_question(db, qid)
        if question and question["paper_id"] == pid:
            sides = _missing_sides(folder, question, bool(question_id))
            if any(column == "ms_markdown" for column, _ in sides) and (answer := choice_scheme(question)):
                store.set_transcript(db, qid, "ms_markdown", answer)
                filled.add(qid)
                sides = [side for side in sides if side[0] != "ms_markdown"]
            if sides:
                todo.append((question, sides))

    lost: dict[str, list[str]] = {column: [] for column in store.SIDES}
    try:
        for index, (question, sides) in enumerate(todo):
            def step(message: str, *_args: Any, **_kwargs: Any) -> None:
                report(
                    f"转写第 {index + 1}/{len(todo)} 题 · {message}", None, "recognizing",
                    current=index, total=len(todo), unit="questions",
                )

            step("开始")
            texts = iter(await _transcribe(folder, [name for _, names in sides for name in names], profile, step))
            for column, names in sides:
                pages = [next(texts) for _ in names]
                if not all(pages):
                    lost[column].append(question["label"])
                if any(pages):  # a lost page is named, so it is not mistaken for a complete text
                    joined = "\n\n".join(page or "（这一页没有识别出来，请看原页）" for page in pages)
                    store.set_transcript(db, question["id"], column, joined)
                    filled.add(question["id"])
    finally:
        # The page PDFs are large and only needed while the engine runs.
        shutil.rmtree(folder / "ocr", ignore_errors=True)
    engine, missing = profile.get("name", "OCR"), _name_lost(lost)
    if missing and not filled:
        raise RuntimeError(f"{engine} 没有返回任何文字：{missing}")
    return {"recognised": len(filled), "note": f"{engine} 没有认全{missing}，请看原页" if missing else ""}
