"""Textbook Deconstruction & Chapter Refinement FastAPI Router."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend.core import mapping_store, material_items
from backend.core.db import get_db
from backend.core.jobs import JobRecord, job_manager
from backend.core.ocr_providers import run_ocr_with_profile
from backend.core.text_models import TextClient, text_model_name
from backend.core.vault_publisher import build_obsidian_uri
from backend.core.workspace_rows import archive_workspace
from backend.modules.textbook import contents_pages, on_demand
from backend.modules.textbook.book_ingestor import (
    extract_toc_from_pdf_bookmarks,
    extract_toc_with_llm,
    load_toc,
    slice_book_by_toc,
)
from backend.modules.textbook.chapter_harness import (
    activate_chapter_version,
    run_chapter_refinement,
)
from backend.modules.textbook.items import DEFAULT_ITEM_PROMPT, extract_sections
from backend.modules.textbook.mapper import rebuild_manifest_and_publish
from backend.modules.textbook.settings import (
    get_textbook_settings,
    list_presets,
    save_preset,
    save_textbook_settings,
)
from backend.modules.textbook.state import load_state, save_state

router = APIRouter(prefix="/api/modules/textbook", tags=["textbook"])


def _slugify(raw: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", raw.strip().lower()).strip("-")
    return s or "book-project"


def _require_workspace(workspace_id: str) -> dict[str, Any]:
    ws = get_db().get_workspace(workspace_id)
    if not ws or ws["module_type"] != "textbook":
        raise HTTPException(status_code=404, detail="Textbook workspace not found")
    return ws


# ---- Tool-Specific Settings (OCR, Role Routing, Prompt Presets) ----
@router.get("/settings")
def api_get_settings() -> dict[str, Any]:
    return get_textbook_settings()


@router.put("/settings")
def api_update_settings(payload: dict[str, Any]) -> dict[str, Any]:
    return save_textbook_settings(payload)


@router.get("/presets")
def api_list_presets() -> list[dict[str, Any]]:
    return list_presets()


@router.put("/presets")
def api_save_preset(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        return save_preset(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


# ---- Workspaces (Projects) ----
class WorkspaceCreate(BaseModel):
    title: str = Field(..., min_length=1)
    subject: str = "General"
    slug: str = ""


class WorkspaceUpdate(BaseModel):
    title: str = Field(..., min_length=1)
    subject: str | None = None


@router.get("/workspaces")
def api_list_workspaces() -> list[dict[str, Any]]:
    items = get_db().list_workspaces(module_type="textbook")
    for ws in items:
        ws["state"] = load_state(
            Path(ws["workspace_path"]), ws["id"], ws["slug"], ws["title"], ws["subject"]
        )
    return items


@router.post("/workspaces")
def api_create_workspace(payload: WorkspaceCreate) -> dict[str, Any]:
    db = get_db()
    slug = _slugify(payload.slug or payload.title)
    if db.get_workspace(slug):
        raise HTTPException(status_code=409, detail=f"Workspace slug '{slug}' already exists")

    ws_dir = db.get_data_root() / "workspaces" / "textbook" / slug
    out_dir = ws_dir / "output"
    for sub in ("raw", "ocr", "parsed", "parsed/chapters", "parsed/kp", "output"):
        os.makedirs(ws_dir / sub, exist_ok=True)

    ws = db.create_workspace(
        module_type="textbook",
        slug=slug,
        title=payload.title.strip(),
        subject=(payload.subject or "").strip() or "General",
        workspace_path=ws_dir,
        output_path=out_dir,
    )
    state = load_state(ws_dir, ws["id"], slug, ws["title"], ws["subject"])
    save_state(ws_dir, state)
    ws["state"] = state
    return ws


@router.get("/workspaces/{workspace_id}")
def api_get_workspace_detail(workspace_id: str) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    ws_dir = Path(ws["workspace_path"])
    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    toc = load_toc(ws_dir)
    if (state.get("book") or {}).get("on_demand"):
        toc = on_demand.chapter_progress(ws_dir, toc)

    return {
        **ws,
        "state": state,
        "toc": toc,
    }


@router.put("/workspaces/{workspace_id}")
def api_update_workspace(workspace_id: str, payload: WorkspaceUpdate) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    db = get_db()
    new_title = (payload.title or "").strip()
    if not new_title:
        raise HTTPException(status_code=400, detail="Workspace title cannot be empty.")
    new_subject = (
        (payload.subject or "").strip() or ws["subject"]
        if payload.subject is not None
        else ws["subject"]
    )

    norm_new = new_title.casefold()
    all_ws = db.list_workspaces(module_type="textbook")
    for other in all_ws:
        if other["id"] == ws["id"]:
            continue
        if str(other.get("title") or "").strip().casefold() == norm_new:
            raise HTTPException(
                status_code=409,
                detail=f"A textbook workspace titled '{new_title}' already exists.",
            )

    old_title = str(ws["title"])
    old_slug = str(ws["slug"])
    old_subject = str(ws["subject"])
    old_dir = Path(ws["workspace_path"])
    old_out = Path(ws["output_path"])

    base_slug = _slugify(new_title)
    other_slugs = {str(o["slug"]) for o in all_ws if o["id"] != ws["id"]}
    new_slug = base_slug
    if new_slug in other_slugs:
        suffix = ws["id"][-6:]
        new_slug = f"{base_slug}-{suffix}"

    ws_root = db.get_data_root() / "workspaces" / "textbook"
    candidate_dir = ws_root / new_slug
    if candidate_dir != old_dir and candidate_dir.exists():
        # Handle case-only rename on Windows vs true directory collision
        try:
            same_dir = old_dir.exists() and old_dir.resolve() == candidate_dir.resolve()
        except OSError:
            same_dir = False
        if not same_dir:
            new_slug = f"{base_slug}-{ws['id'][-6:]}"
            candidate_dir = ws_root / new_slug

    new_dir = candidate_dir if old_dir.exists() else old_dir
    new_out = new_dir / "output"

    old_state_path = old_dir / "state.json"
    old_state_bytes = old_state_path.read_bytes() if old_state_path.exists() else None
    moved = False

    try:
        if old_dir.exists() and new_dir != old_dir:
            new_dir.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(old_dir), str(new_dir))
            moved = True

        updated = db.rename_workspace(
            ws["id"],
            title=new_title,
            slug=new_slug,
            subject=new_subject,
            workspace_path=new_dir,
            output_path=new_out,
        )
        if not updated:
            raise RuntimeError("Workspace disappeared during rename")

        if new_dir.exists():
            state = load_state(new_dir, ws["id"], new_slug, new_title, new_subject)
            state["title"] = new_title
            state["slug"] = new_slug
            state["subject"] = new_subject
            book = state.get("book")
            if isinstance(book, dict) and isinstance(book.get("source_file"), str):
                old_prefix = str(old_dir)
                if book["source_file"].startswith(old_prefix):
                    book["source_file"] = str(new_dir) + book["source_file"][len(old_prefix):]
            save_state(new_dir, state)
    except HTTPException:
        raise
    except Exception as exc:
        try:
            db.rename_workspace(
                ws["id"],
                title=old_title,
                slug=old_slug,
                subject=old_subject,
                workspace_path=old_dir,
                output_path=old_out,
            )
        except Exception:
            pass
        if moved and new_dir.exists() and not old_dir.exists():
            try:
                shutil.move(str(new_dir), str(old_dir))
            except Exception:
                pass
        if old_state_bytes is not None and old_dir.exists():
            try:
                (old_dir / "state.json").write_bytes(old_state_bytes)
            except Exception:
                pass
        raise HTTPException(
            status_code=500, detail=f"Failed to rename workspace: {exc}"
        ) from exc

    return api_get_workspace_detail(ws["id"])


@router.delete("/workspaces/{workspace_id}")
def api_delete_workspace(workspace_id: str) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    db = get_db()
    archive_root = db.get_data_root() / "workspaces" / "textbook" / "ARCHIVED"
    try:
        return archive_workspace(db, ws, archive_root)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to archive workspace: {exc}") from exc


# ---- Shared ingestion helpers ----
class LocalImportPayload(BaseModel):
    file_path: str = Field(..., min_length=1)
    page_offset: int = 0
    ocr_profile_id: str = ""
    on_demand: bool = False


def _resolve_ocr_profile(ocr_profile_id: str, cfg: dict[str, Any]) -> dict[str, Any]:
    db = get_db()
    explicit = (ocr_profile_id or "").strip()
    if explicit:
        prof = db.get_ocr_profile(explicit)
        if not prof:
            raise HTTPException(status_code=400, detail=f"OCR model '{explicit}' not found.")
        return prof
    for pid in (str(cfg.get("default_ocr_profile_id") or "").strip(),):
        if pid:
            prof = db.get_ocr_profile(pid)
            if prof:
                return prof
    prof = db.get_default_ocr_profile()
    if not prof:
        raise HTTPException(
            status_code=400, detail="No OCR model configured. Add one in Settings \u2192 OCR Models first."
        )
    return prof


async def _ocr_any_file(
    src_path: Path,
    ocr_dir: Path,
    profile: dict[str, Any],
    page_offset: int,
    job: JobRecord,
) -> tuple[str, dict[str, Any]]:
    return await run_ocr_with_profile(profile, src_path, ocr_dir, page_offset, job_manager.reporter(job))


# ---- Step B: Textbook Full-Book Digitization & TOC Slicing ----
@router.post("/workspaces/{workspace_id}/book/upload")
async def api_upload_book(
    workspace_id: str,
    file: UploadFile = File(...),
    page_offset: int = Form(0),
    ocr_profile_id: str = Form(""),
    on_demand_only: bool = Form(False, alias="on_demand"),
) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    _require_no_ingest(ws["id"])
    profile = {} if on_demand_only else _resolve_ocr_profile(ocr_profile_id, get_textbook_settings())
    ws_dir = Path(ws["workspace_path"])
    raw_dest = ws_dir / "raw" / f"book_{Path(file.filename or 'textbook.pdf').name}"
    os.makedirs(raw_dest.parent, exist_ok=True)
    with raw_dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    if on_demand_only:
        return _submit_index_job(ws, raw_dest, page_offset)
    return _submit_book_ingest_job(ws, raw_dest, page_offset, profile)


@router.post("/workspaces/{workspace_id}/book/import-local")
async def api_import_local_book(
    workspace_id: str,
    payload: LocalImportPayload,
) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    src = Path(payload.file_path.strip().strip('"'))
    if not src.exists():
        raise HTTPException(status_code=400, detail=f"File not found: {src}")
    _require_no_ingest(ws["id"])
    if payload.on_demand:
        return _submit_index_job(ws, src, payload.page_offset)
    profile = _resolve_ocr_profile(payload.ocr_profile_id, get_textbook_settings())
    return _submit_book_ingest_job(ws, src, payload.page_offset, profile)


def _require_no_ingest(workspace_id: str) -> None:
    for job in job_manager.list_jobs(workspace_id):
        if job["kind"] == "book_ingest" and job["status"] in ("queued", "running", "cancelling"):
            raise HTTPException(status_code=409, detail="这本书还在识别中，请等它结束。")


def _submit_index_job(ws: dict[str, Any], src_path: Path, page_offset: int) -> dict[str, Any]:
    """Read only the table of contents; chapters are recognized later, when asked for."""
    if src_path.suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="只读目录只支持 PDF。")

    async def _run(job: JobRecord) -> dict[str, Any]:
        ws_dir = Path(ws["workspace_path"])
        job_manager.log(job, "读取 PDF 目录...", stage="toc", indeterminate=True)
        page_count = on_demand.pdf_page_count(src_path)
        chapters = extract_toc_from_pdf_bookmarks(src_path, page_offset=page_offset)
        # Bookmarks point at PDF pages, so those chapters need no checking.
        for chapter in chapters:
            chapter["pdf_start"] = int(chapter["start_page"]) + page_offset
            chapter["pdf_end"] = min(int(chapter["end_page"]) + page_offset, page_count)
        state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
        before = state.get("book") or {}
        previous = str(before.get("source_file") or "")
        if before.get("page_count") not in (None, 0, page_count):
            previous = ""  # another book under the same name
        on_demand.adopt_index(ws_dir, src_path, previous)
        # A second read of the same book keeps the chapter table the user has edited.
        if previous and Path(previous) == src_path and load_toc(ws_dir):
            chapters = load_toc(ws_dir)
        on_demand.save_chapters(ws_dir, chapters)
        state["page_offset"] = page_offset
        state["book"] = {
            "status": "indexed",
            "on_demand": True,
            "source_file": str(src_path),
            "page_count": page_count,
            "chapter_count": len(chapters),
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        save_state(ws_dir, state)
        return {"page_count": page_count, "toc_chapters_detected": len(chapters)}

    job = job_manager.submit("book_ingest", ws["id"], f"Read contents ({src_path.name})", _run)
    return job.to_dict()


class ReadContentsPayload(BaseModel):
    first_page: int | None = None
    last_page: int | None = None
    ocr_profile_id: str = ""


def _on_demand_book(ws: dict[str, Any]) -> tuple[Path, dict[str, Any], Path]:
    ws_dir = Path(ws["workspace_path"])
    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    book = state.get("book") or {}
    source = Path(str(book.get("source_file") or ""))
    if not book.get("on_demand") or not source.is_file():
        raise HTTPException(status_code=400, detail="请先用“只读目录”导入这本书（原 PDF 需要还在原处）。")
    return ws_dir, state, source


def _contents_reader(ws_dir: Path, source: Path, profile: dict[str, Any], job: JobRecord) -> contents_pages.Reader:
    return contents_pages.Reader(
        ws_dir, source, on_demand.pdf_page_count(source), profile, job_manager.reporter(job)
    )


def _before_contents(workspace_id: str, payload: "ReadContentsPayload") -> tuple[dict[str, Any], Path, Path, dict[str, Any]]:
    ws = _require_workspace(workspace_id)
    ws_dir, _, source = _on_demand_book(ws)
    _require_no_ingest(ws["id"])
    profile = _resolve_ocr_profile(payload.ocr_profile_id, get_textbook_settings())
    if on_demand.read_pages(ws_dir):
        raise HTTPException(status_code=400, detail="已经识别过章节了，请直接改下面的章节表。")
    return ws, ws_dir, source, profile


@router.post("/workspaces/{workspace_id}/book/find-contents")
async def api_find_contents(workspace_id: str, payload: ReadContentsPayload) -> dict[str, Any]:
    """Step one: which PDF pages hold the contents. The user confirms them before they are read."""
    ws, ws_dir, source, profile = _before_contents(workspace_id, payload)

    async def _run(job: JobRecord) -> dict[str, Any]:
        first, last = await contents_pages.find_contents(_contents_reader(ws_dir, source, profile, job))
        fresh = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
        fresh["book"].update(contents_pages=[first, last], contents_note="")
        save_state(ws_dir, fresh)
        job_manager.log(job, f"目录在 PDF 第 {first}–{last} 页，请确认。", stage="toc")
        return {"contents_pages": [first, last]}

    job = job_manager.submit("book_ingest", ws["id"], "Find contents pages", _run)
    return job.to_dict()


@router.post("/workspaces/{workspace_id}/book/read-contents")
async def api_read_contents(workspace_id: str, payload: ReadContentsPayload) -> dict[str, Any]:
    if not payload.first_page or not payload.last_page:
        raise HTTPException(status_code=400, detail="请填目录在 PDF 的第几页到第几页，或先点“找目录页”。")
    model = str(get_textbook_settings().get("toc_profile_id") or "").strip()
    if not model:
        raise HTTPException(status_code=400, detail="请先在教材设置里选择“考纲与目录提取模型”。")
    ws, ws_dir, source, profile = _before_contents(workspace_id, payload)
    pages = (payload.first_page, payload.last_page)

    async def _run(job: JobRecord) -> dict[str, Any]:
        reader = _contents_reader(ws_dir, source, profile, job)
        found = await contents_pages.read_contents(reader, model, pages)
        fresh = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
        if found["offset"] is not None:
            fresh["page_offset"] = found["offset"]
        fresh["book"].update(
            chapter_count=len(found["chapters"]),
            contents_pages=found["contents_pages"],
            contents_note=found["note"],
            unlocated={},
        )
        on_demand.save_chapters(ws_dir, found["chapters"])
        save_state(ws_dir, fresh)
        return {"toc_chapters_detected": len(found["chapters"]), "note": found["note"]}

    job = job_manager.submit("book_ingest", ws["id"], "Read contents pages", _run)
    return job.to_dict()


@router.get("/workspaces/{workspace_id}/book/pdf-pages/{number}/image")
def api_pdf_page_image(workspace_id: str, number: int) -> dict[str, Any]:
    """A page of the source PDF by its position, for checking the contents."""
    _, _, source = _on_demand_book(_require_workspace(workspace_id))
    import pymupdf

    with pymupdf.open(str(source)) as doc:
        if not 1 <= number <= len(doc):
            raise HTTPException(status_code=404, detail="原书里没有这一页。")
        png = doc[number - 1].get_pixmap(dpi=110).tobytes("png")
    return {"image": "data:image/png;base64," + base64.b64encode(png).decode("ascii")}


class RecognizePayload(BaseModel):
    chapters: list[dict[str, Any]] = Field(..., min_length=1)
    chapter_nos: list[str] = Field(..., min_length=1)
    ocr_profile_id: str = ""
    page_offset: int | None = None


def _take_offset(ws_dir: Path, state: dict[str, Any], offset: int | None) -> None:
    """The default offset only guides where to look; recognized pages keep their numbers."""
    if offset is None or offset == int(state.get("page_offset") or 0):
        return
    state["page_offset"] = offset
    state["book"]["contents_note"] = ""
    save_state(ws_dir, state)


@router.post("/workspaces/{workspace_id}/book/recognize")
async def api_recognize_chapters(workspace_id: str, payload: RecognizePayload) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    ws_dir = Path(ws["workspace_path"])
    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    book = state.get("book") or {}
    source = Path(str(book.get("source_file") or ""))
    if not book.get("on_demand") or not source.is_file():
        raise HTTPException(status_code=400, detail="请先用“只读目录”导入这本书（原 PDF 需要还在原处）。")
    _require_no_ingest(ws["id"])
    profile = _resolve_ocr_profile(payload.ocr_profile_id, get_textbook_settings())
    _take_offset(ws_dir, state, payload.page_offset)
    chapters = _plain_chapters(payload.chapters)
    chosen = [c for c in chapters if str(c["chapter_no"]) in payload.chapter_nos]
    if not chosen:
        raise HTTPException(status_code=400, detail="没有选中章节。")
    offset = int(state.get("page_offset") or 0)
    try:
        waiting = on_demand.pending(ws_dir, chosen, on_demand.pdf_page_count(source))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    on_demand.save_chapters(ws_dir, chapters)
    if not waiting:
        raise HTTPException(status_code=400, detail="所选章节都已经识别过了。")

    async def _run(job: JobRecord) -> dict[str, Any]:
        job_manager.log(job, "准备识别...", stage="preparing", indeterminate=True)
        result = await on_demand.recognize(
            ws_dir, source, chapters, payload.chapter_nos, offset, profile, job_manager.reporter(job)
        )
        fresh = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
        fresh["book"]["chapter_count"] = len(chapters)
        fresh["book"]["ocr_profile_id"] = profile.get("id", "")
        unlocated = {
            no: found
            for no, found in (fresh["book"].get("unlocated") or {}).items()
            if no not in payload.chapter_nos
        }
        unlocated.update(result["unlocated"])
        fresh["book"]["unlocated"] = unlocated
        if result["unlocated"]:
            names = "、".join(result["unlocated"])
            job_manager.log(job, f"第 {names} 章没对上页码，请在章节表里指定首末页。", stage="toc")
        for chapter in on_demand.chapter_progress(ws_dir, chapters):
            if chapter["recognized"]:
                fresh["chapters"].setdefault(
                    str(chapter["chapter_no"]), {"status": "pending", "version": 0, "kp_count": 0}
                )
        save_state(ws_dir, fresh)
        return result

    title = f"Recognize chapter(s) {', '.join(str(c['chapter_no']) for c in chosen)}"
    job = job_manager.submit("book_ingest", ws["id"], title, _run)
    return job.to_dict()


def _plain_chapters(chapters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    try:
        return [
            {
                **{k: v for k, v in c.items() if k not in ("recognized", "pdf_start", "pdf_end")},
                **{k: int(c[k]) for k in ("pdf_start", "pdf_end") if c.get(k)},
                "chapter_no": str(c["chapter_no"]).strip(),
                "start_page": int(c["start_page"]),
                "end_page": int(c["end_page"]),
            }
            for c in chapters
        ]
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail="章节表里有缺号或缺页码的行。") from exc


def _submit_book_ingest_job(
    ws: dict[str, Any],
    src_path: Path,
    page_offset: int,
    profile: dict[str, Any],
) -> dict[str, Any]:
    cfg = get_textbook_settings()

    async def _run(job: JobRecord) -> dict[str, Any]:
        ws_dir = Path(ws["workspace_path"])
        ocr_dir = ws_dir / "ocr"
        job_manager.log(
            job,
            f"Digitizing textbook with {profile['name']}...",
            stage="preparing",
            indeterminate=True,
        )
        md_text, meta = await _ocr_any_file(src_path, ocr_dir, profile, page_offset=page_offset, job=job)
        (ws_dir / "parsed" / "book_full.md").write_text(md_text, encoding="utf-8")
        on_demand.forget(ws_dir)

        # Copy extracted images into ws_dir/ocr/images if located deeper
        if meta.get("images_dir"):
            img_src = Path(meta["images_dir"])
            img_dst = ws_dir / "ocr" / "images"
            if img_src.resolve() != img_dst.resolve() and img_src.is_dir():
                shutil.copytree(img_src, img_dst, dirs_exist_ok=True)

        # Extract initial TOC draft (PDF bookmarks first, else LLM)
        chapters: list[dict[str, Any]] = []
        if src_path.suffix.lower() == ".pdf":
            job_manager.log(
                job,
                "Checking PDF outline bookmarks for Table of Contents...",
                stage="toc",
                indeterminate=True,
            )
            chapters = extract_toc_from_pdf_bookmarks(src_path, page_offset=page_offset)

        toc_pid = str(cfg.get("toc_profile_id") or "").strip()
        if not chapters and toc_pid:
            job_manager.log(
                job,
                "Extracting Table of Contents via LLM...",
                stage="toc",
                indeterminate=True,
            )
            chapters = await extract_toc_with_llm(md_text, profile_id=toc_pid)

        if chapters:
            os.makedirs(ws_dir / "parsed", exist_ok=True)
            (ws_dir / "parsed" / "toc.json").write_text(
                json.dumps({"chapters": chapters}, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

        state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
        state["page_offset"] = page_offset
        state["book"] = {
            "status": "ocr_done",
            "source_file": str(src_path),
            "ocr_provider": profile.get("provider_type", ""),
            "ocr_profile_id": profile.get("id", ""),
            "page_count": meta.get("page_count", 0),
            "chapter_count": len(chapters),
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        save_state(ws_dir, state)
        return {"page_count": meta.get("page_count", 0), "toc_chapters_detected": len(chapters)}

    job = job_manager.submit("book_ingest", ws["id"], f"Digitize Textbook ({src_path.name})", _run)
    return job.to_dict()


class TocConfirmPayload(BaseModel):
    chapters: list[dict[str, Any]]
    trigger_coarse_mapping: bool = False
    page_offset: int | None = None


@router.post("/workspaces/{workspace_id}/book/slice-toc")
async def api_confirm_and_slice_toc(
    workspace_id: str,
    payload: TocConfirmPayload,
) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    ws_dir = Path(ws["workspace_path"])
    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    if (state.get("book") or {}).get("on_demand"):
        _require_no_ingest(ws["id"])
        _take_offset(ws_dir, state, payload.page_offset)
        chapters = _plain_chapters(payload.chapters)
        on_demand.save_chapters(ws_dir, chapters)
        state["book"]["chapter_count"] = len(chapters)
        save_state(ws_dir, state)
        return {"chapters": on_demand.chapter_progress(ws_dir, chapters), "mapping_job": None}
    full_md_path = ws_dir / "parsed" / "book_full.md"
    if not full_md_path.exists():
        raise HTTPException(status_code=400, detail="Full textbook Markdown not found. Digitize the textbook first.")

    book_md = full_md_path.read_text(encoding="utf-8")
    sliced = slice_book_by_toc(ws_dir, book_md, payload.chapters)

    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    state["book"]["status"] = "sliced"
    state["book"]["chapter_count"] = len(sliced)
    for ch in sliced:
        cno = str(ch["chapter_no"])
        if cno not in state["chapters"]:
            state["chapters"][cno] = {"status": "pending", "version": 0, "kp_count": 0}
    save_state(ws_dir, state)

    return {"chapters": sliced, "mapping_job": None}


# ---- Step C: On-demand Chapter Sub-agent Refinement ----
class RefineChaptersPayload(BaseModel):
    chapter_nos: list[str] = Field(..., min_length=1)
    preset_id: str = "pure_math_derivation"
    custom_feedback: str = ""
    auto_update_mapping: bool = False


@router.post("/workspaces/{workspace_id}/chapters/refine")
async def api_refine_chapters(
    workspace_id: str,
    payload: RefineChaptersPayload,
) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    ws_dir = Path(ws["workspace_path"])
    cfg = get_textbook_settings()
    ch_pid = str(cfg.get("chapter_profile_id") or "").strip()
    if not ch_pid:
        raise HTTPException(
            status_code=400,
            detail="Please bind a 'Chapter Sub-agent Refinement' LLM profile in Textbook Tool Settings first.",
        )
    toc_map = {str(c["chapter_no"]): c for c in load_toc(ws_dir)}
    targets = [toc_map[cno] for cno in payload.chapter_nos if str(cno) in toc_map]
    if not targets:
        raise HTTPException(status_code=400, detail="None of the requested chapters exist in TOC.")
    book = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"]).get("book") or {}
    if book.get("on_demand") and not all(c["recognized"] for c in on_demand.chapter_progress(ws_dir, targets)):
        raise HTTPException(status_code=400, detail="所选章节还没有识别，请先在目录表里识别。")

    concurrency = max(1, int(cfg.get("chapter_concurrency") or 3))

    async def _run(job: JobRecord) -> dict[str, Any]:
        sem = asyncio.Semaphore(concurrency)
        completed: list[dict[str, Any]] = []
        total_chapters = len(targets)
        done_count = 0
        job_manager.log(
            job,
            f"Refining {total_chapters} chapter(s)...",
            stage="refining",
            indeterminate=False,
            current=0,
            total=total_chapters,
            unit="chapters",
        )

        async def _one(ch_meta: dict[str, Any]) -> dict[str, Any]:
            nonlocal done_count
            async with sem:
                if job.cancel_event.is_set():
                    raise asyncio.CancelledError()
                cno = str(ch_meta["chapter_no"])
                job_manager.log(
                    job,
                    f"Running sub-agent for Chapter {cno}: {ch_meta['title']}...",
                    stage="refining",
                )
                res = await run_chapter_refinement(
                    workspace=ws,
                    chapter_meta=ch_meta,
                    preset_id=payload.preset_id,
                    profile_id=ch_pid,
                    custom_feedback=payload.custom_feedback,
                )
                done_count += 1
                job_manager.log(
                    job,
                    f"Chapter {cno} refined (v{res['version']}, {res['kp_count']} KPs) ({done_count}/{total_chapters}).",
                    stage="refining",
                    indeterminate=False,
                    current=done_count,
                    total=total_chapters,
                    unit="chapters",
                )
                return res

        results = await asyncio.gather(*(_one(t) for t in targets))
        completed.extend(results)
        rebuild_manifest_and_publish(ws)

        return {"refined": completed}

    title = f"Refine Chapter(s) {', '.join(str(t['chapter_no']) for t in targets)}"
    job = job_manager.submit("chapter_refine", ws["id"], title, _run)
    return job.to_dict()


@router.get("/workspaces/{workspace_id}/chapters/{chapter_no}/markdown")
def api_get_chapter_markdown(workspace_id: str, chapter_no: str, version: int | None = None) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    ws_dir = Path(ws["workspace_path"])
    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    ch_info = (state.get("chapters") or {}).get(str(chapter_no)) or {}
    rel = ch_info.get("output_rel_path")
    target_info = ch_info
    if version is not None and int(ch_info.get("version") or 0) != int(version):
        matched = next(
            (v for v in (ch_info.get("versions") or []) if int(v.get("version") or 0) == int(version)),
            None,
        )
        if matched and matched.get("output_rel_path"):
            rel = matched["output_rel_path"]
            target_info = matched
        else:
            return {"exists": False, "markdown": "", "obsidian_uri": "", "info": ch_info}
    if not rel:
        return {"exists": False, "markdown": "", "obsidian_uri": ""}
    md_path = ws_dir / "output" / rel
    if not md_path.exists():
        return {"exists": False, "markdown": "", "obsidian_uri": ""}

    vault_raw = get_db().get_global_settings().get("obsidian_vault_path", "").strip()
    obs_uri = ""
    if vault_raw and version is None:
        padded = chapter_no.zfill(2) if chapter_no.isdigit() else chapter_no
        vault_rel = f"{ws['subject']}/10_Textbooks/{ws['slug'].upper()}/Chapter {padded}/{md_path.name}"
        obs_uri = build_obsidian_uri(Path(vault_raw), vault_rel)

    return {
        "exists": True,
        "markdown": md_path.read_text(encoding="utf-8"),
        "obsidian_uri": obs_uri,
        "file_path": str(md_path),
        "info": target_info,
    }


@router.post("/workspaces/{workspace_id}/chapters/{chapter_no}/versions/{version}/activate")
def api_activate_chapter_version(
    workspace_id: str,
    chapter_no: str,
    version: int,
) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    try:
        return activate_chapter_version(ws, chapter_no, version)
    except (LookupError, FileNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/workspaces/{workspace_id}/references")
def api_get_workspace_references(workspace_id: str) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    return mapping_store.summarize_source_references(
        get_db(),
        ws["id"],
        target_type="syllabus_point",
        include_rejected=False,
    )


# ---- Obsidian Sync ----
@router.post("/workspaces/{workspace_id}/publish")
def api_publish_to_obsidian(workspace_id: str) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    return rebuild_manifest_and_publish(ws)


# ---- Sections and their items, the material the knowledge graph maps ----
def _workspace_dir(workspace_id: str) -> Path:
    return Path(_require_workspace(workspace_id)["workspace_path"])


@router.get("/item-prompt")
def api_default_item_prompt() -> dict[str, str]:
    return {"default": DEFAULT_ITEM_PROMPT}


@router.get("/workspaces/{workspace_id}/sections")
def api_list_sections(workspace_id: str) -> list[dict[str, Any]]:
    ws_dir = _workspace_dir(workspace_id)
    result = []
    for section in material_items.read_sections(ws_dir):
        data = material_items.load(ws_dir, section["key"])
        result.append(
            {
                **{k: section[k] for k in ("key", "code", "title", "level", "page_start", "page_end")},
                "has_text": bool(section["text"]),
                "item_count": len(data["items"]) if data else 0,
                "pending": material_items.pending_count(data) if data else 0,
            }
        )
    return result


class ExtractSectionsPayload(BaseModel):
    keys: list[str] = Field(..., min_length=1)


@router.post("/workspaces/{workspace_id}/sections/extract")
async def api_extract_sections(workspace_id: str, payload: ExtractSectionsPayload) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    db = get_db()
    cfg = get_textbook_settings()
    profiles = db.list_llm_profiles()
    profile_id = str(cfg.get("item_profile_id") or "") or (profiles[0]["id"] if profiles else "")
    model = text_model_name(db, profile_id)
    if not model:
        raise HTTPException(status_code=400, detail="请先在映射设置里为“提取条目”选择模型。")

    async def _run(job: JobRecord) -> dict[str, Any]:
        def progress(done: int, total: int, title: str) -> None:
            job_manager.log(
                job, f"提取条目 {done}/{total} {title}".strip(), stage="extracting_items",
                indeterminate=False, current=done, total=total, unit="sections",
            )

        return await extract_sections(
            db, ws, payload.keys, client=TextClient(db), profile_id=profile_id, model=model,
            prompt=str(cfg.get("item_prompt") or ""), progress=progress,
        )

    job = job_manager.submit("item_extract", ws["id"], f"Extract items ({len(payload.keys)})", _run)
    return job.to_dict()


@router.get("/workspaces/{workspace_id}/sections/{key}/items")
def api_get_items(workspace_id: str, key: str) -> dict[str, Any]:
    ws_dir = _workspace_dir(workspace_id)
    try:
        data = material_items.load(ws_dir, key)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if data is None:
        raise HTTPException(status_code=404, detail="This section has not been extracted")
    return {**data, "items": material_items.view(data)}


class CorrectionDecision(BaseModel):
    decision: str
    custom: str = ""


def _change_items(change: Any) -> dict[str, Any]:
    try:
        data = change()
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**data, "items": material_items.view(data)}


@router.post("/workspaces/{workspace_id}/sections/{key}/corrections/{correction_id}")
def api_decide_correction(
    workspace_id: str, key: str, correction_id: str, payload: CorrectionDecision
) -> dict[str, Any]:
    ws_dir = _workspace_dir(workspace_id)
    return _change_items(
        lambda: material_items.decide(ws_dir, key, correction_id, payload.decision, payload.custom)
    )


class CorrectionsDecision(BaseModel):
    ids: list[str]
    decision: str  # accept, or empty to take the decisions back


@router.post("/workspaces/{workspace_id}/sections/{key}/decide-corrections")
def api_decide_corrections(workspace_id: str, key: str, payload: CorrectionsDecision) -> dict[str, Any]:
    ws_dir = _workspace_dir(workspace_id)
    return _change_items(lambda: material_items.decide_many(ws_dir, key, payload.ids, payload.decision))


@router.post("/workspaces/{workspace_id}/sections/{key}/accept-confident")
def api_accept_confident(workspace_id: str, key: str) -> dict[str, Any]:
    ws_dir = _workspace_dir(workspace_id)
    return _change_items(lambda: material_items.accept_confident(ws_dir, key))


# ---- Original page images ----
@router.get("/workspaces/{workspace_id}/pages/{printed_page}/image")
def api_page_image(workspace_id: str, printed_page: int, find: str = "") -> dict[str, Any]:
    """The page of the source PDF, with the places of ``find`` as fractions of its size."""
    ws = _require_workspace(workspace_id)
    ws_dir = Path(ws["workspace_path"])
    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    source = Path(str((state.get("book") or {}).get("source_file") or ""))
    if source.suffix.lower() != ".pdf" or not source.is_file():
        raise HTTPException(status_code=404, detail="没有可显示的原书 PDF。")
    pdf_page = material_items.pdf_page_of(ws_dir, printed_page, int(state.get("page_offset") or 0))

    import pymupdf

    with pymupdf.open(str(source)) as doc:
        if not 1 <= pdf_page <= len(doc):
            raise HTTPException(status_code=404, detail="原书里没有这一页。")
        page = doc[pdf_page - 1]
        png = page.get_pixmap(dpi=130).tobytes("png")
        boxes = _find_on_page(ws_dir, pdf_page, page, material_items.plain_text(find)) if find else []
    return {
        "page": printed_page,
        "image": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
        "boxes": boxes,
    }


def _find_on_page(ws_dir: Path, pdf_page: int, page: Any, wanted: str) -> list[list[float]]:
    def squeeze(text: str) -> str:
        return "".join(material_items.plain_text(text).split()).casefold()

    layout = ws_dir / "ocr" / "paddle_layout.json"
    if layout.is_file() and squeeze(wanted):
        info = json.loads(layout.read_text(encoding="utf-8")).get(str(pdf_page)) or {}
        width, height = info.get("width") or 0, info.get("height") or 0
        found = [
            [b["bbox"][0] / width, b["bbox"][1] / height, b["bbox"][2] / width, b["bbox"][3] / height]
            for b in info.get("blocks", [])
            if width and height and squeeze(wanted) in squeeze(b.get("content") or "")
        ]
        if found:
            return found[:4]
    # A PDF with its own text layer can be searched directly.
    rect = page.rect
    return [
        [r.x0 / rect.width, r.y0 / rect.height, r.x1 / rect.width, r.y1 / rect.height]
        for r in page.search_for(wanted)[:4]
    ]
