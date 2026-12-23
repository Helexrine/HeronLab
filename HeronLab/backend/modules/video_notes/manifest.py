"""Video notes manifest. Heavy code is imported inside the functions, as in the other modules."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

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

_ID = "video_notes"


def _resolve_workspace_dir(db: "HeronDB", workspace_id: str, create: bool = False) -> Path | None:
    ws = db.get_workspace(workspace_id)
    if not ws:
        return None
    root = Path(ws["workspace_path"])
    if create:
        root.mkdir(parents=True, exist_ok=True)
    return root if root.is_dir() else None


def _restore_displaced(db: "HeronDB", row: dict[str, Any], _children: Any) -> None:
    with db.connect() as conn:
        insert_workspace_row(conn, row)


def _finalize_restored(
    db: "HeronDB",
    target_dir: Path,
    final_id: str,
    title: str,
    slug: str,
    meta: dict[str, Any],
    _file_snapshots: dict[Path, bytes | None],
) -> dict[str, Any]:
    from .files import read_json

    extra = meta.get("extra") or {}
    saved = extra.get("meta") or {}
    if not saved.get("video"):  # an archive without its metadata file
        saved = {"video": read_json(target_dir / "raw" / "meta.json") or {}}
    status = str(extra.get("status") or "created")
    db.create_workspace(
        module_type=_ID, slug=slug, title=title, subject="", workspace_path=target_dir,
        output_path=target_dir / "output", meta=saved, workspace_id=final_id, status=status,
    )
    return {"id": final_id, "title": title, "slug": slug, "subject": "", "status": status}


def _archive_active(_db: "HeronDB", item_id: str) -> dict[str, Any]:
    from .router import api_archive_video

    return api_archive_video(item_id)


def _agent_summary(db: "HeronDB", workspace_id: str) -> dict[str, Any]:
    ws = db.get_workspace(workspace_id) or {}
    video = (ws.get("meta") or {}).get("video") or {}
    return {
        "title": ws.get("title", ""),
        "status": ws.get("status", ""),
        "author": video.get("author", ""),
        "url": video.get("url", ""),
        "files": "parsed/transcript.md is the transcript; output/<template>/vNNNN.md are the notes.",
    }


_PRESET_GOALS = [
    {
        "id": "vn-key-points",
        "label_zh": "提取视频要点",
        "label_en": "Extract Key Points",
        "prompt": "Read `parsed/transcript.md` and write `parsed/key_points.md`: the main points of the video in the language of the user, each with its timestamp from the transcript.",
        "target_hint": "parsed/key_points.md",
    },
]


def _routers() -> list["APIRouter"]:
    from .router import router

    return [router]


MANIFEST = ModuleManifest(
    id=_ID,
    name="Video Notes",
    description="Online or local video to transcript, and AI notes that link back to the video.",
    role="source",
    api_prefix="/api/modules/video_notes",
    uses=("jobs", "directory", "text_check"),
    has_module_settings=True,
    list_workspaces=lambda db: db.list_workspaces(module_type=_ID),
    resolve_workspace_dir=_resolve_workspace_dir,
    get_archive_root=lambda db: db.get_data_root() / "workspaces" / _ID / "ARCHIVED",
    restore_handler=ModuleRestoreHandler(
        uses_slug=True,
        id_prefix="ws",
        default_slug_fallback="video",
        resolve_target_dir=make_slug_target_dir_resolver(_ID),
        check_conflicts=make_slug_conflict_checker(_ID),
        find_overwrite_conflicts=slug_find_overwrite_conflicts,
        build_displaced_metadata=archive_metadata,
        snapshot_item_state=lambda _db, _item_id: None,
        delete_active_item=lambda db, item_id: db.delete_workspace(item_id),
        restore_displaced_item=_restore_displaced,
        finalize_restored_item=_finalize_restored,
        archive_active_item=_archive_active,
    ),
    rewrite_stored_paths=make_path_rewriter(_ID),
    agent=ModuleAgentCapability(build_summary=_agent_summary, preset_goals=_PRESET_GOALS),
    get_routers=_routers,
)
