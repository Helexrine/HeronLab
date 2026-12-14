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

from backend.core.db import get_db
from backend.core.jobs import JobRecord, job_manager
from backend.core.llm_client import LLMClient
from backend.core.ocr_providers import (
    check_mineru_health,
    import_existing_source,
    run_mineru_local_ocr,
    run_vlm_ocr,
)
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
from backend.modules.textbook.syllabus_parser import (
    load_syllabus,
    parse_syllabus_markdown,
    save_syllabus_manual,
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


@router.get("/mineru-health")
def api_mineru_health() -> dict[str, Any]:
    cfg = get_textbook_settings()
    return check_mineru_health(str(cfg["mineru_host"]), int(cfg["mineru_port"]))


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
    subject: str = Field(..., min_length=1)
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
        subject=payload.subject.strip(),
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
def api_delete_workspace(workspace_id: str) -> dict[str, bool]:
    ws = _require_workspace(workspace_id)
    get_db().delete_workspace(ws["id"])
    return {"deleted": True}


# ---- Step A: Syllabus Ingestion ----
class LocalImportPayload(BaseModel):
    file_path: str = Field(..., min_length=1)
    page_offset: int = 0


async def _ocr_any_file(
    src_path: Path,
    ocr_dir: Path,
    cfg: dict[str, Any],
    page_offset: int,
    job: JobRecord,
) -> tuple[str, dict[str, Any]]:
    ext = src_path.suffix.lower()
    if ext in (".md", ".txt", ".json"):
        job_manager.log(job, f"Importing existing source {src_path.name}...", 0.35)
        return import_existing_source(src_path, ocr_dir, page_offset=page_offset)

    provider = cfg.get("ocr_provider", "mineru_local")
    if provider == "mineru_local":
        return await run_mineru_local_ocr(
            pdf_path=src_path,
            out_dir=ocr_dir,
            host=str(cfg["mineru_host"]),
            port=int(cfg["mineru_port"]),
            tier=str(cfg.get("mineru_tier", "standard")),
            ocr_mode=str(cfg.get("mineru_ocr_mode", "auto")),
            page_offset=page_offset,
            log=lambda m: job_manager.log(job, m),
        )
    if provider == "vlm_api":
        vlm_pid = str(cfg.get("vlm_profile_id") or "").strip()
        if not vlm_pid:
            raise ValueError("VLM OCR selected, but no Vision LLM profile is bound in Textbook Tool Settings.")
        return await run_vlm_ocr(
            pdf_path=src_path,
            out_dir=ocr_dir,
            llm_client=LLMClient(),
            profile_id=vlm_pid,
            dpi=int(cfg.get("vlm_dpi") or 180),
            page_offset=page_offset,
            log=lambda m: job_manager.log(job, m),
        )
    raise ValueError(
        f"OCR provider is set to '{provider}', which requires importing an existing .md or middle_json.json file."
    )


@router.post("/workspaces/{workspace_id}/syllabus/upload")
async def api_upload_syllabus(
    workspace_id: str,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    ws_dir = Path(ws["workspace_path"])
    raw_dest = ws_dir / "raw" / f"syllabus_{Path(file.filename or 'syllabus.pdf').name}"
    os.makedirs(raw_dest.parent, exist_ok=True)
    with raw_dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    return _submit_syllabus_job(ws, raw_dest)


@router.post("/workspaces/{workspace_id}/syllabus/import-local")
async def api_import_local_syllabus(
    workspace_id: str,
    payload: LocalImportPayload,
) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    src = Path(payload.file_path.strip())
    if not src.exists():
        raise HTTPException(status_code=400, detail=f"File not found: {src}")
    return _submit_syllabus_job(ws, src)


def _submit_syllabus_job(ws: dict[str, Any], src_path: Path) -> dict[str, Any]:
    cfg = get_textbook_settings()
    toc_pid = str(cfg.get("toc_profile_id") or "").strip()
    if not toc_pid:
        raise HTTPException(
            status_code=400,
            detail="Please bind a 'TOC & Syllabus Extraction' LLM profile in Textbook Tool Settings first.",
        )

    async def _run(job: JobRecord) -> dict[str, Any]:
        ws_dir = Path(ws["workspace_path"])
        ocr_dir = ws_dir / "ocr" / "syllabus"
        md_text, _meta = await _ocr_any_file(src_path, ocr_dir, cfg, page_offset=0, job=job)
        (ws_dir / "parsed" / "syllabus_raw.md").write_text(md_text, encoding="utf-8")

        job_manager.log(job, "Extracting structured syllabus specification points via LLM...", 0.6)
        result = await parse_syllabus_markdown(
            workspace_id=ws["id"],
            workspace_dir=ws_dir,
            subject=ws["subject"],
            syllabus_md=md_text,
            profile_id=toc_pid,
        )
        state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
        state["syllabus"] = {
            "status": "done",
            "source_file": str(src_path),
            "point_count": len(result["points"]),
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        save_state(ws_dir, state)
        return {"point_count": len(result["points"]), "syllabus_title": result["syllabus_title"]}

    job = job_manager.submit("syllabus_ingest", ws["id"], f"Ingest Syllabus ({src_path.name})", _run)
    return job.to_dict()


class SyllabusManualUpdate(BaseModel):
    syllabus_title: str = ""
    points: list[dict[str, Any]]


@router.put("/workspaces/{workspace_id}/syllabus")
def api_save_syllabus_manual(workspace_id: str, payload: SyllabusManualUpdate) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    ws_dir = Path(ws["workspace_path"])
    result = save_syllabus_manual(
        workspace_id=ws["id"],
        workspace_dir=ws_dir,
        subject=ws["subject"],
        syllabus_title=payload.syllabus_title,
        points=payload.points,
    )
    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    state["syllabus"]["status"] = "done"
    state["syllabus"]["point_count"] = len(result["points"])
    save_state(ws_dir, state)
    return result


# ---- Step B: Textbook Full-Book Digitization & TOC Slicing ----
@router.post("/workspaces/{workspace_id}/book/upload")
async def api_upload_book(
    workspace_id: str,
    file: UploadFile = File(...),
    page_offset: int = Form(0),
) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    ws_dir = Path(ws["workspace_path"])
    raw_dest = ws_dir / "raw" / f"book_{Path(file.filename or 'textbook.pdf').name}"
    os.makedirs(raw_dest.parent, exist_ok=True)
    with raw_dest.open("wb") as f:
        shutil.copyfileobj(file.file, f)
    return _submit_book_ingest_job(ws, raw_dest, page_offset)


@router.post("/workspaces/{workspace_id}/book/import-local")
async def api_import_local_book(
    workspace_id: str,
    payload: LocalImportPayload,
) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    src = Path(payload.file_path.strip())
    if not src.exists():
        raise HTTPException(status_code=400, detail=f"File not found: {src}")
    return _submit_book_ingest_job(ws, src, payload.page_offset)


def _submit_book_ingest_job(ws: dict[str, Any], src_path: Path, page_offset: int) -> dict[str, Any]:
    cfg = get_textbook_settings()

    async def _run(job: JobRecord) -> dict[str, Any]:
        ws_dir = Path(ws["workspace_path"])
        ocr_dir = ws_dir / "ocr"
        md_text, meta = await _ocr_any_file(src_path, ocr_dir, cfg, page_offset=page_offset, job=job)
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
            job_manager.log(job, "Checking PDF outline bookmarks for Table of Contents...", 0.75)
            chapters = extract_toc_from_pdf_bookmarks(src_path, page_offset=page_offset)

        toc_pid = str(cfg.get("toc_profile_id") or "").strip()
        if not chapters and toc_pid:
            job_manager.log(job, "Extracting Table of Contents via LLM...", 0.82)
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
            "ocr_provider": cfg.get("ocr_provider", ""),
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
def api_get_chapter_markdown(workspace_id: str, chapter_no: str) -> dict[str, Any]:
    ws = _require_workspace(workspace_id)
    ws_dir = Path(ws["workspace_path"])
    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    ch_info = (state.get("chapters") or {}).get(str(chapter_no)) or {}
    rel = ch_info.get("output_rel_path")
    if not rel:
        return {"exists": False, "markdown": "", "obsidian_uri": ""}
    md_path = ws_dir / "output" / rel
    if not md_path.exists():
        return {"exists": False, "markdown": "", "obsidian_uri": ""}

    vault_raw = get_db().get_global_settings().get("obsidian_vault_path", "").strip()
    obs_uri = ""
    if vault_raw:
        padded = chapter_no.zfill(2) if chapter_no.isdigit() else chapter_no
        vault_rel = f"{ws['subject']}/10_Textbooks/{ws['slug'].upper()}/Chapter {padded}/{md_path.name}"
        obs_uri = build_obsidian_uri(Path(vault_raw), vault_rel)

    return {
        "exists": True,
        "markdown": md_path.read_text(encoding="utf-8"),
        "obsidian_uri": obs_uri,
        "info": ch_info,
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
