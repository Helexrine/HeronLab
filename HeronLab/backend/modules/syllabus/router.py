"""Syllabus Library FastAPI routers (flat /api/modules/syllabus + legacy /api/modules/textbook/syllabi)."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile

from backend.core.db import get_db
from backend.core.jobs import JobRecord, job_manager
from backend.core.ocr_providers import run_ocr_with_profile
from backend.modules.syllabus.library import (
    bind_workspace,
    compute_cross_book_coverage,
    delete_library_syllabus,
    find_syllabus_title_conflict,
    load_library_syllabus,
    load_syllabus_artifacts,
    load_syllabus_markdown,
    migrate_all_legacy,
    normalize_syllabus_title,
    recover_raw_md_from_ocr,
    save_library_syllabus,
    syllabus_dir,
)
from backend.modules.syllabus.parser import (
    clean_and_extract_syllabus,
    extract_syllabus_points,
    extract_syllabus_toc,
    slice_syllabus_sections,
)
from backend.modules.syllabus.schemas import (
    SyllabusCreatePayload,
    SyllabusExtractPayload,
    SyllabusImportPayload,
    SyllabusLibraryUpdate,
    SyllabusLocalDigitizePayload,
    SyllabusSlicePayload,
)
from backend.modules.syllabus.settings import get_syllabus_settings, save_syllabus_settings

router = APIRouter(prefix="/api/modules/syllabus", tags=["syllabus"])
legacy_router = APIRouter(prefix="/api/modules/textbook", tags=["syllabus-legacy"])


def _reporter(job: JobRecord):
    def _report(msg: str, progress: float | None = None, stage: str | None = None) -> None:
        job_manager.log(job, msg, progress, stage)

    return _report


def _require_textbook_workspace(workspace_id: str) -> dict[str, Any]:
    ws = get_db().get_workspace(workspace_id)
    if not ws or ws["module_type"] != "textbook":
        raise HTTPException(status_code=404, detail="Textbook workspace not found")
    return ws


def _resolve_ocr_profile(ocr_profile_id: str, cfg: dict[str, Any]) -> dict[str, Any]:
    db = get_db()
    explicit = (ocr_profile_id or "").strip()
    if explicit:
        prof = db.get_ocr_profile(explicit)
        if not prof:
            raise HTTPException(status_code=400, detail=f"OCR model '{explicit}' not found.")
        return prof
    default_pid = str(cfg.get("default_ocr_profile_id") or "").strip()
    if default_pid:
        prof = db.get_ocr_profile(default_pid)
        if prof:
            return prof
    prof = db.get_default_ocr_profile()
    if not prof:
        raise HTTPException(
            status_code=400,
            detail="No OCR model configured. Add one in Settings \u2192 OCR Models first.",
        )
    return prof


def require_syllabus(syllabus_id: str) -> dict[str, Any]:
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
    cfg = get_syllabus_settings()
    extract_pid = str(cfg.get("extract_profile_id") or "").strip()
    if not extract_pid:
        get_db().delete_syllabus(row["id"])
        raise HTTPException(
            status_code=400,
            detail="Please bind an 'Extract & Parse' LLM profile in Syllabus Module Settings first.",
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
            found_title, points = await extract_syllabus_points(md_text, row["subject"], extract_pid)
            result = save_library_syllabus(
                sid, row["title"] or found_title, row["subject"], points, str(src_path), "done", db
            )
            if bind_ws:
                report("Binding syllabus to the textbook...", 0.98, "binding")
                bind_workspace(bind_ws, sid, db)
            return {
                "syllabus_id": sid,
                "point_count": len(result["points"]),
                "syllabus_title": result["syllabus_title"],
            }
        except Exception:
            get_db().update_syllabus(sid, status="failed")
            raise

    job = job_manager.submit(
        "syllabus_ingest", bind_ws["id"] if bind_ws else "", f"Digitize Syllabus ({src_path.name})", _run
    )
    return {"syllabus": get_db().get_syllabus(sid), "job": job.to_dict()}


def start_syllabus_from_path(
    src_path: Path,
    title: str,
    subject: str,
    ocr_profile_id: str,
    bind_workspace_id: str,
    row: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = get_syllabus_settings()
    ocr_profile = _resolve_ocr_profile(ocr_profile_id, cfg)
    bind_ws = _require_textbook_workspace(bind_workspace_id) if bind_workspace_id else None
    final_subject = (subject or (bind_ws["subject"] if bind_ws else "")).strip()
    if not final_subject:
        raise HTTPException(status_code=400, detail="Subject is required.")
    if row is None:
        row = get_db().create_syllabus(
            title=(title or src_path.stem).strip(), subject=final_subject, source_file=str(src_path)
        )
    return _submit_syllabus_job(row, src_path, ocr_profile, bind_ws)


def _submit_syllabus_digitize_job(
    row: dict[str, Any],
    src_path: Path,
    ocr_profile: dict[str, Any],
    page_offset: int,
) -> dict[str, Any]:
    sid = row["id"]
    cfg = get_syllabus_settings()
    extract_pid = str(cfg.get("extract_profile_id") or "").strip()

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
                src_path=src_path, raw_md=md_text, profile_id=extract_pid, page_offset=page_offset
            )
            (sdir / "toc.json").write_text(
                json.dumps({"sections": sections}, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (sdir / "toc_raw.md").write_text(toc_md, encoding="utf-8")

            db.update_syllabus(sid, source_file=str(src_path), status="ocr_done")
            return {"syllabus_id": sid, "page_count": meta.get("page_count", 0), "toc_sections": len(sections)}
        except Exception:
            get_db().update_syllabus(sid, status="failed")
            raise

    job = job_manager.submit("syllabus_digitize", sid, f"Digitize Syllabus ({src_path.name})", _run)
    return {"syllabus": get_db().get_syllabus(sid), "job": job.to_dict()}


# ---- Static routes MUST precede /{syllabus_id} ----
@router.get("/settings")
def api_get_syllabus_settings() -> dict[str, Any]:
    return get_syllabus_settings()


@router.put("/settings")
def api_update_syllabus_settings(payload: dict[str, Any]) -> dict[str, Any]:
    return save_syllabus_settings(payload)


@router.post("/upload")
async def api_upload_syllabus_to_library(
    file: UploadFile = File(...),
    title: str = Form(""),
    subject: str = Form(""),
    ocr_profile_id: str = Form(""),
    bind_workspace_id: str = Form(""),
) -> dict[str, Any]:
    cfg = get_syllabus_settings()
    _resolve_ocr_profile(ocr_profile_id, cfg)  # fail fast before touching disk
    bind_ws = _require_textbook_workspace(bind_workspace_id) if bind_workspace_id else None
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
    return start_syllabus_from_path(raw_dest, title, final_subject, ocr_profile_id, bind_workspace_id, row=row)


@router.post("/import-local")
async def api_import_local_syllabus_to_library(payload: SyllabusImportPayload) -> dict[str, Any]:
    src = Path(payload.file_path.strip().strip('"'))
    if not src.exists():
        raise HTTPException(status_code=400, detail=f"File not found: {src}")
    return start_syllabus_from_path(
        src, payload.title, payload.subject, payload.ocr_profile_id, payload.bind_workspace_id
    )


@router.get("")
def api_list_syllabi() -> list[dict[str, Any]]:
    migrate_all_legacy()
    return [_syllabus_summary(r) for r in get_db().list_syllabi()]


@router.post("")
def api_create_syllabus(payload: SyllabusCreatePayload) -> dict[str, Any]:
    title = payload.title.strip()
    _ensure_unique_syllabus_title(title)
    row = get_db().create_syllabus(
        title=title,
        subject=(payload.subject or "").strip() or "General",
        status="pending",
    )
    return {**_syllabus_summary(row), "points": [], **load_syllabus_artifacts(row["id"])}


# ---- Dynamic /{syllabus_id} routes ----
@router.get("/{syllabus_id}")
def api_get_syllabus(syllabus_id: str) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    library = load_library_syllabus(syllabus_id) or {"points": []}
    return {**_syllabus_summary(row), "points": library.get("points") or [], **load_syllabus_artifacts(syllabus_id)}


@router.put("/{syllabus_id}")
def api_update_syllabus(syllabus_id: str, payload: SyllabusLibraryUpdate) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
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


@router.delete("/{syllabus_id}")
def api_delete_syllabus(syllabus_id: str) -> dict[str, Any]:
    require_syllabus(syllabus_id)
    try:
        result = delete_library_syllabus(syllabus_id)
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to archive or delete syllabus directory: {exc}"
        ) from exc
    return {"deleted": bool(result.get("deleted", True)), "archived_to": result.get("archived_to", "")}


@router.post("/{syllabus_id}/digitize-upload")
async def api_digitize_syllabus_upload(
    syllabus_id: str,
    file: UploadFile = File(...),
    page_offset: int = Form(0),
    ocr_profile_id: str = Form(""),
) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    ocr_profile = _resolve_ocr_profile(ocr_profile_id, get_syllabus_settings())
    fname = Path(file.filename or "syllabus.pdf").name
    raw_dest = syllabus_dir(syllabus_id) / "raw" / fname
    os.makedirs(raw_dest.parent, exist_ok=True)
    with raw_dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    get_db().update_syllabus(syllabus_id, source_file=str(raw_dest))
    return _submit_syllabus_digitize_job(row, raw_dest, ocr_profile, page_offset)


@router.post("/{syllabus_id}/digitize-local")
async def api_digitize_syllabus_local(
    syllabus_id: str, payload: SyllabusLocalDigitizePayload
) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    src = Path(payload.file_path.strip().strip('"'))
    if not src.exists():
        raise HTTPException(status_code=400, detail=f"File not found: {src}")
    ocr_profile = _resolve_ocr_profile(payload.ocr_profile_id, get_syllabus_settings())
    get_db().update_syllabus(syllabus_id, source_file=str(src))
    return _submit_syllabus_digitize_job(row, src, ocr_profile, payload.page_offset)


@router.post("/{syllabus_id}/slice")
def api_slice_syllabus(syllabus_id: str, payload: SyllabusSlicePayload) -> dict[str, Any]:
    require_syllabus(syllabus_id)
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


@router.post("/{syllabus_id}/extract")
async def api_extract_syllabus(syllabus_id: str, payload: SyllabusExtractPayload) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    sdir = syllabus_dir(syllabus_id)
    raw_path = sdir / "raw.md"
    raw_text = raw_path.read_text(encoding="utf-8") if raw_path.exists() else ""
    if not raw_text.strip():
        raw_text = recover_raw_md_from_ocr(sdir)
    if not raw_text.strip():
        raise HTTPException(status_code=400, detail="raw.md not found or empty. Digitize the syllabus first.")
    cfg = get_syllabus_settings()
    llm_pid = (payload.llm_profile_id or str(cfg.get("extract_profile_id") or "")).strip()
    if not llm_pid:
        raise HTTPException(
            status_code=400,
            detail="Please select an LLM profile or bind an 'Extract & Parse' model in Syllabus Module Settings.",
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
            return {
                "syllabus_id": syllabus_id,
                "point_count": len(result["points"]),
                "syllabus_title": result["syllabus_title"],
            }
        except Exception:
            get_db().update_syllabus(syllabus_id, status="failed")
            raise

    job = job_manager.submit("syllabus_extract", syllabus_id, f"Extract & Clean Syllabus ({row['title']})", _run)
    return job.to_dict()


@router.get("/{syllabus_id}/markdown")
def api_get_syllabus_markdown(syllabus_id: str, kind: str = "points") -> dict[str, Any]:
    require_syllabus(syllabus_id)
    md = load_syllabus_markdown(syllabus_id, kind=kind)
    return {"kind": kind, "exists": bool(md), "markdown": md}


@router.get("/{syllabus_id}/coverage")
def api_syllabus_coverage(syllabus_id: str) -> dict[str, Any]:
    require_syllabus(syllabus_id)
    return compute_cross_book_coverage(syllabus_id)


# ---- Legacy /api/modules/textbook/syllabi* compatibility aliases ----
legacy_router.add_api_route("/syllabi", api_list_syllabi, methods=["GET"])
legacy_router.add_api_route("/syllabi/upload", api_upload_syllabus_to_library, methods=["POST"])
legacy_router.add_api_route("/syllabi/import-local", api_import_local_syllabus_to_library, methods=["POST"])
legacy_router.add_api_route("/syllabi", api_create_syllabus, methods=["POST"])
legacy_router.add_api_route("/syllabi/{syllabus_id}/digitize-upload", api_digitize_syllabus_upload, methods=["POST"])
legacy_router.add_api_route("/syllabi/{syllabus_id}/digitize-local", api_digitize_syllabus_local, methods=["POST"])
legacy_router.add_api_route("/syllabi/{syllabus_id}/slice", api_slice_syllabus, methods=["POST"])
legacy_router.add_api_route("/syllabi/{syllabus_id}/extract", api_extract_syllabus, methods=["POST"])
legacy_router.add_api_route("/syllabi/{syllabus_id}/markdown", api_get_syllabus_markdown, methods=["GET"])
legacy_router.add_api_route("/syllabi/{syllabus_id}", api_get_syllabus, methods=["GET"])
legacy_router.add_api_route("/syllabi/{syllabus_id}", api_update_syllabus, methods=["PUT"])
legacy_router.add_api_route("/syllabi/{syllabus_id}", api_delete_syllabus, methods=["DELETE"])
legacy_router.add_api_route("/syllabi/{syllabus_id}/coverage", api_syllabus_coverage, methods=["GET"])
