"""HTTP routes of the question bank."""
from __future__ import annotations

import asyncio
import re
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.core.db import get_db
from backend.core.jobs import JobRecord, job_manager

from . import service, source, split, store

router = APIRouter(prefix="/api/modules/past_papers", tags=["past_papers"])

_FILE_RE = re.compile(
    r"^(q\d{2}\.png|ms\d{2}-\d{1,2}\.png|fig-[A-Za-z0-9_.-]+\.(png|jpg|jpeg)|paper\.pdf|ms\.pdf)$", re.I
)
_JOB_KIND = "past_papers"


def _busy(key: str) -> bool:
    return any(
        job["kind"] == _JOB_KIND and job["workspace_id"] == key and job["status"] in ("queued", "running", "cancelling")
        for job in job_manager.list_jobs(key)
    )


def _catalog_view(papers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    stored = {paper["id"] for paper in store.list_papers(get_db())}
    view = []
    for entry in papers:
        pid = store.paper_id(source.SPEC, entry["series"], entry["paper_code"])
        view.append(
            {
                "series": entry["series"],
                "paper_code": entry["paper_code"],
                "paper_name": entry["paper_name"],
                "has_mark_scheme": bool(entry.get("ms_url")),
                "paper_id": pid if pid in stored else "",
            }
        )
    return view


@router.get("/catalog")
def get_catalog() -> dict[str, Any]:
    return {"spec": source.SPEC.upper(), "papers": _catalog_view(service.read_catalog(get_db()))}


@router.post("/catalog/refresh")
async def refresh_catalog() -> dict[str, Any]:
    try:
        papers = await asyncio.to_thread(service.refresh_catalog, get_db())
    except source.SourceError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"spec": source.SPEC.upper(), "papers": _catalog_view(papers)}


def _auto_ocr_profile() -> dict[str, Any] | None:
    """Text is transcribed without asking only when the default engine runs on this computer."""
    profile = get_db().get_default_ocr_profile()
    return profile if profile and service.runs_locally(profile) else None


class ImportRequest(BaseModel):
    series: str
    paper_code: str


@router.post("/papers")
async def import_paper(payload: ImportRequest) -> dict[str, Any]:
    entry = next(
        (p for p in service.read_catalog(get_db())
         if p["series"] == payload.series and p["paper_code"] == payload.paper_code),
        None,
    )
    if not entry:
        raise HTTPException(status_code=404, detail="试卷列表里没有这一套，请先更新列表")
    key = store.paper_id(source.SPEC, payload.series, payload.paper_code)
    if _busy(key):
        raise HTTPException(status_code=409, detail="这套卷子正在处理中")
    # Cutting it again would throw away proofreading.
    if store.get_paper(get_db(), key):
        raise HTTPException(status_code=409, detail="这套卷子已经下载过了")
    profile = _auto_ocr_profile()

    async def _run(job: JobRecord) -> dict[str, Any]:
        report = job_manager.reporter(job)
        pid = await asyncio.to_thread(service.import_paper, get_db(), entry, report)
        note = ""
        if profile:
            try:
                await service.recognise(get_db(), pid, profile, report)
            except Exception as exc:  # the questions are already usable as images
                note = f"转写没有完成：{exc}"
                job_manager.log(job, note)
        return {"paper_id": pid, "note": note}

    title = f"9MA0 {payload.series} {entry['paper_name']}"
    return {"job": job_manager.submit(_JOB_KIND, key, title, _run, cancellable=False).to_dict()}


class RecogniseRequest(BaseModel):
    # Empty takes the default engine; with a question only that one is redone.
    profile_id: str = ""
    question_id: str = ""


@router.post("/papers/{paper_id}/recognise")
async def recognise_paper(paper_id: str, payload: RecogniseRequest) -> dict[str, Any]:
    db = get_db()
    paper = store.get_paper(db, paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="没有这套卷子")
    profile = db.get_ocr_profile(payload.profile_id) if payload.profile_id else db.get_default_ocr_profile()
    if not profile:
        raise HTTPException(status_code=400, detail="请先在设置里添加 OCR 模型")
    if _busy(paper_id):
        raise HTTPException(status_code=409, detail="这套卷子正在处理中")

    async def _run(job: JobRecord) -> dict[str, Any]:
        done = await service.recognise(
            get_db(), paper_id, profile, job_manager.reporter(job), payload.question_id
        )
        return {"paper_id": paper_id, "recognised": done}

    title = f"转写 9MA0 {paper['series']} {source.PAPER_NAMES.get(paper['paper_code'], '')}"
    return {"job": job_manager.submit(_JOB_KIND, paper_id, title, _run).to_dict()}


@router.get("/papers")
def list_papers() -> dict[str, Any]:
    db = get_db()
    default = db.get_default_ocr_profile()
    papers = store.list_papers(db)
    for paper in papers:
        paper["paper_name"] = source.PAPER_NAMES.get(paper["paper_code"], paper["paper_code"])
    return {
        "papers": papers,
        "engines": [{"id": p["id"], "name": p["name"]} for p in db.list_ocr_profiles()],
        "default_engine": (default or {}).get("id", ""),
    }


@router.get("/questions")
def list_questions(q: str = "", series: str = "", paper_code: str = "", flagged: bool = False) -> dict[str, Any]:
    return {"questions": store.search_questions(get_db(), q, series, paper_code, flagged)}


def _question_or_404(question_id: str) -> dict[str, Any]:
    question = store.get_question(get_db(), question_id)
    if not question:
        raise HTTPException(status_code=404, detail="没有这道题")
    return question


@router.get("/questions/{question_id}")
def get_question(question_id: str) -> dict[str, Any]:
    question = _question_or_404(question_id)
    question.pop("dir", None)
    question.pop("ms_text", None)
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
    question = _question_or_404(question_id)
    known = {part["id"] for part in question["parts"]}
    if {part.id for part in payload.parts} != known:
        raise HTTPException(status_code=400, detail="小问和这道题对不上，请刷新后再改")
    # The mark sum is checked again; the other warnings stay until marked as reviewed.
    warnings = [w for w in question["warnings"] if not w.startswith("小问分值合计")]
    warnings += split.check_marks(question["marks"], [part.marks for part in payload.parts])
    store.update_question(
        get_db(), question_id, stem=payload.stem, markdown=payload.markdown, ms_markdown=payload.ms_markdown,
        reviewed=payload.reviewed,
        parts=[part.model_dump() for part in payload.parts], warnings=warnings,
    )
    return get_question(question_id)


@router.get("/papers/{paper_id}/files/{name}")
def paper_file(paper_id: str, name: str) -> FileResponse:
    paper = store.get_paper(get_db(), paper_id)
    if not paper or not _FILE_RE.match(name):
        raise HTTPException(status_code=404, detail="没有这个文件")
    path = service.paper_dir(get_db(), paper) / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="没有这个文件")
    return FileResponse(path)
