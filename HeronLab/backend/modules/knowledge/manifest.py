"""Knowledge graph manifest. Heavy code is imported inside the functions, as in the other modules."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from backend.core.materials import MappingTarget
from backend.core.module_registry import (
    ModuleAgentCapability,
    ModuleManifest,
    ModuleRestoreHandler,
    ReviewItem,
    ReviewSource,
    make_slug_conflict_checker,
    make_slug_target_dir_resolver,
    slug_find_overwrite_conflicts,
)
from backend.modules.knowledge.tables import TABLES

if TYPE_CHECKING:
    import sqlite3
    from fastapi import APIRouter

    from backend.core.db import HeronDB


def _list_workspaces(db: "HeronDB") -> list[dict[str, Any]]:
    from . import workspaces

    return workspaces.list_workspaces(db)


def _resolve_workspace_dir(
    db: "HeronDB", workspace_id: str, create: bool = False
) -> Path | None:
    from . import workspaces

    return workspaces.resolve_workspace_dir(db, workspace_id, create=create)


def _archive_root(db: "HeronDB") -> Path:
    from . import workspaces

    return workspaces.archive_root(db)


def _displaced_metadata(
    item: dict[str, Any], _item_dir: Path | None
) -> dict[str, Any]:
    return {
        "module_type": "knowledge",
        "original_id": str(item.get("id") or ""),
        "title": str(item.get("title") or ""),
        "slug": str(item.get("slug") or ""),
        "subject": str(item.get("subject") or ""),
        "folder_id": str(item.get("folder_id") or ""),
        "is_default": bool(item.get("is_default", 0)),
    }


def _snapshot_state(db: "HeronDB", item_id: str) -> Any:
    from . import workspaces

    return workspaces.snapshot_workspace_state(db, item_id)


def _delete_active(db: "HeronDB", item_id: str) -> None:
    from . import workspaces

    workspaces.delete_workspace_db_only(db, item_id)


def _restore_displaced(
    db: "HeronDB", row: dict[str, Any], snapshot: Any
) -> None:
    from . import workspaces

    if isinstance(snapshot, dict):
        workspaces.finalize_restored_workspace(
            db,
            workspaces.workspace_dir(db, str(row.get("slug") or "")),
            str(row.get("id") or ""),
            str(row.get("title") or ""),
            str(row.get("slug") or ""),
            {
                "state": snapshot,
                "subject": row.get("subject", ""),
                "folder_id": row.get("folder_id", ""),
            },
            {},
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
    from . import workspaces

    return workspaces.finalize_restored_workspace(
        db,
        target_dir,
        final_id,
        target_title,
        target_slug,
        meta,
        file_snapshots,
    )


def _archive_active(db: "HeronDB", item_id: str) -> dict[str, Any]:
    from . import workspaces

    return workspaces.archive_workspace(db, item_id)


def _rewrite_stored_paths(
    conn: "sqlite3.Connection", rewrite: Callable[[str], str], _now: str
) -> None:
    # Knowledge workspace paths are resolved relative to <HERON_DATA_ROOT>/workspaces/knowledge/<slug>,
    # so no absolute paths are persisted in SQLite.
    pass


def _agent_summary(db: "HeronDB", workspace_id: str) -> dict[str, Any]:
    from . import workspaces

    ws = workspaces.get_workspace(db, workspace_id) or {}
    return {
        "slug": ws.get("slug", ""),
        "title": ws.get("title", ""),
        "card_count": ws.get("card_count", 0),
    }


_PRESET_GOALS = [
    {
        "id": "kg-audit-cards",
        "label_zh": "检查知识卡片完整度与分支结构",
        "label_en": "Audit Knowledge Cards & Branches",
        "prompt": "Inspect cards and branches in the current knowledge workspace, check for missing links or empty branches, and summarize issues and recommended edits.",
        "target_hint": "summary",
    },
    {
        "id": "kg-split-long-card",
        "label_zh": "拆分当前长卡片",
        "label_en": "Split Current Long Card",
        "prompt": (
            "Read all pages of the currently focused card with kg_read_card (noting its `rev` and any locked blocks) "
            "and review its mapped materials. Plan a lossless split into a parent overview and focused child cards, "
            "preferring `children[].blocks` (and optional `parent_blocks` / `drop_blocks`) to move blocks verbatim with "
            "their citations and locks intact, then submit kg_split_card for approval."
        ),
        "target_hint": "split plan",
    },
    {
        "id": "kg-organize-branches",
        "label_zh": "梳理分支层级与关联",
        "label_en": "Organize Branches & Links",
        "prompt": "Review the focused card's neighborhood and propose branch reorganization, child/related link cleanups, or metadata improvements via kg_apply_changes.",
        "target_hint": "batch change plan",
    },
]


def _agent_list_tools() -> list[dict[str, Any]]:
    from . import agent_tools

    return agent_tools.list_tools()


def _agent_tool_specs() -> list[Any]:
    from . import agent_tools

    return agent_tools.get_tool_specs()


def _agent_prepare_tool_call(
    ctx: Any, tool_name: str, arguments: dict[str, Any], policy: str
) -> Any:
    from . import agent_tools

    return agent_tools.prepare_tool_call(ctx, tool_name, arguments, policy)


def _agent_execute_tool(
    ctx: Any, tool_name: str, arguments: dict[str, Any]
) -> str | None:
    from . import agent_tools

    return agent_tools.execute_tool(ctx, tool_name, arguments)


def _agent_format_ui_context(ctx: Any, ui_context: dict[str, Any]) -> str:
    from . import agent_tools

    return agent_tools.format_ui_context(ctx, ui_context)


def _review_items(db: "HeronDB", item_ids: list[str]) -> dict[str, ReviewItem]:
    from .store import describe_for_review

    return describe_for_review(db, item_ids)


def _routers() -> list["APIRouter"]:
    from .mapping_router import router as mapping_router
    from .router import router

    return [router, mapping_router]


MANIFEST = ModuleManifest(
    id="knowledge",
    name="Knowledge Graph",
    description="Shared knowledge cards browsed as a zoomable map.",
    role="target",
    api_prefix="/api/knowledge",
    uses=("jobs", "map", "review", "text_check", "materials", "mapping_review"),
    supports_workspaces=True,
    supports_agent_dock=True,
    supports_directory_sidebar=False,
    has_module_settings=True,
    togglable=True,
    list_workspaces=_list_workspaces,
    resolve_workspace_dir=_resolve_workspace_dir,
    get_archive_root=_archive_root,
    restore_handler=ModuleRestoreHandler(
        uses_slug=True,
        id_prefix="kg-ws",
        default_slug_fallback="kg-workspace",
        resolve_target_dir=make_slug_target_dir_resolver("knowledge"),
        check_conflicts=make_slug_conflict_checker("knowledge"),
        find_overwrite_conflicts=slug_find_overwrite_conflicts,
        build_displaced_metadata=_displaced_metadata,
        snapshot_item_state=_snapshot_state,
        delete_active_item=_delete_active,
        restore_displaced_item=_restore_displaced,
        finalize_restored_item=_finalize_restored,
        archive_active_item=_archive_active,
        persist_state_in_archive=True,
    ),
    rewrite_stored_paths=_rewrite_stored_paths,
    agent=ModuleAgentCapability(
        build_summary=_agent_summary,
        preset_goals=_PRESET_GOALS,
        list_tools=_agent_list_tools,
        tool_specs=_agent_tool_specs,
        default_shared_tool_overrides={
            "write_file": {"enabled": False},
            "edit_file": {"enabled": False},
            "run_command": {"enabled": False},
        },
        prepare_tool_call=_agent_prepare_tool_call,
        execute_tool=_agent_execute_tool,
        format_ui_context=_agent_format_ui_context,
    ),
    mapping_target=MappingTarget("kg_entry", ("text_item",)),
    review=ReviewSource(mode="recall", describe=_review_items),
    tables=TABLES,
    get_routers=_routers,
)
