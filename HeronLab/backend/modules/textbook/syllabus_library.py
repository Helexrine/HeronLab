"""Global Syllabus Library: shared syllabi, workspace binding, legacy migration, and cross-book coverage."""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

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


def syllabus_dir(syllabus_id: str, db: HeronDB | None = None) -> Path:
    database = db or get_db()
    root = database.get_data_root() / "syllabi"
    os.makedirs(root, exist_ok=True)
    # 1. Existing directory by id (legacy compatibility)
    legacy = root / syllabus_id
    if legacy.exists():
        return legacy
    # 2. Directory named after the syllabus title
    row = database.get_syllabus(syllabus_id)
    if row and row.get("title"):
        safe_name = _safe_folder_name(str(row["title"]), syllabus_id)
        named = root / safe_name
        if named.exists():
            meta_path = named / "syllabus.json"
            if meta_path.exists():
                try:
                    owner = json.loads(meta_path.read_text(encoding="utf-8")).get("syllabus_id")
                    if owner and owner != syllabus_id:
                        named = root / f"{safe_name}_{syllabus_id[-6:]}"
                except Exception:
                    pass
        os.makedirs(named, exist_ok=True)
        return named
    os.makedirs(legacy, exist_ok=True)
    return legacy


def load_library_syllabus(syllabus_id: str, db: HeronDB | None = None) -> dict[str, Any] | None:
    path = syllabus_dir(syllabus_id, db) / "syllabus.json"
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
    sdir = syllabus_dir(syllabus_id, db)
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
    sdir = syllabus_dir(syllabus_id, db)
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


def save_library_syllabus(
    syllabus_id: str,
    title: str,
    subject: str,
    points: list[dict[str, Any]],
    source_file: str | None = None,
    status: str = "done",
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Persist library points + metadata, then re-sync every workspace bound to this syllabus."""
    database = db or get_db()
    normalized = _normalize_points(points)
    existing = database.get_syllabus(syllabus_id) or {}
    final_title = title.strip() or existing.get("title") or f"{subject} Syllabus"
    result = {
        "syllabus_id": syllabus_id,
        "syllabus_title": final_title,
        "subject": subject or existing.get("subject", ""),
        "points": normalized,
    }
    # Resolve the current directory before updating the title so a rename below
    # starts from the directory that actually holds the old syllabus.json.
    cur_dir = syllabus_dir(syllabus_id, database)
    (cur_dir / "syllabus.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    database.update_syllabus(
        syllabus_id,
        title=final_title,
        subject=result["subject"],
        source_file=source_file,
        status=status,
        point_count=len(normalized),
    )
    # Rename the directory to match the human-readable title when safe
    root = database.get_data_root() / "syllabi"
    target_name = _safe_folder_name(final_title, syllabus_id)
    target_dir = root / target_name
    if cur_dir.name != target_name and target_dir != cur_dir and not target_dir.exists():
        try:
            cur_dir.rename(target_dir)
            if source_file and str(cur_dir) in source_file:
                updated_src = source_file.replace(str(cur_dir), str(target_dir), 1)
                database.update_syllabus(syllabus_id, source_file=updated_src)
        except OSError:
            pass
    for ws in database.list_workspaces_by_syllabus(syllabus_id):
        materialize_to_workspace(ws, result, database)
    return result


def materialize_to_workspace(ws: dict[str, Any], library: dict[str, Any], db: HeronDB) -> None:
    """Copy the library syllabus into a workspace (parsed/syllabus.json + SQLite points + state.json)."""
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


def bind_workspace(ws: dict[str, Any], syllabus_id: str, db: HeronDB | None = None) -> dict[str, Any]:
    """Bind a workspace to a library syllabus ('' unbinds)."""
    database = db or get_db()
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


def delete_library_syllabus(syllabus_id: str, db: HeronDB | None = None) -> bool:
    database = db or get_db()
    for ws in database.list_workspaces_by_syllabus(syllabus_id):
        bind_workspace(ws, "", database)
    ok = database.delete_syllabus(syllabus_id)
    shutil.rmtree(syllabus_dir(syllabus_id, database), ignore_errors=True)
    return ok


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
