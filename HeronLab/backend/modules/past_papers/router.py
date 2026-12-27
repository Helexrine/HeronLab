"""HTTP routes of the question bank."""
from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.core import import_sources, text_check
from backend.core.db import get_db
from backend.core.jobs import JobRecord, job_manager
from backend.core.mcp import http_router
from backend.core.open_file import open_with_default_app
from backend.core.text_models import TextClient, text_model_name

from . import check, importers, ingestion, mcp_service, removal, service, store
from .importers.base import Entry, QuestionImporter, SourceError
from .importers.local_pdf import LocalPdfImporter
from .importers.pdf_importer import PdfPairImporter
from .payload import Asset, set_id

router = APIRouter(prefix="/api/modules/past_papers", tags=["past_papers"])
mcp_router = http_router(
    "/api/mcp/questions", "questions-mcp", mcp_service.tools, lambda body: mcp_service.handle(get_db(), body),
    module_id="past_papers",
)

_FILE_RE = re.compile(
    r"^(q\d{2}\.png|ms\d{2}-\d{1,2}\.png|fig-[A-Za-z0-9_.-]+\.(png|jpg|jpeg|gif|webp)|paper\.pdf|ms\.pdf)$", re.I
)
_PDFS = ("paper.pdf", "ms.pdf")
_JOB_KIND = "past_papers"


def _busy(key: str) -> bool:
    """``key`` is a set, or a collection while its papers are being downloaded."""
    return any(
        job["kind"] == _JOB_KIND and job["workspace_id"] == key and job["status"] in ("queued", "running", "cancelling")
        for job in job_manager.list_jobs(key)
    )


def _importer_or_404(collection_id: str) -> QuestionImporter:
    importer = importers.find(collection_id)
    if not importer:
        raise HTTPException(status_code=404, detail="没有这个来源")
    return importer


def _require_enabled(collection_id: str) -> None:
    try:
        import_sources.require_enabled(get_db(), "past_papers", collection_id)
    except import_sources.SourceDisabledError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _settings() -> dict[str, str]:
    """``ocr_profile`` is empty while the question bank follows the default engine of the app."""
    return get_db().get_tool_settings("past_papers", {"ocr_profile": "", "check_model": ""})


def _ocr_profile() -> dict[str, Any] | None:
    """The engine chosen for the question bank; one that was removed falls back to the app's default."""
    db, chosen = get_db(), _settings()["ocr_profile"]
    return (db.get_ocr_profile(chosen) if chosen else None) or db.get_default_ocr_profile()


def _catalog_view(collection_id: str, papers: list[Entry]) -> dict[str, Any]:
    stored = {paper["id"] for paper in store.list_papers(get_db())}
    view = []
    for entry in papers:
        pid = set_id(collection_id, entry["series"], entry["paper_code"])
        view.append(
            {
                "series": entry["series"],
                "paper_code": entry["paper_code"],
                "paper_name": entry["paper_name"],
                "has_mark_scheme": bool(entry.get("ms_url")),
                "paper_id": pid if pid in stored else "",
            }
        )
    return {"papers": view}


@router.get("/sources")
def list_sources() -> dict[str, Any]:
    """The subjects that can be downloaded."""
    return {"sources": [collection.model_dump() for collection in importers.collections()]}


@router.get("/catalog/{collection_id}")
def get_catalog(collection_id: str) -> dict[str, Any]:
    _importer_or_404(collection_id)
    return _catalog_view(collection_id, service.read_catalog(get_db(), collection_id))


@router.post("/catalog/{collection_id}/refresh")
async def refresh_catalog(collection_id: str) -> dict[str, Any]:
    importer = _importer_or_404(collection_id)
    _require_enabled(collection_id)
    try:
        papers = await asyncio.to_thread(service.refresh_catalog, get_db(), importer, collection_id)
    except SourceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return _catalog_view(collection_id, papers)


def _title(paper: dict[str, Any]) -> str:
    """Name of a stored set for the task list."""
    importer = importers.find(paper["spec"])
    name = paper["title"] or f"{paper['series']} {importer.paper_name(paper) if importer else paper['paper_code']}"
    return f"{paper['collection_title'] or paper['spec'].upper()} {name}"


def _auto_ocr_profile() -> dict[str, Any] | None:
    """Text is transcribed without asking only when the engine in use runs on this computer."""
    profile = _ocr_profile()
    return profile if profile and service.runs_locally(profile) else None


class PaperKey(BaseModel):
    series: str
    paper_code: str


class ImportRequest(BaseModel):
    collection: str
    papers: list[PaperKey] = Field(min_length=1, max_length=200)


@router.post("/papers")
async def import_papers(payload: ImportRequest) -> dict[str, Any]:
    """Download the ticked papers in one job; those already stored are left out."""
    db = get_db()
    importer = _importer_or_404(payload.collection)
    _require_enabled(payload.collection)
    # Two downloads at once would only wait for each other, and might fetch the same paper.
    if _busy(payload.collection):
        raise HTTPException(status_code=409, detail="这门课正在下载，请等它完成")
    offered = {(entry["series"], entry["paper_code"]): entry for entry in service.read_catalog(db, payload.collection)}
    entries: list[Entry] = []
    for key in dict.fromkeys((paper.series, paper.paper_code) for paper in payload.papers):
        if key not in offered:
            raise HTTPException(status_code=404, detail="试卷列表里没有这一套，请先更新列表")
        # Cutting it again would throw away proofreading.
        if not store.get_paper(db, set_id(payload.collection, *key)):
            entries.append(offered[key])
    if not entries:
        raise HTTPException(status_code=409, detail="这些卷子已经下载过了")
    profile = _auto_ocr_profile()

    async def _run(job: JobRecord) -> dict[str, Any]:
        return await service.import_papers(
            get_db(), importer, payload.collection, entries, profile, job_manager.reporter(job)
        )

    collection = next(c for c in importer.collections if c.id == payload.collection)
    name = f"{entries[0]['series']} {entries[0]['paper_name']}" if len(entries) == 1 else f"{len(entries)} 套试卷"
    return {"job": job_manager.submit(_JOB_KIND, payload.collection, f"下载 {collection.title} {name}", _run).to_dict()}


# ---- the user's own files ----
def _local_file(raw: str, suffix: str) -> Path:
    path = Path(raw.strip().strip('"'))
    if path.suffix.lower() != suffix or not path.is_file():
        raise HTTPException(status_code=400, detail=f"找不到这个 {suffix} 文件：{raw}")
    return path


@router.get("/paper-pdf/subjects")
def list_pdf_subjects() -> dict[str, Any]:
    """The subjects whose printed layout can be cut, with their papers and sittings."""
    return {
        "subjects": [
            {
                "id": collection.id, "title": f"{collection.title} {collection.subject}",
                "papers": [{"code": code, "name": name} for code, name in importer.names[collection.id].items()],
                "months": ["06", importer.autumn],
            }
            for importer in importers.IMPORTERS if isinstance(importer, PdfPairImporter)
            for collection in importer.collections
        ]
    }


class CoverRequest(BaseModel):
    path: str


@router.post("/paper-pdf/cover")
def read_cover(payload: CoverRequest) -> dict[str, Any]:
    """What the cover says the paper is; ``cover`` is null when it is none of the known subjects."""
    path = _local_file(payload.path, ".pdf")
    try:
        found = (i.read_cover(path) for i in importers.IMPORTERS if isinstance(i, PdfPairImporter))
        return {"cover": next(filter(None, found), None)}
    except SourceError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class PdfImport(BaseModel):
    paper_path: str
    scheme_path: str = ""
    collection: str
    series: str = Field(pattern=r"^\d{4}-\d{2}$")
    paper_code: str


@router.post("/paper-pdf")
async def import_pdf(payload: PdfImport) -> dict[str, Any]:
    """Cut the user's own copy of a paper in a job, as if it had been downloaded."""
    _require_enabled("pdf")
    layout = _importer_or_404(payload.collection)
    if not isinstance(layout, PdfPairImporter) or payload.paper_code not in layout.names[payload.collection]:
        raise HTTPException(status_code=400, detail="没有这张卷子")
    paper = _local_file(payload.paper_path, ".pdf")
    scheme = _local_file(payload.scheme_path, ".pdf") if payload.scheme_path.strip() else None
    if _busy(payload.collection):
        raise HTTPException(status_code=409, detail="这门课正在下载或导入，请等它完成")
    if store.get_paper(get_db(), set_id(payload.collection, payload.series, payload.paper_code)):
        raise HTTPException(status_code=409, detail="题库里已经有这套卷子了")
    entry: Entry = {
        "series": payload.series, "paper_code": payload.paper_code, "qp_url": "", "ms_url": "",
        "paper_name": layout.names[payload.collection][payload.paper_code],
    }
    importer, profile = LocalPdfImporter(layout, paper, scheme), _auto_ocr_profile()

    async def _run(job: JobRecord) -> dict[str, Any]:
        return await service.import_papers(
            get_db(), importer, payload.collection, [entry], profile, job_manager.reporter(job)
        )

    return {"job": job_manager.submit(_JOB_KIND, payload.collection, f"导入 {paper.name}", _run).to_dict()}


@router.get("/question-file/format")
def question_file_format() -> dict[str, str]:
    """Instructions for an AI that is to write a question file."""
    return {"text": mcp_service.file_instructions()}


class QuestionFile(BaseModel):
    # One of the two.
    path: str = ""
    text: str = ""


@router.post("/question-file")
def import_question_file(payload: QuestionFile) -> dict[str, Any]:
    _require_enabled("file")
    try:
        text = _local_file(payload.path, ".json").read_text(encoding="utf-8-sig") if payload.path else payload.text
        return ingestion.ingest_pushed(get_db(), json.loads(text), "file")
    except ingestion.PayloadError as exc:
        issues = [f"{issue['path']}: {issue['message']}" for issue in exc.issues]
        raise HTTPException(status_code=422, detail={"code": "BAD_FILE", "message": "\n".join(issues)}) from exc
    except ValueError as exc:  # neither UTF-8 nor JSON
        raise HTTPException(status_code=422, detail={"code": "BAD_FILE", "message": f"JSON: {exc}"}) from exc
    except ingestion.DuplicateSetError as exc:
        raise HTTPException(status_code=409, detail="题库里已经有这一套了，没有改动它") from exc


class RecogniseRequest(BaseModel):
    # Empty takes the default engine; with a question only that one is redone.
    profile_id: str = ""
    question_id: str = ""
    # Redoing a question the user has worked on needs a yes.
    discard: bool = False


@router.post("/papers/{paper_id}/recognise")
async def recognise_paper(paper_id: str, payload: RecogniseRequest) -> dict[str, Any]:
    db = get_db()
    paper = store.get_paper(db, paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="没有这套卷子")
    profile = db.get_ocr_profile(payload.profile_id) if payload.profile_id else _ocr_profile()
    if not profile:
        raise HTTPException(status_code=400, detail="请先在设置里添加 OCR 模型")
    if _busy(paper_id) or _busy(paper["spec"]):
        raise HTTPException(status_code=409, detail="这套卷子正在处理中")
    if payload.question_id and not payload.discard:
        question = store.get_question(db, payload.question_id)
        if question and store.has_user_work(question):
            raise HTTPException(status_code=409, detail="这道题有核对或校对过的内容，重新转写会丢掉")

    async def _run(job: JobRecord) -> dict[str, Any]:
        done = await service.recognise(
            get_db(), paper_id, profile, job_manager.reporter(job), payload.question_id
        )
        return {"paper_id": paper_id, **done}

    title = f"转写 {_title(paper)}"
    return {"job": job_manager.submit(_JOB_KIND, paper_id, title, _run).to_dict()}


class CheckRequest(BaseModel):
    profile_id: str
    question_id: str = ""
    # Check one question anew; decisions already made are lost, which needs a yes.
    again: bool = False
    discard: bool = False


@router.post("/papers/{paper_id}/check")
async def check_paper(paper_id: str, payload: CheckRequest) -> dict[str, Any]:
    """Only the user's click starts this: transcribing and downloading never ask a model."""
    db = get_db()
    paper = store.get_paper(db, paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="没有这套卷子")
    model = text_model_name(db, payload.profile_id)
    if not model:
        raise HTTPException(status_code=400, detail="请选择一个可用的模型")
    if _busy(paper_id) or _busy(paper["spec"]):
        raise HTTPException(status_code=409, detail="这套卷子正在处理中")
    if payload.again:
        question = store.get_question(db, payload.question_id)
        if not question or question["paper_id"] != paper_id:
            raise HTTPException(status_code=400, detail="重新检查只能针对一道题")
        if not payload.discard and any(check.decisions(question["checks"], side) for side in store.SIDES):
            raise HTTPException(status_code=409, detail="重新检查会丢掉已经做过的决定")

    async def _run(job: JobRecord) -> dict[str, Any]:
        def progress(done: int, total: int, label: str) -> None:
            job_manager.log(
                job, f"检查第 {done + 1}/{total} 题", stage="checking", indeterminate=False,
                current=done, total=total, unit="questions",
            )

        return await check.run(
            get_db(), paper_id, client=TextClient(get_db()), profile_id=payload.profile_id, model=model,
            question_id=payload.question_id, again=payload.again, progress=progress,
        )

    title = f"检查文字 {_title(paper)}"
    return {"job": job_manager.submit(_JOB_KIND, paper_id, title, _run).to_dict()}


@router.get("/collections")
def list_collections() -> dict[str, Any]:
    return {"collections": store.list_collections(get_db())}


@router.get("/papers")
def list_papers() -> dict[str, Any]:
    db = get_db()
    default = _ocr_profile()
    papers = store.list_papers(db)
    for paper in papers:
        paper["can_cut_again"] = _can_cut_again(paper)
    return {
        "papers": papers,
        "engines": [{"id": p["id"], "name": p["name"]} for p in db.list_ocr_profiles()],
        "default_engine": (default or {}).get("id", ""),
    }


# ---- deleting, cutting again, and taking either back ----
def _can_cut_again(paper: dict[str, Any]) -> bool:
    return bool(importers.find(paper["spec"])) and (service.paper_dir(get_db(), paper) / "paper.pdf").is_file()


def _idle_paper_or_error(paper_id: str) -> dict[str, Any]:
    paper = store.get_paper(get_db(), paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="没有这套卷子")
    if _busy(paper_id) or _busy(paper["spec"]):
        raise HTTPException(status_code=409, detail="这套卷子正在处理中，请等它完成")
    return paper


@router.get("/papers/{paper_id}/work")
def list_work(paper_id: str, question_id: str = "") -> dict[str, Any]:
    """What the user has put into a set or a question, to be shown before it is deleted."""
    db = get_db()
    try:
        rows = store.snapshot(db, paper_id, question_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    questions = [q for group in rows["groups"] if (q := store.get_question(db, group["id"]))]
    questions.sort(key=lambda q: q["number"])
    return {
        "questions": len(questions),
        "worked_on": [q["label"] for q in questions if q["reviewed"] or store.has_user_work(q)],
        "in_review": len(rows["review"]["schedule"]),
        "links": len(rows["links"]),
    }


def _remove(paper_id: str, question_id: str = "") -> dict[str, str]:
    _idle_paper_or_error(paper_id)
    try:
        return {"removed": removal.remove(get_db(), paper_id, question_id)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except SourceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/papers/{paper_id}")
def delete_paper(paper_id: str) -> dict[str, str]:
    return _remove(paper_id)


@router.delete("/questions/{question_id}")
def delete_question(question_id: str) -> dict[str, str]:
    return _remove(_question_or_404(question_id)["paper_id"], question_id)


@router.get("/removed")
def list_removed() -> dict[str, Any]:
    return {"removed": removal.listing(get_db()), "keep_days": removal.KEEP_DAYS}


class Restore(BaseModel):
    # Undoing a re-cut takes out the version it made.
    replace: bool = False


@router.post("/removed/{removed_id}/restore")
def restore_removed(removed_id: str, payload: Restore) -> dict[str, str]:
    try:
        return {"paper_id": removal.restore(get_db(), removed_id, payload.replace)}
    except (removal.NotRestorable, SourceError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/papers/{paper_id}/cut-again")
async def cut_again(paper_id: str) -> dict[str, Any]:
    paper = _idle_paper_or_error(paper_id)
    importer = importers.find(paper["spec"])
    if not importer or not _can_cut_again(paper):
        raise HTTPException(status_code=400, detail="这一套没有原始 PDF，不能重新切题")
    profile = _auto_ocr_profile()

    async def _run(job: JobRecord) -> dict[str, Any]:
        report = job_manager.reporter(job)
        work = asyncio.ensure_future(asyncio.to_thread(removal.cut_again, get_db(), importer, paper_id, report))
        try:
            replaced = await asyncio.shield(work)
        except asyncio.CancelledError:
            await asyncio.wait([work])  # a thread cannot be stopped
            raise
        note = ""
        if profile:
            try:
                note = (await service.recognise(get_db(), paper_id, profile, report))["note"]
            except Exception as exc:  # the questions are already usable as images
                note = f"转写没有完成：{exc}"
        return {"paper_ids": [paper_id], "replaced": replaced, "note": note}

    return {"job": job_manager.submit(_JOB_KIND, paper_id, f"重新切题 {_title(paper)}", _run).to_dict()}


# ---- questions typed in by hand ----
class ManualQuestion(BaseModel):
    collection: str = Field(min_length=1, max_length=120)
    set: str = Field(min_length=1, max_length=120)
    label: str = Field(min_length=1, max_length=20)
    marks: int | None = Field(default=None, ge=0, le=200)
    markdown: str = Field(min_length=1, max_length=50000)
    answer: str = Field(default="", max_length=200000)
    # Pictures the texts refer to.
    assets: list[Asset] = Field(default_factory=list, max_length=20)


@router.post("/manual")
def add_manual_question(payload: ManualQuestion) -> dict[str, str]:
    """Add one question to the set of that name, which is made if there is none."""
    _require_enabled("manual")
    try:
        return ingestion.add_by_hand(get_db(), **payload.model_dump())
    except ingestion.PayloadError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/papers/{paper_id}/dismiss-warnings")
def dismiss_warnings(paper_id: str) -> dict[str, bool]:
    if not store.dismiss_warnings(get_db(), paper_id):
        raise HTTPException(status_code=404, detail="没有这套卷子")
    return {"ok": True}


class Settings(BaseModel):
    ocr_profile: str = ""
    check_model: str = ""


@router.get("/settings")
def get_settings() -> dict[str, str]:
    return _settings()


@router.put("/settings")
def save_settings(payload: Settings) -> dict[str, str]:
    """Fields left out of the request keep their value."""
    return get_db().save_tool_settings("past_papers", _settings() | payload.model_dump(exclude_unset=True))


@router.get("/questions")
def list_questions(
    q: str = "", collection: str = "", series: str = "", paper_code: str = "", flagged: bool = False,
    doubtful: bool = False,
) -> dict[str, Any]:
    return {"questions": store.search_questions(get_db(), q, collection, series, paper_code, flagged, doubtful)}


def _question_or_404(question_id: str) -> dict[str, Any]:
    question = store.get_question(get_db(), question_id)
    if not question:
        raise HTTPException(status_code=404, detail="没有这道题")
    return question


@router.get("/questions/{question_id}")
def get_question(question_id: str) -> dict[str, Any]:
    question = _question_or_404(question_id)
    folder = service.paper_dir(get_db(), question)
    question.pop("dir")
    question.pop("ms_text", None)
    question["has_user_work"] = store.has_user_work(question)
    question["pdfs"] = [name for name in _PDFS if (folder / name).is_file()]
    question["text_check"] = {}
    for side, state in question.pop("checks").items():
        _, marks = text_check.shown(side, state["base"], state["doubts"])
        question["text_check"][side] = {
            "marks": marks,
            **{key: state[key] for key in ("model", "checked_at", "discarded")},
            "doubts": text_check.in_context(state["doubts"], {side: state["base"]}),
        }
    return question


class PartEdit(BaseModel):
    id: str
    label: str = Field(max_length=20)
    text: str = Field(max_length=20000)
    marks: int = Field(ge=0, le=100)


class QuestionEdit(BaseModel):
    stem: str = Field(max_length=20000)
    markdown: str = Field(max_length=50000)
    ms_markdown: str = Field(max_length=200000)
    reviewed: bool
    parts: list[PartEdit]


@router.patch("/questions/{question_id}")
def edit_question(question_id: str, payload: QuestionEdit) -> dict[str, Any]:
    with store.lock:
        dropped = _save_edit(question_id, payload)
    return {**get_question(question_id), "dropped_doubts": dropped}


def _save_edit(question_id: str, payload: QuestionEdit) -> int:
    question = _question_or_404(question_id)
    checks, dropped = question["checks"], 0
    for side, state in checks.items():
        text = getattr(payload, side)
        if text and text != question[side]:
            dropped += check.rebase(state, side, text)
    known = {part["id"] for part in question["parts"]}
    if {part.id for part in payload.parts} != known:
        raise HTTPException(status_code=400, detail="小问和这道题对不上，请刷新后再改")
    # The mark sum is checked again; the other warnings stay until marked as reviewed.
    warnings = [w for w in question["warnings"] if not w.startswith("小问分值合计")]
    warnings += ingestion.check_marks(question["marks"], [part.marks for part in payload.parts])
    store.update_question(
        get_db(), question_id, stem=payload.stem, markdown=payload.markdown, ms_markdown=payload.ms_markdown,
        reviewed=payload.reviewed,
        parts=[part.model_dump() for part in payload.parts], warnings=warnings, checks=checks,
    )
    return dropped


class Decision(BaseModel):
    decision: str
    custom: str = Field(default="", max_length=2000)


def _change_doubts(question_id: str, side: str, change: Any) -> dict[str, Any]:
    def apply(_question: dict[str, Any], checks: dict[str, Any]) -> None:
        if side not in checks:
            raise LookupError("这部分文字还没有检查过")
        change(checks[side]["doubts"])

    try:
        store.change_text(get_db(), question_id, apply)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return get_question(question_id)


@router.post("/questions/{question_id}/doubts/{side}/{doubt_id}")
def decide_doubt(question_id: str, side: str, doubt_id: str, payload: Decision) -> dict[str, Any]:
    return _change_doubts(
        question_id, side, lambda doubts: text_check.decide(doubts, doubt_id, payload.decision, payload.custom)
    )


class Decisions(BaseModel):
    ids: list[str]
    decision: str  # accept, keep, or empty to take the decisions back


@router.post("/questions/{question_id}/decide-doubts/{side}")
def decide_doubts(question_id: str, side: str, payload: Decisions) -> dict[str, Any]:
    return _change_doubts(
        question_id, side, lambda doubts: text_check.decide_many(doubts, payload.ids, payload.decision)
    )


@router.post("/questions/{question_id}/accept-confident/{side}")
def accept_confident(question_id: str, side: str) -> dict[str, Any]:
    return _change_doubts(question_id, side, text_check.accept_confident)


def _paper_path(paper_id: str, name: str) -> Path:
    paper = store.get_paper(get_db(), paper_id)
    path = service.paper_dir(get_db(), paper) / name if paper and _FILE_RE.match(name) else None
    if not path or not path.is_file():
        raise HTTPException(status_code=404, detail="没有这个文件")
    return path


@router.get("/papers/{paper_id}/files/{name}")
def paper_file(paper_id: str, name: str) -> FileResponse:
    return FileResponse(_paper_path(paper_id, name))


@router.post("/papers/{paper_id}/open/{name}")
def open_pdf(paper_id: str, name: str) -> dict[str, bool]:
    """Show an original PDF in the program the user reads PDFs with."""
    if name not in _PDFS:
        raise HTTPException(status_code=404, detail="没有这个文件")
    open_with_default_app(_paper_path(paper_id, name))
    return {"ok": True}
