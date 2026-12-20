"""Global Syllabus Library: shared syllabi, workspace binding, legacy migration, and cross-book coverage."""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.core.archive import ARCHIVE_META_FILENAME, move_to_archive
from backend.core.db import HeronDB, get_db
from backend.core.ocr_providers import load_ocr_output_dir
from backend.modules.textbook.mapper import load_mapping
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


def load_library_syllabus(syllabus_id: str, db: HeronDB | None = None) -> dict[str, Any] | None:
    sdir = find_syllabus_dir(syllabus_id, db)
    if sdir is None:
        return None
    path = sdir / "syllabus.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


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
    result = {
        "syllabus_id": syllabus_id,
        "syllabus_title": final_title,
        "subject": final_subject,
        "points": normalized,
    }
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
        (cur_dir / "syllabus.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        database.update_syllabus(
            syllabus_id,
            title=final_title,
            subject=final_subject,
            source_file=effective_source,
            status=status,
            point_count=len(normalized),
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


def _write_workspace_materialization(ws: dict[str, Any], library: dict[str, Any], db: HeronDB) -> None:
    """Write parsed/syllabus.json, SQLite points, and state.json for a bound workspace."""
    ws_dir = Path(ws["workspace_path"])
    os.makedirs(ws_dir / "parsed", exist_ok=True)
    points = [{**p, "id": f"sp-{ws['id']}-{p['code']}"} for p in library["points"]]
    local = {
        "syllabus_id": library["syllabus_id"],
        "syllabus_title": library["syllabus_title"],
        "subject": library.get("subject") or ws["subject"],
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
    return {"syllabus_id": syllabus_id, "point_count": len(library["points"])}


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


def delete_library_syllabus(syllabus_id: str, db: HeronDB | None = None) -> dict[str, Any]:
    """Archive the syllabus folder, unbind its workspaces, then delete the DB row.

    Returns ``{"deleted": bool, "archived_to": str}``. If archiving fails nothing
    is unbound or deleted; if a later step fails the archived folder is moved
    back, the snapshotted bound workspaces are re-bound on a best-effort basis,
    and the original exception is re-raised.
    """
    database = db or get_db()
    bound_workspaces = database.list_workspaces_by_syllabus(syllabus_id)
    row = database.get_syllabus(syllabus_id) or {}
    sdir = find_syllabus_dir(syllabus_id, database)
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
    try:
        if sdir is not None:
            archived = move_to_archive(sdir, archive_root, metadata=metadata)
        unbind_started = True
        for ws in bound_workspaces:
            bind_workspace(ws, "", database)
        ok = database.delete_syllabus(syllabus_id)
    except Exception:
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


def compute_cross_book_coverage(syllabus_id: str, db: HeronDB | None = None) -> dict[str, Any]:
    """Aggregate, per syllabus point, which bound books cover it (refined KP vs coarse TOC match)."""
    database = db or get_db()
    library = load_library_syllabus(syllabus_id, database) or {"points": []}
    books = database.list_workspaces_by_syllabus(syllabus_id)

    coverage: dict[str, list[dict[str, Any]]] = {}
    for ws in books:
        mapping = load_mapping(Path(ws["workspace_path"]))
        refined_by_ch: dict[str, Any] = mapping.get("refined_by_chapter") or {}
        refined_chapters = set(refined_by_ch.keys())
        per_code: dict[str, dict[str, Any]] = {}

        for ch_no, ch_data in refined_by_ch.items():
            for al in ch_data.get("alignments") or []:
                entry = per_code.setdefault(
                    str(al["syllabus_code"]), {"level": "refined", "chapters": set(), "kp_count": 0}
                )
                entry["level"] = "refined"
                entry["chapters"].add(str(ch_no))
                entry["kp_count"] += 1
        for code, hits in (mapping.get("coarse_by_syllabus") or {}).items():
            for hit in hits:
                ch_no = str(hit.get("chapter_no"))
                if ch_no in refined_chapters:
                    continue
                entry = per_code.setdefault(str(code), {"level": "coarse", "chapters": set(), "kp_count": 0})
                entry["chapters"].add(ch_no)

        for code, entry in per_code.items():
            coverage.setdefault(code, []).append(
                {
                    "workspace_id": ws["id"],
                    "book_title": ws["title"],
                    "slug": ws["slug"],
                    "level": entry["level"],
                    "chapters": sorted(entry["chapters"], key=lambda c: (0, int(c)) if c.isdigit() else (1, c)),
                    "kp_count": entry["kp_count"],
                }
            )

    points_out: list[dict[str, Any]] = []
    refined_n = covered_n = 0
    for pt in library.get("points") or []:
        hits = coverage.get(pt["code"], [])
        if any(h["level"] == "refined" for h in hits):
            status = "refined"
            refined_n += 1
            covered_n += 1
        elif hits:
            status = "coarse"
            covered_n += 1
        else:
            status = "uncovered"
        points_out.append({**pt, "status": status, "covered_by": hits})

    total = len(points_out)
    return {
        "syllabus_id": syllabus_id,
        "books": [{"id": b["id"], "title": b["title"], "slug": b["slug"]} for b in books],
        "total": total,
        "covered": covered_n,
        "refined": refined_n,
        "uncovered": total - covered_n,
        "points": points_out,
    }
