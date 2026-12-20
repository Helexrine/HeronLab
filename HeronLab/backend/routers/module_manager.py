"""Module Manager API: built-in module listing, archive restore, and session cleanup."""
from __future__ import annotations

import json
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
    safe_resolve_archive_dir,
)
from backend.core.db import HeronDB, get_db
from backend.core.module_registry import ModuleManifest, get_module, list_modules

router = APIRouter(prefix="/api/modules-manager", tags=["modules-manager"])


class CheckRestorePayload(BaseModel):
    new_title: str | None = None
    new_slug: str | None = None


class RestorePayload(BaseModel):
    strategy: Literal["direct", "rename", "auto_suffix", "archive_and_overwrite"]
    new_title: str | None = None
    new_slug: str | None = None


def _slugify(raw: str) -> str:
    s = re.sub(r"[^a-zA-Z0-9_-]+", "-", (raw or "").strip().lower()).strip("-")
    return s or "book-project"


def _safe_folder_name(title: str, fallback: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", (title or "").strip())
    cleaned = cleaned.strip(" .")
    return cleaned or fallback or "syllabus"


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


def _syllabus_target_dir(
    db: HeronDB, title: str, fallback_id: str = "", fallback_slug: str = ""
) -> Path:
    fallback = fallback_id or fallback_slug or "syllabus"
    folder_name = _safe_folder_name(title, fallback)
    return db.get_data_root() / "workspaces" / "syllabus" / folder_name


def _conflict_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(item.get("id") or ""),
        "title": str(item.get("title") or ""),
        "slug": str(item.get("slug") or ""),
    }


def _check_conflicts(
    manifest: ModuleManifest,
    db: HeronDB,
    title: str,
    slug: str,
    original_id: str,
) -> tuple[str | None, dict[str, Any] | None]:
    active = _active_items(manifest, db)
    title_key = (title or "").strip().casefold()
    slug_key = (slug or "").strip()
    if manifest.id == "textbook":
        if slug_key:
            by_slug = next(
                (w for w in active if str(w.get("slug") or "") == slug_key), None
            )
            if by_slug is not None:
                return "slug_exists", _conflict_item(by_slug)
        if title_key:
            by_title = next(
                (
                    w
                    for w in active
                    if str(w.get("title") or "").strip().casefold() == title_key
                ),
                None,
            )
            if by_title is not None:
                return "title_exists", _conflict_item(by_title)
        if original_id:
            by_id = next(
                (
                    w
                    for w in active
                    if str(w.get("id") or "") == original_id
                    and (
                        str(w.get("slug") or "") != slug_key
                        or str(w.get("title") or "").strip().casefold() != title_key
                    )
                ),
                None,
            )
            if by_id is not None:
                return "id_exists", _conflict_item(by_id)
        if slug_key:
            target_dir = db.get_data_root() / "workspaces" / "textbook" / slug_key
            if target_dir.exists():
                return "dir_exists", None
        return None, None

    from backend.modules.textbook.syllabus_library import (
        find_syllabus_title_conflict,
        normalize_syllabus_title,
    )

    existing_title = find_syllabus_title_conflict(title, db=db)
    if existing_title is not None:
        return "title_exists", _conflict_item(existing_title)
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
            return "id_exists", _conflict_item(by_id)
    target_dir = _syllabus_target_dir(db, title, original_id, slug)
    if target_dir.exists():
        return "dir_exists", None
    return None, None


def _id_in_use(manifest: ModuleManifest, db: HeronDB, item_id: str) -> bool:
    if not item_id:
        return False
    return any(str(i.get("id") or "") == item_id for i in _active_items(manifest, db))


def _suggest_unique(
    manifest: ModuleManifest,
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
    base = (base_title or "").strip() or _strip_archive_suffix(fallback_slug or "Restored")
    for n in range(1, 1000):
        candidate_title = (
            f"{base} (Restored)" if n == 1 else f"{base} (Restored {n})"
        )
        if candidate_title.strip().casefold() in title_keys:
            continue
        if manifest.id == "syllabus":
            target = _syllabus_target_dir(
                db, candidate_title, fallback_id, fallback_slug
            )
            if target.exists():
                continue
            return candidate_title, ""
        candidate_slug = _slugify(candidate_title)
        if candidate_slug in slug_keys:
            continue
        target = db.get_data_root() / "workspaces" / "textbook" / candidate_slug
        if target.exists():
            continue
        return candidate_title, candidate_slug
    candidate_title = f"{base} (Restored {uuid.uuid4().hex[:4]})"
    candidate_slug = _slugify(candidate_title) if manifest.id == "textbook" else ""
    return candidate_title, candidate_slug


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


@router.post("/modules/{module_id}/archives/{archive_name}/check-restore")
def api_check_restore(
    module_id: str, archive_name: str, payload: CheckRestorePayload | None = None
) -> dict[str, Any]:
    manifest = _require_workspace_module(module_id)
    db = get_db()
    _archive_dir, meta = _load_archive(manifest, db, archive_name)
    original_id = str(meta.get("original_id") or "")
    base_title = str(meta.get("title") or "").strip() or _strip_archive_suffix(
        meta["archive_name"]
    )
    base_slug = str(meta.get("slug") or "").strip()
    if manifest.id == "textbook" and not base_slug:
        base_slug = _slugify(base_title)

    new_title = (payload.new_title or "").strip() if payload and payload.new_title else ""
    new_slug = (payload.new_slug or "").strip() if payload and payload.new_slug else ""
    requested_title = new_title or base_title
    if manifest.id == "textbook":
        if new_slug:
            requested_slug = _slugify(new_slug)
        elif new_title:
            requested_slug = _slugify(requested_title)
        else:
            requested_slug = base_slug or _slugify(requested_title)
    else:
        requested_slug = ""

    reason, conflict_item = _check_conflicts(
        manifest, db, requested_title, requested_slug, original_id
    )
    suggested_title, suggested_slug = _suggest_unique(
        manifest, db, requested_title, original_id, base_slug
    )
    return {
        "archive_name": meta["archive_name"],
        "can_restore_directly": reason is None,
        "has_conflict": reason is not None,
        "conflict_reason": reason,
        "conflicting_active_item": conflict_item,
        "suggested_title": suggested_title,
        "suggested_slug": suggested_slug,
        "will_preserve_id": bool(original_id) and not _id_in_use(manifest, db, original_id),
        "linked_session_count": (
            db.count_chat_sessions_for_workspace(module_id, original_id)
            if original_id
            else 0
        ),
    }


def _displaced_metadata(
    module_id: str, item: dict[str, Any], item_dir: Path | None
) -> dict[str, Any]:
    if module_id == "textbook":
        return {
            "module_type": "textbook",
            "original_id": item.get("id", ""),
            "title": item.get("title", ""),
            "slug": item.get("slug", ""),
            "subject": item.get("subject", ""),
            "meta": item.get("meta") or {},
            "status": item.get("status", ""),
        }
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


_TEXTBOOK_CHILD_TABLES = (
    "syllabus_points",
    "knowledge_points",
    "syllabus_kp_links",
    "vault_documents",
)


def _snapshot_workspace_children(
    db: HeronDB, workspace_id: str
) -> dict[str, list[dict[str, Any]]]:
    snapshot: dict[str, list[dict[str, Any]]] = {}
    with db.connect() as conn:
        for table in _TEXTBOOK_CHILD_TABLES:
            rows = conn.execute(
                f"SELECT * FROM {table} WHERE workspace_id = ?", (workspace_id,)
            ).fetchall()
            snapshot[table] = [dict(r) for r in rows]
    return snapshot


def _restore_workspace_children(
    conn: Any, children: dict[str, list[dict[str, Any]]]
) -> None:
    for table, rows in children.items():
        if not rows or table not in _TEXTBOOK_CHILD_TABLES:
            continue
        cols = list(rows[0].keys())
        col_sql = ", ".join(cols)
        placeholders = ", ".join("?" for _ in cols)
        for child_row in rows:
            conn.execute(
                f"INSERT OR IGNORE INTO {table} ({col_sql}) VALUES ({placeholders})",
                tuple(child_row[c] for c in cols),
            )


def _rollback_restore(
    db: HeronDB,
    module_id: str,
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
            if module_id == "textbook":
                db.delete_workspace(created_id)
            else:
                db.delete_syllabus(created_id)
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
                    try:
                        (dst / ARCHIVE_META_FILENAME).unlink(missing_ok=True)
                    except OSError:
                        pass
            row = rec.get("db_row")
            if not row or not rec.get("db_deleted"):
                continue
            if module_id == "textbook":
                with db.connect() as conn:
                    conn.execute(
                        """
                        INSERT INTO workspaces
                            (id, module_type, slug, title, subject, workspace_path, output_path,
                             status, meta_json, folder_id, sort_order, created_at, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(row.get("id") or ""),
                            str(row.get("module_type") or "textbook"),
                            str(row.get("slug") or ""),
                            str(row.get("title") or ""),
                            str(row.get("subject") or ""),
                            str(row.get("workspace_path") or ""),
                            str(row.get("output_path") or ""),
                            str(row.get("status") or "created"),
                            json.dumps(row.get("meta") or {}, ensure_ascii=False),
                            str(row.get("folder_id") or ""),
                            int(row.get("sort_order") or 0),
                            str(row.get("created_at") or ""),
                            str(row.get("updated_at") or ""),
                        ),
                    )
                    if rec.get("db_children"):
                        _restore_workspace_children(conn, rec["db_children"])
            else:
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
        except Exception:
            pass


@router.post("/modules/{module_id}/archives/{archive_name}/restore")
def api_restore_archive(
    module_id: str, archive_name: str, payload: RestorePayload
) -> dict[str, Any]:
    manifest = _require_workspace_module(module_id)
    db = get_db()
    archive_dir, meta = _load_archive(manifest, db, archive_name)
    strategy = payload.strategy
    original_id = str(meta.get("original_id") or "")
    base_title = str(meta.get("title") or "").strip() or _strip_archive_suffix(
        meta["archive_name"]
    )
    base_slug = str(meta.get("slug") or "").strip()
    if manifest.id == "textbook" and not base_slug:
        base_slug = _slugify(base_title)
    extra = meta.get("extra") if isinstance(meta.get("extra"), dict) else {}
    data_root = db.get_data_root()

    if strategy == "rename":
        new_title = (payload.new_title or "").strip()
        if not new_title:
            raise HTTPException(
                status_code=400, detail="new_title is required for rename strategy"
            )
        target_title = new_title
        target_slug = (
            _slugify((payload.new_slug or "").strip() or target_title)
            if manifest.id == "textbook"
            else ""
        )
        reason, _item = _check_conflicts(
            manifest, db, target_title, target_slug, original_id
        )
        if reason is not None:
            raise HTTPException(
                status_code=409, detail=f"Cannot restore archive: {reason}"
            )
    elif strategy == "direct":
        target_title = base_title
        target_slug = base_slug if manifest.id == "textbook" else ""
        reason, _item = _check_conflicts(
            manifest, db, target_title, target_slug, original_id
        )
        if reason is not None:
            raise HTTPException(
                status_code=409, detail=f"Cannot restore archive: {reason}"
            )
    elif strategy == "auto_suffix":
        target_title, target_slug = _suggest_unique(
            manifest, db, base_title, original_id, base_slug
        )
    else:  # archive_and_overwrite
        target_title = base_title
        target_slug = base_slug if manifest.id == "textbook" else ""

    if manifest.id == "textbook":
        target_dir = data_root / "workspaces" / "textbook" / target_slug
    else:
        target_dir = _syllabus_target_dir(db, target_title, original_id, base_slug)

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
            title_key = target_title.strip().casefold()
            slug_key = target_slug.strip()
            conflicting_items: list[dict[str, Any]] = []
            if manifest.id == "textbook":
                for item in active_items:
                    if (
                        (slug_key and str(item.get("slug") or "") == slug_key)
                        or (
                            title_key
                            and str(item.get("title") or "").strip().casefold()
                            == title_key
                        )
                        or (
                            original_id
                            and str(item.get("id") or "") == original_id
                        )
                    ):
                        conflicting_items.append(item)
            else:
                from backend.modules.textbook.syllabus_library import (
                    normalize_syllabus_title,
                )

                for item in active_items:
                    if (
                        normalize_syllabus_title(str(item.get("title") or ""))
                        == title_key
                        or (
                            original_id
                            and str(item.get("id") or "") == original_id
                        )
                    ):
                        conflicting_items.append(item)

            archive_root = _archive_root(manifest, db)
            for item in conflicting_items:
                item_id = str(item.get("id") or "")
                if manifest.id == "textbook":
                    item_dir: Path | None = Path(item["workspace_path"])
                else:
                    from backend.modules.textbook.syllabus_library import (
                        find_syllabus_dir,
                    )

                    item_dir = find_syllabus_dir(item_id, db)
                metadata = _displaced_metadata(module_id, item, item_dir)
                archived_path = (
                    move_to_archive(item_dir, archive_root, metadata=metadata)
                    if item_dir is not None
                    else None
                )
                displaced_entry: dict[str, Any] = {
                    "db_row": item,
                    "original_dir": item_dir,
                    "archive_path": archived_path,
                    "db_deleted": False,
                    "db_children": (
                        _snapshot_workspace_children(db, item_id)
                        if manifest.id == "textbook"
                        else None
                    ),
                }
                displaced.append(displaced_entry)
                if manifest.id == "textbook":
                    db.delete_workspace(item_id)
                else:
                    db.delete_syllabus(item_id)
                displaced_entry["db_deleted"] = True
                if archived_path is not None:
                    displaced_names.append(archived_path.name)

            if target_dir.exists():
                orphan_meta = {
                    "module_type": module_id,
                    "original_id": "",
                    "title": _strip_archive_suffix(target_dir.name),
                    "slug": target_dir.name if module_id == "textbook" else "",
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

        if manifest.id == "textbook":
            active_ids = {
                str(i.get("id") or "") for i in _active_items(manifest, db)
            }
            preserve_id = bool(original_id) and original_id not in active_ids
            final_id = (
                original_id if preserve_id else f"ws-{uuid.uuid4().hex[:8]}"
            )
        else:
            active_ids = {
                str(i.get("id") or "") for i in _active_items(manifest, db)
            }
            preserve_id = bool(original_id) and original_id not in active_ids
            final_id = (
                original_id if preserve_id else f"syl-{uuid.uuid4().hex[:8]}"
            )

        target_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(archive_dir), str(target_dir))
        archive_moved = True
        try:
            (target_dir / ARCHIVE_META_FILENAME).unlink(missing_ok=True)
        except OSError:
            pass

        if manifest.id == "textbook":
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
                meta.get("subject")
                or (state_data or {}).get("subject")
                or "General"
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
            db_meta = (
                extra.get("meta") if isinstance(extra.get("meta"), dict) else {}
            )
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
            created_id = final_id
            restored_item = {
                "id": final_id,
                "title": target_title,
                "slug": target_slug,
                "subject": subject,
                "status": status,
            }
        else:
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
                meta.get("subject")
                or (syl_data or {}).get("subject")
                or "General"
            )
            status = str(
                extra.get("status")
                or ("done" if point_count > 0 else "pending")
            )
            source_file = str(
                extra.get("source_file")
                or (syl_data or {}).get("source_file")
                or ""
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
            db.create_syllabus(
                title=target_title,
                subject=subject,
                source_file=source_file,
                status=status,
                syllabus_id=final_id,
                point_count=point_count,
            )
            created_id = final_id
            restored_item = {
                "id": final_id,
                "title": target_title,
                "slug": "",
                "subject": subject,
                "status": status,
            }
    except HTTPException:
        raise
    except Exception as exc:
        _rollback_restore(
            db,
            module_id,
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
