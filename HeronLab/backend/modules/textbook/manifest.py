"""Textbook module manifest: everything the framework needs to know about this module.

Heavy module code is imported inside the functions so that reading the manifest
stays cheap and free of import cycles.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from backend.core.materials import Container, MaterialItem, MaterialSource, Unit
from backend.core.module_registry import (
    ModuleAgentCapability,
    ModuleManifest,
    ModuleRestoreHandler,
    make_slug_conflict_checker,
    make_slug_target_dir_resolver,
    slug_find_overwrite_conflicts,
)
from backend.core.workspace_rows import archive_metadata, insert_workspace_row, make_path_rewriter

if TYPE_CHECKING:
    from fastapi import APIRouter

    from backend.core.db import HeronDB


_CHILD_TABLES = (
    "syllabus_points",
    "knowledge_points",
    "syllabus_kp_links",
    "vault_documents",
)


def _list_workspaces(db: "HeronDB") -> list[dict[str, Any]]:
    return db.list_workspaces(module_type="textbook")


def _resolve_workspace_dir(
    db: "HeronDB", workspace_id: str, create: bool = False
) -> Path | None:
    ws = db.get_workspace(workspace_id)
    if not ws:
        return None
    root = Path(ws["workspace_path"])
    if create:
        os.makedirs(root, exist_ok=True)
        return root
    return root if root.is_dir() else None


def _archive_root(db: "HeronDB") -> Path:
    return db.get_data_root() / "workspaces" / "textbook" / "ARCHIVED"


def _snapshot_children(
    db: "HeronDB", workspace_id: str
) -> dict[str, list[dict[str, Any]]]:
    snapshot: dict[str, list[dict[str, Any]]] = {}
    with db.connect() as conn:
        for table in _CHILD_TABLES:
            rows = conn.execute(
                f"SELECT * FROM {table} WHERE workspace_id = ?", (workspace_id,)
            ).fetchall()
            snapshot[table] = [dict(r) for r in rows]
    return snapshot


def _delete_active(db: "HeronDB", item_id: str) -> None:
    db.delete_workspace(item_id)


def _restore_displaced(
    db: "HeronDB", row: dict[str, Any], children: Any
) -> None:
    with db.connect() as conn:
        insert_workspace_row(conn, row)
        if isinstance(children, dict):
            for table, rows in children.items():
                if not rows or table not in _CHILD_TABLES:
                    continue
                cols = list(rows[0].keys())
                col_sql = ", ".join(cols)
                placeholders = ", ".join("?" for _ in cols)
                for child_row in rows:
                    conn.execute(
                        f"INSERT OR IGNORE INTO {table} ({col_sql}) VALUES ({placeholders})",
                        tuple(child_row[c] for c in cols),
                    )


def _finalize_restored(
    db: "HeronDB",
    target_dir: Path,
    final_id: str,
    target_title: str,
    target_slug: str,
    meta: dict[str, Any],
    file_snapshots: dict[Path, bytes | None],
) -> dict[str, Any]:
    extra = meta.get("extra") if isinstance(meta.get("extra"), dict) else {}
    state_path = target_dir / "state.json"
    state_data: dict[str, Any] | None = None
    if state_path.is_file():
        file_snapshots[state_path] = state_path.read_bytes()
        try:
            parsed = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            parsed = None
        if isinstance(parsed, dict):
            state_data = parsed
    subject = str(
        meta.get("subject") or (state_data or {}).get("subject") or "General"
    )
    status = str(extra.get("status") or "created") or "created"
    if state_data is not None:
        state_data["title"] = target_title
        state_data["slug"] = target_slug
        state_data["subject"] = subject
        state_data["workspace_id"] = final_id
        state_data["workspace_path"] = str(target_dir)
        state_data["output_path"] = str(target_dir / "output")
        from backend.modules.textbook.state import save_state

        save_state(target_dir, state_data)
    db_meta = extra.get("meta") if isinstance(extra.get("meta"), dict) else {}
    db.create_workspace(
        module_type="textbook",
        slug=target_slug,
        title=target_title,
        subject=subject,
        workspace_path=target_dir,
        output_path=target_dir / "output",
        meta=db_meta,
        workspace_id=final_id,
        status=status,
    )
    return {
        "id": final_id,
        "title": target_title,
        "slug": target_slug,
        "subject": subject,
        "status": status,
    }


def _archive_active(_db: "HeronDB", item_id: str) -> dict[str, Any]:
    from backend.modules.textbook.router import api_delete_workspace

    return api_delete_workspace(item_id)


def _agent_summary(db: "HeronDB", workspace_id: str) -> dict[str, Any]:
    ws = db.get_workspace(workspace_id) or {}
    return {
        "title": ws.get("title", ""),
        "subject": ws.get("subject", ""),
        "status": ws.get("status", ""),
    }


_PRESET_GOALS = [
    {
        "id": "tb-summary-md",
        "label_zh": "生成/精炼教材总结文档",
        "label_en": "Generate/Refine Summary MD",
        "prompt": "Inspect the textbook workspace files and write or refine `parsed/summary.md` with a clear structured summary of chapters and key concepts.",
        "target_hint": "parsed/summary.md",
    },
    {
        "id": "tb-coverage-gaps",
        "label_zh": "检查考纲覆盖缺口",
        "label_en": "Check Coverage Gaps MD",
        "prompt": "Inspect syllabus mapping and chapter files in this workspace, then write `parsed/coverage_gaps.md` listing uncovered or weakly covered syllabus points.",
        "target_hint": "parsed/coverage_gaps.md",
    },
]


def _routers() -> list["APIRouter"]:
    from backend.modules.textbook.router import router

    return [router]


def _prepare_data(db: "HeronDB") -> None:
    from backend.modules.textbook.settings import ensure_builtin_presets

    ensure_builtin_presets(db)


def _containers(db: "HeronDB") -> list[Container]:
    from backend.modules.textbook import materials

    return materials.list_containers(db)


def _units(db: "HeronDB", workspace_id: str) -> list[Unit]:
    from backend.modules.textbook import materials

    return materials.list_units(db, workspace_id)


def _items(db: "HeronDB", workspace_id: str, keys: list[str]) -> list[MaterialItem]:
    from backend.modules.textbook import materials

    return materials.load_items(db, workspace_id, keys)


def _extract(db: "HeronDB", workspace_id: str, keys: list[str]) -> dict[str, Any]:
    from backend.modules.textbook import materials

    return materials.start_extraction(db, workspace_id, keys)


def _page_image(db: "HeronDB", workspace_id: str, page: int, find: str) -> dict[str, Any]:
    from backend.modules.textbook import materials

    return materials.page_image(db, workspace_id, page, find)


def _point_units(db: "HeronDB", workspace_id: str) -> list[Unit]:
    from backend.modules.textbook import chapter_materials

    return chapter_materials.list_point_units(db, workspace_id)


def _point_items(db: "HeronDB", workspace_id: str, keys: list[str]) -> list[MaterialItem]:
    from backend.modules.textbook import chapter_materials

    return chapter_materials.load_point_items(db, workspace_id, keys)


def _point_detail(item: MaterialItem) -> list[tuple[str, str]]:
    from backend.modules.textbook import chapter_materials

    return chapter_materials.point_detail(item)


def _contents_units(db: "HeronDB", workspace_id: str) -> list[Unit]:
    from backend.modules.textbook import chapter_materials

    return chapter_materials.list_contents_units(db, workspace_id)


def _contents_items(db: "HeronDB", workspace_id: str, keys: list[str]) -> list[MaterialItem]:
    from backend.modules.textbook import chapter_materials

    return chapter_materials.load_contents_items(db, workspace_id, keys)


def _decide_doubt(db: "HeronDB", *args: str) -> None:
    from backend.modules.textbook import materials

    materials.decide_doubt(db, *args)


def _item_settings(db: "HeronDB") -> dict[str, str]:
    from backend.modules.textbook import materials

    return materials.get_item_settings(db)


def _save_item_settings(db: "HeronDB", values: dict[str, str]) -> None:
    from backend.modules.textbook import materials

    materials.save_item_settings(db, values)


MANIFEST = ModuleManifest(
    id="textbook",
    name="Textbook Deconstruction",
    description=(
        "Syllabus & textbook digitization, on-demand chapter sub-agent refinement, "
        "and progressive syllabus mapping."
    ),
    role="source",
    api_prefix="/api/modules/textbook",
    uses=("jobs", "ocr", "publish", "directory", "text_check", "materials"),
    supports_workspaces=True,
    supports_agent_dock=True,
    supports_directory_sidebar=True,
    has_module_settings=True,
    togglable=True,
    list_workspaces=_list_workspaces,
    resolve_workspace_dir=_resolve_workspace_dir,
    get_archive_root=_archive_root,
    restore_handler=ModuleRestoreHandler(
        uses_slug=True,
        id_prefix="ws",
        default_slug_fallback="book-project",
        resolve_target_dir=make_slug_target_dir_resolver("textbook"),
        check_conflicts=make_slug_conflict_checker("textbook"),
        find_overwrite_conflicts=slug_find_overwrite_conflicts,
        build_displaced_metadata=archive_metadata,
        snapshot_item_state=_snapshot_children,
        delete_active_item=_delete_active,
        restore_displaced_item=_restore_displaced,
        finalize_restored_item=_finalize_restored,
        archive_active_item=_archive_active,
    ),
    rewrite_stored_paths=make_path_rewriter("textbook"),
    agent=ModuleAgentCapability(
        build_summary=_agent_summary,
        preset_goals=_PRESET_GOALS,
    ),
    materials=(
        MaterialSource(
            kind="text_item",
            mapping_source_type="textbook_kp",
            match_level="direct",
            list_containers=_containers,
            list_units=_units,
            load_items=_items,
            prepare=_extract,
            page_image=_page_image,
            decide_doubt=_decide_doubt,
            get_settings=_item_settings,
            save_settings=_save_item_settings,
        ),
        MaterialSource(
            kind="chapter_point",
            mapping_source_type="textbook_kp",
            match_level="refined",
            list_containers=_containers,
            list_units=_point_units,
            load_items=_point_items,
            item_detail=_point_detail,
            label=("按知识点（精细）", "By knowledge point (detailed)"),
            unavailable_label=("未精读", "Not refined"),
            hint=("没精读的章，先到教材里做精读。", "Refine a chapter in the textbook first."),
        ),
        MaterialSource(
            kind="chapter",
            mapping_source_type="textbook_toc",
            match_level="coarse",
            list_containers=_containers,
            list_units=_contents_units,
            load_items=_contents_items,
            label=("按章节目录（粗略）", "By table of contents (rough)"),
            unavailable_label=("还没有目录", "No contents yet"),
        ),
    ),
    get_routers=_routers,
    prepare_data=_prepare_data,
)
