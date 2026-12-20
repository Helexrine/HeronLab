"""Textbook Deconstruction & Syllabus Mapping FastAPI Router."""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field

from backend.core.archive import ARCHIVE_META_FILENAME, move_to_archive
from backend.core.db import get_db
from backend.core.jobs import JobRecord, job_manager
from backend.core.ocr_providers import run_ocr_with_profile
from backend.core.vault_publisher import build_obsidian_uri
from backend.modules.textbook.book_ingestor import (
    extract_toc_from_pdf_bookmarks,
    extract_toc_with_llm,
    load_toc,
    slice_book_by_toc,
)
from backend.modules.textbook.chapter_harness import run_chapter_refinement
from backend.modules.textbook.mapper import (
    generate_coarse_mapping,
    rebuild_manifest_and_publish,
    update_mapping_for_chapter,
)
from backend.modules.textbook.settings import (
    get_textbook_settings,
    list_presets,
    save_preset,
    save_textbook_settings,
)
from backend.modules.textbook.state import load_state, save_state
from backend.modules.textbook.syllabus_library import (
    bind_workspace,
    compute_cross_book_coverage,
    delete_library_syllabus,
    find_syllabus_title_conflict,
    load_library_syllabus,
    load_syllabus_artifacts,
    load_syllabus_markdown,
    migrate_all_legacy,
    migrate_legacy_workspace,
    normalize_syllabus_title,
    recover_raw_md_from_ocr,
    save_library_syllabus,
    syllabus_dir,
)
from backend.modules.textbook.syllabus_parser import (
    clean_and_extract_syllabus,
    extract_syllabus_points,
    extract_syllabus_toc,
    load_syllabus,
    slice_syllabus_sections,
)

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
    if migrate_legacy_workspace(ws):
        ws = _require_workspace(workspace_id)
    ws_dir = Path(ws["workspace_path"])
    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    syllabus = load_syllabus(ws_dir)
    toc = load_toc(ws_dir)
    outline_path = ws_dir / "output" / "Syllabus_Mapping_Outline.md"
    outline_md = outline_path.read_text(encoding="utf-8") if outline_path.exists() else ""

    vault_raw = get_db().get_global_settings().get("obsidian_vault_path", "").strip()
    obsidian_map_uri = ""
    if vault_raw and outline_path.exists():
        rel = f"{ws['subject']}/00_Syllabus_Maps/{ws['slug'].upper()} - Syllabus Mapping Outline.md"
        obsidian_map_uri = build_obsidian_uri(Path(vault_raw), rel)

    return {
        **ws,
        "state": state,
        "syllabus": syllabus,
        "toc": toc,
        "outline_md": outline_md,
        "obsidian_map_uri": obsidian_map_uri,
    }


@router.delete("/workspaces/{workspace_id}")
def api_delete_workspace(workspace_id: str) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    db = get_db()
    ws_dir = Path(ws["workspace_path"])
    archive_root = db.get_data_root() / "workspaces" / "textbook" / "ARCHIVED"
    metadata = {
        "module_type": "textbook",
        "original_id": ws["id"],
        "title": ws.get("title", ""),
        "slug": ws.get("slug", ""),
        "subject": ws.get("subject", ""),
        "meta": ws.get("meta") or {},
        "status": ws.get("status", ""),
    }
    try:
        archived = move_to_archive(ws_dir, archive_root, metadata=metadata)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to archive workspace directory: {exc}"
        ) from exc
    try:
        db.delete_workspace(ws["id"])
    except Exception as exc:
        if archived is not None:
            try:
                ws_dir.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(archived), str(ws_dir))
                try:
                    (ws_dir / ARCHIVE_META_FILENAME).unlink(missing_ok=True)
                except OSError:
                    pass
                try:
                    archived.parent.rmdir()
                except OSError:
                    pass
            except Exception:
                pass
        raise HTTPException(
            status_code=500, detail=f"Failed to delete workspace from database: {exc}"
        ) from exc
    return {"deleted": True, "archived_to": str(archived) if archived is not None else ""}


# ---- Step A: Syllabus Library & Binding ----
class LocalImportPayload(BaseModel):
    file_path: str = Field(..., min_length=1)
    page_offset: int = 0
    ocr_profile_id: str = ""


class SyllabusImportPayload(BaseModel):
    file_path: str = Field(..., min_length=1)
    title: str = ""
    subject: str = ""
    ocr_profile_id: str = ""
    bind_workspace_id: str = ""


class SyllabusBindPayload(BaseModel):
    syllabus_id: str = ""


class SyllabusLibraryUpdate(BaseModel):
    title: str = ""
    subject: str = ""
    points: list[dict[str, Any]]


def _reporter(job: JobRecord):
    def _report(msg: str, progress: float | None = None, stage: str | None = None) -> None:
        job_manager.log(job, msg, progress, stage)

    return _report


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


def _require_syllabus(syllabus_id: str) -> dict[str, Any]:
    row = get_db().get_syllabus(syllabus_id)
    if not row:
        raise HTTPException(status_code=404, detail="Syllabus not found")
    return row


def _ensure_unique_syllabus_title(title: str, exclude_id: str = "") -> None:
    conflict = find_syllabus_title_conflict(title, exclude_id=exclude_id)
    if conflict:
        raise HTTPException(
            status_code=409, detail=f"Syllabus title '{title.strip()}' already exists"
        )


def _syllabus_summary(row: dict[str, Any]) -> dict[str, Any]:
    books = get_db().list_workspaces_by_syllabus(row["id"])
    return {**row, "books": [{"id": b["id"], "title": b["title"], "slug": b["slug"]} for b in books]}


def _submit_syllabus_job(
    row: dict[str, Any],
    src_path: Path,
    ocr_profile: dict[str, Any],
    bind_ws: dict[str, Any] | None,
) -> dict[str, Any]:
    cfg = get_textbook_settings()
    toc_pid = str(cfg.get("toc_profile_id") or "").strip()
    if not toc_pid:
        get_db().delete_syllabus(row["id"])
        raise HTTPException(
            status_code=400,
            detail="Please bind a 'TOC & Syllabus Extraction' LLM profile in Textbook Tool Settings first.",
        )
    sid = row["id"]

    async def _run(job: JobRecord) -> dict[str, Any]:
        report = _reporter(job)
        db = get_db()
        try:
            sdir = syllabus_dir(sid, db)
            report(f"Digitizing syllabus with {ocr_profile['name']}...", 0.01, "preparing")
            md_text, _meta = await run_ocr_with_profile(ocr_profile, src_path, sdir / "ocr", 0, report)
            (sdir / "raw.md").write_text(md_text, encoding="utf-8")

            report("Extracting structured syllabus points via LLM...", 0.93, "parsing_syllabus")
            found_title, points = await extract_syllabus_points(md_text, row["subject"], toc_pid)
            result = save_library_syllabus(
                sid, row["title"] or found_title, row["subject"], points, str(src_path), "done", db
            )
            if bind_ws:
                report("Binding syllabus to the textbook...", 0.98, "binding")
                bind_workspace(bind_ws, sid, db)
            return {"syllabus_id": sid, "point_count": len(result["points"]), "syllabus_title": result["syllabus_title"]}
        except Exception:
            get_db().update_syllabus(sid, status="failed")
            raise

    job = job_manager.submit(
        "syllabus_ingest", bind_ws["id"] if bind_ws else "", f"Digitize Syllabus ({src_path.name})", _run
    )
    return {"syllabus": get_db().get_syllabus(sid), "job": job.to_dict()}


def _start_syllabus_from_path(
    src_path: Path,
    title: str,
    subject: str,
    ocr_profile_id: str,
    bind_workspace_id: str,
    row: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = get_textbook_settings()
    ocr_profile = _resolve_ocr_profile(ocr_profile_id, cfg)
    bind_ws = _require_workspace(bind_workspace_id) if bind_workspace_id else None
    final_subject = (subject or (bind_ws["subject"] if bind_ws else "")).strip()
    if not final_subject:
        raise HTTPException(status_code=400, detail="Subject is required.")
    if row is None:
        row = get_db().create_syllabus(
            title=(title or src_path.stem).strip(), subject=final_subject, source_file=str(src_path)
        )
    return _submit_syllabus_job(row, src_path, ocr_profile, bind_ws)


@router.get("/syllabi")
def api_list_syllabi() -> list[dict[str, Any]]:
    migrate_all_legacy()
    return [_syllabus_summary(r) for r in get_db().list_syllabi()]


@router.post("/syllabi/upload")
async def api_upload_syllabus_to_library(
    file: UploadFile = File(...),
    title: str = Form(""),
    subject: str = Form(""),
    ocr_profile_id: str = Form(""),
    bind_workspace_id: str = Form(""),
) -> dict[str, Any]:
    cfg = get_textbook_settings()
    _resolve_ocr_profile(ocr_profile_id, cfg)  # fail fast before touching disk
    bind_ws = _require_workspace(bind_workspace_id) if bind_workspace_id else None
    final_subject = (subject or (bind_ws["subject"] if bind_ws else "")).strip()
    if not final_subject:
        raise HTTPException(status_code=400, detail="Subject is required.")
    fname = Path(file.filename or "syllabus.pdf").name
    row = get_db().create_syllabus(title=(title or Path(fname).stem).strip(), subject=final_subject)
    raw_dest = syllabus_dir(row["id"]) / "raw" / fname
    os.makedirs(raw_dest.parent, exist_ok=True)
    with raw_dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    get_db().update_syllabus(row["id"], source_file=str(raw_dest))
    return _start_syllabus_from_path(raw_dest, title, final_subject, ocr_profile_id, bind_workspace_id, row=row)


@router.post("/syllabi/import-local")
async def api_import_local_syllabus_to_library(payload: SyllabusImportPayload) -> dict[str, Any]:
    src = Path(payload.file_path.strip().strip('"'))
    if not src.exists():
        raise HTTPException(status_code=400, detail=f"File not found: {src}")
    return _start_syllabus_from_path(
        src, payload.title, payload.subject, payload.ocr_profile_id, payload.bind_workspace_id
    )


class SyllabusCreatePayload(BaseModel):
    title: str = Field(..., min_length=1)
    subject: str = "General"


class SyllabusSlicePayload(BaseModel):
    sections: list[dict[str, Any]]


class SyllabusExtractPayload(BaseModel):
    llm_profile_id: str = ""


@router.post("/syllabi")
def api_create_syllabus(payload: SyllabusCreatePayload) -> dict[str, Any]:
    title = payload.title.strip()
    _ensure_unique_syllabus_title(title)
    row = get_db().create_syllabus(
        title=title,
        subject=(payload.subject or "").strip() or "General",
        status="pending",
    )
    return {**_syllabus_summary(row), "points": [], **load_syllabus_artifacts(row["id"])}


def _submit_syllabus_digitize_job(
    row: dict[str, Any],
    src_path: Path,
    ocr_profile: dict[str, Any],
    page_offset: int,
) -> dict[str, Any]:
    sid = row["id"]
    cfg = get_textbook_settings()
    toc_pid = str(cfg.get("toc_profile_id") or "").strip()

    async def _run(job: JobRecord) -> dict[str, Any]:
        report = _reporter(job)
        db = get_db()
        try:
            sdir = syllabus_dir(sid, db)
            report(f"Digitizing syllabus with {ocr_profile['name']}...", 0.02, "preparing")
            md_text, meta = await run_ocr_with_profile(ocr_profile, src_path, sdir / "ocr", page_offset, report)
            (sdir / "raw.md").write_text(md_text, encoding="utf-8")

            report("Extracting syllabus TOC & identifying exam-content sections...", 0.92, "toc")
            sections, toc_md = await extract_syllabus_toc(
                src_path=src_path, raw_md=md_text, profile_id=toc_pid, page_offset=page_offset
            )
            (sdir / "toc.json").write_text(json.dumps({"sections": sections}, ensure_ascii=False, indent=2), encoding="utf-8")
            (sdir / "toc_raw.md").write_text(toc_md, encoding="utf-8")

            db.update_syllabus(sid, source_file=str(src_path), status="ocr_done")
            return {"syllabus_id": sid, "page_count": meta.get("page_count", 0), "toc_sections": len(sections)}
        except Exception:
            get_db().update_syllabus(sid, status="failed")
            raise

    job = job_manager.submit("syllabus_digitize", sid, f"Digitize Syllabus ({src_path.name})", _run)
    return {"syllabus": get_db().get_syllabus(sid), "job": job.to_dict()}


@router.post("/syllabi/{syllabus_id}/digitize-upload")
async def api_digitize_syllabus_upload(
    syllabus_id: str,
    file: UploadFile = File(...),
    page_offset: int = Form(0),
    ocr_profile_id: str = Form(""),
) -> dict[str, Any]:
    row = _require_syllabus(syllabus_id)
    ocr_profile = _resolve_ocr_profile(ocr_profile_id, get_textbook_settings())
    fname = Path(file.filename or "syllabus.pdf").name
    raw_dest = syllabus_dir(syllabus_id) / "raw" / fname
    os.makedirs(raw_dest.parent, exist_ok=True)
    with raw_dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    get_db().update_syllabus(syllabus_id, source_file=str(raw_dest))
    return _submit_syllabus_digitize_job(row, raw_dest, ocr_profile, page_offset)


@router.post("/syllabi/{syllabus_id}/digitize-local")
async def api_digitize_syllabus_local(syllabus_id: str, payload: LocalImportPayload) -> dict[str, Any]:
    row = _require_syllabus(syllabus_id)
    src = Path(payload.file_path.strip().strip('"'))
    if not src.exists():
        raise HTTPException(status_code=400, detail=f"File not found: {src}")
    ocr_profile = _resolve_ocr_profile(payload.ocr_profile_id, get_textbook_settings())
    get_db().update_syllabus(syllabus_id, source_file=str(src))
    return _submit_syllabus_digitize_job(row, src, ocr_profile, payload.page_offset)


@router.post("/syllabi/{syllabus_id}/slice")
def api_slice_syllabus(syllabus_id: str, payload: SyllabusSlicePayload) -> dict[str, Any]:
    _require_syllabus(syllabus_id)
    sdir = syllabus_dir(syllabus_id)
    raw_path = sdir / "raw.md"
    raw_md = raw_path.read_text(encoding="utf-8") if raw_path.exists() else ""
    if not raw_md.strip():
        raw_md = recover_raw_md_from_ocr(sdir)
    if not raw_md.strip():
        raise HTTPException(status_code=400, detail="raw.md not found or empty. Digitize the syllabus first.")
    sliced = slice_syllabus_sections(sdir, raw_md, payload.sections)
    get_db().update_syllabus(syllabus_id, status="sliced")
    return {"sections": sliced, "exam_section_count": sum(1 for s in sliced if s.get("is_exam_content"))}


@router.post("/syllabi/{syllabus_id}/extract")
async def api_extract_syllabus(syllabus_id: str, payload: SyllabusExtractPayload) -> dict[str, Any]:
    row = _require_syllabus(syllabus_id)
    sdir = syllabus_dir(syllabus_id)
    raw_path = sdir / "raw.md"
    raw_text = raw_path.read_text(encoding="utf-8") if raw_path.exists() else ""
    if not raw_text.strip():
        raw_text = recover_raw_md_from_ocr(sdir)
    if not raw_text.strip():
        raise HTTPException(status_code=400, detail="raw.md not found or empty. Digitize the syllabus first.")
    cfg = get_textbook_settings()
    llm_pid = (payload.llm_profile_id or str(cfg.get("toc_profile_id") or "")).strip()
    if not llm_pid:
        raise HTTPException(
            status_code=400,
            detail="Please select an LLM profile or bind a 'TOC & Syllabus Extraction' model in Textbook Tool Settings.",
        )

    async def _run(job: JobRecord) -> dict[str, Any]:
        report = _reporter(job)
        db = get_db()
        try:
            final_title, points, _readable = await clean_and_extract_syllabus(
                sdir=sdir,
                subject=row["subject"],
                syllabus_title=row["title"],
                profile_id=llm_pid,
                report=report,
            )
            report("Saving structured points & syncing bound books...", 0.95, "binding")
            result = save_library_syllabus(
                syllabus_id, row["title"] or final_title, row["subject"], points, None, "done", db
            )
            return {"syllabus_id": syllabus_id, "point_count": len(result["points"]), "syllabus_title": result["syllabus_title"]}
        except Exception:
            get_db().update_syllabus(syllabus_id, status="failed")
            raise

    job = job_manager.submit("syllabus_extract", syllabus_id, f"Extract & Clean Syllabus ({row['title']})", _run)
    return job.to_dict()


@router.get("/syllabi/{syllabus_id}/markdown")
def api_get_syllabus_markdown(syllabus_id: str, kind: str = "points") -> dict[str, Any]:
    _require_syllabus(syllabus_id)
    md = load_syllabus_markdown(syllabus_id, kind=kind)
    return {"kind": kind, "exists": bool(md), "markdown": md}


@router.get("/syllabi/{syllabus_id}")
def api_get_syllabus(syllabus_id: str) -> dict[str, Any]:
    row = _require_syllabus(syllabus_id)
    library = load_library_syllabus(syllabus_id) or {"points": []}
    return {**_syllabus_summary(row), "points": library.get("points") or [], **load_syllabus_artifacts(syllabus_id)}


@router.put("/syllabi/{syllabus_id}")
def api_update_syllabus(syllabus_id: str, payload: SyllabusLibraryUpdate) -> dict[str, Any]:
    row = _require_syllabus(syllabus_id)
    new_title = payload.title or row["title"]
    if normalize_syllabus_title(new_title) != normalize_syllabus_title(row.get("title") or ""):
        _ensure_unique_syllabus_title(new_title, exclude_id=syllabus_id)
    try:
        save_library_syllabus(
            syllabus_id,
            new_title,
            payload.subject or row["subject"],
            payload.points,
            None,
            "done",
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to save syllabus: {exc}") from exc
    return api_get_syllabus(syllabus_id)


@router.delete("/syllabi/{syllabus_id}")
def api_delete_syllabus(syllabus_id: str) -> dict[str, Any]:
    _require_syllabus(syllabus_id)
    try:
        result = delete_library_syllabus(syllabus_id)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to archive or delete syllabus directory: {exc}"
        ) from exc
    return {"deleted": bool(result.get("deleted", True)), "archived_to": result.get("archived_to", "")}


@router.get("/syllabi/{syllabus_id}/coverage")
def api_syllabus_coverage(syllabus_id: str) -> dict[str, Any]:
    _require_syllabus(syllabus_id)
    return compute_cross_book_coverage(syllabus_id)


@router.post("/workspaces/{workspace_id}/syllabus/bind")
def api_bind_syllabus(workspace_id: str, payload: SyllabusBindPayload) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    if payload.syllabus_id:
        row = _require_syllabus(payload.syllabus_id)
        if row["status"] != "done":
            raise HTTPException(status_code=400, detail="This syllabus has not finished digitization.")
    return bind_workspace(ws, payload.syllabus_id)


# Legacy per-workspace endpoints (compat): create a library syllabus bound to the workspace.
@router.post("/workspaces/{workspace_id}/syllabus/upload")
async def api_upload_syllabus(
    workspace_id: str,
    file: UploadFile = File(...),
    ocr_profile_id: str = Form(""),
) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    return await api_upload_syllabus_to_library(
        file=file,
        title=f"{ws['title']} Syllabus",
        subject=ws["subject"],
        ocr_profile_id=ocr_profile_id,
        bind_workspace_id=ws["id"],
    )


@router.post("/workspaces/{workspace_id}/syllabus/import-local")
async def api_import_local_syllabus(workspace_id: str, payload: LocalImportPayload) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    src = Path(payload.file_path.strip().strip('"'))
    if not src.exists():
        raise HTTPException(status_code=400, detail=f"File not found: {src}")
    return _start_syllabus_from_path(
        src, f"{ws['title']} Syllabus", ws["subject"], payload.ocr_profile_id, ws["id"]
    )


class SyllabusManualUpdate(BaseModel):
    syllabus_title: str = ""
    points: list[dict[str, Any]]


@router.put("/workspaces/{workspace_id}/syllabus")
def api_save_syllabus_manual(workspace_id: str, payload: SyllabusManualUpdate) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    sid = (ws.get("meta") or {}).get("syllabus_id") or ""
    if not sid:
        sid = get_db().create_syllabus(
            title=payload.syllabus_title or f"{ws['title']} Syllabus", subject=ws["subject"], status="done"
        )["id"]
    result = save_library_syllabus(sid, payload.syllabus_title, ws["subject"], payload.points, None, "done")
    bind_workspace(ws, sid)
    return result


async def _ocr_any_file(
    src_path: Path,
    ocr_dir: Path,
    profile: dict[str, Any],
    page_offset: int,
    job: JobRecord,
) -> tuple[str, dict[str, Any]]:
    return await run_ocr_with_profile(profile, src_path, ocr_dir, page_offset, _reporter(job))


# ---- Step B: Textbook Full-Book Digitization & TOC Slicing ----
@router.post("/workspaces/{workspace_id}/book/upload")
async def api_upload_book(
    workspace_id: str,
    file: UploadFile = File(...),
    page_offset: int = Form(0),
    ocr_profile_id: str = Form(""),
) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    profile = _resolve_ocr_profile(ocr_profile_id, get_textbook_settings())
    ws_dir = Path(ws["workspace_path"])
    raw_dest = ws_dir / "raw" / f"book_{Path(file.filename or 'textbook.pdf').name}"
    os.makedirs(raw_dest.parent, exist_ok=True)
    with raw_dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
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
    profile = _resolve_ocr_profile(payload.ocr_profile_id, get_textbook_settings())
    return _submit_book_ingest_job(ws, src, payload.page_offset, profile)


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
        job_manager.log(job, f"Digitizing textbook with {profile['name']}...", 0.01, "preparing")
        md_text, meta = await _ocr_any_file(src_path, ocr_dir, profile, page_offset=page_offset, job=job)
        (ws_dir / "parsed" / "book_full.md").write_text(md_text, encoding="utf-8")

        # Copy extracted images into ws_dir/ocr/images if located deeper
        if meta.get("images_dir"):
            img_src = Path(meta["images_dir"])
            img_dst = ws_dir / "ocr" / "images"
            if img_src.resolve() != img_dst.resolve() and img_src.is_dir():
                shutil.copytree(img_src, img_dst, dirs_exist_ok=True)

        # Extract initial TOC draft (PDF bookmarks first, else LLM)
        chapters: list[dict[str, Any]] = []
        if src_path.suffix.lower() == ".pdf":
            job_manager.log(job, "Checking PDF outline bookmarks for Table of Contents...", 0.94, "toc")
            chapters = extract_toc_from_pdf_bookmarks(src_path, page_offset=page_offset)

        toc_pid = str(cfg.get("toc_profile_id") or "").strip()
        if not chapters and toc_pid:
            job_manager.log(job, "Extracting Table of Contents via LLM...", 0.96, "toc")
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
    trigger_coarse_mapping: bool = True


@router.post("/workspaces/{workspace_id}/book/slice-toc")
async def api_confirm_and_slice_toc(
    workspace_id: str,
    payload: TocConfirmPayload,
) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    ws_dir = Path(ws["workspace_path"])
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

    mapping_job: dict[str, Any] | None = None
    cfg = get_textbook_settings()
    map_pid = str(cfg.get("mapping_profile_id") or cfg.get("toc_profile_id") or "").strip()
    if payload.trigger_coarse_mapping and map_pid and load_syllabus(ws_dir):
        async def _map_job(job: JobRecord) -> dict[str, Any]:
            job_manager.log(job, "Generating Stage-1 coarse TOC-to-Syllabus mapping skeleton...", 0.4)
            res = await generate_coarse_mapping(ws, profile_id=map_pid)
            return res["stats"]

        mapping_job = job_manager.submit(
            "coarse_mapping", ws["id"], f"Coarse Syllabus Mapping ({ws['title']})", _map_job
        ).to_dict()

    return {"chapters": sliced, "mapping_job": mapping_job}


# ---- Step C: On-demand Chapter Sub-agent Refinement ----
class RefineChaptersPayload(BaseModel):
    chapter_nos: list[str] = Field(..., min_length=1)
    preset_id: str = "pure_math_derivation"
    custom_feedback: str = ""
    auto_update_mapping: bool = True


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
    map_pid = str(cfg.get("mapping_profile_id") or ch_pid).strip()
    toc_map = {str(c["chapter_no"]): c for c in load_toc(ws_dir)}
    targets = [toc_map[cno] for cno in payload.chapter_nos if str(cno) in toc_map]
    if not targets:
        raise HTTPException(status_code=400, detail="None of the requested chapters exist in TOC.")

    concurrency = max(1, int(cfg.get("chapter_concurrency") or 3))

    async def _run(job: JobRecord) -> dict[str, Any]:
        sem = asyncio.Semaphore(concurrency)
        completed: list[dict[str, Any]] = []

        async def _one(ch_meta: dict[str, Any]) -> dict[str, Any]:
            async with sem:
                cno = str(ch_meta["chapter_no"])
                job_manager.log(job, f"Running sub-agent for Chapter {cno}: {ch_meta['title']}...")
                res = await run_chapter_refinement(
                    workspace=ws,
                    chapter_meta=ch_meta,
                    preset_id=payload.preset_id,
                    profile_id=ch_pid,
                    custom_feedback=payload.custom_feedback,
                )
                job_manager.log(
                    job,
                    f"Chapter {cno} refined (v{res['version']}, {res['kp_count']} KPs).",
                )
                return res

        results = await asyncio.gather(*(_one(t) for t in targets))
        completed.extend(results)

        if payload.auto_update_mapping and load_syllabus(ws_dir):
            for res in completed:
                cno = str(res["chapter_no"])
                job_manager.log(job, f"Incrementally updating Syllabus Mapping Outline for Chapter {cno}...", 0.85)
                await update_mapping_for_chapter(ws, chapter_no=cno, profile_id=map_pid)
        else:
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


# ---- Step D: Manual Mapping Refresh & Obsidian Sync ----
@router.post("/workspaces/{workspace_id}/mapping/rebuild")
async def api_rebuild_mapping(workspace_id: str) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    cfg = get_textbook_settings()
    map_pid = str(cfg.get("mapping_profile_id") or cfg.get("toc_profile_id") or "").strip()
    if not map_pid:
        raise HTTPException(
            status_code=400,
            detail="Please bind a 'Syllabus Mapping' LLM profile in Textbook Tool Settings first.",
        )

    async def _run(job: JobRecord) -> dict[str, Any]:
        ws_dir = Path(ws["workspace_path"])
        job_manager.log(job, "Running coarse TOC-to-Syllabus alignment...", 0.3)
        res = await generate_coarse_mapping(ws, profile_id=map_pid)
        state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
        done_chapters = [
            cno for cno, info in (state.get("chapters") or {}).items() if info.get("status") == "done"
        ]
        for cno in done_chapters:
            job_manager.log(job, f"Re-aligning refined Chapter {cno} KPs...", 0.7)
            res = await update_mapping_for_chapter(ws, chapter_no=cno, profile_id=map_pid)
        return res["stats"]

    job = job_manager.submit("mapping_rebuild", ws["id"], f"Rebuild Mapping Outline ({ws['title']})", _run)
    return job.to_dict()


@router.post("/workspaces/{workspace_id}/publish")
def api_publish_to_obsidian(workspace_id: str) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    return rebuild_manifest_and_publish(ws)
