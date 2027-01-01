"""Syllabus module manifest: everything the framework needs to know about this module.

Heavy module code is imported inside the functions so that reading the manifest
stays cheap and free of import cycles.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from backend.core.materials import MappingTarget
from backend.core.module_registry import (
    ModuleAgentCapability,
    ModuleManifest,
    ModuleRestoreHandler,
    conflict_item,
)
from backend.modules.syllabus.tables import TABLES

if TYPE_CHECKING:
    import sqlite3

    from fastapi import APIRouter

    from backend.core.db import HeronDB


def _safe_folder_name(title: str, fallback: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (title or "").strip())
    cleaned = cleaned.strip(" .")
    return cleaned or fallback or "syllabus"


def _list_workspaces(db: "HeronDB") -> list[dict[str, Any]]:
    from backend.modules.syllabus import store

    return store.list_syllabi(db)


def _resolve_workspace_dir(
    db: "HeronDB", syllabus_id: str, create: bool = False
) -> Path | None:
    from backend.modules.syllabus import store

    if not store.get_syllabus(db, syllabus_id):
        return None
    from backend.modules.syllabus.library import find_syllabus_dir, syllabus_dir

    if create:
        return syllabus_dir(syllabus_id, db)
    return find_syllabus_dir(syllabus_id, db)


def _archive_root(db: "HeronDB") -> Path:
    return db.get_data_root() / "workspaces" / "syllabus" / "ARCHIVED"


def _target_dir(
    db: "HeronDB", title: str, slug: str = "", original_id: str = ""
) -> Path:
    fallback = original_id or slug or "syllabus"
    folder_name = _safe_folder_name(title, fallback)
    return db.get_data_root() / "workspaces" / "syllabus" / folder_name


def _check_conflicts(
    db: "HeronDB",
    active: list[dict[str, Any]],
    title: str,
    slug: str,
    original_id: str,
) -> tuple[str | None, dict[str, Any] | None]:
    from backend.modules.syllabus.library import (
        find_syllabus_title_conflict,
        normalize_syllabus_title,
    )

    title_key = (title or "").strip().casefold()
    existing_title = find_syllabus_title_conflict(title, db=db)
    if existing_title is not None:
        return "title_exists", conflict_item(existing_title)
    if original_id:
        by_id = next(
            (
                s
                for s in active
                if str(s.get("id") or "") == original_id
                and normalize_syllabus_title(str(s.get("title") or "")) != title_key
            ),
            None,
        )
        if by_id is not None:
            return "id_exists", conflict_item(by_id)
    target_dir = _target_dir(db, title, slug, original_id)
    if target_dir.exists():
        return "dir_exists", None
    return None, None


def _find_overwrite_conflicts(
    _db: "HeronDB",
    active: list[dict[str, Any]],
    title: str,
    _slug: str,
    original_id: str,
) -> list[dict[str, Any]]:
    from backend.modules.syllabus.library import normalize_syllabus_title

    title_key = (title or "").strip().casefold()
    out: list[dict[str, Any]] = []
    for item in active:
        if (
            normalize_syllabus_title(str(item.get("title") or "")) == title_key
            or (original_id and str(item.get("id") or "") == original_id)
        ):
            out.append(item)
    return out


def _displaced_metadata(
    item: dict[str, Any], item_dir: Path | None
) -> dict[str, Any]:
    return {
        "module_type": "syllabus",
        "original_id": item.get("id", ""),
        "title": item.get("title", ""),
        "slug": item_dir.name if item_dir is not None else "",
        "subject": item.get("subject", ""),
        "source_file": item.get("source_file", ""),
        "status": item.get("status", ""),
        "point_count": item.get("point_count", 0),
    }


def _snapshot_state(_db: "HeronDB", _item_id: str) -> Any:
    return None


def _delete_active(db: "HeronDB", item_id: str) -> None:
    from backend.modules.syllabus import store

    store.delete_syllabus(db, item_id)


def _restore_displaced(
    db: "HeronDB", row: dict[str, Any], _snapshot: Any
) -> None:
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO syllabi
                (id, title, subject, source_file, status, point_count,
                 folder_id, sort_order, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(row.get("id") or ""),
                str(row.get("title") or ""),
                str(row.get("subject") or ""),
                str(row.get("source_file") or ""),
                str(row.get("status") or "pending"),
                int(row.get("point_count") or 0),
                str(row.get("folder_id") or ""),
                int(row.get("sort_order") or 0),
                str(row.get("created_at") or ""),
                str(row.get("updated_at") or ""),
            ),
        )


def _finalize_restored(
    db: "HeronDB",
    target_dir: Path,
    final_id: str,
    target_title: str,
    _target_slug: str,
    meta: dict[str, Any],
    file_snapshots: dict[Path, bytes | None],
) -> dict[str, Any]:
    from backend.modules.syllabus import store

    extra = meta.get("extra") if isinstance(meta.get("extra"), dict) else {}
    syl_path = target_dir / "syllabus.json"
    syl_data: dict[str, Any] | None = None
    point_count = int(extra.get("point_count") or 0)
    if syl_path.is_file():
        file_snapshots[syl_path] = syl_path.read_bytes()
        try:
            parsed = json.loads(syl_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            parsed = None
        if isinstance(parsed, dict):
            syl_data = parsed
            points = syl_data.get("points")
            if isinstance(points, list):
                point_count = len(points)
    else:
        file_snapshots[syl_path] = None
    subject = str(
        meta.get("subject") or (syl_data or {}).get("subject") or "General"
    )
    status = str(
        extra.get("status") or ("done" if point_count > 0 else "pending")
    )
    source_file = str(
        extra.get("source_file") or (syl_data or {}).get("source_file") or ""
    )
    if syl_data is None:
        syl_data = {"points": []}
    syl_data["syllabus_id"] = final_id
    syl_data["title"] = target_title
    syl_data["syllabus_title"] = target_title
    syl_data["subject"] = subject
    syl_path.write_text(
        json.dumps(syl_data, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    store.create_syllabus(
        db,
        title=target_title,
        subject=subject,
        source_file=source_file,
        status=status,
        syllabus_id=final_id,
        point_count=point_count,
    )
    return {
        "id": final_id,
        "title": target_title,
        "slug": "",
        "subject": subject,
        "status": status,
    }


def _archive_active(_db: "HeronDB", item_id: str) -> dict[str, Any]:
    from backend.modules.syllabus.router import api_delete_syllabus

    return api_delete_syllabus(item_id)


def _rewrite_stored_paths(
    conn: "sqlite3.Connection", rewrite: Callable[[str], str], now: str
) -> None:
    for r in conn.execute("SELECT id, source_file FROM syllabi").fetchall():
        new_src = rewrite(r["source_file"])
        if new_src != r["source_file"]:
            conn.execute(
                "UPDATE syllabi SET source_file=?, updated_at=? WHERE id=?",
                (new_src, now, r["id"]),
            )


def _agent_summary(db: "HeronDB", workspace_id: str) -> dict[str, Any]:
    from backend.modules.syllabus import store

    syl = store.get_syllabus(db, workspace_id) or {}
    return {
        "title": syl.get("title", ""),
        "subject": syl.get("subject", ""),
        "status": syl.get("status", ""),
        "point_count": syl.get("point_count", 0),
    }


def _describe_scopes(db: "HeronDB", syllabus_ids: list[str]) -> dict[str, dict[str, str]]:
    from backend.modules.syllabus import store

    rows = (store.get_syllabus(db, syllabus_id) for syllabus_id in syllabus_ids)
    return {row["id"]: {"title": row["title"], "subject": row["subject"]} for row in rows if row}


_PRESET_GOALS = [
    {
        "id": "syl-summary-md",
        "label_zh": "生成/精炼考纲总结文档",
        "label_en": "Generate/Refine Syllabus Summary MD",
        "prompt": "Inspect the syllabus files in this workspace and write or refine `summary.md` with a concise structured overview of exam sections and key points.",
        "target_hint": "summary.md",
    },
    {
        "id": "syl-audit-points",
        "label_zh": "核对考纲提取完整性",
        "label_en": "Audit Extracted Points MD",
        "prompt": "Compare `raw.md` and extracted syllabus files in this workspace, then write `audit_report.md` noting any missing or ambiguous points.",
        "target_hint": "audit_report.md",
    },
]


def _routers() -> list["APIRouter"]:
    from backend.modules.syllabus.router import router

    return [router]


def _prepare_data(db: "HeronDB") -> None:
    from backend.modules.syllabus.library import migrate_legacy_syllabi_dir

    migrate_legacy_syllabi_dir(db)


MANIFEST = ModuleManifest(
    id="syllabus",
    name="Syllabus Library",
    description=(
        "Global syllabus library with digitization, TOC extraction, and cross-book coverage."
    ),
    role="target",
    api_prefix="/api/modules/syllabus",
    uses=("jobs", "ocr", "publish", "directory", "materials", "mapping_review", "map"),
    supports_workspaces=True,
    supports_agent_dock=True,
    supports_directory_sidebar=True,
    has_module_settings=True,
    togglable=True,
    list_workspaces=_list_workspaces,
    resolve_workspace_dir=_resolve_workspace_dir,
    get_archive_root=_archive_root,
    restore_handler=ModuleRestoreHandler(
        uses_slug=False,
        id_prefix="syl",
        default_slug_fallback="syllabus",
        resolve_target_dir=_target_dir,
        check_conflicts=_check_conflicts,
        find_overwrite_conflicts=_find_overwrite_conflicts,
        build_displaced_metadata=_displaced_metadata,
        snapshot_item_state=_snapshot_state,
        delete_active_item=_delete_active,
        restore_displaced_item=_restore_displaced,
        finalize_restored_item=_finalize_restored,
        archive_active_item=_archive_active,
    ),
    rewrite_stored_paths=_rewrite_stored_paths,
    agent=ModuleAgentCapability(
        build_summary=_agent_summary,
        preset_goals=_PRESET_GOALS,
    ),
    mapping_target=MappingTarget(
        "syllabus_point", ("chapter_point", "chapter"), describe_scopes=_describe_scopes
    ),
    tables=TABLES,
    get_routers=_routers,
    prepare_data=_prepare_data,
)
