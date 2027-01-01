"""Syllabus Library FastAPI router (/api/modules/syllabus)."""
from __future__ import annotations

import base64
import json
import os
import shutil
from pathlib import Path
from contextlib import contextmanager
from typing import Any, Iterator

from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile

from backend.core import legacy_links, mapping_store
from backend.core.db import get_db
from backend.core.jobs import JobRecord, job_manager
from backend.core.ocr_providers import run_ocr_with_profile
from backend.modules.syllabus import review as mapping_reviews
from backend.modules.syllabus import store
from backend.modules.syllabus.library import (
    bind_workspace,
    compute_cross_book_coverage,
    delete_library_syllabus,
    delete_or_migrate_syllabus_point,
    find_syllabus_dir,
    find_syllabus_title_conflict,
    get_syllabus_point_references,
    load_library_syllabus,
    load_syllabus_artifacts,
    load_syllabus_markdown,
    migrate_all_legacy,
    normalize_syllabus_title,
    recover_raw_md_from_ocr,
    save_library_syllabus,
    syllabus_dir,
    sync_syllabus_json_v2,
    validate_syllabus_route,
)
from backend.modules.syllabus.parser import (
    clean_and_extract_syllabus,
    extract_syllabus_points,
    extract_syllabus_toc,
    slice_syllabus_sections,
)
from backend.modules.syllabus.schemas import (
    SyllabusAnalyzePartsPayload,
    SyllabusCreatePayload,
    SyllabusExtractPartPayload,
    SyllabusExtractPayload,
    SyllabusHomeChangePayload,
    SyllabusReviewPayload,
    SyllabusImportPayload,
    SyllabusLibraryUpdate,
    SyllabusLocalDigitizePayload,
    SyllabusMappingRunPayload,
    SyllabusMappingStatusUpdatePayload,
    SyllabusPartsSavePayload,
    SyllabusPointDeletePayload,
    SyllabusPublishOutlinePayload,
    SyllabusRecomputeStalePayload,
    SyllabusRoutePayload,
    SyllabusSlicePayload,
)
from backend.modules.syllabus.settings import (
    get_syllabus_settings,
    resolve_mapping_profile_id,
    save_syllabus_settings,
)

router = APIRouter(prefix="/api/modules/syllabus", tags=["syllabus"])


def _require_book_workspace(workspace_id: str) -> dict[str, Any]:
    ws = legacy_links.former_workspace(get_db(), workspace_id)
    if not ws:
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
    row = store.get_syllabus(get_db(), syllabus_id)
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
    books = store.list_workspaces_by_syllabus(get_db(), row["id"])
    return {**row, "books": [{"id": b["id"], "title": b["title"], "slug": b["slug"]} for b in books]}


def _syllabus_meta(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "exam_board": str(row.get("exam_board") or ""),
        "spec_code": str(row.get("spec_code") or ""),
        "spec_version": str(row.get("spec_version") or ""),
        "route_rules": row.get("route_rules") if isinstance(row.get("route_rules"), dict) else {},
        "schema_version": int(row.get("schema_version") or 1),
    }


def _read_raw_md_or_400(sdir: Path) -> str:
    raw_path = sdir / "raw.md"
    raw_md = raw_path.read_text(encoding="utf-8") if raw_path.exists() else ""
    if not raw_md.strip():
        raw_md = recover_raw_md_from_ocr(sdir)
    if not raw_md.strip():
        raise HTTPException(
            status_code=400, detail="raw.md not found or empty. Digitize the syllabus first."
        )
    return raw_md


def _resolve_llm_profile_or_400(llm_profile_id: str) -> dict[str, Any]:
    cfg = get_syllabus_settings()
    llm_pid = (llm_profile_id or str(cfg.get("extract_profile_id") or "")).strip()
    if not llm_pid:
        raise HTTPException(
            status_code=400,
            detail="Please select an LLM profile or bind an 'Extract & Parse' model in Syllabus Module Settings.",
        )
    profile = get_db().get_llm_profile(llm_pid)
    if not profile:
        raise HTTPException(status_code=400, detail=f"LLM profile '{llm_pid}' not found.")
    return profile


def _part_markdown_cache_dir(sdir: Path) -> Path:
    return sdir / "parts"


def _save_part_markdown_cache(
    sdir: Path, part_id: str, cleaned_markdown: str, appendix_markdown: str
) -> None:
    cache_dir = _part_markdown_cache_dir(sdir)
    os.makedirs(cache_dir, exist_ok=True)
    payload = {
        "cleaned_markdown": str(cleaned_markdown or ""),
        "appendix_markdown": str(appendix_markdown or ""),
    }
    (cache_dir / f"{part_id}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _load_all_part_markdowns(sdir: Path) -> dict[str, dict[str, str]]:
    cache_dir = _part_markdown_cache_dir(sdir)
    if not cache_dir.is_dir():
        return {}
    out: dict[str, dict[str, str]] = {}
    for p in sorted(cache_dir.glob("*.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            out[p.stem] = {
                "cleaned_markdown": str(data.get("cleaned_markdown") or ""),
                "appendix_markdown": str(data.get("appendix_markdown") or ""),
            }
    return out


def _render_and_sync_v2(syllabus_id: str, sdir: Path, db: Any) -> dict[str, Any]:
    import backend.modules.syllabus.parser as parser_mod

    row = store.get_syllabus(db, syllabus_id) or {}
    parts = store.list_syllabus_parts(db, syllabus_id)
    points = store.list_syllabus_library_points(db, syllabus_id)
    part_markdowns = _load_all_part_markdowns(sdir)
    rendered = parser_mod.render_syllabus_v2_markdown(
        row, parts, points, part_markdowns=part_markdowns
    )
    (sdir / "Syllabus_Points.md").write_text(rendered, encoding="utf-8")
    return sync_syllabus_json_v2(syllabus_id, db)


def _map_requires_part_codes(
    parts: list[dict[str, Any]], raw_by_code: dict[str, dict[str, Any]]
) -> list[dict[str, Any]]:
    code_to_id = {
        str(p.get("part_code") or "").strip(): str(p["id"])
        for p in parts
        if str(p.get("part_code") or "").strip()
    }
    paper_to_ids: dict[str, list[str]] = {}
    for p in parts:
        for pc in p.get("paper_codes") or []:
            spc = str(pc or "").strip()
            if spc:
                paper_to_ids.setdefault(spc, []).append(str(p["id"]))

    updated: list[dict[str, Any]] = []
    for saved in parts:
        pcode = str(saved.get("part_code") or "").strip()
        raw = raw_by_code.get(pcode) or {}
        req_ids: list[str] = []
        seen: set[str] = set()
        for existing_id in raw.get("requires_part_ids") or saved.get("requires_part_ids") or []:
            seid = str(existing_id or "").strip()
            if seid and seid != saved["id"] and seid not in seen:
                seen.add(seid)
                req_ids.append(seid)
        for req_code in raw.get("requires_part_codes") or []:
            src = str(req_code or "").strip()
            if not src:
                continue
            target_id = code_to_id.get(src)
            if not target_id:
                matches = paper_to_ids.get(src) or []
                if len(matches) == 1:
                    target_id = matches[0]
            if target_id and target_id != saved["id"] and target_id not in seen:
                seen.add(target_id)
                req_ids.append(target_id)
        updated.append({**saved, "requires_part_ids": req_ids})
    return updated


def _submit_syllabus_job(
    row: dict[str, Any],
    src_path: Path,
    ocr_profile: dict[str, Any],
    bind_ws: dict[str, Any] | None,
) -> dict[str, Any]:
    cfg = get_syllabus_settings()
    extract_pid = str(cfg.get("extract_profile_id") or "").strip()
    if not extract_pid:
        store.delete_syllabus(get_db(), row["id"])
        raise HTTPException(
            status_code=400,
            detail="Please bind an 'Extract & Parse' LLM profile in Syllabus Module Settings first.",
        )
    sid = row["id"]

    async def _run(job: JobRecord) -> dict[str, Any]:
        report = job_manager.reporter(job)
        db = get_db()
        try:
            sdir = syllabus_dir(sid, db)
            report(f"Digitizing syllabus with {ocr_profile['name']}...", None, "preparing", indeterminate=True)
            md_text, _meta = await run_ocr_with_profile(ocr_profile, src_path, sdir / "ocr", 0, report)
            (sdir / "raw.md").write_text(md_text, encoding="utf-8")

            report("Extracting structured syllabus points via LLM...", None, "parsing_syllabus", indeterminate=True)
            found_title, points = await extract_syllabus_points(md_text, row["subject"], extract_pid)
            result = save_library_syllabus(
                sid, row["title"] or found_title, row["subject"], points, str(src_path), "done", db
            )
            if bind_ws:
                report("Binding syllabus to the textbook...", None, "binding", indeterminate=True)
                bind_workspace(bind_ws, sid, db)
            return {
                "syllabus_id": sid,
                "point_count": len(result["points"]),
                "syllabus_title": result["syllabus_title"],
            }
        except Exception:
            store.update_syllabus(get_db(), sid, status="failed")
            raise

    job = job_manager.submit(
        "syllabus_ingest", bind_ws["id"] if bind_ws else "", f"Digitize Syllabus ({src_path.name})", _run
    )
    return {"syllabus": store.get_syllabus(get_db(), sid), "job": job.to_dict()}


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
    bind_ws = _require_book_workspace(bind_workspace_id) if bind_workspace_id else None
    final_subject = (subject or (bind_ws["subject"] if bind_ws else "")).strip()
    if not final_subject:
        raise HTTPException(status_code=400, detail="Subject is required.")
    if row is None:
        row = store.create_syllabus(
            get_db(),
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
        report = job_manager.reporter(job)
        db = get_db()
        try:
            sdir = syllabus_dir(sid, db)
            report(f"Digitizing syllabus with {ocr_profile['name']}...", None, "preparing", indeterminate=True)
            md_text, meta = await run_ocr_with_profile(ocr_profile, src_path, sdir / "ocr", page_offset, report)
            (sdir / "raw.md").write_text(md_text, encoding="utf-8")

            report("Extracting syllabus TOC & identifying exam-content sections...", None, "toc", indeterminate=True)
            sections, toc_md = await extract_syllabus_toc(
                src_path=src_path, raw_md=md_text, profile_id=extract_pid, page_offset=page_offset
            )
            (sdir / "toc.json").write_text(
                json.dumps({"sections": sections}, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            (sdir / "toc_raw.md").write_text(toc_md, encoding="utf-8")

            store.update_syllabus(db, sid, source_file=str(src_path), status="ocr_done")
            return {"syllabus_id": sid, "page_count": meta.get("page_count", 0), "toc_sections": len(sections)}
        except Exception:
            store.update_syllabus(get_db(), sid, status="failed")
            raise

    job = job_manager.submit("syllabus_digitize", sid, f"Digitize Syllabus ({src_path.name})", _run)
    return {"syllabus": store.get_syllabus(get_db(), sid), "job": job.to_dict()}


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
    bind_ws = _require_book_workspace(bind_workspace_id) if bind_workspace_id else None
    final_subject = (subject or (bind_ws["subject"] if bind_ws else "")).strip()
    if not final_subject:
        raise HTTPException(status_code=400, detail="Subject is required.")
    fname = Path(file.filename or "syllabus.pdf").name
    row = store.create_syllabus(get_db(), title=(title or Path(fname).stem).strip(), subject=final_subject)
    raw_dest = syllabus_dir(row["id"]) / "raw" / fname
    os.makedirs(raw_dest.parent, exist_ok=True)
    with raw_dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    store.update_syllabus(get_db(), row["id"], source_file=str(raw_dest))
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
    return [_syllabus_summary(r) for r in store.list_syllabi(get_db())]


@router.post("")
def api_create_syllabus(payload: SyllabusCreatePayload) -> dict[str, Any]:
    title = payload.title.strip()
    _ensure_unique_syllabus_title(title)
    row = store.create_syllabus(
        get_db(),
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
    return {
        **_syllabus_summary(row),
        "schema_version": library.get("schema_version", row.get("schema_version", 1)),
        "exam_board": library.get("exam_board", row.get("exam_board", "")),
        "spec_code": library.get("spec_code", row.get("spec_code", "")),
        "spec_version": library.get("spec_version", row.get("spec_version", "")),
        "route_rules": library.get("route_rules", row.get("route_rules", {})),
        "parts": library.get("parts") or [],
        "routes": library.get("routes") or [],
        "active_route": library.get("active_route"),
        "active_route_id": library.get("active_route_id", ""),
        "route_validation": library.get("route_validation"),
        "points": library.get("points") or [],
        **load_syllabus_artifacts(syllabus_id),
    }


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
    store.update_syllabus(get_db(), syllabus_id, source_file=str(raw_dest))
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
    store.update_syllabus(get_db(), syllabus_id, source_file=str(src))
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
    store.update_syllabus(get_db(), syllabus_id, status="sliced")
    return {"sections": sliced, "exam_section_count": sum(1 for s in sliced if s.get("is_exam_content"))}


@router.post("/{syllabus_id}/analyze-parts")
async def api_analyze_syllabus_parts(
    syllabus_id: str, payload: SyllabusAnalyzePartsPayload
) -> dict[str, Any]:
    import backend.modules.syllabus.parser as parser_mod

    row = require_syllabus(syllabus_id)
    db = get_db()
    sdir = syllabus_dir(syllabus_id, db)
    raw_md = _read_raw_md_or_400(sdir)

    llm_profile: dict[str, Any] | None = None
    if payload.use_llm:
        cfg = get_syllabus_settings()
        llm_pid = (payload.llm_profile_id or str(cfg.get("extract_profile_id") or "")).strip()
        if llm_pid:
            prof = db.get_llm_profile(llm_pid)
            if not prof:
                raise HTTPException(status_code=400, detail=f"LLM profile '{llm_pid}' not found.")
            llm_profile = prof

    src_str = str(row.get("source_file") or "").strip()
    pdf_path = Path(src_str) if src_str and Path(src_str).is_file() else None
    analysis = await parser_mod.analyze_syllabus_parts(
        raw_md,
        pdf_path=pdf_path,
        llm_profile=llm_profile,
        use_llm=payload.use_llm,
    )

    existing_by_code = {
        str(p.get("part_code") or "").strip(): str(p["id"])
        for p in store.list_syllabus_parts(db, syllabus_id)
        if str(p.get("part_code") or "").strip()
    }
    raw_parts = list(analysis.get("parts") or [])
    initial_parts: list[dict[str, Any]] = []
    for idx, rp in enumerate(raw_parts):
        pcode = str(rp.get("part_code") or "").strip()
        pid = str(rp.get("id") or existing_by_code.get(pcode) or "").strip()
        initial_parts.append(
            {
                "id": pid,
                "part_code": pcode,
                "title": str(rp.get("title") or pcode).strip(),
                "paper_codes": list(rp.get("paper_codes") or []),
                "requirement": str(rp.get("requirement") or "compulsory"),
                "option_group": str(rp.get("option_group") or ""),
                "requires_part_ids": list(rp.get("requires_part_ids") or []),
                "page_ranges": list(rp.get("page_ranges") or []),
                "sort_order": int(rp["sort_order"]) if rp.get("sort_order") is not None else idx,
            }
        )

    saved_parts = store.replace_syllabus_parts(db, syllabus_id, initial_parts)
    if saved_parts and raw_parts:
        raw_by_code = {
            str(rp.get("part_code") or "").strip(): rp
            for rp in raw_parts
            if str(rp.get("part_code") or "").strip()
        }
        mapped_parts = _map_requires_part_codes(saved_parts, raw_by_code)
        saved_parts = store.replace_syllabus_parts(db, syllabus_id, mapped_parts)

    updated_row = store.update_syllabus_meta(
        db,
        syllabus_id,
        exam_board=str(analysis.get("exam_board") or row.get("exam_board") or ""),
        spec_code=str(analysis.get("spec_code") or row.get("spec_code") or ""),
        spec_version=str(analysis.get("spec_version") or row.get("spec_version") or ""),
        route_rules=(
            analysis.get("route_rules")
            if isinstance(analysis.get("route_rules"), dict)
            else (row.get("route_rules") or {})
        ),
        schema_version=2,
    ) or row

    if saved_parts and not store.list_syllabus_routes(db, syllabus_id):
        optional_parts = [p for p in saved_parts if p.get("requirement") == "optional"]
        if optional_parts:
            default_part_ids = [
                str(p["id"])
                for p in saved_parts
                if p.get("requirement") in ("compulsory", "optional")
            ]
        else:
            default_part_ids = [
                str(p["id"])
                for p in saved_parts
                if p.get("requirement") != "shared_meta"
            ] or [str(p["id"]) for p in saved_parts]
        store.upsert_syllabus_route(
            db,
            syllabus_id,
            name="Default",
            part_ids=default_part_ids,
            is_active=True,
        )

    sync_syllabus_json_v2(syllabus_id, db)

    preview_by_code = {
        str(rp.get("part_code") or "").strip(): str(rp.get("preview_text") or "")
        for rp in raw_parts
    }
    parts_response = [
        {**p, "preview_text": preview_by_code.get(str(p.get("part_code") or "").strip(), "")}
        for p in saved_parts
    ]
    return {
        "syllabus_id": syllabus_id,
        "meta": _syllabus_meta(updated_row),
        "parts": parts_response,
        "routes": store.list_syllabus_routes(db, syllabus_id),
        "excluded_sections": list(analysis.get("excluded_sections") or []),
        "warnings": list(analysis.get("warnings") or []),
    }


@router.get("/{syllabus_id}/parts")
def api_get_syllabus_parts(syllabus_id: str) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    parts = store.list_syllabus_parts(get_db(), syllabus_id)
    return {
        "syllabus_id": syllabus_id,
        "meta": _syllabus_meta(row),
        "parts": parts,
    }


@router.put("/{syllabus_id}/parts")
def api_save_syllabus_parts(
    syllabus_id: str, payload: SyllabusPartsSavePayload
) -> dict[str, Any]:
    require_syllabus(syllabus_id)
    db = get_db()
    updated_row = store.update_syllabus_meta(
        db,
        syllabus_id,
        exam_board=payload.exam_board,
        spec_code=payload.spec_code,
        spec_version=payload.spec_version,
        route_rules=payload.route_rules,
        schema_version=2,
    ) or require_syllabus(syllabus_id)
    part_dicts = [p.model_dump() for p in payload.parts]
    saved_parts = store.replace_syllabus_parts(db, syllabus_id, part_dicts)
    sync_syllabus_json_v2(syllabus_id, db)
    return {
        "syllabus_id": syllabus_id,
        "meta": _syllabus_meta(updated_row),
        "parts": saved_parts,
    }


@router.post("/{syllabus_id}/parts/{part_id}/extract")
async def api_extract_syllabus_part(
    syllabus_id: str, part_id: str, payload: SyllabusExtractPartPayload
) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    db = get_db()
    part = store.get_syllabus_part(db, part_id)
    if not part or str(part.get("syllabus_id") or "") != syllabus_id:
        raise HTTPException(status_code=404, detail="Syllabus part not found")
    sdir = syllabus_dir(syllabus_id, db)
    raw_text = _read_raw_md_or_400(sdir)
    llm_profile = _resolve_llm_profile_or_400(payload.llm_profile_id)

    async def _run(job: JobRecord) -> dict[str, Any]:
        import backend.modules.syllabus.parser as parser_mod

        report = job_manager.reporter(job)
        job_db = get_db()
        store.update_syllabus_part_status(job_db, part_id, "running")
        try:
            current_part = store.get_syllabus_part(job_db, part_id) or part
            report(
                f"Extracting part {current_part['part_code']} ({current_part['title']})...",
                None,
                "extracting_part",
                indeterminate=True,
            )
            result = await parser_mod.extract_part_points(
                raw_text, current_part, llm_profile, on_progress=report
            )
            pts = list(result.get("points") or [])
            warnings = [str(w) for w in (result.get("warnings") or [])]
            saved_pts = store.replace_part_library_points(job_db, syllabus_id, part_id, pts)
            _save_part_markdown_cache(
                sdir,
                part_id,
                str(result.get("cleaned_markdown") or ""),
                str(result.get("appendix_markdown") or ""),
            )
            updated_part = store.update_syllabus_part_status(job_db, part_id, "done", warnings)
            report("Rendering Syllabus_Points.md & syncing syllabus.json...", None, "rendering", indeterminate=True)
            _render_and_sync_v2(syllabus_id, sdir, job_db)
            return {
                "syllabus_id": syllabus_id,
                "part_id": part_id,
                "part_code": current_part.get("part_code", ""),
                "point_count": len(saved_pts),
                "warnings": warnings,
                "part": updated_part,
            }
        except Exception as exc:
            store.update_syllabus_part_status(job_db, part_id, "failed", [str(exc)])
            raise

    job = job_manager.submit(
        "syllabus_extract_part",
        syllabus_id,
        f"Extract Part {part['part_code']} ({row['title']})",
        _run,
    )
    return job.to_dict()


@router.post("/{syllabus_id}/extract")
async def api_extract_syllabus(syllabus_id: str, payload: SyllabusExtractPayload) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    db = get_db()
    sdir = syllabus_dir(syllabus_id, db)
    raw_text = _read_raw_md_or_400(sdir)
    parts = store.list_syllabus_parts(db, syllabus_id)

    if parts:
        llm_profile = _resolve_llm_profile_or_400(payload.llm_profile_id)

        async def _run_v2(job: JobRecord) -> dict[str, Any]:
            import backend.modules.syllabus.parser as parser_mod

            report = job_manager.reporter(job)
            job_db = get_db()
            try:
                cur_parts = store.list_syllabus_parts(job_db, syllabus_id)
                targets = [
                    p for p in cur_parts if p.get("requirement") != "shared_meta" or p.get("page_ranges")
                ]
                all_warnings: list[str] = []
                total_targets = len(targets)

                def _part_msg_report(
                    msg: str,
                    _progress: float | None = None,
                    stage: str | None = None,
                    **_kw: Any,
                ) -> None:
                    job_manager.log(job, msg, stage=stage or "extracting_part")

                for idx, part in enumerate(targets):
                    if job.cancel_event.is_set():
                        import asyncio as _asyncio

                        raise _asyncio.CancelledError()
                    pid = str(part["id"])
                    report(
                        f"Extracting part {idx + 1}/{total_targets}: {part['part_code']} ({part['title']})...",
                        None,
                        "extracting_part",
                        indeterminate=False,
                        current=idx,
                        total=total_targets,
                        unit="parts",
                    )
                    store.update_syllabus_part_status(job_db, pid, "running")
                    try:
                        res = await parser_mod.extract_part_points(
                            raw_text, part, llm_profile, on_progress=_part_msg_report
                        )
                        pts = list(res.get("points") or [])
                        warnings = [str(w) for w in (res.get("warnings") or [])]
                        all_warnings.extend(warnings)
                        store.replace_part_library_points(job_db, syllabus_id, pid, pts)
                        _save_part_markdown_cache(
                            sdir,
                            pid,
                            str(res.get("cleaned_markdown") or ""),
                            str(res.get("appendix_markdown") or ""),
                        )
                        store.update_syllabus_part_status(job_db, pid, "done", warnings)
                        report(
                            f"Completed part {idx + 1}/{total_targets}: {part['part_code']}.",
                            None,
                            "extracting_part",
                            indeterminate=False,
                            current=idx + 1,
                            total=total_targets,
                            unit="parts",
                        )
                    except Exception as exc:
                        store.update_syllabus_part_status(job_db, pid, "failed", [str(exc)])
                        raise

                report("Rendering Syllabus_Points.md & syncing syllabus.json...", None, "rendering", indeterminate=True)
                _render_and_sync_v2(syllabus_id, sdir, job_db)
                all_points = store.list_syllabus_library_points(job_db, syllabus_id)
                store.update_syllabus(job_db, syllabus_id, status="ready", point_count=len(all_points))
                return {
                    "syllabus_id": syllabus_id,
                    "part_count": len(targets),
                    "point_count": len(all_points),
                    "warnings": all_warnings,
                    "syllabus_title": row["title"],
                }
            except Exception:
                store.update_syllabus(job_db, syllabus_id, status="failed")
                raise

        job = job_manager.submit(
            "syllabus_extract", syllabus_id, f"Extract Syllabus Parts ({row['title']})", _run_v2
        )
        return job.to_dict()

    cfg = get_syllabus_settings()
    llm_pid = (payload.llm_profile_id or str(cfg.get("extract_profile_id") or "")).strip()
    if not llm_pid:
        raise HTTPException(
            status_code=400,
            detail="Please select an LLM profile or bind an 'Extract & Parse' model in Syllabus Module Settings.",
        )

    async def _run(job: JobRecord) -> dict[str, Any]:
        report = job_manager.reporter(job)
        db = get_db()
        try:
            final_title, points, _readable = await clean_and_extract_syllabus(
                sdir=sdir,
                subject=row["subject"],
                syllabus_title=row["title"],
                profile_id=llm_pid,
                report=report,
            )
            report("Saving structured points & syncing bound books...", None, "binding", indeterminate=True)
            result = save_library_syllabus(
                syllabus_id, row["title"] or final_title, row["subject"], points, None, "done", db
            )
            return {
                "syllabus_id": syllabus_id,
                "point_count": len(result["points"]),
                "syllabus_title": result["syllabus_title"],
            }
        except Exception:
            store.update_syllabus(get_db(), syllabus_id, status="failed")
            raise

    job = job_manager.submit("syllabus_extract", syllabus_id, f"Extract & Clean Syllabus ({row['title']})", _run)
    return job.to_dict()


@router.get("/{syllabus_id}/routes")
def api_list_syllabus_routes(syllabus_id: str) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    db = get_db()
    parts = store.list_syllabus_parts(db, syllabus_id)
    routes = store.list_syllabus_routes(db, syllabus_id)
    active_route = next((r for r in routes if r.get("is_active")), None)
    enriched = [
        {**r, "validation": validate_syllabus_route(row, parts, r.get("part_ids") or [])}
        for r in routes
    ]
    return {
        "syllabus_id": syllabus_id,
        "active_route_id": str(active_route["id"]) if active_route else "",
        "routes": enriched,
    }


@router.post("/{syllabus_id}/routes")
def api_create_syllabus_route(
    syllabus_id: str, payload: SyllabusRoutePayload
) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    db = get_db()
    route = store.upsert_syllabus_route(
        db,
        syllabus_id,
        name=payload.name,
        part_ids=payload.part_ids,
        is_active=payload.is_active,
    )
    parts = store.list_syllabus_parts(db, syllabus_id)
    if parts or int(row.get("schema_version") or 1) >= 2:
        sync_syllabus_json_v2(syllabus_id, db)
    validation = validate_syllabus_route(row, parts, route.get("part_ids") or [])
    return {"route": route, "validation": validation}


@router.put("/{syllabus_id}/routes/{route_id}")
def api_update_syllabus_route(
    syllabus_id: str, route_id: str, payload: SyllabusRoutePayload
) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    db = get_db()
    existing = store.get_syllabus_route(db, route_id)
    if not existing or str(existing.get("syllabus_id") or "") != syllabus_id:
        raise HTTPException(status_code=404, detail="Syllabus route not found")
    route = store.upsert_syllabus_route(
        db,
        syllabus_id,
        route_id=route_id,
        name=payload.name,
        part_ids=payload.part_ids,
        is_active=payload.is_active,
    )
    parts = store.list_syllabus_parts(db, syllabus_id)
    if parts or int(row.get("schema_version") or 1) >= 2:
        sync_syllabus_json_v2(syllabus_id, db)
    validation = validate_syllabus_route(row, parts, route.get("part_ids") or [])
    return {"route": route, "validation": validation}


@router.delete("/{syllabus_id}/routes/{route_id}")
def api_delete_syllabus_route(syllabus_id: str, route_id: str) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    db = get_db()
    deleted = store.delete_syllabus_route(db, syllabus_id, route_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Syllabus route not found")
    if store.list_syllabus_parts(db, syllabus_id) or int(row.get("schema_version") or 1) >= 2:
        sync_syllabus_json_v2(syllabus_id, db)
    return {"deleted": True, "route_id": route_id}


@router.post("/{syllabus_id}/routes/{route_id}/activate")
def api_activate_syllabus_route(syllabus_id: str, route_id: str) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    db = get_db()
    route = store.set_active_syllabus_route(db, syllabus_id, route_id)
    if not route:
        raise HTTPException(status_code=404, detail="Syllabus route not found")
    parts = store.list_syllabus_parts(db, syllabus_id)
    if parts or int(row.get("schema_version") or 1) >= 2:
        sync_syllabus_json_v2(syllabus_id, db)
    validation = validate_syllabus_route(row, parts, route.get("part_ids") or [])
    return {"route": route, "validation": validation}


@router.get("/{syllabus_id}/page-preview")
def api_get_syllabus_page_preview(
    syllabus_id: str, pdf_page: int, max_chars: int = 1200
) -> dict[str, Any]:
    import backend.modules.syllabus.parser as parser_mod

    require_syllabus(syllabus_id)
    sdir = find_syllabus_dir(syllabus_id)
    if sdir is None:
        raise HTTPException(
            status_code=400, detail="raw.md not found or empty. Digitize the syllabus first."
        )
    raw_md = _read_raw_md_or_400(sdir)
    return parser_mod.get_pdf_page_preview(raw_md, pdf_page, max_chars=max_chars)


@router.get("/{syllabus_id}/pdf-page")
def api_get_syllabus_pdf_page(syllabus_id: str, page: int = 1, find: str = "") -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    source = Path(str(row.get("source_file") or "").strip())
    if source.suffix.lower() != ".pdf" or not source.is_file():
        raise HTTPException(status_code=404, detail="没有可显示的考纲原 PDF。")
    import pymupdf

    with pymupdf.open(str(source)) as doc:
        page_count = len(doc)
        if not 1 <= page <= page_count:
            raise HTTPException(status_code=404, detail=f"考纲 PDF 没有第 {page} 页（共 {page_count} 页）。")
        page_obj = doc[page - 1]
        png = page_obj.get_pixmap(dpi=130).tobytes("png")
        boxes: list[list[float]] = []
        wanted = find.strip()
        if wanted:
            rect = page_obj.rect
            if rect.width and rect.height:
                boxes = [
                    [r.x0 / rect.width, r.y0 / rect.height, r.x1 / rect.width, r.y1 / rect.height]
                    for r in page_obj.search_for(wanted)[:4]
                ]
    return {
        "page": page,
        "page_count": page_count,
        "image": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
        "boxes": boxes,
    }


@router.get("/{syllabus_id}/markdown")
def api_get_syllabus_markdown(syllabus_id: str, kind: str = "points") -> dict[str, Any]:
    require_syllabus(syllabus_id)
    md = load_syllabus_markdown(syllabus_id, kind=kind)
    return {"kind": kind, "exists": bool(md), "markdown": md}


@router.get("/{syllabus_id}/coverage")
def api_syllabus_coverage(syllabus_id: str, route_id: str = "") -> dict[str, Any]:
    require_syllabus(syllabus_id)
    if route_id:
        route = store.get_syllabus_route(get_db(), route_id)
        if not route or str(route.get("syllabus_id") or "") != syllabus_id:
            raise HTTPException(status_code=404, detail="Syllabus route not found")
    return compute_cross_book_coverage(syllabus_id, route_id=route_id or None)


@router.get("/{syllabus_id}/points/{point_id}/references")
def api_get_syllabus_point_references(syllabus_id: str, point_id: str) -> dict[str, Any]:
    require_syllabus(syllabus_id)
    try:
        return get_syllabus_point_references(syllabus_id, point_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{syllabus_id}/points/{point_id}")
def api_delete_syllabus_point(
    syllabus_id: str,
    point_id: str,
    payload: SyllabusPointDeletePayload | None = Body(default=None),
) -> dict[str, Any]:
    require_syllabus(syllabus_id)
    req = payload or SyllabusPointDeletePayload()
    try:
        return delete_or_migrate_syllabus_point(
            syllabus_id,
            point_id,
            mode=req.mode,
            target_point_id=req.target_point_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to delete or migrate syllabus point: {exc}"
        ) from exc


# ---- M2 Mapping Hub & Obsidian Outline Publish routes ----
def _resolve_mapping_llm_profile_or_400(llm_profile_id: str) -> dict[str, Any]:
    llm_pid = resolve_mapping_profile_id(llm_profile_id)
    if not llm_pid:
        raise HTTPException(
            status_code=400,
            detail="Please select an LLM profile or bind a 'Mapping' / 'Extract & Parse' model in Syllabus Module Settings.",
        )
    profile = get_db().get_llm_profile(llm_pid)
    if not profile:
        raise HTTPException(status_code=400, detail=f"LLM profile '{llm_pid}' not found.")
    return profile


@contextmanager
def _review_errors() -> Iterator[None]:
    try:
        yield
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc.args[0]) if exc.args else "") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/{syllabus_id}/mapping/summary")
def api_mapping_summary(syllabus_id: str, route_id: str = "") -> dict[str, Any]:
    require_syllabus(syllabus_id)
    with _review_errors():
        return mapping_reviews.summary(get_db(), syllabus_id, route_id.strip())


@router.post("/{syllabus_id}/mapping/review")
def api_open_mapping_review(syllabus_id: str, payload: SyllabusReviewPayload) -> dict[str, Any]:
    require_syllabus(syllabus_id)
    with _review_errors():
        return mapping_reviews.open_review(
            get_db(),
            syllabus_id,
            units=[u.model_dump() for u in payload.units],
            everything=payload.everything,
            route_id=payload.route_id.strip(),
        )


@router.get("/{syllabus_id}/mapping/review")
def api_get_mapping_review(syllabus_id: str) -> dict[str, Any]:
    require_syllabus(syllabus_id)
    with _review_errors():
        return mapping_reviews.view(get_db(), syllabus_id)


@router.post("/{syllabus_id}/mapping/review/homes")
def api_change_mapping_homes(syllabus_id: str, payload: SyllabusHomeChangePayload) -> dict[str, Any]:
    require_syllabus(syllabus_id)
    with _review_errors():
        return mapping_reviews.change_homes(get_db(), syllabus_id, **payload.model_dump())


@router.post("/{syllabus_id}/mapping/review/confirm-by-rule")
def api_confirm_mappings_by_rule(syllabus_id: str) -> dict[str, Any]:
    require_syllabus(syllabus_id)
    with _review_errors():
        return mapping_reviews.confirm_by_rule(get_db(), syllabus_id)


@router.get("/{syllabus_id}/mappings")
def api_list_syllabus_mappings(
    syllabus_id: str,
    workspace_id: str = "",
    point_id: str = "",
    status: str = "",
    match_level: str = "",
    route_id: str = "",
) -> dict[str, Any]:
    require_syllabus(syllabus_id)
    db = get_db()

    statuses: list[str] | None = None
    if status.strip():
        st = status.strip()
        if st not in mapping_store.VALID_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid mapping status: '{st}'")
        statuses = [st]

    clean_ml: str | None = None
    if match_level.strip():
        ml = match_level.strip()
        if ml not in mapping_store.VALID_MATCH_LEVELS:
            raise HTTPException(status_code=400, detail=f"Invalid match_level: '{ml}'")
        clean_ml = ml

    target_ids: list[str] | None = None
    if route_id.strip():
        route = store.get_syllabus_route(db, route_id.strip())
        if not route or str(route.get("syllabus_id") or "") != syllabus_id:
            raise HTTPException(status_code=404, detail="Syllabus route not found")
        route_pts = store.list_syllabus_library_points(db, syllabus_id, part_ids=list(route.get("part_ids") or []))
        target_ids = [str(p["point_id"]) for p in route_pts if p.get("point_id")]
        if point_id.strip():
            target_ids = [tid for tid in target_ids if tid == point_id.strip()]

    rows = mapping_store.list_by_target(
        db,
        target_type="syllabus_point",
        target_scope_id=syllabus_id,
        target_id=(point_id.strip() or None) if target_ids is None else None,
        target_ids=target_ids,
        source_workspace_id=workspace_id.strip() or None,
        match_level=clean_ml,
        statuses=statuses,
    )

    ws_lookup = {str(ws["id"]): ws for ws in db.list_workspaces()}
    parts = store.list_syllabus_parts(db, syllabus_id)
    part_code_by_id = {str(p["id"]): str(p.get("part_code") or "") for p in parts}
    pt_lookup: dict[str, dict[str, Any]] = {}
    for p in store.list_syllabus_library_points(db, syllabus_id):
        pid = str(p.get("point_id") or "")
        if pid:
            pt_lookup[pid] = {
                "part_code": str(p.get("part_code") or part_code_by_id.get(str(p.get("part_id") or ""), "")),
                "code": str(p.get("code") or ""),
                "title": str(p.get("title") or ""),
            }

    enriched: list[dict[str, Any]] = []
    stale_count = 0
    for r in rows:
        if r.get("status") == "stale":
            stale_count += 1
        ws = ws_lookup.get(str(r.get("source_workspace_id") or "")) or {}
        pinfo = pt_lookup.get(str(r.get("target_id") or "")) or {}
        enriched.append(
            {
                **r,
                "book_title": str(ws.get("title") or (r.get("evidence") or {}).get("workspace_title") or r.get("source_workspace_id") or ""),
                "part_code": pinfo.get("part_code", ""),
                "point_code": pinfo.get("code", ""),
                "point_title": pinfo.get("title", ""),
            }
        )

    return {
        "syllabus_id": syllabus_id,
        "total": len(enriched),
        "stale_count": stale_count,
        "items": enriched,
    }


@router.post("/{syllabus_id}/mappings/run")
async def api_run_syllabus_mappings(
    syllabus_id: str, payload: SyllabusMappingRunPayload
) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    if payload.route_id.strip():
        route = store.get_syllabus_route(get_db(), payload.route_id.strip())
        if not route or str(route.get("syllabus_id") or "") != syllabus_id:
            raise HTTPException(status_code=404, detail="Syllabus route not found")
    units = [u.model_dump() for u in payload.units]
    if units and not payload.remap:
        with _review_errors():
            units = mapping_reviews.unasked(get_db(), syllabus_id, units, payload.route_id.strip())
    if payload.units and not units:
        return {"id": "", "status": "done"}  # nothing that has not been asked about
    profile = _resolve_mapping_llm_profile_or_400(payload.llm_profile_id)

    async def _run(job: JobRecord) -> dict[str, Any]:
        import backend.modules.syllabus.mapper as mapper_mod

        report = job_manager.reporter(job)
        return await mapper_mod.run_mappings_for_syllabus(
            syllabus_id,
            payload.workspace_ids,
            units=units or None,
            mode=payload.mode,
            chapter_nos_by_workspace=payload.chapter_nos_by_workspace,
            profile_id=profile["id"],
            route_id=payload.route_id.strip(),
            db=get_db(),
            on_progress=report,
            cancel_event=job.cancel_event,
            should_rollback=lambda: job.rollback_requested,
        )

    job = job_manager.submit(
        "syllabus_mapping",
        syllabus_id,
        f"Map Textbooks ({row['title']})",
        _run,
        supports_rollback=True,
    )
    return job.to_dict()


@router.post("/{syllabus_id}/mappings/recompute-stale")
async def api_recompute_stale_mappings(
    syllabus_id: str, payload: SyllabusRecomputeStalePayload | None = Body(default=None)
) -> dict[str, Any]:
    row = require_syllabus(syllabus_id)
    req = payload or SyllabusRecomputeStalePayload()
    profile = _resolve_mapping_llm_profile_or_400(req.llm_profile_id)

    async def _run(job: JobRecord) -> dict[str, Any]:
        import backend.modules.syllabus.mapper as mapper_mod

        report = job_manager.reporter(job)
        return await mapper_mod.recompute_stale_mappings(
            syllabus_id,
            workspace_ids=req.workspace_ids,
            profile_id=profile["id"],
            db=get_db(),
            on_progress=report,
            cancel_event=job.cancel_event,
            should_rollback=lambda: job.rollback_requested,
        )

    job = job_manager.submit(
        "syllabus_mapping_stale",
        syllabus_id,
        f"Recompute Stale Mappings ({row['title']})",
        _run,
        supports_rollback=True,
    )
    return job.to_dict()


@router.patch("/{syllabus_id}/mappings/{mapping_id}")
def api_update_syllabus_mapping_status(
    syllabus_id: str,
    mapping_id: str,
    payload: SyllabusMappingStatusUpdatePayload,
) -> dict[str, Any]:
    require_syllabus(syllabus_id)
    db = get_db()
    existing = mapping_store.get_mapping(db, mapping_id)
    if (
        not existing
        or str(existing.get("target_type") or "") != "syllabus_point"
        or str(existing.get("target_scope_id") or "") != syllabus_id
    ):
        raise HTTPException(status_code=404, detail="Mapping not found for this syllabus")
    updated = mapping_store.update_status(
        db,
        mapping_id,
        payload.status,
        role=payload.role,
        evidence_patch={"confirmed_by": None, **mapping_store.after_decision(existing, payload.status)},
    )
    if updated and existing["status"] == "stale" and payload.status == "confirmed":
        mapping_reviews.confirm_current(db, updated)
        updated = mapping_store.get_mapping(db, mapping_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Mapping not found for this syllabus")
    return updated


@router.post("/{syllabus_id}/publish-outline")
def api_publish_syllabus_outline(
    syllabus_id: str,
    payload: SyllabusPublishOutlinePayload | None = Body(default=None),
) -> dict[str, Any]:
    import backend.modules.syllabus.mapper as mapper_mod

    require_syllabus(syllabus_id)
    req = payload or SyllabusPublishOutlinePayload()
    if req.route_id.strip():
        route = store.get_syllabus_route(get_db(), req.route_id.strip())
        if not route or str(route.get("syllabus_id") or "") != syllabus_id:
            raise HTTPException(status_code=404, detail="Syllabus route not found")
    try:
        return mapper_mod.generate_and_publish_syllabus_outline(
            syllabus_id,
            route_id=req.route_id.strip(),
            workspace_ids=req.workspace_ids,
            include_unconfirmed=req.include_unconfirmed,
            db=get_db(),
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to generate or publish syllabus outline: {exc}"
        ) from exc
