"""Module Manager API: built-in module listing, archive restore, and session cleanup.

Fully generic over ``ModuleManifest`` + ``ModuleRestoreHandler`` — zero
module-ID hardcoding.
"""
from __future__ import annotations

import logging
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend.core.archive import (
    ARCHIVE_META_FILENAME,
    list_archives,
    move_to_archive,
    read_archive_metadata,
    read_archive_state,
    remove_archive_sidecars,
    safe_resolve_archive_dir,
)
from backend.core.db import HeronDB, get_db
from backend.core.module_registry import (
    ModuleManifest,
    ModuleRestoreHandler,
    get_module,
    list_modules,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/modules-manager", tags=["modules-manager"])


class CheckRestorePayload(BaseModel):
    new_title: str | None = None
    new_slug: str | None = None


class RestorePayload(BaseModel):
    strategy: Literal["direct", "rename", "auto_suffix", "archive_and_overwrite"]
    new_title: str | None = None
    new_slug: str | None = None


def _slugify(raw: str, fallback: str = "workspace") -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", (raw or "").strip().lower()).strip("-")
    return s or fallback


def _strip_archive_suffix(name: str) -> str:
    return re.sub(r"_\d{8}-\d{6}(?:-\d+)?$", "", name) or name


def _require_module(module_id: str) -> ModuleManifest:
    manifest = get_module(module_id)
    if manifest is None:
        raise HTTPException(status_code=404, detail="Module not found")
    return manifest


def _require_workspace_module(module_id: str) -> ModuleManifest:
    manifest = _require_module(module_id)
    if not manifest.supports_workspaces:
        raise HTTPException(status_code=400, detail="Module does not manage workspaces")
    return manifest


def _require_restore_handler(manifest: ModuleManifest) -> ModuleRestoreHandler:
    if manifest.restore_handler is None:
        raise HTTPException(
            status_code=400,
            detail=f"Module '{manifest.id}' does not register a restore handler",
        )
    return manifest.restore_handler


def _active_items(manifest: ModuleManifest, db: HeronDB) -> list[dict[str, Any]]:
    if manifest.list_workspaces is None:
        return []
    return list(manifest.list_workspaces(db))


def _archive_root(manifest: ModuleManifest, db: HeronDB) -> Path:
    if manifest.get_archive_root is None:
        raise HTTPException(status_code=400, detail="Module has no archive root")
    return manifest.get_archive_root(db)


def _load_archive(
    manifest: ModuleManifest, db: HeronDB, archive_name: str
) -> tuple[Path, dict[str, Any]]:
    root = _archive_root(manifest, db)
    try:
        archive_dir = safe_resolve_archive_dir(root, archive_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not archive_dir.is_dir():
        raise HTTPException(status_code=404, detail="Archive not found")
    return archive_dir, read_archive_metadata(archive_dir, manifest.id)


def _id_in_use(manifest: ModuleManifest, db: HeronDB, item_id: str) -> bool:
    if not item_id:
        return False
    return any(str(i.get("id") or "") == item_id for i in _active_items(manifest, db))


def _suggest_unique(
    manifest: ModuleManifest,
    handler: ModuleRestoreHandler,
    db: HeronDB,
    base_title: str,
    fallback_id: str = "",
    fallback_slug: str = "",
) -> tuple[str, str]:
    active = _active_items(manifest, db)
    title_keys = {
        str(w.get("title") or "").strip().casefold()
        for w in active
        if str(w.get("title") or "").strip()
    }
    slug_keys = {str(w.get("slug") or "") for w in active if w.get("slug")}
    base = (base_title or "").strip() or _strip_archive_suffix(
        fallback_slug or "Restored"
    )
    for n in range(1, 1000):
        candidate_title = (
            f"{base} (Restored)" if n == 1 else f"{base} (Restored {n})"
        )
        if candidate_title.strip().casefold() in title_keys:
            continue
        if handler.uses_slug:
            candidate_slug = _slugify(candidate_title, handler.default_slug_fallback)
            if candidate_slug in slug_keys:
                continue
            target = handler.resolve_target_dir(
                db, candidate_title, candidate_slug, fallback_id
            )
            if target.exists():
                continue
            return candidate_title, candidate_slug
        target = handler.resolve_target_dir(
            db, candidate_title, fallback_slug, fallback_id
        )
        if target.exists():
            continue
        return candidate_title, ""
    candidate_title = f"{base} (Restored {uuid.uuid4().hex[:4]})"
    candidate_slug = (
        _slugify(candidate_title, handler.default_slug_fallback)
        if handler.uses_slug
        else ""
    )
    return candidate_title, candidate_slug


def _rollback_restore(
    db: HeronDB,
    handler: ModuleRestoreHandler,
    archive_dir: Path,
    target_dir: Path,
    archive_moved: bool,
    meta_bytes: bytes | None,
    file_snapshots: dict[Path, bytes | None],
    created_id: str | None,
    displaced: list[dict[str, Any]],
) -> None:
    if created_id:
        try:
            handler.delete_active_item(db, created_id)
        except Exception:
            pass
    if archive_moved:
        try:
            for path, content in file_snapshots.items():
                try:
                    if path.exists() or path.is_file():
                        path.unlink()
                except OSError:
                    pass
                if content is not None:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
            archive_dir.parent.mkdir(parents=True, exist_ok=True)
            if target_dir.exists():
                if archive_dir.exists():
                    shutil.rmtree(target_dir, ignore_errors=True)
                else:
                    shutil.move(str(target_dir), str(archive_dir))
            if meta_bytes is not None and archive_dir.is_dir():
                (archive_dir / ARCHIVE_META_FILENAME).write_bytes(meta_bytes)
            elif archive_dir.is_dir():
                try:
                    (archive_dir / ARCHIVE_META_FILENAME).unlink(missing_ok=True)
                except OSError:
                    pass
        except Exception:
            pass
    for rec in reversed(displaced):
        try:
            arch_path = rec.get("archive_path")
            orig_dir = rec.get("original_dir")
            if arch_path is not None and orig_dir is not None:
                src = Path(arch_path)
                dst = Path(orig_dir)
                if src.is_dir():
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    if dst.exists():
                        shutil.rmtree(dst, ignore_errors=True)
                    shutil.move(str(src), str(dst))
                    remove_archive_sidecars(dst)
            row = rec.get("db_row")
            if not row or not rec.get("db_deleted"):
                continue
            handler.restore_displaced_item(db, row, rec.get("db_snapshot"))
        except Exception:
            pass


# ---- Endpoints ----
@router.get("/modules")
def api_list_modules() -> list[dict[str, Any]]:
    db = get_db()
    out: list[dict[str, Any]] = []
    for manifest in list_modules():
        active_count = 0
        archived_count = 0
        if manifest.supports_workspaces and manifest.list_workspaces is not None:
            active_count = len(_active_items(manifest, db))
        if manifest.get_archive_root is not None:
            archived_count = len(
                list_archives(manifest.get_archive_root(db), manifest.id)
            )
        out.append(
            {
                **manifest.to_public_dict(),
                "active_count": active_count,
                "archived_count": archived_count,
            }
        )
    return out


@router.get("/attention")
def api_list_attention() -> list[dict[str, Any]]:
    """Pending work per module, for navigation badges and the reminder bar."""
    db = get_db()
    out: list[dict[str, Any]] = []
    for manifest in list_modules():
        if manifest.get_attention is None:
            continue
        try:
            attention = manifest.get_attention(db)
        except Exception:
            # One failing module must not hide the badges of the others.
            logger.exception("Attention status failed for module %s", manifest.id)
            continue
        row: dict[str, Any] = {
            "module_id": manifest.id,
            "count": attention.count,
            "remind": attention.remind,
        }
        if attention.parts:
            row["parts"] = attention.parts
        out.append(row)
    return out


@router.get("/modules/{module_id}/items")
def api_list_module_items(module_id: str) -> dict[str, Any]:
    manifest = _require_workspace_module(module_id)
    db = get_db()
    active: list[dict[str, Any]] = []
    for item in _active_items(manifest, db):
        item_id = str(item.get("id") or "")
        active.append(
            {
                "id": item_id,
                "title": str(item.get("title") or ""),
                "slug": str(item.get("slug") or ""),
                "subject": str(item.get("subject") or ""),
                "status": str(item.get("status") or ""),
                "updated_at": str(item.get("updated_at") or ""),
                "session_count": db.count_chat_sessions_for_workspace(
                    module_id, item_id
                ),
            }
        )
    archived: list[dict[str, Any]] = []
    for meta in list_archives(_archive_root(manifest, db), module_id):
        original_id = str(meta.get("original_id") or "")
        archived.append(
            {
                "archive_name": meta["archive_name"],
                "module_type": meta["module_type"],
                "original_id": original_id,
                "title": meta["title"],
                "slug": meta["slug"],
                "subject": meta["subject"],
                "archived_at": meta["archived_at"],
                "has_meta_file": meta["has_meta_file"],
                "session_count": (
                    db.count_chat_sessions_for_workspace(module_id, original_id)
                    if original_id
                    else 0
                ),
            }
        )
    return {"module_id": module_id, "active": active, "archived": archived}


@router.delete("/modules/{module_id}/items/{item_id}")
def api_archive_module_item(module_id: str, item_id: str) -> dict[str, Any]:
    manifest = _require_workspace_module(module_id)
    handler = _require_restore_handler(manifest)
    if handler.archive_active_item is None:
        raise HTTPException(
            status_code=400,
            detail=f"Archive action not supported for module '{module_id}'",
        )
    db = get_db()
    try:
        return handler.archive_active_item(db, item_id)
    except HTTPException:
        raise
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to archive item: {exc}"
        ) from exc


@router.post("/modules/{module_id}/archives/{archive_name}/check-restore")
def api_check_restore(
    module_id: str, archive_name: str, payload: CheckRestorePayload | None = None
) -> dict[str, Any]:
    manifest = _require_workspace_module(module_id)
    handler = _require_restore_handler(manifest)
    db = get_db()
    _archive_dir, meta = _load_archive(manifest, db, archive_name)
    original_id = str(meta.get("original_id") or "")
    base_title = str(meta.get("title") or "").strip() or _strip_archive_suffix(
        meta["archive_name"]
    )
    base_slug = str(meta.get("slug") or "").strip()
    if handler.uses_slug and not base_slug:
        base_slug = _slugify(base_title, handler.default_slug_fallback)

    new_title = (payload.new_title or "").strip() if payload and payload.new_title else ""
    new_slug = (payload.new_slug or "").strip() if payload and payload.new_slug else ""
    requested_title = new_title or base_title
    if handler.uses_slug:
        if new_slug:
            requested_slug = _slugify(new_slug, handler.default_slug_fallback)
        elif new_title:
            requested_slug = _slugify(requested_title, handler.default_slug_fallback)
        else:
            requested_slug = base_slug or _slugify(
                requested_title, handler.default_slug_fallback
            )
    else:
        requested_slug = ""

    active = _active_items(manifest, db)
    reason, conflict_item = handler.check_conflicts(
        db, active, requested_title, requested_slug, original_id
    )
    suggested_title, suggested_slug = _suggest_unique(
        manifest, handler, db, requested_title, original_id, base_slug
    )
    return {
        "archive_name": meta["archive_name"],
        "can_restore_directly": reason is None,
        "has_conflict": reason is not None,
        "conflict_reason": reason,
        "conflicting_active_item": conflict_item,
        "suggested_title": suggested_title,
        "suggested_slug": suggested_slug,
        "will_preserve_id": bool(original_id)
        and not _id_in_use(manifest, db, original_id),
        "linked_session_count": (
            db.count_chat_sessions_for_workspace(module_id, original_id)
            if original_id
            else 0
        ),
    }


@router.post("/modules/{module_id}/archives/{archive_name}/restore")
def api_restore_archive(
    module_id: str, archive_name: str, payload: RestorePayload
) -> dict[str, Any]:
    manifest = _require_workspace_module(module_id)
    handler = _require_restore_handler(manifest)
    db = get_db()
    archive_dir, meta = _load_archive(manifest, db, archive_name)
    if handler.persist_state_in_archive:
        try:
            meta["state"] = read_archive_state(archive_dir)
        except ValueError as exc:
            raise HTTPException(
                status_code=422, detail=f"Cannot restore archive: {exc}"
            ) from exc
    strategy = payload.strategy
    original_id = str(meta.get("original_id") or "")
    base_title = str(meta.get("title") or "").strip() or _strip_archive_suffix(
        meta["archive_name"]
    )
    base_slug = str(meta.get("slug") or "").strip()
    if handler.uses_slug and not base_slug:
        base_slug = _slugify(base_title, handler.default_slug_fallback)

    if strategy == "rename":
        new_title = (payload.new_title or "").strip()
        if not new_title:
            raise HTTPException(
                status_code=400, detail="new_title is required for rename strategy"
            )
        target_title = new_title
        target_slug = (
            _slugify(
                (payload.new_slug or "").strip() or target_title,
                handler.default_slug_fallback,
            )
            if handler.uses_slug
            else ""
        )
        reason, _item = handler.check_conflicts(
            db, _active_items(manifest, db), target_title, target_slug, original_id
        )
        if reason is not None:
            raise HTTPException(
                status_code=409, detail=f"Cannot restore archive: {reason}"
            )
    elif strategy == "direct":
        target_title = base_title
        target_slug = base_slug if handler.uses_slug else ""
        reason, _item = handler.check_conflicts(
            db, _active_items(manifest, db), target_title, target_slug, original_id
        )
        if reason is not None:
            raise HTTPException(
                status_code=409, detail=f"Cannot restore archive: {reason}"
            )
    elif strategy == "auto_suffix":
        target_title, target_slug = _suggest_unique(
            manifest, handler, db, base_title, original_id, base_slug
        )
    else:  # archive_and_overwrite
        target_title = base_title
        target_slug = base_slug if handler.uses_slug else ""

    target_dir = handler.resolve_target_dir(
        db,
        target_title,
        target_slug if handler.uses_slug else base_slug,
        original_id,
    )

    file_snapshots: dict[Path, bytes | None] = {}
    displaced: list[dict[str, Any]] = []
    displaced_names: list[str] = []
    archive_moved = False
    meta_path = archive_dir / ARCHIVE_META_FILENAME
    meta_bytes = meta_path.read_bytes() if meta_path.is_file() else None
    created_id: str | None = None

    try:
        if strategy == "archive_and_overwrite":
            active_items = _active_items(manifest, db)
            conflicting_items = handler.find_overwrite_conflicts(
                db, active_items, target_title, target_slug, original_id
            )
            archive_root = _archive_root(manifest, db)
            for item in conflicting_items:
                item_id = str(item.get("id") or "")
                item_dir = (
                    manifest.resolve_workspace_dir(db, item_id, False)
                    if manifest.resolve_workspace_dir is not None
                    else None
                )
                metadata = handler.build_displaced_metadata(item, item_dir)
                db_snapshot = handler.snapshot_item_state(db, item_id)
                archived_path = (
                    move_to_archive(
                        item_dir,
                        archive_root,
                        metadata=metadata,
                        state=(
                            db_snapshot if handler.persist_state_in_archive else None
                        ),
                    )
                    if item_dir is not None
                    else None
                )
                displaced_entry: dict[str, Any] = {
                    "db_row": item,
                    "original_dir": item_dir,
                    "archive_path": archived_path,
                    "db_deleted": False,
                    "db_snapshot": db_snapshot,
                }
                displaced.append(displaced_entry)
                handler.delete_active_item(db, item_id)
                displaced_entry["db_deleted"] = True
                if archived_path is not None:
                    displaced_names.append(archived_path.name)

            if target_dir.exists():
                orphan_meta = {
                    "module_type": module_id,
                    "original_id": "",
                    "title": _strip_archive_suffix(target_dir.name),
                    "slug": target_dir.name if handler.uses_slug else "",
                    "subject": "",
                }
                archived_orphan = move_to_archive(
                    target_dir, archive_root, metadata=orphan_meta
                )
                displaced.append(
                    {
                        "db_row": None,
                        "original_dir": target_dir,
                        "archive_path": archived_orphan,
                    }
                )
                if archived_orphan is not None:
                    displaced_names.append(archived_orphan.name)

        active_ids = {
            str(i.get("id") or "") for i in _active_items(manifest, db)
        }
        preserve_id = bool(original_id) and original_id not in active_ids
        final_id = (
            original_id
            if preserve_id
            else f"{handler.id_prefix}-{uuid.uuid4().hex[:8]}"
        )

        target_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(archive_dir), str(target_dir))
        archive_moved = True
        try:
            (target_dir / ARCHIVE_META_FILENAME).unlink(missing_ok=True)
        except OSError:
            pass

        restored_item = handler.finalize_restored_item(
            db,
            target_dir,
            final_id,
            target_title,
            target_slug,
            meta,
            file_snapshots,
        )
        created_id = final_id
        # Kept until the rows are back so a failed restore leaves the archive intact.
        remove_archive_sidecars(target_dir)
    except HTTPException:
        if archive_moved or displaced or created_id:
            _rollback_restore(
                db,
                handler,
                archive_dir,
                target_dir,
                archive_moved,
                meta_bytes,
                file_snapshots,
                created_id,
                displaced,
            )
        raise
    except Exception as exc:
        _rollback_restore(
            db,
            handler,
            archive_dir,
            target_dir,
            archive_moved,
            meta_bytes,
            file_snapshots,
            created_id,
            displaced,
        )
        raise HTTPException(
            status_code=500, detail=f"Failed to restore archive: {exc}"
        ) from exc

    return {
        "ok": True,
        "module_id": module_id,
        "restored_item": restored_item,
        "preserved_original_id": bool(preserve_id),
        "displaced_archive_name": displaced_names[0] if displaced_names else None,
    }


@router.get("/modules/{module_id}/archives/{archive_name}/sessions")
def api_archive_sessions(module_id: str, archive_name: str) -> dict[str, Any]:
    manifest = _require_workspace_module(module_id)
    db = get_db()
    _archive_dir, meta = _load_archive(manifest, db, archive_name)
    original_id = str(meta.get("original_id") or "")
    sessions = (
        db.list_chat_sessions_with_counts(module_id, original_id, include_archived=True)
        if original_id
        else []
    )
    return {
        "archive_name": meta["archive_name"],
        "module_id": module_id,
        "original_id": original_id,
        "sessions": [
            {
                "id": s["id"],
                "title": s.get("title", ""),
                "archived": bool(s.get("archived")),
                "message_count": int(s.get("message_count") or 0),
                "updated_at": s.get("updated_at", ""),
            }
            for s in sessions
        ],
    }


@router.delete("/modules/{module_id}/archives/{archive_name}")
def api_delete_archive(
    module_id: str,
    archive_name: str,
    delete_sessions: bool = Query(default=False),
) -> dict[str, Any]:
    manifest = _require_workspace_module(module_id)
    db = get_db()
    archive_dir, meta = _load_archive(manifest, db, archive_name)
    original_id = str(meta.get("original_id") or "")
    shutil.rmtree(archive_dir)
    deleted_sessions_count = 0
    if delete_sessions and original_id:
        deleted_sessions_count = db.delete_chat_sessions_by_workspace(
            module_id, original_id
        )
    return {
        "ok": True,
        "archive_name": meta["archive_name"],
        "deleted_sessions_count": deleted_sessions_count,
    }


class UpdateAiToolPayload(BaseModel):
    kind: Literal["agent", "mcp"]
    name: str
    enabled: bool | None = None
    policy: Literal["auto", "ask"] | None = None


@router.get("/modules/{module_id}/ai-tools")
def api_get_module_ai_tools(
    module_id: str,
    command_policy: str | None = Query(default=None),
) -> dict[str, Any]:
    from backend.core.agent_tool_policy import list_module_ai_tools

    db = get_db()
    try:
        return list_module_ai_tools(db, module_id, command_policy=command_policy)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/modules/{module_id}/ai-tools")
def api_update_module_ai_tool(
    module_id: str,
    payload: UpdateAiToolPayload,
    command_policy: str | None = Query(default=None),
) -> dict[str, Any]:
    from backend.core.agent_tool_policy import (
        update_module_agent_tool,
        update_module_mcp_tool,
    )

    db = get_db()
    try:
        if payload.kind == "agent":
            return update_module_agent_tool(
                db,
                module_id,
                payload.name,
                enabled=payload.enabled,
                policy=payload.policy,
                command_policy=command_policy,
            )
        if payload.enabled is None:
            raise HTTPException(
                status_code=400, detail="Field 'enabled' is required for MCP tools"
            )
        return update_module_mcp_tool(
            db,
            module_id,
            payload.name,
            enabled=payload.enabled,
            command_policy=command_policy,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/modules/{module_id}/ai-tools/reset")
def api_reset_module_ai_tools(
    module_id: str,
    command_policy: str | None = Query(default=None),
) -> dict[str, Any]:
    from backend.core.agent_tool_policy import reset_module_ai_tools

    db = get_db()
    try:
        return reset_module_ai_tools(db, module_id, command_policy=command_policy)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

