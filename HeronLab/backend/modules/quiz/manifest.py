"""Memory Quiz module manifest: everything the framework needs to know about this module.

Heavy module code is imported inside the functions so that reading the manifest
stays cheap and free of import cycles.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from backend.core.import_sources import ImportSources, SourceUsage
from backend.core.mcp import McpModule
from backend.core.module_registry import (
    AgentToolContext,
    ModuleAgentCapability,
    ModuleManifest,
    ModuleRestoreHandler,
    ReviewItem,
    ReviewSource,
    make_slug_conflict_checker,
    make_slug_target_dir_resolver,
    slug_find_overwrite_conflicts,
)
from backend.modules.quiz.tables import TABLES

if TYPE_CHECKING:
    import sqlite3

    from fastapi import APIRouter

    from backend.core.db import HeronDB


def _list_workspaces(db: "HeronDB") -> list[dict[str, Any]]:
    from backend.modules.quiz.repository import list_decks

    return list_decks(db)


def _resolve_workspace_dir(
    db: "HeronDB", deck_id: str, create: bool = False
) -> Path | None:
    from backend.modules.quiz.storage import resolve_deck_dir

    return resolve_deck_dir(db, deck_id, create=create)


def _archive_root(db: "HeronDB") -> Path:
    from backend.modules.quiz.storage import quiz_archive_root

    return quiz_archive_root(db)


def _displaced_metadata(
    item: dict[str, Any], _item_dir: Path | None
) -> dict[str, Any]:
    from backend.modules.quiz.repository import build_deck_archive_metadata

    return build_deck_archive_metadata(item)


def _snapshot_state(db: "HeronDB", item_id: str) -> Any:
    from backend.modules.quiz.repository import snapshot_deck_children

    return snapshot_deck_children(db, item_id)


def _delete_active(db: "HeronDB", item_id: str) -> None:
    from backend.modules.quiz.repository import delete_deck_row

    delete_deck_row(db, item_id)


def _restore_displaced(
    db: "HeronDB", row: dict[str, Any], snapshot: Any
) -> None:
    from backend.modules.quiz.repository import restore_deck_row_and_children

    restore_deck_row_and_children(
        db, row, snapshot if isinstance(snapshot, dict) else None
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
    from backend.modules.quiz.repository import (
        create_deck,
        delete_deck_row,
        restore_deck_children,
    )
    from backend.modules.quiz.storage import (
        DECK_META_FILENAME,
        read_deck_manifest,
        write_deck_manifest,
    )

    extra = meta.get("extra") if isinstance(meta.get("extra"), dict) else {}
    manifest_path = target_dir / DECK_META_FILENAME
    if manifest_path.is_file():
        file_snapshots[manifest_path] = manifest_path.read_bytes()
    else:
        file_snapshots[manifest_path] = None
    existing_manifest = read_deck_manifest(target_dir) or {}

    description = str(
        extra.get("description")
        or existing_manifest.get("description")
        or ""
    )
    question_type = str(
        extra.get("question_type")
        or existing_manifest.get("question_type")
        or "text_recall"
    )
    source_type = str(
        extra.get("source_type")
        or existing_manifest.get("source_type")
        or "manual"
    )
    source_ref = str(
        extra.get("source_ref")
        or existing_manifest.get("source_ref")
        or ""
    )
    version = int(extra.get("version") or existing_manifest.get("version") or 1)
    raw_tags = (
        extra.get("tags")
        if isinstance(extra.get("tags"), list)
        else existing_manifest.get("tags")
    )
    tags = [str(t) for t in raw_tags] if isinstance(raw_tags, list) else []
    status = str(
        extra.get("status")
        or existing_manifest.get("status")
        or "active"
    )
    db_meta = (
        extra.get("meta")
        if isinstance(extra.get("meta"), dict)
        else (
            existing_manifest.get("meta")
            if isinstance(existing_manifest.get("meta"), dict)
            else {}
        )
    )

    deck = create_deck(
        db,
        title=target_title,
        description=description,
        question_type=question_type,
        source_type=source_type,
        source_ref=source_ref,
        version=version,
        tags=tags,
        status=status,
        meta=db_meta,
        slug=target_slug,
        deck_id=final_id,
        workspace_path=target_dir,
        create_dir=False,
    )
    try:
        state = meta.get("state")
        if isinstance(state, dict):
            restore_deck_children(db, final_id, state)
        write_deck_manifest(target_dir, deck)
    except Exception:
        delete_deck_row(db, final_id)
        raise
    return {
        "id": final_id,
        "title": target_title,
        "slug": target_slug,
        "subject": "",
        "status": status,
    }


def _archive_active(db: "HeronDB", item_id: str) -> dict[str, Any]:
    from backend.modules.quiz.repository import archive_deck

    return archive_deck(db, item_id)


def _rewrite_stored_paths(
    conn: "sqlite3.Connection", rewrite: Callable[[str], str], _now: str
) -> None:
    for r in conn.execute("SELECT id, workspace_path FROM quiz_decks").fetchall():
        new_ws = rewrite(r["workspace_path"])
        if new_ws != r["workspace_path"]:
            # Keep updated_at: it drives the visible deck order.
            conn.execute(
                "UPDATE quiz_decks SET workspace_path=? WHERE id=?", (new_ws, r["id"])
            )


def _review_items(db: "HeronDB", item_ids: list[str]) -> dict[str, ReviewItem]:
    from backend.modules.quiz.review_items import describe

    return describe(db, item_ids)


def _agent_summary(db: "HeronDB", workspace_id: str) -> dict[str, Any]:
    from backend.modules.quiz.repository import count_deck_items, get_deck

    deck = get_deck(db, workspace_id) or {}
    return {
        "slug": deck.get("slug", ""),
        "title": deck.get("title", ""),
        "question_type": deck.get("question_type", ""),
        "source_type": deck.get("source_type", ""),
        "version": deck.get("version", 1),
        "status": deck.get("status", ""),
        "item_count": count_deck_items(db, workspace_id) if deck else 0,
    }


def _agent_tools() -> list[dict[str, Any]]:
    from backend.modules.quiz.mcp_service import (
        get_quiz_agent_dock_tools,
        get_quiz_openai_tools,
    )

    return [*get_quiz_openai_tools(), *get_quiz_agent_dock_tools()]


def _execute_agent_tool(
    ctx: AgentToolContext, name: str, args: dict[str, Any]
) -> str | None:
    from backend.modules.quiz.mcp_service import (
        AGENT_DOCK_QUIZ_TOOLS,
        execute_quiz_agent_dock_tool,
        execute_quiz_mcp_tool,
    )
    from backend.modules.quiz.schema import MCP_WHITELIST_TOOLS

    if name in MCP_WHITELIST_TOOLS:
        result = execute_quiz_mcp_tool(
            ctx.db, name, args, channel="agent_dock", workspace_dir=ctx.ws_root
        )
        return ctx.truncate(json.dumps(result, ensure_ascii=False, indent=2))
    if name in AGENT_DOCK_QUIZ_TOOLS:
        result = execute_quiz_agent_dock_tool(
            ctx.db, name, args, deck_id=ctx.workspace_id, session_id=ctx.session_id
        )
        encoded = json.dumps(result, ensure_ascii=False, indent=2)
        # Keep mutation/restore payloads intact so the harness can parse workspace_mutated.
        if name in ("quiz_edit_deck", "quiz_restore_backup"):
            return encoded
        return ctx.truncate(encoded)
    return None


_PRESET_GOALS = [
    {
        "id": "quiz-audit-items",
        "label_zh": "检查题目质量",
        "label_en": "Audit Deck Items",
        "prompt": "Read every item of the current deck with the quiz tools, then write `audit_report.md` listing duplicate prompts, ambiguous or likely wrong answers, and missing aliases. Do not change the deck itself.",
        "target_hint": "audit_report.md",
    },
]


def _source_ids() -> list[str]:
    from backend.modules.quiz import sources

    return sources.list_ids()


def _source_usage(db: "HeronDB") -> dict[str, SourceUsage]:
    from backend.modules.quiz import sources

    return sources.usage(db)


def _mcp() -> McpModule:
    from backend.modules.quiz.mcp_service import SERVER, handle_mcp_jsonrpc

    return McpModule(
        "heron-quiz", SERVER, lambda db, message: handle_mcp_jsonrpc(db, message, channel="mcp_stdio")
    )


def _routers() -> list["APIRouter"]:
    from backend.modules.quiz.mcp_router import router as mcp_router
    from backend.modules.quiz.router import router

    return [router, mcp_router]


MANIFEST = ModuleManifest(
    id="quiz",
    name="Memory Quiz",
    description=(
        "Standalone memory quiz and deck workspace."
    ),
    role="tool",
    api_prefix="/api/modules/quiz",
    uses=("jobs", "ocr", "review", "import_sources"),
    mcp=_mcp,
    import_sources=ImportSources(list_ids=_source_ids, usage=_source_usage),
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
        id_prefix="deck",
        default_slug_fallback="quiz-deck",
        resolve_target_dir=make_slug_target_dir_resolver("quiz"),
        check_conflicts=make_slug_conflict_checker("quiz"),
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
    review=ReviewSource(mode="answer", describe=_review_items),
    agent=ModuleAgentCapability(
        build_summary=_agent_summary,
        preset_goals=_PRESET_GOALS,
        list_tools=_agent_tools,
        execute_tool=_execute_agent_tool,
    ),
    tables=TABLES,
    get_routers=_routers,
)
