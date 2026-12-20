"""Global Syllabus Library: shared syllabi, workspace binding, legacy migration, and cross-book coverage."""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.core import mapping_store
from backend.core.archive import ARCHIVE_META_FILENAME, move_to_archive
from backend.core.db import HeronDB, get_db
from backend.core.ocr_providers import load_ocr_output_dir
from backend.modules.textbook.state import load_state, save_state


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _safe_folder_name(title: str, fallback: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (title or "").strip())
    cleaned = cleaned.strip(" .")
    return cleaned or fallback


def normalize_syllabus_title(title: str) -> str:
    """Case/whitespace-insensitive key used for syllabus title uniqueness."""
    return (title or "").strip().casefold()


def find_syllabus_title_conflict(
    title: str, exclude_id: str = "", db: HeronDB | None = None
) -> dict[str, Any] | None:
    """Return another syllabus whose normalized title equals *title*, if any."""
    database = db or get_db()
    key = normalize_syllabus_title(title)
    for row in database.list_syllabi():
        if exclude_id and row["id"] == exclude_id:
            continue
        if normalize_syllabus_title(str(row.get("title") or "")) == key:
            return row
    return None


def _dir_owner(path: Path) -> str:
    """Return the syllabus_id recorded in path/syllabus.json, or '' when unknown."""
    meta_path = path / "syllabus.json"
    if not meta_path.is_file():
        return ""
    try:
        data = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("syllabus_id") or "")


def find_syllabus_dir(syllabus_id: str, db: HeronDB | None = None) -> Path | None:
    """Resolve an existing syllabus directory without creating anything.

    Uses the same legacy-by-id and syllabus.json owner rules as ``syllabus_dir``
    and returns ``None`` when no directory exists for this syllabus.
    """
    database = db or get_db()
    root = database.get_data_root() / "workspaces" / "syllabus"
    if not root.is_dir():
        return None
    # 1. Existing directory by id (legacy compatibility)
    legacy = root / syllabus_id
    if legacy.is_dir():
        return legacy
    row = database.get_syllabus(syllabus_id)
    title = str((row or {}).get("title") or "").strip()
    safe_name = _safe_folder_name(title, syllabus_id) if title else ""
    # 2. Existing directory whose syllabus.json names this syllabus as owner.
    #    This survives title renames (including suffixed folder names).
    candidates: list[Path] = []
    if safe_name:
        candidates = [root / safe_name, root / f"{safe_name}_{syllabus_id[-6:]}"]
        for candidate in candidates:
            if candidate.is_dir() and _dir_owner(candidate) == syllabus_id:
                return candidate
    for child in sorted(root.iterdir(), key=lambda p: p.name.casefold()):
        if child.name.casefold() == "archived" or not child.is_dir() or child in candidates:
            continue
        if _dir_owner(child) == syllabus_id:
            return child
    # 3. Fallback for pre-existing unowned directories created without syllabus.json
    #    (e.g. newly created / OCR-digitized / TOC-sliced syllabi before Step 3).
    for candidate in candidates:
        if (
            candidate.name.casefold() != "archived"
            and candidate.is_dir()
            and _dir_owner(candidate) == ""
        ):
            return candidate
    return None


def _ensure_syllabus_meta_stub(sdir: Path, syllabus_id: str, row: dict[str, Any] | None) -> None:
    """Persist a lightweight syllabus.json ownership stub if missing for a DB-backed syllabus."""
    if not row:
        return
    meta_path = sdir / "syllabus.json"
    if meta_path.exists():
        return
    stub = {
        "syllabus_id": syllabus_id,
        "syllabus_title": str(row.get("title") or "").strip(),
        "subject": str(row.get("subject") or ""),
        "points": [],
    }
    meta_path.write_text(json.dumps(stub, ensure_ascii=False, indent=2), encoding="utf-8")


def syllabus_dir(syllabus_id: str, db: HeronDB | None = None) -> Path:
    database = db or get_db()
    root = database.get_data_root() / "workspaces" / "syllabus"
    os.makedirs(root, exist_ok=True)
    row = database.get_syllabus(syllabus_id)
    found = find_syllabus_dir(syllabus_id, database)
    if found is not None:
        _ensure_syllabus_meta_stub(found, syllabus_id, row)
        return found
    title = str((row or {}).get("title") or "").strip()
    safe_name = _safe_folder_name(title, syllabus_id) if title else ""
    # 3. Directory named after the syllabus title (create when nothing exists yet)
    if safe_name:
        named = root / safe_name
        if named.exists():
            owner = _dir_owner(named)
            if owner and owner != syllabus_id:
                named = root / f"{safe_name}_{syllabus_id[-6:]}"
        os.makedirs(named, exist_ok=True)
        _ensure_syllabus_meta_stub(named, syllabus_id, row)
        return named
    legacy = root / syllabus_id
    os.makedirs(legacy, exist_ok=True)
    _ensure_syllabus_meta_stub(legacy, syllabus_id, row)
    return legacy


def _write_json_atomic(path: Path, payload: dict[str, Any]) -> None:
    """Atomically write JSON to *path* using a sibling temp file + os.replace."""
    os.makedirs(path.parent, exist_ok=True)
    tmp_path = path.with_suffix(path.suffix + ".tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, path)


def _format_v2_points(
    raw_points: list[dict[str, Any]], part_code_by_id: dict[str, str]
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for pt in raw_points:
        pid = str(pt.get("part_id") or "")
        out.append(
            {
                "point_id": str(pt.get("point_id") or ""),
                "part_id": pid,
                "part_code": str(pt.get("part_code") or part_code_by_id.get(pid, "")),
                "topic_code": str(pt.get("topic_code") or ""),
                "topic_title": str(pt.get("topic_title") or ""),
                "code": str(pt.get("code") or ""),
                "parent_code": str(pt.get("parent_code") or ""),
                "title": str(pt.get("title") or ""),
                "description": str(pt.get("description") or ""),
                "guidance": str(pt.get("guidance") or ""),
                "pdf_pages": list(pt.get("pdf_pages") or []),
            }
        )
    return out


def validate_syllabus_route(
    syllabus: dict[str, Any], parts: list[dict[str, Any]], part_ids: list[str]
) -> dict[str, Any]:
    """Perform non-blocking validation of a syllabus route selection."""
    parts_by_id = {str(p["id"]): p for p in parts if p.get("id")}
    selected_part_ids: list[str] = []
    seen: set[str] = set()
    for pid in part_ids or []:
        spid = str(pid or "").strip()
        if spid and spid not in seen:
            seen.add(spid)
            selected_part_ids.append(spid)
    selected_set = set(selected_part_ids)

    warnings: list[dict[str, Any]] = []
    unknown_ids = [pid for pid in selected_part_ids if pid not in parts_by_id]
    for uid in unknown_ids:
        warnings.append(
            {
                "code": "unknown_part",
                "severity": "warning",
                "part_id": uid,
                "message": f"Selected part '{uid}' does not exist in this syllabus.",
            }
        )

    missing_compulsory: list[str] = []
    for p in parts:
        if p.get("requirement") == "compulsory" and str(p["id"]) not in selected_set:
            label = str(p.get("part_code") or p["id"])
            missing_compulsory.append(label)
            warnings.append(
                {
                    "code": "missing_compulsory",
                    "severity": "warning",
                    "part_id": str(p["id"]),
                    "part_code": str(p.get("part_code") or ""),
                    "message": f"Missing compulsory part: {label} ({p.get('title') or label}).",
                }
            )

    missing_prerequisites: list[dict[str, str]] = []
    for pid in selected_part_ids:
        part = parts_by_id.get(pid)
        if not part:
            continue
        pcode = str(part.get("part_code") or pid)
        for req_id in part.get("requires_part_ids") or []:
            sreq = str(req_id or "").strip()
            if not sreq or sreq in selected_set:
                continue
            req_part = parts_by_id.get(sreq)
            req_code = str(req_part.get("part_code") if req_part else sreq)
            missing_prerequisites.append(
                {
                    "part_id": pid,
                    "part_code": pcode,
                    "requires_part_id": sreq,
                    "requires_part_code": req_code,
                }
            )
            warnings.append(
                {
                    "code": "missing_prerequisite",
                    "severity": "warning",
                    "part_id": pid,
                    "part_code": pcode,
                    "requires_part_id": sreq,
                    "requires_part_code": req_code,
                    "message": f"Part {pcode} requires prerequisite part {req_code}.",
                }
            )

    rules = syllabus.get("route_rules") if isinstance(syllabus.get("route_rules"), dict) else {}
    optional_parts = [p for p in parts if p.get("requirement") == "optional"]
    selected_optional = [
        parts_by_id[pid]
        for pid in selected_part_ids
        if pid in parts_by_id and parts_by_id[pid].get("requirement") == "optional"
    ]
    optional_count = len(selected_optional)

    min_opt_raw = rules.get("min_optional")
    try:
        min_optional = int(min_opt_raw) if min_opt_raw is not None else 0
    except (TypeError, ValueError):
        min_optional = 0

    max_rec_raw = rules.get("max_recommended_optional")
    if max_rec_raw is None:
        max_rec_raw = rules.get("recommended_optional")
    if max_rec_raw is None:
        max_rec_raw = rules.get("max_optional")
    max_recommended_optional: int | None
    if max_rec_raw is not None:
        try:
            max_recommended_optional = int(max_rec_raw)
        except (TypeError, ValueError):
            max_recommended_optional = None
    else:
        max_recommended_optional = 2 if len(optional_parts) > 2 else None

    if "allow_extra_optional" in rules:
        allow_extra_optional = bool(rules.get("allow_extra_optional"))
    elif "allow_extra" in rules:
        allow_extra_optional = bool(rules.get("allow_extra"))
    else:
        allow_extra_optional = True

    below_min = min_optional > 0 and optional_count < min_optional
    if below_min:
        warnings.append(
            {
                "code": "below_min_optional",
                "severity": "warning",
                "optional_count": optional_count,
                "min_optional": min_optional,
                "message": f"Selected {optional_count} optional part(s); recommended minimum is {min_optional}.",
            }
        )

    is_over_selected = bool(
        max_recommended_optional is not None and optional_count > max_recommended_optional
    )
    if is_over_selected:
        warnings.append(
            {
                "code": "over_selected",
                "severity": "info" if allow_extra_optional else "warning",
                "allow_extra_optional": allow_extra_optional,
                "optional_count": optional_count,
                "max_recommended_optional": max_recommended_optional,
                "message": (
                    f"Selected {optional_count} optional parts (more than the recommended "
                    f"{max_recommended_optional}); extra optional parts are "
                    f"{'allowed' if allow_extra_optional else 'discouraged'}."
                ),
            }
        )

    valid = (
        not unknown_ids
        and not missing_compulsory
        and not missing_prerequisites
        and not below_min
        and (allow_extra_optional or not is_over_selected)
    )
    return {
        "valid": valid,
        "warnings": warnings,
        "selected_part_ids": selected_part_ids,
        "missing_compulsory": missing_compulsory,
        "missing_prerequisites": missing_prerequisites,
        "optional_count": optional_count,
        "is_over_selected": is_over_selected,
        "allow_extra_optional": allow_extra_optional,
    }


def sync_syllabus_json_v2(syllabus_id: str, db: HeronDB | None = None) -> dict[str, Any]:
    """Assemble authoritative v2 syllabus data from SQLite and atomically write syllabus.json."""
    database = db or get_db()
    row = database.get_syllabus(syllabus_id)
    if not row:
        raise FileNotFoundError(f"Syllabus '{syllabus_id}' not found.")
    parts = database.list_syllabus_parts(syllabus_id)
    routes = database.list_syllabus_routes(syllabus_id)
    raw_points = database.list_syllabus_library_points(syllabus_id)
    part_code_by_id = {str(p["id"]): str(p.get("part_code") or "") for p in parts}
    points_out = _format_v2_points(raw_points, part_code_by_id)
    active_route = next((r for r in routes if r.get("is_active")), None)

    payload: dict[str, Any] = {
        "schema_version": 2,
        "syllabus_id": syllabus_id,
        "syllabus_title": str(row.get("title") or "").strip(),
        "subject": str(row.get("subject") or ""),
        "exam_board": str(row.get("exam_board") or ""),
        "spec_code": str(row.get("spec_code") or ""),
        "spec_version": str(row.get("spec_version") or ""),
        "route_rules": row.get("route_rules") if isinstance(row.get("route_rules"), dict) else {},
        "parts": parts,
        "routes": routes,
        "active_route_id": str(active_route["id"]) if active_route else "",
        "points": points_out,
    }
    sdir = syllabus_dir(syllabus_id, database)
    _write_json_atomic(sdir / "syllabus.json", payload)
    return payload


def load_library_syllabus(syllabus_id: str, db: HeronDB | None = None) -> dict[str, Any] | None:
    """Load syllabus metadata, parts, routes, and points (DB-authoritative for v2; legacy v1 compatible).

    Strictly read-only: never creates directories on disk.
    """
    database = db or get_db()
    row = database.get_syllabus(syllabus_id)
    parts = database.list_syllabus_parts(syllabus_id) if row else []
    routes = database.list_syllabus_routes(syllabus_id) if row else []
    db_points = database.list_syllabus_library_points(syllabus_id) if row else []

    sdir = find_syllabus_dir(syllabus_id, database)
    disk_data: dict[str, Any] | None = None
    if sdir is not None:
        path = sdir / "syllabus.json"
        if path.exists():
            try:
                parsed = json.loads(path.read_text(encoding="utf-8"))
                disk_data = parsed if isinstance(parsed, dict) else None
            except (OSError, json.JSONDecodeError):
                disk_data = None

    is_v2 = bool(
        parts
        or db_points
        or (row and int(row.get("schema_version") or 1) >= 2)
        or (disk_data and int(disk_data.get("schema_version") or 1) >= 2)
    )

    if is_v2 and row is not None:
        part_code_by_id = {str(p["id"]): str(p.get("part_code") or "") for p in parts}
        if db_points or parts:
            points_out = _format_v2_points(db_points, part_code_by_id)
        else:
            points_out = list((disk_data or {}).get("points") or [])
        active_route = next((r for r in routes if r.get("is_active")), None)
        route_validation = None
        if parts:
            selected_ids = (
                list(active_route.get("part_ids") or [])
                if active_route
                else [str(p["id"]) for p in parts]
            )
            route_validation = validate_syllabus_route(row, parts, selected_ids)
        return {
            "schema_version": max(2, int(row.get("schema_version") or 2)),
            "syllabus_id": syllabus_id,
            "syllabus_title": str(row.get("title") or (disk_data or {}).get("syllabus_title") or "").strip(),
            "subject": str(row.get("subject") or (disk_data or {}).get("subject") or ""),
            "exam_board": str(row.get("exam_board") or (disk_data or {}).get("exam_board") or ""),
            "spec_code": str(row.get("spec_code") or (disk_data or {}).get("spec_code") or ""),
            "spec_version": str(row.get("spec_version") or (disk_data or {}).get("spec_version") or ""),
            "route_rules": (
                row.get("route_rules")
                if isinstance(row.get("route_rules"), dict)
                else ((disk_data or {}).get("route_rules") or {})
            ),
            "parts": parts,
            "routes": routes,
            "active_route": active_route,
            "active_route_id": str(active_route["id"]) if active_route else "",
            "route_validation": route_validation,
            "points": points_out,
        }

    if disk_data is None:
        return None

    return {
        **disk_data,
        "schema_version": int(disk_data.get("schema_version") or (row or {}).get("schema_version") or 1),
        "syllabus_id": str(disk_data.get("syllabus_id") or syllabus_id),
        "syllabus_title": str(disk_data.get("syllabus_title") or (row or {}).get("title") or ""),
        "subject": str(disk_data.get("subject") or (row or {}).get("subject") or ""),
        "exam_board": str(disk_data.get("exam_board") or (row or {}).get("exam_board") or ""),
        "spec_code": str(disk_data.get("spec_code") or (row or {}).get("spec_code") or ""),
        "spec_version": str(disk_data.get("spec_version") or (row or {}).get("spec_version") or ""),
        "route_rules": (
            disk_data.get("route_rules")
            if isinstance(disk_data.get("route_rules"), dict)
            else ((row or {}).get("route_rules") or {})
        ),
        "parts": list(disk_data.get("parts") or []),
        "routes": list(disk_data.get("routes") or []),
        "active_route": disk_data.get("active_route"),
        "active_route_id": str(disk_data.get("active_route_id") or ""),
        "route_validation": disk_data.get("route_validation"),
        "points": list(disk_data.get("points") or []),
    }


def recover_raw_md_from_ocr(sdir: Path) -> str:
    """Re-render raw.md from sdir/ocr when raw.md is missing or whitespace-only."""
    ocr_dir = sdir / "ocr"
    if not ocr_dir.is_dir():
        return ""
    try:
        md_text, _meta = load_ocr_output_dir(ocr_dir)
    except Exception:
        return ""
    if not md_text or not md_text.strip():
        return ""
    (sdir / "raw.md").write_text(md_text, encoding="utf-8")
    return md_text


def _ensure_raw_md(sdir: Path) -> str:
    raw_path = sdir / "raw.md"
    if raw_path.exists():
        text = raw_path.read_text(encoding="utf-8")
        if text.strip():
            return text
    return recover_raw_md_from_ocr(sdir)


def load_syllabus_artifacts(syllabus_id: str, db: HeronDB | None = None) -> dict[str, Any]:
    """Return status flags and TOC structure for a syllabus directory."""
    sdir = find_syllabus_dir(syllabus_id, db)
    if sdir is None:
        return {
            "has_raw_md": False,
            "has_toc_md": False,
            "has_points_md": False,
            "toc": [],
        }
    raw_text = _ensure_raw_md(sdir)
    toc_path = sdir / "toc.json"
    sections: list[dict[str, Any]] = []
    if toc_path.exists():
        try:
            sections = json.loads(toc_path.read_text(encoding="utf-8")).get("sections") or []
        except json.JSONDecodeError:
            sections = []
    return {
        "has_raw_md": bool(raw_text.strip()),
        "has_toc_md": (sdir / "toc_raw.md").exists(),
        "has_points_md": (sdir / "Syllabus_Points.md").exists(),
        "toc": sections,
    }


def load_syllabus_markdown(syllabus_id: str, kind: str = "points", db: HeronDB | None = None) -> str:
    """Read Syllabus_Points.md (kind='points'), raw.md ('raw'), or toc_raw.md ('toc')."""
    sdir = find_syllabus_dir(syllabus_id, db)
    if sdir is None:
        return ""
    if kind == "raw":
        return _ensure_raw_md(sdir)
    mapping = {
        "points": sdir / "Syllabus_Points.md",
        "toc": sdir / "toc_raw.md",
    }
    target = mapping.get(kind)
    if not target or not target.exists():
        return ""
    return target.read_text(encoding="utf-8")


def _normalize_points(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    seen: set[str] = set()
    out: list[dict[str, Any]] = []
    for pt in points:
        code = str(pt.get("code", "")).strip()
        title = str(pt.get("title", "")).strip()
        if not code or not title or code in seen:
            continue
        seen.add(code)
        out.append(
            {
                "code": code,
                "parent_code": str(pt.get("parent_code", "")).strip(),
                "title": title,
                "description": str(pt.get("description", "")).strip(),
            }
        )
    return out


def _same_directory(a: Path, b: Path) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return a == b


def _rewrite_path_prefix(path_str: str, old_dir: Path, new_dir: Path) -> str:
    """Rewrite *path_str* onto *new_dir* when it points inside *old_dir*."""
    if not path_str:
        return path_str
    try:
        rel = Path(path_str).resolve().relative_to(old_dir.resolve())
    except (OSError, ValueError):
        old_str = str(old_dir)
        if path_str == old_str:
            return str(new_dir)
        for sep in ("/", "\\"):
            if path_str.startswith(old_str + sep):
                return str(new_dir) + path_str[len(old_str):]
        return path_str
    return str(new_dir / rel)


def _choose_syllabus_target_dir(root: Path, cur_dir: Path, title: str, syllabus_id: str) -> Path:
    """Pick the folder for *title*; returns *cur_dir* when it should stay in place."""
    safe_name = _safe_folder_name(title, syllabus_id)
    base = root / safe_name
    if base.exists() and _same_directory(base, cur_dir):
        # Same folder, possibly differing only in letter case.
        return base
    if not base.exists():
        return base
    if _dir_owner(base) == syllabus_id:
        # A duplicate folder already claims this syllabus; keep using the current one.
        return cur_dir
    # Base name belongs to another syllabus: use the consistent suffix scheme.
    suffixed = root / f"{safe_name}_{syllabus_id[-6:]}"
    if suffixed.exists() and not _same_directory(suffixed, cur_dir):
        if _dir_owner(suffixed) == syllabus_id:
            return cur_dir
        raise OSError(f"Syllabus folder '{suffixed.name}' already exists")
    return suffixed


def _restore_workspace_materializations(
    workspaces: list[dict[str, Any]], library: dict[str, Any], database: HeronDB
) -> None:
    """Best-effort re-materialization of bound workspaces from an older library snapshot."""
    for ws in workspaces:
        try:
            _write_workspace_materialization(ws, library, database)
        except Exception:
            pass


def _rollback_library_save(
    database: HeronDB,
    syllabus_id: str,
    old_dir: Path,
    cur_dir: Path,
    renamed: bool,
    old_row: dict[str, Any],
    old_library: dict[str, Any] | None,
    old_meta_text: str | None,
    bound_workspaces: list[dict[str, Any]],
) -> None:
    """Best-effort rollback of a failed save_library_syllabus transaction."""
    # 1. Restore the DB row first so workspace state picks up the old source_file.
    if old_row:
        try:
            database.update_syllabus(
                syllabus_id,
                title=old_row.get("title"),
                subject=old_row.get("subject"),
                source_file=old_row.get("source_file"),
                status=old_row.get("status"),
                point_count=old_row.get("point_count"),
            )
        except Exception:
            pass
    # 2. Restore the folder name, then the old syllabus.json content.
    if renamed:
        try:
            cur_dir.rename(old_dir)
        except OSError:
            pass
    meta_dir = old_dir if old_dir.is_dir() else cur_dir
    try:
        meta_path = meta_dir / "syllabus.json"
        if old_meta_text is None:
            if meta_path.exists():
                meta_path.unlink()
        else:
            meta_path.write_text(old_meta_text, encoding="utf-8")
    except OSError:
        pass
    # 3. Restore bound workspace state from the old library data without going
    #    through the public materialize hook (which may be the failing step).
    restore_library = old_library or {
        "syllabus_id": syllabus_id,
        "syllabus_title": str(old_row.get("title") or ""),
        "subject": str(old_row.get("subject") or ""),
        "points": [],
    }
    _restore_workspace_materializations(bound_workspaces, restore_library, database)


def save_library_syllabus(
    syllabus_id: str,
    title: str,
    subject: str,
    points: list[dict[str, Any]],
    source_file: str | None = None,
    status: str = "done",
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Persist library points + metadata, then re-sync every workspace bound to this syllabus.

    A title change renames the syllabus folder before the new title is committed
    to the database; source paths inside the old folder are rewritten to the new
    folder path. Folder/content/DB/workspace changes roll back together when any
    step, including the bound-workspace sync, fails.
    """
    database = db or get_db()
    normalized = _normalize_points(points)
    existing = database.get_syllabus(syllabus_id) or {}
    final_title = title.strip() or existing.get("title") or f"{subject} Syllabus"
    final_subject = subject or existing.get("subject", "")
    effective_source = (
        source_file if source_file is not None else str(existing.get("source_file") or "")
    )
    existing_parts = database.list_syllabus_parts(syllabus_id) if existing else []
    is_v2_save = bool(
        existing_parts
        or (existing and int(existing.get("schema_version") or 1) >= 2)
    )
    if is_v2_save and existing_parts:
        parts_by_id = {str(p["id"]): p for p in existing_parts}
        parts_by_code = {str(p.get("part_code") or ""): p for p in existing_parts if p.get("part_code")}
        existing_db_pts = database.list_syllabus_library_points(syllabus_id)
        existing_by_pid = {str(p["point_id"]): p for p in existing_db_pts if p.get("point_id")}
        existing_by_key = {
            (str(p["part_id"]), str(p["code"])): p for p in existing_db_pts
        }
        v2_rows: list[dict[str, Any]] = []
        seen_keys: set[tuple[str, str]] = set()
        for idx, pt in enumerate(points):
            raw_code = str(pt.get("raw_code") or pt.get("code") or "").strip()
            title_val = str(pt.get("title") or "").strip()
            if not raw_code or not title_val:
                continue
            part_id = str(pt.get("part_id") or "").strip()
            if part_id not in parts_by_id:
                incoming_pid = str(pt.get("point_id") or "").strip()
                if incoming_pid in existing_by_pid:
                    part_id = str(existing_by_pid[incoming_pid]["part_id"])
                elif ":" in raw_code:
                    prefix, rest = raw_code.split(":", 1)
                    if prefix in parts_by_code and rest.strip():
                        part_id = str(parts_by_code[prefix]["id"])
                        raw_code = rest.strip()
                elif len(existing_parts) == 1:
                    part_id = str(existing_parts[0]["id"])
            if part_id not in parts_by_id:
                continue
            key = (part_id, raw_code)
            if key in seen_keys:
                continue
            seen_keys.add(key)
            prev = existing_by_pid.get(str(pt.get("point_id") or "")) or existing_by_key.get(key) or {}
            v2_rows.append(
                {
                    "point_id": str(pt.get("point_id") or prev.get("point_id") or ""),
                    "part_id": part_id,
                    "topic_code": str(pt.get("topic_code") if "topic_code" in pt else prev.get("topic_code") or ""),
                    "topic_title": str(pt.get("topic_title") if "topic_title" in pt else prev.get("topic_title") or ""),
                    "code": raw_code,
                    "parent_code": str(pt.get("parent_code") if "parent_code" in pt else prev.get("parent_code") or ""),
                    "title": title_val,
                    "description": str(pt.get("description") if "description" in pt else prev.get("description") or ""),
                    "guidance": str(pt.get("guidance") if "guidance" in pt else prev.get("guidance") or ""),
                    "pdf_pages": list(pt["pdf_pages"]) if "pdf_pages" in pt and isinstance(pt["pdf_pages"], list) else list(prev.get("pdf_pages") or []),
                    "sort_order": idx,
                }
            )
        part_code_by_id = {str(p["id"]): str(p.get("part_code") or "") for p in existing_parts}
        routes = database.list_syllabus_routes(syllabus_id)
        active_route = next((r for r in routes if r.get("is_active")), None)
        result = {
            "schema_version": max(2, int(existing.get("schema_version") or 2)),
            "syllabus_id": syllabus_id,
            "syllabus_title": final_title,
            "subject": final_subject,
            "exam_board": str(existing.get("exam_board") or ""),
            "spec_code": str(existing.get("spec_code") or ""),
            "spec_version": str(existing.get("spec_version") or ""),
            "route_rules": existing.get("route_rules") if isinstance(existing.get("route_rules"), dict) else {},
            "parts": existing_parts,
            "routes": routes,
            "active_route": active_route,
            "active_route_id": str(active_route["id"]) if active_route else "",
            "points": _format_v2_points(v2_rows, part_code_by_id),
        }
        point_count_to_save = len(v2_rows)
        disk_result = {k: v for k, v in result.items() if k != "active_route"}
    else:
        v2_rows = None
        result = {
            "syllabus_id": syllabus_id,
            "syllabus_title": final_title,
            "subject": final_subject,
            "points": normalized,
        }
        point_count_to_save = len(normalized)
        disk_result = result
    # Snapshot everything needed to undo this save before touching disk or DB.
    old_dir = syllabus_dir(syllabus_id, database)
    old_meta_path = old_dir / "syllabus.json"
    old_meta_text: str | None = None
    old_library: dict[str, Any] | None = None
    if old_meta_path.is_file():
        try:
            old_meta_text = old_meta_path.read_text(encoding="utf-8")
        except OSError:
            old_meta_text = None
        if old_meta_text is not None:
            try:
                parsed = json.loads(old_meta_text)
                old_library = parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                old_library = None
    bound_workspaces = database.list_workspaces_by_syllabus(syllabus_id)
    target_dir = _choose_syllabus_target_dir(
        database.get_data_root() / "workspaces" / "syllabus", old_dir, final_title, syllabus_id
    )
    moved = target_dir != old_dir or target_dir.name != old_dir.name
    cur_dir = old_dir
    renamed = False
    try:
        if moved:
            try:
                old_dir.rename(target_dir)
            except OSError as exc:
                raise OSError(
                    f"Failed to rename syllabus folder '{old_dir.name}' to '{target_dir.name}': {exc}"
                ) from exc
            renamed = True
            effective_source = _rewrite_path_prefix(effective_source, old_dir, target_dir)
            cur_dir = target_dir
        if v2_rows is not None:
            saved_db_pts = database.replace_syllabus_library_points(syllabus_id, v2_rows)
            part_code_by_id = {str(p["id"]): str(p.get("part_code") or "") for p in existing_parts}
            result["points"] = _format_v2_points(saved_db_pts, part_code_by_id)
            disk_result["points"] = result["points"]
            point_count_to_save = len(saved_db_pts)
        _write_json_atomic(cur_dir / "syllabus.json", disk_result)
        database.update_syllabus(
            syllabus_id,
            title=final_title,
            subject=final_subject,
            source_file=effective_source,
            status=status,
            point_count=point_count_to_save,
        )
        for ws in bound_workspaces:
            materialize_to_workspace(ws, result, database)
    except Exception:
        try:
            _rollback_library_save(
                database,
                syllabus_id,
                old_dir,
                cur_dir,
                renamed,
                existing,
                old_library,
                old_meta_text,
                bound_workspaces,
            )
        except Exception:
            pass
        raise
    return result


def _select_materialized_points(
    library: dict[str, Any], ws_id: str, db: HeronDB
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Build workspace-scoped points list (handling v2 route filtering, prefixing, and point_id passthrough)."""
    syllabus_id = str(library.get("syllabus_id") or "")
    parts = list(library.get("parts") or [])
    if not parts and syllabus_id:
        parts = db.list_syllabus_parts(syllabus_id)

    if not parts:
        points = [{**p, "id": f"sp-{ws_id}-{p['code']}"} for p in library.get("points") or []]
        return points, {}

    part_by_id = {str(p["id"]): p for p in parts}
    part_order = {str(p["id"]): idx for idx, p in enumerate(parts)}
    active_route = library.get("active_route")
    if not isinstance(active_route, dict) and syllabus_id:
        active_route = db.get_active_syllabus_route(syllabus_id)
    if isinstance(active_route, dict):
        selected_part_ids = {str(pid) for pid in (active_route.get("part_ids") or [])}
    else:
        selected_part_ids = set(part_by_id.keys())

    is_multi_part = len(parts) > 1
    raw_points = list(library.get("points") or [])
    if not raw_points and syllabus_id:
        raw_points = db.list_syllabus_library_points(syllabus_id)

    filtered = [p for p in raw_points if str(p.get("part_id") or "") in selected_part_ids]
    filtered.sort(key=lambda p: part_order.get(str(p.get("part_id") or ""), 999999))

    points: list[dict[str, Any]] = []
    for p in filtered:
        pid = str(p.get("part_id") or "")
        part = part_by_id.get(pid) or {}
        part_code = str(p.get("part_code") or part.get("part_code") or "").strip()
        raw_code = str(p.get("raw_code") or p.get("code") or "").strip()
        raw_parent = str(p.get("parent_code") or "").strip()
        if is_multi_part and part_code:
            mat_code = raw_code if raw_code.startswith(f"{part_code}:") else f"{part_code}:{raw_code}"
            if raw_parent:
                mat_parent = (
                    raw_parent
                    if raw_parent.startswith(f"{part_code}:")
                    else f"{part_code}:{raw_parent}"
                )
            else:
                mat_parent = ""
        else:
            mat_code = raw_code
            mat_parent = raw_parent

        points.append(
            {
                **p,
                "id": f"sp-{ws_id}-{mat_code}",
                "code": mat_code,
                "parent_code": mat_parent,
                "raw_code": raw_code,
                "point_id": str(p.get("point_id") or ""),
                "part_id": pid,
                "part_code": part_code,
            }
        )

    extra_meta: dict[str, Any] = {
        "schema_version": 2,
        "route_id": str(active_route.get("id") or "") if isinstance(active_route, dict) else "",
        "route_name": str(active_route.get("name") or "") if isinstance(active_route, dict) else "",
    }
    return points, extra_meta


def _write_workspace_materialization(ws: dict[str, Any], library: dict[str, Any], db: HeronDB) -> int:
    """Write parsed/syllabus.json, SQLite points, and state.json for a bound workspace."""
    ws_dir = Path(ws["workspace_path"])
    os.makedirs(ws_dir / "parsed", exist_ok=True)
    points, extra_meta = _select_materialized_points(library, ws["id"], db)
    local: dict[str, Any] = {
        "syllabus_id": library["syllabus_id"],
        "syllabus_title": library["syllabus_title"],
        "subject": library.get("subject") or ws["subject"],
        **extra_meta,
        "points": points,
    }
    (ws_dir / "parsed" / "syllabus.json").write_text(
        json.dumps(local, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    db.replace_syllabus_points(ws["id"], library["syllabus_id"], ws["subject"], points)
    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    state["syllabus"] = {
        "status": "done",
        "syllabus_id": library["syllabus_id"],
        "syllabus_title": library["syllabus_title"],
        "source_file": (db.get_syllabus(library["syllabus_id"]) or {}).get("source_file", ""),
        "point_count": len(points),
        "updated_at": _now(),
    }
    save_state(ws_dir, state)
    return len(points)


def materialize_to_workspace(ws: dict[str, Any], library: dict[str, Any], db: HeronDB) -> None:
    """Copy the library syllabus into a workspace (parsed/syllabus.json + SQLite points + state.json)."""
    _write_workspace_materialization(ws, library, db)


def _bind_workspace_impl(ws: dict[str, Any], syllabus_id: str, database: HeronDB) -> dict[str, Any]:
    ws_dir = Path(ws["workspace_path"])
    if not syllabus_id:
        database.update_workspace_status(ws["id"], ws.get("status", "created"), {"syllabus_id": ""})
        local = ws_dir / "parsed" / "syllabus.json"
        if local.exists():
            local.unlink()
        database.replace_syllabus_points(ws["id"], "", ws["subject"], [])
        state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
        state["syllabus"] = {
            "status": "pending",
            "syllabus_id": "",
            "syllabus_title": "",
            "source_file": "",
            "point_count": 0,
            "updated_at": _now(),
        }
        save_state(ws_dir, state)
        return {"syllabus_id": "", "point_count": 0}

    library = load_library_syllabus(syllabus_id, database)
    if not library or not database.get_syllabus(syllabus_id):
        raise FileNotFoundError(f"Syllabus '{syllabus_id}' not found in library or not digitized yet.")
    database.update_workspace_status(ws["id"], ws.get("status", "created"), {"syllabus_id": syllabus_id})
    refreshed = database.get_workspace(ws["id"]) or ws
    materialize_to_workspace(refreshed, library, database)
    mat_points, _ = _select_materialized_points(library, refreshed["id"], database)
    return {"syllabus_id": syllabus_id, "point_count": len(mat_points)}


def bind_workspace(ws: dict[str, Any], syllabus_id: str, db: HeronDB | None = None) -> dict[str, Any]:
    """Bind a workspace to a library syllabus ('' unbinds)."""
    return _bind_workspace_impl(ws, syllabus_id, db or get_db())


def migrate_legacy_workspace(ws: dict[str, Any], db: HeronDB | None = None) -> bool:
    """Promote a legacy per-workspace syllabus (parsed/syllabus.json without binding) into the library."""
    database = db or get_db()
    if (ws.get("meta") or {}).get("syllabus_id"):
        return False
    local = Path(ws["workspace_path"]) / "parsed" / "syllabus.json"
    if not local.exists():
        return False
    try:
        data = json.loads(local.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return False
    points = data.get("points") or []
    if not points:
        return False
    row = database.create_syllabus(
        title=data.get("syllabus_title") or f"{ws['subject']} Syllabus",
        subject=ws["subject"],
        source_file=str(load_state(Path(ws["workspace_path"])).get("syllabus", {}).get("source_file", "")),
        status="done",
    )
    save_library_syllabus(row["id"], row["title"], ws["subject"], points, row["source_file"], "done", database)
    bind_workspace(ws, row["id"], database)
    return True


def migrate_all_legacy(db: HeronDB | None = None) -> int:
    database = db or get_db()
    return sum(1 for ws in database.list_workspaces(module_type="textbook") if migrate_legacy_workspace(ws, database))


def _unique_child_path(parent: Path, name: str, *, is_dir: bool) -> Path:
    """Return a non-colliding path inside *parent*, appending -2, -3, ... when needed."""
    candidate = parent / name
    if not candidate.exists():
        return candidate
    if is_dir:
        stem, suffix = name, ""
    else:
        parsed = Path(name)
        stem, suffix = parsed.stem, parsed.suffix
    idx = 2
    while True:
        candidate = parent / f"{stem}-{idx}{suffix}"
        if not candidate.exists():
            return candidate
        idx += 1


def _replace_prefix_case_insensitive(
    path_str: str, old_prefix: Path, new_prefix: Path
) -> str | None:
    """If *path_str* equals or sits inside *old_prefix*, return rewritten path under *new_prefix*."""
    raw = (path_str or "").strip()
    if not raw:
        return None
    norm_raw = os.path.normpath(raw)
    norm_raw_cmp = norm_raw.casefold() if os.name == "nt" else norm_raw
    old_candidates: list[Path] = [old_prefix]
    try:
        resolved_old = old_prefix.resolve(strict=False)
        if resolved_old != old_prefix:
            old_candidates.append(resolved_old)
    except OSError:
        pass
    raw_candidates: list[tuple[str, str]] = [(norm_raw, norm_raw_cmp)]
    try:
        resolved_raw = os.path.normpath(str(Path(raw).resolve(strict=False)))
        resolved_cmp = resolved_raw.casefold() if os.name == "nt" else resolved_raw
        if resolved_cmp != norm_raw_cmp:
            raw_candidates.append((resolved_raw, resolved_cmp))
    except OSError:
        pass

    for old in old_candidates:
        old_norm = os.path.normpath(str(old)).rstrip("\\/")
        old_cmp = old_norm.casefold() if os.name == "nt" else old_norm
        sep_prefix = old_cmp + os.sep
        for cand_norm, cand_cmp in raw_candidates:
            if cand_cmp == old_cmp:
                return str(new_prefix)
            if cand_cmp.startswith(sep_prefix):
                tail = cand_norm[len(old_norm) + 1 :]
                return str(new_prefix / tail)
    return None


def _rewrite_legacy_syllabus_path(
    path_str: str,
    legacy_root: Path,
    new_root: Path,
    moved_pairs: list[tuple[Path, Path]],
) -> str:
    """Rewrite a legacy <data_root>/syllabi/... path onto <data_root>/workspaces/syllabus/..."""
    if not path_str or not path_str.strip():
        return path_str
    for old_dir, dst_dir in moved_pairs:
        rewritten = _replace_prefix_case_insensitive(path_str, old_dir, dst_dir)
        if rewritten is not None:
            return rewritten
    rewritten = _replace_prefix_case_insensitive(path_str, legacy_root, new_root)
    return rewritten if rewritten is not None else path_str


def migrate_legacy_syllabi_dir(db: HeronDB | None = None) -> dict[str, int]:
    """Idempotently migrate <data_root>/syllabi/ into <data_root>/workspaces/syllabus/.

    Moves active syllabus entries and merges ARCHIVED/ contents without overwriting
    existing items (appending -2, -3, ... on collision), removes empty legacy
    directories, and rewrites legacy source_file paths in SQLite and bound textbook
    state.json files.
    """
    database = db or get_db()
    data_root = database.get_data_root()
    legacy_root = data_root / "syllabi"
    new_root = data_root / "workspaces" / "syllabus"

    moved_items = 0
    moved_archives = 0
    removed_legacy_root = 0
    rewritten_syllabi = 0
    rewritten_states = 0
    moved_pairs: list[tuple[Path, Path]] = []

    if legacy_root.is_dir():
        os.makedirs(new_root, exist_ok=True)
        for child in sorted(legacy_root.iterdir(), key=lambda p: p.name.casefold()):
            if child.name.casefold() == "archived" and child.is_dir():
                arch_children = sorted(child.iterdir(), key=lambda p: p.name.casefold())
                if arch_children:
                    new_archive_root = new_root / "ARCHIVED"
                    os.makedirs(new_archive_root, exist_ok=True)
                    for arch_child in arch_children:
                        dst = _unique_child_path(
                            new_archive_root, arch_child.name, is_dir=arch_child.is_dir()
                        )
                        shutil.move(str(arch_child), str(dst))
                        moved_pairs.append((arch_child, dst))
                        moved_archives += 1
                try:
                    child.rmdir()
                except OSError:
                    pass
                continue

            dst = _unique_child_path(new_root, child.name, is_dir=child.is_dir())
            shutil.move(str(child), str(dst))
            if dst.name != child.name:
                moved_pairs.append((child, dst))
            moved_items += 1

        try:
            legacy_root.rmdir()
            removed_legacy_root = 1
        except OSError:
            pass

    # Rewrite legacy source_file paths in SQLite syllabi table
    for row in database.list_syllabi():
        old_src = str(row.get("source_file") or "")
        new_src = _rewrite_legacy_syllabus_path(old_src, legacy_root, new_root, moved_pairs)
        if new_src != old_src:
            database.update_syllabus(row["id"], source_file=new_src)
            rewritten_syllabi += 1

    # Rewrite legacy syllabus.source_file paths in existing textbook state.json files
    for ws in database.list_workspaces(module_type="textbook"):
        ws_path = str(ws.get("workspace_path") or "").strip()
        if not ws_path:
            continue
        state_path = Path(ws_path) / "state.json"
        if not state_path.is_file():
            continue
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(state, dict):
            continue
        syl_state = state.get("syllabus")
        if not isinstance(syl_state, dict):
            continue
        old_src = str(syl_state.get("source_file") or "")
        new_src = _rewrite_legacy_syllabus_path(old_src, legacy_root, new_root, moved_pairs)
        if new_src != old_src:
            syl_state["source_file"] = new_src
            state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            rewritten_states += 1

    return {
        "moved_items": moved_items,
        "moved_archives": moved_archives,
        "rewritten_syllabi": rewritten_syllabi,
        "rewritten_states": rewritten_states,
        "removed_legacy_root": removed_legacy_root,
    }


def _snapshot_syllabus_mappings(database: HeronDB, syllabus_id: str) -> list[dict[str, Any]]:
    with database.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM knowledge_mappings WHERE target_type = 'syllabus_point' AND target_scope_id = ?",
            (syllabus_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def _restore_syllabus_mappings(
    database: HeronDB, syllabus_id: str, old_rows: list[dict[str, Any]]
) -> None:
    with database.connect() as conn:
        conn.execute(
            "DELETE FROM knowledge_mappings WHERE target_type = 'syllabus_point' AND target_scope_id = ?",
            (syllabus_id,),
        )
        if old_rows:
            cols = list(old_rows[0].keys())
            placeholders = ", ".join("?" for _ in cols)
            col_sql = ", ".join(cols)
            conn.executemany(
                f"INSERT INTO knowledge_mappings ({col_sql}) VALUES ({placeholders})",
                [tuple(r[c] for c in cols) for r in old_rows],
            )


def delete_library_syllabus(syllabus_id: str, db: HeronDB | None = None) -> dict[str, Any]:
    """Archive the syllabus folder, unbind its workspaces, clean up knowledge_mappings, then delete the DB row.

    Returns ``{"deleted": bool, "archived_to": str}``. If archiving fails nothing
    is unbound or deleted; if a later step fails the archived folder is moved
    back, mappings and bound workspaces are restored on a best-effort basis,
    and the original exception is re-raised.
    """
    database = db or get_db()
    bound_workspaces = database.list_workspaces_by_syllabus(syllabus_id)
    row = database.get_syllabus(syllabus_id) or {}
    sdir = find_syllabus_dir(syllabus_id, database)
    old_km_rows = _snapshot_syllabus_mappings(database, syllabus_id)
    archive_root = database.get_data_root() / "workspaces" / "syllabus" / "ARCHIVED"
    metadata = {
        "module_type": "syllabus",
        "original_id": syllabus_id,
        "title": row.get("title", ""),
        "slug": sdir.name if sdir is not None else "",
        "subject": row.get("subject", ""),
        "source_file": row.get("source_file", ""),
        "status": row.get("status", ""),
        "point_count": row.get("point_count", 0),
    }
    archived: Path | None = None
    unbind_started = False
    mappings_deleted = False
    try:
        if sdir is not None:
            archived = move_to_archive(sdir, archive_root, metadata=metadata)
        unbind_started = True
        for ws in bound_workspaces:
            bind_workspace(ws, "", database)
        mappings_deleted = True
        mapping_store.delete_by_target(database, "syllabus_point", target_scope_id=syllabus_id)
        ok = database.delete_syllabus(syllabus_id)
    except Exception:
        if mappings_deleted:
            try:
                _restore_syllabus_mappings(database, syllabus_id, old_km_rows)
            except Exception:
                pass
        if archived is not None and sdir is not None:
            try:
                sdir.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(archived), str(sdir))
                try:
                    (sdir / ARCHIVE_META_FILENAME).unlink(missing_ok=True)
                except OSError:
                    pass
                try:
                    archived.parent.rmdir()
                except OSError:
                    pass
            except Exception:
                pass
        if unbind_started:
            for ws in bound_workspaces:
                try:
                    bind_workspace(ws, syllabus_id, database)
                except Exception:
                    try:
                        _bind_workspace_impl(ws, syllabus_id, database)
                    except Exception:
                        pass
        raise
    return {"deleted": bool(ok), "archived_to": str(archived) if archived is not None else ""}


def _empty_status_counts() -> dict[str, int]:
    return {
        "suggested": 0,
        "confirmed": 0,
        "stale": 0,
        "rejected": 0,
    }


def _build_mapping_evidence_entry(
    m: dict[str, Any], ws_lookup: dict[str, dict[str, Any]]
) -> dict[str, Any]:
    ws_id = str(m.get("source_workspace_id") or "")
    ws = ws_lookup.get(ws_id) or {}
    ev = m.get("evidence") if isinstance(m.get("evidence"), dict) else {}
    ch_no = str(m.get("source_chapter_no") or ev.get("chapter_no") or "")
    ml = str(m.get("match_level") or "coarse")
    book_title = str(ws.get("title") or ev.get("workspace_title") or ws_id)
    slug = str(ws.get("slug") or "")
    return {
        "mapping_id": str(m.get("id") or ""),
        "workspace_id": ws_id,
        "book_title": book_title,
        "slug": slug,
        "chapter_no": ch_no,
        "source_type": str(m.get("source_type") or ""),
        "source_id": str(m.get("source_id") or ""),
        "source_version": str(m.get("source_version") or ""),
        "match_level": ml,
        "level": ml,
        "role": str(m.get("role") or "primary"),
        "status": str(m.get("status") or "suggested"),
        "evidence": ev,
        "chapters": [ch_no] if ch_no else [],
        "kp_count": 1 if m.get("source_type") == "textbook_kp" else 0,
    }


def _evaluate_point_coverage(
    pt: dict[str, Any],
    mappings_by_target: dict[str, list[dict[str, Any]]],
    ws_lookup: dict[str, dict[str, Any]],
    *,
    allow_code_fallback: bool,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    """Compute per-point coverage status, active covered_by, full books_evidence, and status_counts."""
    keys: list[str] = []
    point_id = str(pt.get("point_id") or "").strip()
    code = str(pt.get("code") or "").strip()
    if point_id:
        keys.append(point_id)
    if allow_code_fallback and code:
        keys.append(code)
    matched_rows: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for k in dict.fromkeys(keys):
        for m in mappings_by_target.get(k, []):
            mid = str(m.get("id") or "")
            if mid and mid in seen_ids:
                continue
            if mid:
                seen_ids.add(mid)
            matched_rows.append(m)

    status_counts = _empty_status_counts()
    books_evidence: list[dict[str, Any]] = []
    active_evidence: list[dict[str, Any]] = []
    for m in matched_rows:
        st = str(m.get("status") or "suggested")
        if st in status_counts:
            status_counts[st] += 1
        entry = _build_mapping_evidence_entry(m, ws_lookup)
        books_evidence.append(entry)
        if st != "rejected":
            active_evidence.append(entry)

    books_evidence.sort(
        key=lambda e: (
            e["book_title"].casefold(),
            _chapter_sort_key(e["chapter_no"]),
            0 if e["match_level"] == "refined" else 1,
            e["mapping_id"],
        )
    )
    active_evidence.sort(
        key=lambda e: (
            e["book_title"].casefold(),
            _chapter_sort_key(e["chapter_no"]),
            0 if e["match_level"] == "refined" else 1,
            e["mapping_id"],
        )
    )

    if any(e["match_level"] in ("refined", "direct") for e in active_evidence):
        cov_status = "refined"
    elif active_evidence:
        cov_status = "coarse"
    else:
        cov_status = "uncovered"
    return cov_status, active_evidence, books_evidence, status_counts


def compute_cross_book_coverage(
    syllabus_id: str, db: HeronDB | None = None, route_id: str | None = None
) -> dict[str, Any]:
    """Aggregate per-book coverage and independent evidence from ``knowledge_mappings`` (ADR-007).

    Strictly read-only: never creates directories or touches legacy mapping files.
    For v2 syllabi with parts, scopes coverage denominator to the specified *route_id*
    (or active route, falling back to all parts when no route is active).
    ``rejected`` mappings are excluded from covered counts but included in ``books_evidence``
    and ``status_counts``.
    """
    database = db or get_db()
    row = database.get_syllabus(syllabus_id) or {}
    parts = database.list_syllabus_parts(syllabus_id)

    all_mappings = mapping_store.list_by_target(
        database,
        target_type="syllabus_point",
        target_scope_id=syllabus_id,
    )
    mappings_by_target: dict[str, list[dict[str, Any]]] = {}
    referenced_ws_ids: set[str] = set()
    for m in all_mappings:
        tid = str(m.get("target_id") or "").strip()
        if tid:
            mappings_by_target.setdefault(tid, []).append(m)
        ws_id = str(m.get("source_workspace_id") or "").strip()
        if ws_id:
            referenced_ws_ids.add(ws_id)
    for b in database.list_workspaces_by_syllabus(syllabus_id):
        referenced_ws_ids.add(str(b["id"]))

    ws_lookup = {
        str(ws["id"]): ws for ws in database.list_workspaces(module_type="textbook")
    }
    books_summary = []
    for ws_id in referenced_ws_ids:
        ws = ws_lookup.get(ws_id)
        if ws:
            books_summary.append(
                {
                    "id": ws_id,
                    "title": str(ws.get("title") or ws.get("slug") or ws_id),
                    "slug": str(ws.get("slug") or ""),
                }
            )
        else:
            books_summary.append({"id": ws_id, "title": ws_id, "slug": ""})
    books_summary.sort(key=lambda b: (b["title"].casefold(), b["id"]))

    if parts:
        target_route: dict[str, Any] | None = None
        if route_id:
            cand = database.get_syllabus_route(route_id)
            if cand and str(cand.get("syllabus_id") or "") == syllabus_id:
                target_route = cand
        else:
            target_route = database.get_active_syllabus_route(syllabus_id)

        if target_route is not None:
            selected_part_ids = list(target_route.get("part_ids") or [])
        else:
            selected_part_ids = [str(p["id"]) for p in parts]
        selected_id_set = set(selected_part_ids)
        route_validation = validate_syllabus_route(row, parts, selected_part_ids)

        part_code_by_id = {str(p["id"]): str(p.get("part_code") or "") for p in parts}
        all_v2_points = _format_v2_points(
            database.list_syllabus_library_points(syllabus_id, part_ids=selected_part_ids),
            part_code_by_id,
        )
        pts_by_part: dict[str, list[dict[str, Any]]] = {}
        for pt in all_v2_points:
            pts_by_part.setdefault(str(pt.get("part_id") or ""), []).append(pt)

        points_out: list[dict[str, Any]] = []
        parts_out: list[dict[str, Any]] = []
        refined_n = coarse_n = 0
        total_status_counts = _empty_status_counts()
        for p in parts:
            pid = str(p["id"])
            if pid not in selected_id_set:
                continue
            p_points_out: list[dict[str, Any]] = []
            p_refined = p_coarse = 0
            p_status_counts = _empty_status_counts()
            for pt in pts_by_part.get(pid, []):
                cov_status, active_hits, all_hits, pt_sc = _evaluate_point_coverage(
                    pt,
                    mappings_by_target,
                    ws_lookup,
                    allow_code_fallback=False,
                )
                if cov_status == "refined":
                    p_refined += 1
                    refined_n += 1
                elif cov_status == "coarse":
                    p_coarse += 1
                    coarse_n += 1
                for k, v in pt_sc.items():
                    p_status_counts[k] += v
                    total_status_counts[k] += v
                item = {
                    **pt,
                    "status": cov_status,
                    "covered_by": active_hits,
                    "books_evidence": all_hits,
                    "stale_count": pt_sc["stale"],
                    "status_counts": pt_sc,
                }
                p_points_out.append(item)
                points_out.append(item)
            p_total = len(p_points_out)
            p_covered = p_refined + p_coarse
            parts_out.append(
                {
                    "id": pid,
                    "part_code": str(p.get("part_code") or ""),
                    "title": str(p.get("title") or ""),
                    "paper_codes": list(p.get("paper_codes") or []),
                    "requirement": str(p.get("requirement") or "compulsory"),
                    "option_group": str(p.get("option_group") or ""),
                    "extract_status": str(p.get("extract_status") or "pending"),
                    "total": p_total,
                    "covered": p_covered,
                    "refined": p_refined,
                    "coarse": p_coarse,
                    "uncovered": p_total - p_covered,
                    "stale_count": p_status_counts["stale"],
                    "status_counts": p_status_counts,
                    "points": p_points_out,
                }
            )

        total = len(points_out)
        covered_n = refined_n + coarse_n
        return {
            "syllabus_id": syllabus_id,
            "books": books_summary,
            "total": total,
            "covered": covered_n,
            "refined": refined_n,
            "coarse": coarse_n,
            "uncovered": total - covered_n,
            "stale_count": total_status_counts["stale"],
            "status_counts": total_status_counts,
            "route_id": str(target_route["id"]) if target_route else "",
            "route_name": str(target_route["name"]) if target_route else "",
            "route_validation": route_validation,
            "parts": parts_out,
            "points": points_out,
        }

    library = load_library_syllabus(syllabus_id, database) or {"points": []}
    points_out = []
    refined_n = coarse_n = 0
    total_status_counts = _empty_status_counts()
    for pt in library.get("points") or []:
        cov_status, active_hits, all_hits, pt_sc = _evaluate_point_coverage(
            pt,
            mappings_by_target,
            ws_lookup,
            allow_code_fallback=True,
        )
        if cov_status == "refined":
            refined_n += 1
        elif cov_status == "coarse":
            coarse_n += 1
        for k, v in pt_sc.items():
            total_status_counts[k] += v
        points_out.append(
            {
                **pt,
                "status": cov_status,
                "covered_by": active_hits,
                "books_evidence": all_hits,
                "stale_count": pt_sc["stale"],
                "status_counts": pt_sc,
            }
        )

    total = len(points_out)
    covered_n = refined_n + coarse_n
    return {
        "syllabus_id": syllabus_id,
        "books": books_summary,
        "total": total,
        "covered": covered_n,
        "refined": refined_n,
        "coarse": coarse_n,
        "uncovered": total - covered_n,
        "stale_count": total_status_counts["stale"],
        "status_counts": total_status_counts,
        "route_id": "",
        "route_name": "",
        "route_validation": None,
        "parts": [],
        "points": points_out,
    }


def _load_ws_toc_titles_readonly(ws_dir: Path) -> dict[str, str]:
    path = ws_dir / "parsed" / "toc.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    chapters = data if isinstance(data, list) else (data.get("chapters") if isinstance(data, dict) else [])
    titles: dict[str, str] = {}
    for ch in chapters or []:
        if not isinstance(ch, dict):
            continue
        ch_no = str(ch.get("chapter_no") or "").strip()
        title = str(ch.get("title") or "").strip()
        if not ch_no:
            continue
        if title:
            titles[ch_no] = title if title.lower().startswith("chapter ") else f"Chapter {ch_no}: {title}"
        else:
            titles[ch_no] = f"Chapter {ch_no}"
    return titles


def _chapter_sort_key(ch_no: str) -> tuple[int, Any]:
    return (0, int(ch_no)) if ch_no.isdigit() else (1, ch_no)


def _get_syllabus_point_context(
    database: HeronDB, syllabus_id: str, point_id: str
) -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    row = database.get_syllabus(syllabus_id)
    if not row:
        raise LookupError("Syllabus not found")
    parts = database.list_syllabus_parts(syllabus_id)
    part_code_by_id = {str(p["id"]): str(p.get("part_code") or "") for p in parts}
    points = _format_v2_points(database.list_syllabus_library_points(syllabus_id), part_code_by_id)
    target = next((p for p in points if str(p.get("point_id") or "") == point_id), None)
    if not target:
        raise LookupError("Syllabus point not found")
    return row, parts, target


def get_syllabus_point_references(
    syllabus_id: str, point_id: str, db: HeronDB | None = None
) -> dict[str, Any]:
    """Return read-only cross-workspace reference statistics from ``knowledge_mappings`` (ADR-007).

    Never creates directories or modifies files/DB.
    """
    database = db or get_db()
    _row, _parts, point = _get_syllabus_point_context(database, syllabus_id, point_id)
    rows = mapping_store.list_by_target(
        database,
        target_type="syllabus_point",
        target_scope_id=syllabus_id,
        target_id=point_id,
    )
    ws_lookup = {
        str(ws["id"]): ws for ws in database.list_workspaces(module_type="textbook")
    }
    by_ws: dict[str, list[dict[str, Any]]] = {}
    for m in rows:
        ws_id = str(m.get("source_workspace_id") or "").strip()
        if ws_id:
            by_ws.setdefault(ws_id, []).append(m)

    workspaces_out: list[dict[str, Any]] = []
    total_references = 0
    for ws_id, ws_rows in sorted(
        by_ws.items(),
        key=lambda kv: (
            str((ws_lookup.get(kv[0]) or {}).get("title") or kv[0]).casefold(),
            kv[0],
        ),
    ):
        ws = ws_lookup.get(ws_id) or {}
        ws_dir = Path(str(ws.get("workspace_path") or "")) if ws.get("workspace_path") else None
        toc_titles = _load_ws_toc_titles_readonly(ws_dir) if ws_dir else {}
        chapters = {
            str(m.get("source_chapter_no") or "").strip()
            for m in ws_rows
            if str(m.get("source_chapter_no") or "").strip()
        }
        kp_count = sum(1 for m in ws_rows if m.get("source_type") == "textbook_kp")
        stale_count = sum(1 for m in ws_rows if m.get("status") == "stale")
        chapter_titles = [
            toc_titles.get(ch_no) or f"Chapter {ch_no}"
            for ch_no in sorted(chapters, key=_chapter_sort_key)
        ]
        total_references += len(ws_rows)
        workspaces_out.append(
            {
                "workspace_id": ws_id,
                "title": str(ws.get("title") or ws.get("slug") or ws_id),
                "mapping_count": len(ws_rows),
                "mapping_chapter_count": len(chapters),
                "kp_link_count": kp_count,
                "stale_count": stale_count,
                "chapter_titles": chapter_titles,
            }
        )

    return {
        "syllabus_id": syllabus_id,
        "point_id": point_id,
        "part_id": str(point.get("part_id") or ""),
        "part_code": str(point.get("part_code") or ""),
        "code": str(point.get("code") or ""),
        "title": str(point.get("title") or ""),
        "total_references": total_references,
        "workspaces": workspaces_out,
    }


def _load_part_markdown_cache_readonly(sdir: Path | None) -> dict[str, dict[str, str]]:
    if sdir is None:
        return {}
    cache_dir = sdir / "parts"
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


def _snapshot_file_bytes(path: Path) -> bytes | None:
    if path.is_file():
        return path.read_bytes()
    return None


def _restore_file_bytes(path: Path, data: bytes | None) -> None:
    try:
        if data is None:
            if path.exists():
                path.unlink()
        else:
            os.makedirs(path.parent, exist_ok=True)
            path.write_bytes(data)
    except OSError:
        pass


def delete_or_migrate_syllabus_point(
    syllabus_id: str,
    point_id: str,
    mode: str = "unbind",
    target_point_id: str = "",
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Delete a syllabus library point (unbinding or migrating ``knowledge_mappings``) with full rollback."""
    if mode not in ("unbind", "migrate"):
        raise ValueError(f"Invalid delete mode: '{mode}'")

    database = db or get_db()
    row, parts, _src_point = _get_syllabus_point_context(database, syllabus_id, point_id)

    clean_target_id = (target_point_id or "").strip() if mode == "migrate" else ""
    if mode == "migrate":
        if not clean_target_id:
            raise ValueError("target_point_id is required when mode='migrate'.")
        if clean_target_id == point_id:
            raise ValueError("Cannot migrate a syllabus point to itself.")
        with database.connect() as conn:
            trow = conn.execute(
                "SELECT * FROM syllabus_library_points WHERE point_id = ? AND syllabus_id = ?",
                (clean_target_id, syllabus_id),
            ).fetchone()
        if not trow:
            raise ValueError(f"Target point '{clean_target_id}' not found in this syllabus.")

    bound_workspaces = database.list_workspaces_by_syllabus(syllabus_id)

    # ---- Snapshot DB state ----
    old_km_rows = _snapshot_syllabus_mappings(database, syllabus_id)
    src_affected_ws_ids = {
        str(r.get("source_workspace_id") or "").strip()
        for r in old_km_rows
        if str(r.get("target_id") or "") == point_id and str(r.get("source_workspace_id") or "").strip()
    }
    with database.connect() as conn:
        old_syl_row = conn.execute("SELECT * FROM syllabi WHERE id = ?", (syllabus_id,)).fetchone()
        old_lib_rows = [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM syllabus_library_points WHERE syllabus_id = ?", (syllabus_id,)
            ).fetchall()
        ]
        ws_sp_snapshots: dict[str, list[dict[str, Any]]] = {}
        for ws in bound_workspaces:
            wid = str(ws["id"])
            ws_sp_snapshots[wid] = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM syllabus_points WHERE workspace_id = ?", (wid,)
                ).fetchall()
            ]

    # ---- Snapshot disk files ----
    existing_sdir = find_syllabus_dir(syllabus_id, database)
    file_snapshots: list[tuple[Path, bytes | None]] = []
    if existing_sdir is not None:
        for rel in ("syllabus.json", "Syllabus_Points.md"):
            fpath = existing_sdir / rel
            file_snapshots.append((fpath, _snapshot_file_bytes(fpath)))
    for ws in bound_workspaces:
        ws_dir = Path(ws["workspace_path"])
        for rel in ("parsed/syllabus.json", "state.json"):
            fpath = ws_dir / rel
            file_snapshots.append((fpath, _snapshot_file_bytes(fpath)))

    affected_workspaces = len(src_affected_ws_ids)
    updated_links = 0
    target_sdir: Path | None = existing_sdir

    try:
        # 1. Delete source point from syllabus_library_points and update point_count
        with database.connect() as conn:
            conn.execute(
                "DELETE FROM syllabus_library_points WHERE syllabus_id = ? AND point_id = ?",
                (syllabus_id, point_id),
            )
            remaining_count = int(
                conn.execute(
                    "SELECT COUNT(*) FROM syllabus_library_points WHERE syllabus_id = ?",
                    (syllabus_id,),
                ).fetchone()[0]
            )
            conn.execute(
                "UPDATE syllabi SET point_count = ?, updated_at = ? WHERE id = ?",
                (remaining_count, _now(), syllabus_id),
            )

        # 2. Clean or migrate references in knowledge_mappings via mapping_store
        if mode == "unbind":
            updated_links = mapping_store.delete_by_target(
                database,
                "syllabus_point",
                point_id,
                target_scope_id=syllabus_id,
            )
        else:
            mig_res = mapping_store.migrate_target(
                database,
                "syllabus_point",
                point_id,
                clean_target_id,
                from_target_scope_id=syllabus_id,
                to_target_scope_id=syllabus_id,
            )
            updated_links = int(mig_res.get("total") or 0)

        # 3. Re-materialize bound workspaces (M1 compat until M2-5 cleanup)
        part_code_by_id = {str(p["id"]): str(p.get("part_code") or "") for p in parts}
        remaining_lib_points = _format_v2_points(
            database.list_syllabus_library_points(syllabus_id), part_code_by_id
        )
        updated_library = load_library_syllabus(syllabus_id, database) or {
            "syllabus_id": syllabus_id,
            "syllabus_title": str(row.get("title") or ""),
            "subject": str(row.get("subject") or ""),
            "parts": parts,
            "points": remaining_lib_points,
        }
        updated_library["points"] = remaining_lib_points
        for ws in bound_workspaces:
            materialize_to_workspace(ws, updated_library, database)

        # 4. Refresh Syllabus_Points.md and syllabus.json v2
        target_sdir = syllabus_dir(syllabus_id, database)
        if existing_sdir is None:
            for p in (target_sdir / "syllabus.json", target_sdir / "Syllabus_Points.md"):
                file_snapshots.append((p, _snapshot_file_bytes(p)))
        import backend.modules.syllabus.parser as parser_mod

        latest_row = database.get_syllabus(syllabus_id) or row
        latest_parts = database.list_syllabus_parts(syllabus_id)
        latest_points = database.list_syllabus_library_points(syllabus_id)
        part_markdowns = _load_part_markdown_cache_readonly(target_sdir)
        rendered_md = parser_mod.render_syllabus_v2_markdown(
            latest_row, latest_parts, latest_points, part_markdowns=part_markdowns
        )
        (target_sdir / "Syllabus_Points.md").write_text(rendered_md, encoding="utf-8")
        sync_syllabus_json_v2(syllabus_id, database)
    except Exception:
        # Roll back DB rows (including knowledge_mappings verbatim snapshot)
        try:
            _restore_syllabus_mappings(database, syllabus_id, old_km_rows)
            with database.connect() as conn:
                conn.execute(
                    "DELETE FROM syllabus_library_points WHERE syllabus_id = ?", (syllabus_id,)
                )
                if old_lib_rows:
                    cols = list(old_lib_rows[0].keys())
                    placeholders = ", ".join("?" for _ in cols)
                    col_sql = ", ".join(cols)
                    conn.executemany(
                        f"INSERT INTO syllabus_library_points ({col_sql}) VALUES ({placeholders})",
                        [tuple(r[c] for c in cols) for r in old_lib_rows],
                    )
                if old_syl_row is not None:
                    conn.execute(
                        "UPDATE syllabi SET point_count = ?, updated_at = ? WHERE id = ?",
                        (int(old_syl_row["point_count"]), str(old_syl_row["updated_at"]), syllabus_id),
                    )
                for wid, old_sp in ws_sp_snapshots.items():
                    conn.execute("DELETE FROM syllabus_points WHERE workspace_id = ?", (wid,))
                    if old_sp:
                        scols = list(old_sp[0].keys())
                        sph = ", ".join("?" for _ in scols)
                        conn.executemany(
                            f"INSERT INTO syllabus_points ({', '.join(scols)}) VALUES ({sph})",
                            [tuple(r[c] for c in scols) for r in old_sp],
                        )
        except Exception:
            pass
        # Roll back disk files
        for fpath, old_bytes in file_snapshots:
            _restore_file_bytes(fpath, old_bytes)
        raise

    return {
        "deleted": True,
        "mode": mode,
        "point_id": point_id,
        "target_point_id": clean_target_id,
        "affected_workspaces": affected_workspaces,
        "updated_links": updated_links,
    }
