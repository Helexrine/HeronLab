"""Syllabus-side multi-book Mapping engine and Obsidian outline publisher (ADR-007).

All mapping reads and writes go exclusively through ``backend.core.mapping_store``
using global immutable ``point_id`` targets and stable textbook ``source_id`` keys.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backend.core import mapping_store
from backend.core.db import HeronDB, get_db
from backend.core.llm_client import LLMClient
from backend.core.vault_publisher import publish_workspace_output
from backend.modules.syllabus.library import (
    _safe_folder_name,
    load_library_syllabus,
    syllabus_dir,
)
from backend.modules.syllabus.settings import resolve_mapping_profile_id

ProgressCallback = Callable[..., None]


def _emit_progress(
    on_progress: ProgressCallback | None,
    message: str,
    progress: float | None = None,
    stage: str | None = None,
    *,
    indeterminate: bool | None = None,
    current: int | None = None,
    total: int | None = None,
    unit: str | None = None,
) -> None:
    if not on_progress:
        return
    try:
        on_progress(
            message,
            progress,
            stage,
            indeterminate=indeterminate,
            current=current,
            total=total,
            unit=unit,
        )
    except TypeError:
        try:
            on_progress(message, progress, stage)
        except TypeError:
            on_progress(message)


def _snapshot_mappings(
    database: HeronDB,
    syllabus_id: str,
    workspace_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    rows = mapping_store.list_by_target(
        database,
        target_type="syllabus_point",
        target_scope_id=syllabus_id,
    )
    ws_filter = {str(w).strip() for w in (workspace_ids or []) if str(w).strip()}
    if ws_filter:
        rows = [r for r in rows if str(r.get("source_workspace_id") or "") in ws_filter]
    return [dict(r) for r in rows]


def _restore_mappings_snapshot(
    database: HeronDB,
    syllabus_id: str,
    snapshot: list[dict[str, Any]],
    workspace_ids: list[str] | None = None,
) -> int:
    ws_filter = {str(w).strip() for w in (workspace_ids or []) if str(w).strip()}
    if ws_filter:
        for ws_id in sorted(ws_filter):
            mapping_store.delete_by_source(
                database,
                source_workspace_id=ws_id,
                target_type="syllabus_point",
                target_scope_id=syllabus_id,
            )
    else:
        mapping_store.delete_by_target(
            database,
            target_type="syllabus_point",
            target_scope_id=syllabus_id,
        )
    if snapshot:
        mapping_store.upsert_mappings(
            database,
            snapshot,
            preserve_rejected=False,
            preserve_confirmed=False,
        )
    return len(snapshot)

COARSE_MAPPING_PROMPT = """You are a curriculum alignment specialist.
Map each Syllabus Point to the matching Textbook Chapters/Sections based on the textbook Table of Contents.
Return STRICT JSON:
{
  "matches": [
    {
      "point_id": "spt-xxxxxxxx",
      "chapter_no": "1",
      "section_label": "§1.1 Proof by contradiction (pp. 2-5)",
      "role": "primary",
      "note": "Brief alignment note"
    }
  ]
}
Rules:
- Always use the exact `point_id` from the provided syllabus points list.
- A syllabus point may map to 0, 1, or multiple chapters/sections.
- `role` must be one of: "primary", "secondary", "example", "prerequisite".
- If a syllabus point does NOT appear anywhere in this textbook's TOC, omit it from `matches`.
- Output ONLY valid JSON."""

CHAPTER_KP_MAPPING_PROMPT = """You are a curriculum alignment specialist.
Align the refined Knowledge Points (KPs) extracted from ONE textbook chapter against the Syllabus Point list.
Return STRICT JSON:
{
  "alignments": [
    {
      "point_id": "spt-xxxxxxxx",
      "kp_id": "KP-BOOK-5.1-1",
      "role": "primary",
      "note": "Brief alignment note"
    }
  ]
}
Rules:
- Always use exact `point_id` values from the provided syllabus points and exact `kp_id` values from the provided chapter KPs.
- `role` must be one of: "primary", "secondary", "example", "prerequisite".
- Map each KP to every syllabus point it genuinely addresses.
- Output ONLY valid JSON."""

_CH_STEM_RE = re.compile(r"^ch(.+)$", re.IGNORECASE)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _chapter_sort_key(ch_no: str) -> tuple[int, int, str]:
    text = str(ch_no or "").strip()
    if text.isdigit():
        return (0, int(text), text)
    return (1, 0, text.casefold())


def _pad_chapter_no(ch_no: str) -> str:
    text = str(ch_no or "").strip()
    return text.zfill(2) if text.isdigit() else text


def _format_pages_str(pages: list[Any]) -> str:
    cleaned = [str(p).strip() for p in pages if str(p).strip()]
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return f"p. {cleaned[0]}"
    return f"pp. {cleaned[0]}–{cleaned[-1]}"


def _load_json_readonly(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _load_toc_readonly(ws_dir: Path) -> list[dict[str, Any]]:
    data = _load_json_readonly(ws_dir / "parsed" / "toc.json")
    if isinstance(data, list):
        return [c for c in data if isinstance(c, dict)]
    if isinstance(data, dict):
        chapters = data.get("chapters")
        if isinstance(chapters, list):
            return [c for c in chapters if isinstance(c, dict)]
    return []


def _load_state_readonly(ws_dir: Path) -> dict[str, Any]:
    data = _load_json_readonly(ws_dir / "state.json")
    return data if isinstance(data, dict) else {}


def _resolve_kp_file(ws_dir: Path, chapter_no: str) -> Path | None:
    kp_dir = ws_dir / "parsed" / "kp"
    if not kp_dir.is_dir():
        return None
    raw = str(chapter_no or "").strip()
    padded = _pad_chapter_no(raw)
    candidates = [kp_dir / f"ch{padded}.json"]
    if raw and raw != padded:
        candidates.append(kp_dir / f"ch{raw}.json")
    if raw.isdigit():
        unpadded = str(int(raw))
        if unpadded not in (raw, padded):
            candidates.append(kp_dir / f"ch{unpadded}.json")
    for cand in candidates:
        if cand.is_file():
            return cand
    return None


def _infer_chapter_no_from_kp(
    path: Path,
    payload: dict[str, Any],
    state_chapters: dict[str, Any],
    toc_by_no: dict[str, dict[str, Any]],
) -> str:
    explicit = str(payload.get("chapter_no") if payload.get("chapter_no") is not None else "").strip()
    if explicit:
        return explicit
    match = _CH_STEM_RE.match(path.stem)
    suffix = match.group(1).strip() if match else path.stem
    if suffix in state_chapters or suffix in toc_by_no:
        return suffix
    if suffix.isdigit():
        unpadded = str(int(suffix))
        if unpadded in state_chapters or unpadded in toc_by_no:
            return unpadded
        return unpadded
    return suffix


def _list_refined_chapters_readonly(
    ws_dir: Path,
    state: dict[str, Any],
    toc_by_no: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    kp_dir = ws_dir / "parsed" / "kp"
    if not kp_dir.is_dir():
        return []
    state_chapters = state.get("chapters") if isinstance(state.get("chapters"), dict) else {}
    entries: list[dict[str, Any]] = []
    seen_ch: set[str] = set()
    for kp_file in sorted(kp_dir.glob("ch*.json")):
        payload = _load_json_readonly(kp_file)
        if not isinstance(payload, dict):
            continue
        ch_no = _infer_chapter_no_from_kp(kp_file, payload, state_chapters, toc_by_no)
        if not ch_no or ch_no in seen_ch:
            continue
        seen_ch.add(ch_no)
        state_ch = state_chapters.get(ch_no) or state_chapters.get(_pad_chapter_no(ch_no)) or {}
        if not isinstance(state_ch, dict):
            state_ch = {}
        toc_ch = toc_by_no.get(ch_no) or toc_by_no.get(_pad_chapter_no(ch_no)) or {}
        raw_ver = payload.get("version") or state_ch.get("version") or 1
        try:
            ver = int(raw_ver)
        except (TypeError, ValueError):
            ver = 1
        source_version = str(payload.get("source_version") or "").strip() or f"v{ver}"
        title = (
            str(toc_ch.get("title") or "").strip()
            or str(state_ch.get("title") or "").strip()
            or str(payload.get("title") or "").strip()
            or f"Chapter {ch_no}"
        )
        kps = payload.get("knowledge_points")
        kp_count = len(kps) if isinstance(kps, list) else 0
        entries.append(
            {
                "chapter_no": ch_no,
                "title": title,
                "version": ver,
                "source_version": source_version,
                "kp_count": kp_count,
            }
        )
    entries.sort(key=lambda item: _chapter_sort_key(item["chapter_no"]))
    return entries


def _chapter_obsidian_stem(ws_dir: Path, ch_no: str, state: dict[str, Any]) -> str:
    state_chapters = state.get("chapters") if isinstance(state.get("chapters"), dict) else {}
    ch_info = state_chapters.get(ch_no) or state_chapters.get(_pad_chapter_no(ch_no)) or {}
    out_rel = str(ch_info.get("output_rel_path") or "").strip() if isinstance(ch_info, dict) else ""
    if out_rel:
        return Path(out_rel).stem
    return f"Chapter{_pad_chapter_no(ch_no)}_Refinement"


def _load_syllabus_points_for_mapping(
    syllabus_id: str,
    database: HeronDB,
    *,
    route_id: str = "",
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Return (syllabus_row, mapping_points, is_multi_part)."""
    row = database.get_syllabus(syllabus_id)
    if not row:
        raise LookupError(f"Syllabus '{syllabus_id}' not found.")
    parts = database.list_syllabus_parts(syllabus_id)
    if parts:
        is_multi_part = len(parts) > 1
        part_code_by_id = {str(p["id"]): str(p.get("part_code") or "") for p in parts}
        selected_part_ids: list[str] | None = None
        if route_id:
            route = database.get_syllabus_route(route_id)
            if not route or str(route.get("syllabus_id") or "") != syllabus_id:
                raise LookupError(f"Syllabus route '{route_id}' not found.")
            selected_part_ids = list(route.get("part_ids") or [])
        raw_pts = database.list_syllabus_library_points(syllabus_id, part_ids=selected_part_ids)
        points: list[dict[str, Any]] = []
        for pt in raw_pts:
            part_id = str(pt.get("part_id") or "")
            part_code = str(pt.get("part_code") or part_code_by_id.get(part_id, "")).strip()
            code = str(pt.get("code") or "").strip()
            display_code = f"{part_code}:{code}" if (is_multi_part and part_code and code) else code
            point_id = str(pt.get("point_id") or "").strip()
            if not point_id:
                continue
            points.append(
                {
                    "point_id": point_id,
                    "part_id": part_id,
                    "part_code": part_code,
                    "code": code,
                    "display_code": display_code,
                    "title": str(pt.get("title") or "").strip(),
                    "description": str(pt.get("description") or "").strip(),
                }
            )
        return row, points, is_multi_part

    library = load_library_syllabus(syllabus_id, database) or {"points": []}
    points = []
    for pt in library.get("points") or []:
        code = str(pt.get("code") or "").strip()
        point_id = str(pt.get("point_id") or code).strip()
        if not point_id:
            continue
        points.append(
            {
                "point_id": point_id,
                "part_id": "",
                "part_code": "",
                "code": code,
                "display_code": code,
                "title": str(pt.get("title") or "").strip(),
                "description": str(pt.get("description") or "").strip(),
            }
        )
    return row, points, False


def _build_point_resolver(
    points: list[dict[str, Any]], *, is_multi_part: bool
) -> tuple[set[str], dict[str, str]]:
    valid_ids: set[str] = set()
    code_to_pid: dict[str, str] = {}
    ambiguous_codes: set[str] = set()
    for pt in points:
        pid = pt["point_id"]
        valid_ids.add(pid)
        candidates = [pt["display_code"]]
        if not is_multi_part and pt["code"] and pt["code"] != pt["display_code"]:
            candidates.append(pt["code"])
        for c in candidates:
            sc = str(c or "").strip()
            if not sc:
                continue
            if sc in code_to_pid and code_to_pid[sc] != pid:
                ambiguous_codes.add(sc)
            else:
                code_to_pid[sc] = pid
    for ac in ambiguous_codes:
        code_to_pid.pop(ac, None)
    return valid_ids, code_to_pid


def _resolve_target_point_id(
    item: dict[str, Any], valid_ids: set[str], code_to_pid: dict[str, str]
) -> str:
    raw_pid = str(item.get("point_id") or "").strip()
    if raw_pid in valid_ids:
        return raw_pid
    for field in ("syllabus_code", "code"):
        raw_code = str(item.get(field) or "").strip()
        if raw_code in code_to_pid:
            return code_to_pid[raw_code]
    if raw_pid in code_to_pid:
        return code_to_pid[raw_pid]
    return ""


def _safe_role(raw_role: Any) -> str:
    role = str(raw_role or "primary").strip()
    return role if role in mapping_store.VALID_ROLES else "primary"


def list_available_textbooks(syllabus_id: str, db: HeronDB | None = None) -> list[dict[str, Any]]:
    """List all active textbook workspaces with readiness and mapping counts for *syllabus_id*."""
    database = db or get_db()
    existing_mappings = mapping_store.list_by_target(
        database,
        target_type="syllabus_point",
        target_scope_id=syllabus_id,
    )
    stats_by_ws: dict[str, dict[str, int]] = {}
    for m in existing_mappings:
        ws_id = str(m.get("source_workspace_id") or "")
        bucket = stats_by_ws.setdefault(
            ws_id,
            {
                "total_mappings": 0,
                "stale_count": 0,
                "coarse_count": 0,
                "refined_count": 0,
            },
        )
        bucket["total_mappings"] += 1
        if m.get("status") == "stale":
            bucket["stale_count"] += 1
        ml = str(m.get("match_level") or "")
        if ml == "coarse":
            bucket["coarse_count"] += 1
        elif ml == "refined":
            bucket["refined_count"] += 1

    out: list[dict[str, Any]] = []
    for ws in database.list_workspaces(module_type="textbook"):
        ws_id = str(ws["id"])
        ws_dir = Path(str(ws.get("workspace_path") or ""))
        toc = _load_toc_readonly(ws_dir) if str(ws.get("workspace_path") or "") else []
        state = _load_state_readonly(ws_dir) if str(ws.get("workspace_path") or "") else {}
        toc_by_no = {
            str(ch.get("chapter_no") or "").strip(): ch
            for ch in toc
            if str(ch.get("chapter_no") or "").strip()
        }
        refined_chapters = (
            _list_refined_chapters_readonly(ws_dir, state, toc_by_no)
            if str(ws.get("workspace_path") or "")
            else []
        )
        stats = stats_by_ws.get(
            ws_id,
            {
                "total_mappings": 0,
                "stale_count": 0,
                "coarse_count": 0,
                "refined_count": 0,
            },
        )
        out.append(
            {
                "id": ws_id,
                "workspace_id": ws_id,
                "slug": str(ws.get("slug") or ""),
                "title": str(ws.get("title") or ws.get("slug") or ws_id),
                "subject": str(ws.get("subject") or ""),
                "book_code": str(ws.get("slug") or "").upper(),
                "has_toc": len(toc) > 0,
                "toc_ready": len(toc) > 0,
                "chapter_count": len(toc),
                "refined_chapter_count": len(refined_chapters),
                "refined_chapters": refined_chapters,
                "total_mappings": stats["total_mappings"],
                "stale_count": stats["stale_count"],
                "coarse_count": stats["coarse_count"],
                "refined_count": stats["refined_count"],
            }
        )
    return out


async def run_coarse_mapping_for_book(
    syllabus_id: str,
    workspace: dict[str, Any],
    profile_id: str = "",
    *,
    route_id: str = "",
    llm_client: LLMClient | None = None,
    db: HeronDB | None = None,
    on_progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Align syllabus points (by immutable point_id) against a textbook's parsed/toc.json."""
    database = db or get_db()
    resolved_pid = resolve_mapping_profile_id(profile_id, database)
    if not resolved_pid:
        raise ValueError("No mapping or extract LLM profile configured for syllabus module.")

    _row, points, is_multi_part = _load_syllabus_points_for_mapping(
        syllabus_id, database, route_id=route_id
    )
    if not points:
        raise ValueError("Syllabus has no points to map.")

    ws_id = str(workspace["id"])
    ws_title = str(workspace.get("title") or workspace.get("slug") or ws_id)
    book_code = str(workspace.get("slug") or ws_id).upper()
    ws_dir = Path(str(workspace["workspace_path"]))
    toc = _load_toc_readonly(ws_dir)
    if not toc:
        raise ValueError(f"Textbook '{ws_title}' TOC not sliced yet (parsed/toc.json missing or empty).")

    if on_progress:
        _emit_progress(
            on_progress,
            f"Coarse TOC mapping: {ws_title}...",
            None,
            "coarse_mapping",
            indeterminate=True,
        )

    toc_by_no = {
        str(ch.get("chapter_no") or "").strip(): ch
        for ch in toc
        if str(ch.get("chapter_no") or "").strip()
    }
    syl_digest = [
        {
            "point_id": pt["point_id"],
            "code": pt["display_code"],
            "part_code": pt["part_code"],
            "title": pt["title"],
            "description": pt["description"],
        }
        for pt in points
    ]
    toc_digest = [
        {
            "chapter_no": str(ch.get("chapter_no") or "").strip(),
            "title": str(ch.get("title") or "").strip(),
            "pages": f"{ch.get('start_page', '')}-{ch.get('end_page', '')}".strip("-"),
            "sections": ch.get("sections") or [],
        }
        for ch in toc
    ]
    user_prompt = (
        f"Syllabus Points:\n{json.dumps(syl_digest, ensure_ascii=False, indent=2)}\n\n"
        f"Textbook ({ws_title}) Table of Contents:\n{json.dumps(toc_digest, ensure_ascii=False, indent=2)}"
    )

    client = llm_client or LLMClient(db=database)
    data = await client.chat_json(
        profile_id=resolved_pid,
        system_prompt=COARSE_MAPPING_PROMPT,
        user_prompt=user_prompt,
        temperature=0.1,
        label=f"Coarse Map ({ws_title})",
        module_type="syllabus",
        workspace_id=syllabus_id,
    )

    valid_ids, code_to_pid = _build_point_resolver(points, is_multi_part=is_multi_part)
    records_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for m in (data.get("matches") if isinstance(data, dict) else []) or []:
        if not isinstance(m, dict):
            continue
        point_id = _resolve_target_point_id(m, valid_ids, code_to_pid)
        ch_no = str(m.get("chapter_no") if m.get("chapter_no") is not None else "").strip()
        if not point_id or not ch_no:
            continue
        source_id = f"tbtoc-{ws_id}-{ch_no}"
        key = (source_id, point_id)
        toc_ch = toc_by_no.get(ch_no) or toc_by_no.get(_pad_chapter_no(ch_no)) or {}
        ch_title = str(toc_ch.get("title") or "").strip()
        section_label = str(m.get("section_label") or "").strip()
        note = str(m.get("note") or "").strip()
        if key in records_by_key:
            ev = records_by_key[key]["evidence"]
            if section_label and section_label not in ev.get("section_label", ""):
                ev["section_label"] = (
                    f"{ev['section_label']}; {section_label}" if ev.get("section_label") else section_label
                )
            if note and note not in ev.get("note", ""):
                ev["note"] = f"{ev['note']}; {note}" if ev.get("note") else note
            continue
        records_by_key[key] = {
            "source_type": "textbook_toc",
            "source_workspace_id": ws_id,
            "source_id": source_id,
            "source_version": "",
            "source_chapter_no": ch_no,
            "target_type": "syllabus_point",
            "target_scope_id": syllabus_id,
            "target_id": point_id,
            "match_level": "coarse",
            "role": _safe_role(m.get("role")),
            "status": "suggested",
            "evidence": {
                "workspace_title": ws_title,
                "book_code": book_code,
                "chapter_no": ch_no,
                "chapter_title": ch_title,
                "section_label": section_label,
                "note": note,
            },
        }

    upserted = mapping_store.upsert_mappings(
        database, list(records_by_key.values()), preserve_rejected=True
    )
    return {
        "workspace_id": ws_id,
        "workspace_title": ws_title,
        "match_level": "coarse",
        "created": upserted["created"],
        "updated": upserted["updated"],
        "total": upserted["total"],
        "items": upserted["items"],
    }


async def run_refined_mapping_for_chapter(
    syllabus_id: str,
    workspace: dict[str, Any],
    chapter_no: str,
    profile_id: str = "",
    *,
    route_id: str = "",
    llm_client: LLMClient | None = None,
    db: HeronDB | None = None,
    on_progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Align one refined textbook chapter's KPs against syllabus points via mapping_store."""
    database = db or get_db()
    resolved_pid = resolve_mapping_profile_id(profile_id, database)
    if not resolved_pid:
        raise ValueError("No mapping or extract LLM profile configured for syllabus module.")

    _row, points, is_multi_part = _load_syllabus_points_for_mapping(
        syllabus_id, database, route_id=route_id
    )
    if not points:
        raise ValueError("Syllabus has no points to map.")

    ws_id = str(workspace["id"])
    ws_title = str(workspace.get("title") or workspace.get("slug") or ws_id)
    book_code = str(workspace.get("slug") or ws_id).upper()
    ws_dir = Path(str(workspace["workspace_path"]))
    ch_no = str(chapter_no).strip()

    kp_path = _resolve_kp_file(ws_dir, ch_no)
    if kp_path is None:
        raise FileNotFoundError(
            f"Refined KP JSON not found for workspace '{ws_id}' chapter '{ch_no}'."
        )

    kp_payload = _load_json_readonly(kp_path)
    if not isinstance(kp_payload, dict):
        raise ValueError(f"Invalid KP JSON file: {kp_path}")

    kps = [kp for kp in (kp_payload.get("knowledge_points") or []) if isinstance(kp, dict) and kp.get("id")]
    if not kps:
        return {
            "workspace_id": ws_id,
            "workspace_title": ws_title,
            "chapter_no": ch_no,
            "match_level": "refined",
            "source_version": str(kp_payload.get("source_version") or "v1"),
            "created": 0,
            "updated": 0,
            "total": 0,
            "items": [],
        }

    state = _load_state_readonly(ws_dir)
    state_chapters = state.get("chapters") if isinstance(state.get("chapters"), dict) else {}
    state_ch = state_chapters.get(ch_no) or state_chapters.get(_pad_chapter_no(ch_no)) or {}
    if not isinstance(state_ch, dict):
        state_ch = {}

    toc = _load_toc_readonly(ws_dir)
    toc_by_no = {
        str(ch.get("chapter_no") or "").strip(): ch
        for ch in toc
        if str(ch.get("chapter_no") or "").strip()
    }
    toc_ch = toc_by_no.get(ch_no) or toc_by_no.get(_pad_chapter_no(ch_no)) or {}

    raw_ver = kp_payload.get("version") or state_ch.get("version") or 1
    try:
        ch_ver = int(raw_ver)
    except (TypeError, ValueError):
        ch_ver = 1
    ch_source_version = str(kp_payload.get("source_version") or "").strip() or f"v{ch_ver}"
    ch_title = (
        str(toc_ch.get("title") or "").strip()
        or str(state_ch.get("title") or "").strip()
        or str(kp_payload.get("title") or "").strip()
        or f"Chapter {ch_no}"
    )
    stem = _chapter_obsidian_stem(ws_dir, ch_no, state)

    if on_progress:
        _emit_progress(
            on_progress,
            f"Refined KP mapping: {ws_title} Ch.{ch_no}...",
            None,
            "refined_mapping",
            indeterminate=True,
        )

    kp_lookup: dict[str, dict[str, Any]] = {}
    kp_digest: list[dict[str, Any]] = []
    for kp in kps:
        kp_id = str(kp["id"]).strip()
        kp_title = str(kp.get("title") or kp_id).strip()
        pages = list(kp.get("pages") or [])
        pages_str = _format_pages_str(pages)
        source_id = str(kp.get("source_id") or "").strip() or f"tbkp-{ws_id}-{ch_no}-{kp_id}"
        source_version = str(kp.get("source_version") or "").strip() or ch_source_version
        obsidian_link = str(kp.get("obsidian_link") or f"[[{stem}#{kp_title}|{kp_title}]]")
        entry = {
            "kp_id": kp_id,
            "kp_title": kp_title,
            "source_id": source_id,
            "source_version": source_version,
            "pages": pages,
            "pages_str": pages_str,
            "obsidian_link": obsidian_link,
        }
        kp_lookup[kp_id] = entry
        if source_id != kp_id:
            kp_lookup[source_id] = entry
        kp_digest.append(
            {
                "kp_id": kp_id,
                "title": kp_title,
                "section": str(kp.get("section") or ""),
                "core_statement": str(kp.get("core_statement") or "")[:300],
            }
        )

    syl_digest = [
        {
            "point_id": pt["point_id"],
            "code": pt["display_code"],
            "part_code": pt["part_code"],
            "title": pt["title"],
            "description": pt["description"],
        }
        for pt in points
    ]
    user_prompt = (
        f"Syllabus Points:\n{json.dumps(syl_digest, ensure_ascii=False, indent=2)}\n\n"
        f"Textbook ({ws_title}) Chapter {ch_no} Knowledge Points:\n"
        f"{json.dumps(kp_digest, ensure_ascii=False, indent=2)}"
    )

    client = llm_client or LLMClient(db=database)
    data = await client.chat_json(
        profile_id=resolved_pid,
        system_prompt=CHAPTER_KP_MAPPING_PROMPT,
        user_prompt=user_prompt,
        temperature=0.1,
        label=f"Refine Map ({ws_title} Ch.{ch_no})",
        module_type="syllabus",
        workspace_id=syllabus_id,
    )

    valid_ids, code_to_pid = _build_point_resolver(points, is_multi_part=is_multi_part)
    records_by_key: dict[tuple[str, str], dict[str, Any]] = {}
    for al in (data.get("alignments") if isinstance(data, dict) else []) or []:
        if not isinstance(al, dict):
            continue
        raw_kid = str(al.get("kp_id") or al.get("source_id") or "").strip()
        kp_entry = kp_lookup.get(raw_kid)
        point_id = _resolve_target_point_id(al, valid_ids, code_to_pid)
        if not kp_entry or not point_id:
            continue
        key = (kp_entry["source_id"], point_id)
        note = str(al.get("note") or "").strip()
        if key in records_by_key:
            ev = records_by_key[key]["evidence"]
            if note and note not in ev.get("note", ""):
                ev["note"] = f"{ev['note']}; {note}" if ev.get("note") else note
            continue
        records_by_key[key] = {
            "source_type": "textbook_kp",
            "source_workspace_id": ws_id,
            "source_id": kp_entry["source_id"],
            "source_version": kp_entry["source_version"],
            "source_chapter_no": ch_no,
            "target_type": "syllabus_point",
            "target_scope_id": syllabus_id,
            "target_id": point_id,
            "match_level": "refined",
            "role": _safe_role(al.get("role")),
            "status": "suggested",
            "evidence": {
                "workspace_title": ws_title,
                "book_code": book_code,
                "chapter_no": ch_no,
                "chapter_title": ch_title,
                "kp_id": kp_entry["kp_id"],
                "kp_title": kp_entry["kp_title"],
                "pages": kp_entry["pages"],
                "pages_str": kp_entry["pages_str"],
                "obsidian_link": kp_entry["obsidian_link"],
                "note": note,
            },
        }

    upserted = mapping_store.upsert_mappings(
        database, list(records_by_key.values()), preserve_rejected=True
    )
    return {
        "workspace_id": ws_id,
        "workspace_title": ws_title,
        "chapter_no": ch_no,
        "match_level": "refined",
        "source_version": ch_source_version,
        "created": upserted["created"],
        "updated": upserted["updated"],
        "total": upserted["total"],
        "items": upserted["items"],
    }


async def recompute_stale_mappings(
    syllabus_id: str,
    *,
    workspace_ids: list[str] | None = None,
    profile_id: str = "",
    llm_client: LLMClient | None = None,
    db: HeronDB | None = None,
    on_progress: ProgressCallback | None = None,
    cancel_event: asyncio.Event | None = None,
    should_rollback: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Recompute all ``stale`` mappings for *syllabus_id* grouped by (workspace_id, chapter_no).

    Never revives ``rejected`` rows (delegates to upsert_mappings with preserve_rejected=True).
    """
    database = db or get_db()
    resolved_pid = resolve_mapping_profile_id(profile_id, database)
    if not resolved_pid:
        raise ValueError("No mapping or extract LLM profile configured for syllabus module.")

    ws_filter = {str(w).strip() for w in (workspace_ids or []) if str(w).strip()}
    target_ws_ids = sorted(ws_filter) if ws_filter else None
    snapshot = (
        _snapshot_mappings(database, syllabus_id, target_ws_ids)
        if cancel_event is not None or should_rollback is not None
        else []
    )

    stale_rows = mapping_store.list_by_target(
        database,
        target_type="syllabus_point",
        target_scope_id=syllabus_id,
        statuses=["stale"],
    )
    if ws_filter:
        stale_rows = [r for r in stale_rows if str(r.get("source_workspace_id") or "") in ws_filter]

    groups: dict[tuple[str, str], set[str]] = {}
    for row in stale_rows:
        ws_id = str(row.get("source_workspace_id") or "").strip()
        ch_no = str(row.get("source_chapter_no") or "").strip()
        st = str(row.get("source_type") or "")
        if not ws_id:
            continue
        if st == "textbook_toc":
            groups.setdefault((ws_id, ""), set()).add("textbook_toc")
        else:
            groups.setdefault((ws_id, ch_no), set()).add(st)

    client = llm_client or LLMClient(db=database)
    sorted_groups = sorted(groups.keys(), key=lambda pair: (pair[0], _chapter_sort_key(pair[1])))
    total_groups = len(sorted_groups)
    total_created = 0
    total_updated = 0
    results: list[dict[str, Any]] = []
    warnings: list[str] = []

    try:
        for idx, (ws_id, ch_no) in enumerate(sorted_groups):
            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError()
            _emit_progress(
                on_progress,
                f"Recomputing stale mapping {idx + 1}/{total_groups} ({ws_id} {ch_no or 'TOC'})...",
                None,
                "recompute_stale",
                indeterminate=False,
                current=idx,
                total=total_groups,
                unit="units",
            )
            ws = database.get_workspace(ws_id)
            if not ws or ws.get("module_type") != "textbook":
                warnings.append(f"Workspace '{ws_id}' not found; skipped stale recompute.")
                continue
            source_types = groups[(ws_id, ch_no)]
            try:
                if not ch_no or source_types == {"textbook_toc"}:
                    res = await run_coarse_mapping_for_book(
                        syllabus_id,
                        ws,
                        resolved_pid,
                        llm_client=client,
                        db=database,
                    )
                else:
                    res = await run_refined_mapping_for_chapter(
                        syllabus_id,
                        ws,
                        ch_no,
                        resolved_pid,
                        llm_client=client,
                        db=database,
                    )
                total_created += int(res.get("created") or 0)
                total_updated += int(res.get("updated") or 0)
                results.append(
                    {
                        "workspace_id": ws_id,
                        "chapter_no": ch_no,
                        "match_level": res.get("match_level"),
                        "created": res.get("created", 0),
                        "updated": res.get("updated", 0),
                        "total": res.get("total", 0),
                    }
                )
            except Exception as exc:
                warnings.append(f"{ws.get('title') or ws_id} ({ch_no or 'TOC'}): {exc}")
            _emit_progress(
                on_progress,
                f"Recomputed stale mapping {idx + 1}/{total_groups} ({ws_id} {ch_no or 'TOC'}).",
                None,
                "recompute_stale",
                indeterminate=False,
                current=idx + 1,
                total=total_groups,
                unit="units",
            )
    except asyncio.CancelledError:
        if should_rollback and should_rollback():
            _restore_mappings_snapshot(database, syllabus_id, snapshot, target_ws_ids)
            _emit_progress(on_progress, "Rolled back partial mappings.", None, "cancelled")
        else:
            _emit_progress(on_progress, "Cancelled; kept completed mappings.", None, "cancelled")
        raise

    remaining_stale = len(
        mapping_store.list_by_target(
            database,
            target_type="syllabus_point",
            target_scope_id=syllabus_id,
            statuses=["stale"],
        )
    )
    return {
        "syllabus_id": syllabus_id,
        "mode": "stale_only",
        "profile_id": resolved_pid,
        "recomputed_groups": len(results),
        "total_created": total_created,
        "total_updated": total_updated,
        "total_processed": total_created + total_updated,
        "remaining_stale": remaining_stale,
        "results": results,
        "warnings": warnings,
    }


async def run_mappings_for_syllabus(
    syllabus_id: str,
    workspace_ids: list[str],
    *,
    mode: str = "both",
    chapter_nos_by_workspace: dict[str, list[str]] | None = None,
    profile_id: str = "",
    route_id: str = "",
    llm_client: LLMClient | None = None,
    db: HeronDB | None = None,
    on_progress: ProgressCallback | None = None,
    cancel_event: asyncio.Event | None = None,
    should_rollback: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Run coarse, refined, both, or stale_only mapping across 1..N textbooks."""
    database = db or get_db()
    if mode not in ("coarse", "refined", "both", "stale_only"):
        raise ValueError(f"Unsupported mapping mode: {mode!r}")

    if mode == "stale_only":
        return await recompute_stale_mappings(
            syllabus_id,
            workspace_ids=workspace_ids,
            profile_id=profile_id,
            llm_client=llm_client,
            db=database,
            on_progress=on_progress,
            cancel_event=cancel_event,
            should_rollback=should_rollback,
        )

    resolved_pid = resolve_mapping_profile_id(profile_id, database)
    if not resolved_pid:
        raise ValueError("No mapping or extract LLM profile configured for syllabus module.")

    dedup_ws_ids: list[str] = []
    seen_ws: set[str] = set()
    for wid in workspace_ids or []:
        swid = str(wid or "").strip()
        if swid and swid not in seen_ws:
            seen_ws.add(swid)
            dedup_ws_ids.append(swid)

    snapshot = (
        _snapshot_mappings(database, syllabus_id, dedup_ws_ids)
        if (cancel_event is not None or should_rollback is not None) and dedup_ws_ids
        else []
    )

    client = llm_client or LLMClient(db=database)
    ch_map = chapter_nos_by_workspace or {}
    total_created = 0
    total_updated = 0
    results: list[dict[str, Any]] = []
    warnings: list[str] = []

    # Pre-plan countable work units for honest progress reporting
    plan: list[tuple[dict[str, Any], bool, list[str]]] = []
    total_units = 0
    for ws_id in dedup_ws_ids:
        ws = database.get_workspace(ws_id)
        if not ws or ws.get("module_type") != "textbook":
            warnings.append(f"Textbook workspace '{ws_id}' not found; skipped.")
            continue
        ws_title = str(ws.get("title") or ws.get("slug") or ws_id)
        ws_dir = Path(str(ws["workspace_path"]))
        do_coarse = False
        if mode in ("coarse", "both"):
            toc = _load_toc_readonly(ws_dir)
            if not toc:
                if mode == "coarse":
                    raise ValueError(
                        f"Textbook '{ws_title}' TOC not sliced yet (parsed/toc.json missing or empty)."
                    )
                warnings.append(f"{ws_title}: TOC not sliced yet; skipped coarse mapping.")
            else:
                do_coarse = True
                total_units += 1

        target_chs: list[str] = []
        if mode in ("refined", "both"):
            explicit_chs = [str(c).strip() for c in (ch_map.get(ws_id) or []) if str(c).strip()]
            if explicit_chs:
                target_chs = sorted(dict.fromkeys(explicit_chs), key=_chapter_sort_key)
            else:
                toc = _load_toc_readonly(ws_dir)
                state = _load_state_readonly(ws_dir)
                toc_by_no = {
                    str(ch.get("chapter_no") or "").strip(): ch
                    for ch in toc
                    if str(ch.get("chapter_no") or "").strip()
                }
                refined_info = _list_refined_chapters_readonly(ws_dir, state, toc_by_no)
                target_chs = [item["chapter_no"] for item in refined_info]

            if not target_chs and mode == "refined":
                warnings.append(f"{ws_title}: no refined chapters found.")
            total_units += len(target_chs)

        plan.append((ws, do_coarse, target_chs))

    completed_units = 0
    try:
        for ws, do_coarse, target_chs in plan:
            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError()
            ws_id = str(ws["id"])
            ws_title = str(ws.get("title") or ws.get("slug") or ws_id)
            book_entry: dict[str, Any] = {
                "workspace_id": ws_id,
                "workspace_title": ws_title,
                "coarse": None,
                "refined": [],
            }

            if do_coarse:
                if cancel_event is not None and cancel_event.is_set():
                    raise asyncio.CancelledError()
                _emit_progress(
                    on_progress,
                    f"Coarse mapping {ws_title} ({completed_units + 1}/{total_units})...",
                    None,
                    "coarse_mapping",
                    indeterminate=False,
                    current=completed_units,
                    total=total_units,
                    unit="units",
                )
                c_res = await run_coarse_mapping_for_book(
                    syllabus_id,
                    ws,
                    resolved_pid,
                    route_id=route_id,
                    llm_client=client,
                    db=database,
                )
                completed_units += 1
                total_created += int(c_res["created"])
                total_updated += int(c_res["updated"])
                book_entry["coarse"] = {
                    "created": c_res["created"],
                    "updated": c_res["updated"],
                    "total": c_res["total"],
                }
                _emit_progress(
                    on_progress,
                    f"Coarse mapped {ws_title} ({completed_units}/{total_units}).",
                    None,
                    "coarse_mapping",
                    indeterminate=False,
                    current=completed_units,
                    total=total_units,
                    unit="units",
                )

            for ch_no in target_chs:
                if cancel_event is not None and cancel_event.is_set():
                    raise asyncio.CancelledError()
                _emit_progress(
                    on_progress,
                    f"Refined mapping {ws_title} Ch.{ch_no} ({completed_units + 1}/{total_units})...",
                    None,
                    "refined_mapping",
                    indeterminate=False,
                    current=completed_units,
                    total=total_units,
                    unit="units",
                )
                r_res = await run_refined_mapping_for_chapter(
                    syllabus_id,
                    ws,
                    ch_no,
                    resolved_pid,
                    route_id=route_id,
                    llm_client=client,
                    db=database,
                )
                completed_units += 1
                total_created += int(r_res["created"])
                total_updated += int(r_res["updated"])
                book_entry["refined"].append(
                    {
                        "chapter_no": ch_no,
                        "source_version": r_res["source_version"],
                        "created": r_res["created"],
                        "updated": r_res["updated"],
                        "total": r_res["total"],
                    }
                )
                _emit_progress(
                    on_progress,
                    f"Refined mapped {ws_title} Ch.{ch_no} ({completed_units}/{total_units}).",
                    None,
                    "refined_mapping",
                    indeterminate=False,
                    current=completed_units,
                    total=total_units,
                    unit="units",
                )

            results.append(book_entry)
    except asyncio.CancelledError:
        if should_rollback and should_rollback():
            _restore_mappings_snapshot(database, syllabus_id, snapshot, dedup_ws_ids)
            _emit_progress(on_progress, "Rolled back partial mappings.", None, "cancelled")
        else:
            _emit_progress(on_progress, "Cancelled; kept completed mappings.", None, "cancelled")
        raise

    return {
        "syllabus_id": syllabus_id,
        "mode": mode,
        "profile_id": resolved_pid,
        "total_created": total_created,
        "total_updated": total_updated,
        "total_processed": total_created + total_updated,
        "results": results,
        "warnings": warnings,
    }


def render_syllabus_mapping_outline(
    syllabus_id: str,
    *,
    route_id: str = "",
    workspace_ids: list[str] | None = None,
    include_unconfirmed: bool = True,
    db: HeronDB | None = None,
) -> tuple[str, dict[str, Any]]:
    """Render syllabus-centric Mapping Outline Markdown with heron_managed: true frontmatter."""
    database = db or get_db()
    row = database.get_syllabus(syllabus_id)
    if not row:
        raise LookupError(f"Syllabus '{syllabus_id}' not found.")

    title = str(row.get("title") or syllabus_id).strip()
    subject = str(row.get("subject") or "General").strip() or "General"
    parts = database.list_syllabus_parts(syllabus_id)
    route_name = ""
    effective_route_id = ""

    if parts:
        target_route = None
        if route_id:
            cand = database.get_syllabus_route(route_id)
            if not cand or str(cand.get("syllabus_id") or "") != syllabus_id:
                raise LookupError(f"Syllabus route '{route_id}' not found.")
            target_route = cand
        else:
            target_route = database.get_active_syllabus_route(syllabus_id)
        if target_route is not None:
            selected_part_ids = list(target_route.get("part_ids") or [])
            effective_route_id = str(target_route.get("id") or "")
            route_name = str(target_route.get("name") or "")
        else:
            selected_part_ids = [str(p["id"]) for p in parts]
        selected_set = set(selected_part_ids)
        part_code_by_id = {str(p["id"]): str(p.get("part_code") or "") for p in parts}
        is_multi_part = len(parts) > 1
        raw_pts = database.list_syllabus_library_points(syllabus_id, part_ids=selected_part_ids)
        grouped_parts: list[tuple[dict[str, Any] | None, list[dict[str, Any]]]] = []
        pts_by_part: dict[str, list[dict[str, Any]]] = {}
        for pt in raw_pts:
            pid = str(pt.get("part_id") or "")
            pcode = str(pt.get("part_code") or part_code_by_id.get(pid, "")).strip()
            code = str(pt.get("code") or "").strip()
            pts_by_part.setdefault(pid, []).append(
                {
                    "point_id": str(pt.get("point_id") or ""),
                    "code": code,
                    "display_code": f"{pcode}:{code}" if (is_multi_part and pcode and code) else code,
                    "title": str(pt.get("title") or "").strip(),
                    "description": str(pt.get("description") or "").strip(),
                }
            )
        for p in parts:
            pid = str(p["id"])
            if pid in selected_set:
                grouped_parts.append((p, pts_by_part.get(pid, [])))
    else:
        library = load_library_syllabus(syllabus_id, database) or {"points": []}
        flat_pts = [
            {
                "point_id": str(pt.get("point_id") or pt.get("code") or "").strip(),
                "code": str(pt.get("code") or "").strip(),
                "display_code": str(pt.get("code") or "").strip(),
                "title": str(pt.get("title") or "").strip(),
                "description": str(pt.get("description") or "").strip(),
            }
            for pt in (library.get("points") or [])
        ]
        grouped_parts = [(None, flat_pts)]

    ws_titles = {
        str(ws["id"]): str(ws.get("title") or ws.get("slug") or ws["id"])
        for ws in database.list_workspaces(module_type="textbook")
    }
    raw_mappings = mapping_store.list_by_target(
        database,
        target_type="syllabus_point",
        target_scope_id=syllabus_id,
        exclude_statuses=["rejected"],
    )
    ws_filter = {str(w).strip() for w in (workspace_ids or []) if str(w).strip()}
    if ws_filter:
        raw_mappings = [m for m in raw_mappings if str(m.get("source_workspace_id") or "") in ws_filter]
    if not include_unconfirmed:
        raw_mappings = [m for m in raw_mappings if m.get("status") == "confirmed"]

    by_point: dict[str, list[dict[str, Any]]] = {}
    for m in raw_mappings:
        by_point.setdefault(str(m.get("target_id") or ""), []).append(m)

    now = _now_iso()
    doc_id = f"doc-sylmap-{syllabus_id}"
    lines: list[str] = [
        "---",
        "heron_managed: true",
        f'heron_doc_id: "{doc_id}"',
        'module: "syllabus_map"',
        f'subject: "{subject}"',
        f'syllabus_id: "{syllabus_id}"',
    ]
    if effective_route_id:
        lines.append(f'route_id: "{effective_route_id}"')
    lines.extend(
        [
            f'updated_at: "{now}"',
            "---",
            "",
            f"# Syllabus Mapping Outline: {title}",
            "",
        ]
    )
    if route_name:
        lines.append(f"> **Route:** {route_name}")
        lines.append("")

    total_points = 0
    covered_points = 0
    refined_points = 0
    coarse_points = 0
    mapping_count = 0
    uncovered_points: list[dict[str, Any]] = []
    all_point_ids: list[str] = []

    for part, pts in grouped_parts:
        if part is not None:
            pcode = str(part.get("part_code") or "")
            ptitle = str(part.get("title") or pcode)
            lines.append(f"## {pcode} — {ptitle}")
            lines.append("")
        else:
            lines.append("## Syllabus Knowledge Points & Textbook Mapping")
            lines.append("")

        for pt in pts:
            total_points += 1
            pid = pt["point_id"]
            if pid:
                all_point_ids.append(pid)
            hits = by_point.get(pid) or []
            if not hits:
                uncovered_points.append(pt)
                continue

            covered_points += 1
            if any(h.get("match_level") in ("refined", "direct") for h in hits):
                refined_points += 1
            else:
                coarse_points += 1

            lines.append(f"### [{pt['display_code']}] {pt['title']}")
            if pt.get("description"):
                lines.append(f"*{pt['description']}*")
            lines.append("")

            hits_sorted = sorted(
                hits,
                key=lambda h: (
                    0 if h.get("match_level") == "refined" else 1,
                    ws_titles.get(str(h.get("source_workspace_id") or ""), "").casefold(),
                    _chapter_sort_key(str(h.get("source_chapter_no") or "")),
                    str(h.get("source_id") or ""),
                ),
            )
            for idx, h in enumerate(hits_sorted, start=1):
                mapping_count += 1
                ev = h.get("evidence") if isinstance(h.get("evidence"), dict) else {}
                ws_id = str(h.get("source_workspace_id") or "")
                book_label = str(ev.get("workspace_title") or ws_titles.get(ws_id) or ws_id)
                ch_no = str(h.get("source_chapter_no") or ev.get("chapter_no") or "")
                ml = str(h.get("match_level") or "coarse")
                status = str(h.get("status") or "suggested")
                role = str(h.get("role") or "primary")
                tag = f"`[{ml} · {status} · {role}]`"
                if ml == "refined":
                    link = str(ev.get("obsidian_link") or ev.get("kp_title") or h.get("source_id") or "")
                    pg = str(ev.get("pages_str") or "")
                    if not pg and isinstance(ev.get("pages"), list):
                        pg = _format_pages_str(ev["pages"])
                    pg_part = f" ({pg})" if pg else ""
                    note_part = f" — {ev['note']}" if ev.get("note") else ""
                    ch_part = f" Ch.{ch_no}" if ch_no else ""
                    lines.append(f"{idx}. {tag} **{book_label}**{ch_part}: {link}{pg_part}{note_part}")
                else:
                    sec_label = str(ev.get("section_label") or ev.get("chapter_title") or f"Chapter {ch_no}")
                    note_part = f" — {ev['note']}" if ev.get("note") else ""
                    ch_part = f"Chapter {ch_no} · " if ch_no else ""
                    lines.append(f"{idx}. {tag} **{book_label}**: {ch_part}{sec_label}{note_part}")
            lines.append("")

    lines.append("## Uncovered Syllabus Points")
    lines.append("")
    if uncovered_points:
        for idx, pt in enumerate(uncovered_points, start=1):
            desc = f" — {pt['description']}" if pt.get("description") else ""
            lines.append(f"{idx}. **[{pt['display_code']}] {pt['title']}**{desc}")
    else:
        lines.append("*All syllabus points in scope have at least one matching textbook reference.*")
    lines.append("")

    stats = {
        "total_points": total_points,
        "covered_points": covered_points,
        "refined_points": refined_points,
        "coarse_points": coarse_points,
        "uncovered_points": len(uncovered_points),
        "mapping_count": mapping_count,
        "route_id": effective_route_id,
        "route_name": route_name,
        "syllabus_refs": all_point_ids,
    }
    return "\n".join(lines).strip() + "\n", stats


def generate_and_publish_syllabus_outline(
    syllabus_id: str,
    *,
    route_id: str = "",
    workspace_ids: list[str] | None = None,
    include_unconfirmed: bool = True,
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Generate <syllabus_dir>/output/Syllabus_Mapping_Outline.md + manifest.json (ADR-002) and publish to Vault."""
    database = db or get_db()
    row = database.get_syllabus(syllabus_id)
    if not row:
        raise LookupError(f"Syllabus '{syllabus_id}' not found.")

    outline_md, stats = render_syllabus_mapping_outline(
        syllabus_id,
        route_id=route_id,
        workspace_ids=workspace_ids,
        include_unconfirmed=include_unconfirmed,
        db=database,
    )
    syllabus_refs = stats.pop("syllabus_refs", [])

    sdir = syllabus_dir(syllabus_id, database)
    out_dir = sdir / "output"
    os.makedirs(out_dir, exist_ok=True)
    outline_path = out_dir / "Syllabus_Mapping_Outline.md"
    outline_path.write_text(outline_md, encoding="utf-8")

    title = str(row.get("title") or syllabus_id).strip()
    subject = str(row.get("subject") or "General").strip() or "General"
    safe_title = _safe_folder_name(title, syllabus_id)
    doc_id = f"doc-sylmap-{syllabus_id}"
    vault_rel_path = f"{subject}/00_Syllabus_Maps/{safe_title} - Syllabus Mapping Outline.md"

    manifest = {
        "schema": 1,
        "workspace_id": syllabus_id,
        "module_type": "syllabus",
        "slug": safe_title,
        "title": title,
        "subject": subject,
        "updated_at": _now_iso(),
        "documents": [
            {
                "doc_id": doc_id,
                "doc_type": "syllabus_map",
                "source_rel_path": "Syllabus_Mapping_Outline.md",
                "vault_rel_path": vault_rel_path,
                "syllabus_refs": syllabus_refs,
            }
        ],
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    pub_result = publish_workspace_output(out_dir, db=database)
    return {
        "syllabus_id": syllabus_id,
        "output_path": str(outline_path),
        "manifest_path": str(manifest_path),
        "manifest": manifest,
        "stats": stats,
        "publish": pub_result,
    }
