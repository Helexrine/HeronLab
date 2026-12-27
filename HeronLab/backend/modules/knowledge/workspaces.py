"""Knowledge graph workspaces repository and lifecycle management (M6 Batch 3).

Follows HeronLab DATA_SCHEMA.md contracts:
- Preserves backward compatibility: zero writes to DB and zero directory creations on disk
  for unmigrated legacy databases during read-only probes (logical virtual default workspace).
- First write operation transactionally materializes the default workspace row,
  membership records in kg_workspace_cards, and <HERON_DATA_ROOT>/workspaces/knowledge/<slug>/workspace.json.
- Full workspace CRUD, card moves, directory resolution, and archive/restore support
  with .heron_archive_state.json and cross-workspace reference handling.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import uuid
from pathlib import Path
from typing import Any, Callable

from fastapi import HTTPException

from backend.core import mapping_store, review
from backend.core.archive import (
    ARCHIVE_META_FILENAME,
    move_to_archive,
    remove_archive_sidecars,
)
from backend.core.db import HeronDB, utc_now

DEFAULT_WORKSPACE_ID = "kg-ws-default"
DEFAULT_WORKSPACE_SLUG = "default"
DEFAULT_WORKSPACE_TITLE = "默认工作区"
WORKSPACE_META_FILENAME = "workspace.json"
SCHEMA_VERSION = 1


def slugify_workspace(raw: str, fallback: str = "kg-workspace") -> str:
    """Normalize a workspace title/slug into a filesystem-safe directory slug."""
    s = re.sub(r"[^a-zA-Z0-9_\u4e00-\u9fa5-]+", "-", (raw or "").strip().lower()).strip("-")
    if not s:
        s = re.sub(r"[^a-zA-Z0-9_-]+", "-", (raw or "").strip().lower()).strip("-")
    return s or fallback


def knowledge_workspaces_root(db: HeronDB) -> Path:
    return db.get_data_root() / "workspaces" / "knowledge"


def workspace_dir(db: HeronDB, slug: str) -> Path:
    return knowledge_workspaces_root(db) / slug


def archive_root(db: HeronDB) -> Path:
    return knowledge_workspaces_root(db) / "ARCHIVED"


def is_migrated(conn: sqlite3.Connection) -> bool:
    row = conn.execute("SELECT COUNT(*) AS c FROM kg_workspaces").fetchone()
    return bool(row and row["c"] > 0)


def ensure_default_workspace_materialized(db: HeronDB) -> str:
    """Transactionally materialize the default workspace row, workspace.json, and card rows on first write."""
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if not is_migrated(conn):
            now = utc_now()
            ws_id = DEFAULT_WORKSPACE_ID
            slug = DEFAULT_WORKSPACE_SLUG
            title = DEFAULT_WORKSPACE_TITLE
            conn.execute(
                "INSERT INTO kg_workspaces (id, slug, title, subject, folder_id, sort_order, is_default, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)",
                (ws_id, slug, title, "", "", 0, now, now),
            )
            conn.execute(
                "INSERT OR IGNORE INTO kg_workspace_cards (card_id, workspace_id) SELECT id, ? FROM kg_cards",
                (ws_id,),
            )
            # Write workspace.json on disk
            ws_path = workspace_dir(db, slug)
            ws_path.mkdir(parents=True, exist_ok=True)
            meta = {
                "schema_version": SCHEMA_VERSION,
                "workspace_id": ws_id,
                "slug": slug,
                "title": title,
                "subject": "",
                "folder_id": "",
                "is_default": True,
                "created_at": now,
            }
            (ws_path / WORKSPACE_META_FILENAME).write_text(
                json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return ws_id

        # Existing migration: ensure unassigned cards are assigned to default/first workspace
        row = conn.execute(
            "SELECT id FROM kg_workspaces ORDER BY is_default DESC, sort_order, created_at LIMIT 1"
        ).fetchone()
        ws_id = str(row["id"]) if row else DEFAULT_WORKSPACE_ID
        conn.execute(
            "INSERT OR IGNORE INTO kg_workspace_cards (card_id, workspace_id)"
            " SELECT id, ? FROM kg_cards WHERE id NOT IN (SELECT card_id FROM kg_workspace_cards)",
            (ws_id,),
        )
        return ws_id


def list_workspaces(db: HeronDB) -> list[dict[str, Any]]:
    """Read-only listing of workspaces. Zero disk creation, zero DB modifications."""
    with db.connect() as conn:
        if not is_migrated(conn):
            total_cards = conn.execute("SELECT COUNT(*) AS c FROM kg_cards").fetchone()["c"]
            return [
                {
                    "id": DEFAULT_WORKSPACE_ID,
                    "slug": DEFAULT_WORKSPACE_SLUG,
                    "title": DEFAULT_WORKSPACE_TITLE,
                    "subject": "",
                    "folder_id": "",
                    "sort_order": 0,
                    "is_default": 1,
                    "created_at": "",
                    "updated_at": "",
                    "card_count": total_cards,
                }
            ]

        rows = conn.execute(
            """
            SELECT w.*,
                   (SELECT COUNT(*) FROM kg_workspace_cards wc WHERE wc.workspace_id = w.id) AS card_count
            FROM kg_workspaces w
            ORDER BY w.sort_order, w.created_at
            """
        ).fetchall()
        return [
            {
                "id": str(r["id"]),
                "slug": str(r["slug"]),
                "title": str(r["title"]),
                "subject": str(r["subject"]),
                "folder_id": str(r["folder_id"]),
                "sort_order": int(r["sort_order"]),
                "is_default": int(r["is_default"]),
                "created_at": str(r["created_at"]),
                "updated_at": str(r["updated_at"]),
                "card_count": int(r["card_count"]),
            }
            for r in rows
        ]


def get_workspace(db: HeronDB, workspace_id: str) -> dict[str, Any] | None:
    with db.connect() as conn:
        if not is_migrated(conn):
            if workspace_id == DEFAULT_WORKSPACE_ID:
                total_cards = conn.execute("SELECT COUNT(*) AS c FROM kg_cards").fetchone()["c"]
                return {
                    "id": DEFAULT_WORKSPACE_ID,
                    "slug": DEFAULT_WORKSPACE_SLUG,
                    "title": DEFAULT_WORKSPACE_TITLE,
                    "subject": "",
                    "folder_id": "",
                    "sort_order": 0,
                    "is_default": 1,
                    "created_at": "",
                    "updated_at": "",
                    "card_count": total_cards,
                }
            return None

        row = conn.execute(
            """
            SELECT w.*,
                   (SELECT COUNT(*) FROM kg_workspace_cards wc WHERE wc.workspace_id = w.id) AS card_count
            FROM kg_workspaces w
            WHERE w.id = ?
            """,
            (workspace_id,),
        ).fetchone()
        if not row:
            return None
        return {
            "id": str(row["id"]),
            "slug": str(row["slug"]),
            "title": str(row["title"]),
            "subject": str(row["subject"]),
            "folder_id": str(row["folder_id"]),
            "sort_order": int(row["sort_order"]),
            "is_default": int(row["is_default"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
            "card_count": int(row["card_count"]),
        }


def get_card_workspace_id(db: HeronDB, card_id: str) -> str:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT workspace_id FROM kg_workspace_cards WHERE card_id = ?", (card_id,)
        ).fetchone()
        if row:
            return str(row["workspace_id"])
        if not is_migrated(conn):
            return DEFAULT_WORKSPACE_ID
        default_row = conn.execute(
            "SELECT id FROM kg_workspaces ORDER BY is_default DESC, sort_order, created_at LIMIT 1"
        ).fetchone()
        return str(default_row["id"]) if default_row else DEFAULT_WORKSPACE_ID


def ensure_unique_slug(db: HeronDB, raw: str, exclude_id: str | None = None) -> str:
    base = slugify_workspace(raw)
    with db.connect() as conn:
        slug = base
        idx = 2
        while True:
            params = (slug, exclude_id) if exclude_id else (slug,)
            where = "slug = ? AND id != ?" if exclude_id else "slug = ?"
            row = conn.execute(f"SELECT 1 FROM kg_workspaces WHERE {where}", params).fetchone()
            if not row:
                return slug
            slug = f"{base}-{idx}"
            idx += 1


def create_workspace(
    db: HeronDB,
    title: str,
    slug: str | None = None,
    subject: str = "",
    folder_id: str = "",
    create_dir: bool = True,
    workspace_id: str | None = None,
) -> dict[str, Any]:
    title = str(title or "").strip()
    if not title:
        raise ValueError("Title is required")

    ensure_default_workspace_materialized(db)
    final_slug = ensure_unique_slug(db, slug or title)
    final_id = workspace_id or f"kg-ws-{uuid.uuid4().hex[:12]}"
    now = utc_now()

    with db.connect() as conn:
        next_order_row = conn.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 AS next_order FROM kg_workspaces"
        ).fetchone()
        next_order = next_order_row["next_order"] if next_order_row else 0
        conn.execute(
            "INSERT INTO kg_workspaces (id, slug, title, subject, folder_id, sort_order, is_default, created_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)",
            (final_id, final_slug, title, subject, folder_id, next_order, now, now),
        )

    if create_dir:
        ws_path = workspace_dir(db, final_slug)
        ws_path.mkdir(parents=True, exist_ok=True)
        meta = {
            "schema_version": SCHEMA_VERSION,
            "workspace_id": final_id,
            "slug": final_slug,
            "title": title,
            "subject": subject,
            "folder_id": folder_id,
            "is_default": False,
            "created_at": now,
        }
        (ws_path / WORKSPACE_META_FILENAME).write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    return {
        "id": final_id,
        "slug": final_slug,
        "title": title,
        "subject": subject,
        "folder_id": folder_id,
        "sort_order": next_order,
        "is_default": 0,
        "created_at": now,
        "updated_at": now,
        "card_count": 0,
    }


def update_workspace(
    db: HeronDB,
    workspace_id: str,
    *,
    title: str | None = None,
    slug: str | None = None,
    subject: str | None = None,
    folder_id: str | None = None,
    sort_order: int | None = None,
    is_default: bool | None = None,
) -> dict[str, Any]:
    ensure_default_workspace_materialized(db)
    ws = get_workspace(db, workspace_id)
    if not ws:
        raise LookupError(f"Workspace {workspace_id} not found")

    old_slug = ws["slug"]
    new_title = ws["title"] if title is None else str(title).strip()
    if not new_title:
        raise ValueError("Title is required")

    new_slug = old_slug
    if slug is not None:
        target_slug = slugify_workspace(slug)
        if target_slug != old_slug:
            new_slug = ensure_unique_slug(db, target_slug, exclude_id=workspace_id)

    new_subject = ws["subject"] if subject is None else str(subject).strip()
    new_folder_id = ws["folder_id"] if folder_id is None else str(folder_id).strip()
    new_sort_order = ws["sort_order"] if sort_order is None else int(sort_order)
    new_is_default = ws["is_default"] if is_default is None else (1 if is_default else 0)

    # Slug directory rename
    if new_slug != old_slug:
        old_dir = workspace_dir(db, old_slug)
        new_dir = workspace_dir(db, new_slug)
        if old_dir.is_dir():
            shutil.move(str(old_dir), str(new_dir))

    now = utc_now()
    with db.connect() as conn:
        if new_is_default:
            conn.execute("UPDATE kg_workspaces SET is_default = 0 WHERE is_default = 1")
        conn.execute(
            """
            UPDATE kg_workspaces
            SET title = ?, slug = ?, subject = ?, folder_id = ?, sort_order = ?, is_default = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_title,
                new_slug,
                new_subject,
                new_folder_id,
                new_sort_order,
                new_is_default,
                now,
                workspace_id,
            ),
        )

    # Refresh workspace.json if directory exists
    target_dir = workspace_dir(db, new_slug)
    if target_dir.is_dir():
        meta = {
            "schema_version": SCHEMA_VERSION,
            "workspace_id": workspace_id,
            "slug": new_slug,
            "title": new_title,
            "subject": new_subject,
            "folder_id": new_folder_id,
            "is_default": bool(new_is_default),
            "updated_at": now,
        }
        (target_dir / WORKSPACE_META_FILENAME).write_text(
            json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    ws_updated = get_workspace(db, workspace_id)
    if ws_updated is None:
        raise LookupError(f"Workspace {workspace_id} not found")
    return ws_updated


def resolve_workspace_dir(db: HeronDB, workspace_id: str, create: bool = False) -> Path | None:
    ws = get_workspace(db, workspace_id)
    if not ws:
        return None
    root = workspace_dir(db, ws["slug"])
    if create:
        os.makedirs(root, exist_ok=True)
        meta_file = root / WORKSPACE_META_FILENAME
        if not meta_file.exists():
            meta = {
                "schema_version": SCHEMA_VERSION,
                "workspace_id": ws["id"],
                "slug": ws["slug"],
                "title": ws["title"],
                "subject": ws.get("subject", ""),
                "folder_id": ws.get("folder_id", ""),
                "is_default": bool(ws.get("is_default", False)),
                "created_at": ws.get("created_at", utc_now()),
            }
            meta_file.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        return root
    return root if root.is_dir() else None


def snapshot_workspace_state(db: HeronDB, workspace_id: str) -> dict[str, Any]:
    """Capture full database rows of cards, branches, versions, mappings, reviews for workspace_id."""
    with db.connect() as conn:
        ws_row = conn.execute("SELECT * FROM kg_workspaces WHERE id = ?", (workspace_id,)).fetchone()
        if not ws_row:
            return {}

        ws_cards_rows = conn.execute(
            "SELECT * FROM kg_workspace_cards WHERE workspace_id = ?", (workspace_id,)
        ).fetchall()
        card_ids = [str(r["card_id"]) for r in ws_cards_rows]

        cards_data: list[dict[str, Any]] = []
        names_data: list[dict[str, Any]] = []
        versions_data: list[dict[str, Any]] = []
        branches_data: list[dict[str, Any]] = []
        branch_items_data: list[dict[str, Any]] = []
        positions_data: list[dict[str, Any]] = []
        external_refs_data: list[dict[str, Any]] = []

        if card_ids:
            placeholders = ", ".join("?" for _ in card_ids)
            cards_data = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM kg_cards WHERE id IN ({placeholders})", card_ids
                ).fetchall()
            ]
            names_data = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM kg_card_names WHERE card_id IN ({placeholders}) ORDER BY rowid",
                    card_ids,
                ).fetchall()
            ]
            versions_data = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM kg_card_versions WHERE card_id IN ({placeholders}) ORDER BY rowid",
                    card_ids,
                ).fetchall()
            ]
            branches_data = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM kg_branches WHERE card_id IN ({placeholders}) ORDER BY card_id, sort_order",
                    card_ids,
                ).fetchall()
            ]
            # Branch items inside this workspace's branches
            branch_ids = [str(b["id"]) for b in branches_data]
            if branch_ids:
                b_placeholders = ", ".join("?" for _ in branch_ids)
                branch_items_data = [
                    dict(r)
                    for r in conn.execute(
                        f"SELECT * FROM kg_branch_items WHERE branch_id IN ({b_placeholders}) ORDER BY branch_id, sort_order",
                        branch_ids,
                    ).fetchall()
                ]
            # External branches in other workspaces listing our cards
            external_refs_data = [
                dict(r)
                for r in conn.execute(
                    f"""
                    SELECT i.*, b.card_id AS branch_owner_id
                    FROM kg_branch_items i
                    JOIN kg_branches b ON b.id = i.branch_id
                    WHERE i.card_id IN ({placeholders})
                      AND b.card_id NOT IN ({placeholders})
                    """,
                    card_ids + card_ids,
                ).fetchall()
            ]
            positions_data = [
                dict(r)
                for r in conn.execute(
                    f"SELECT * FROM kg_positions WHERE center_id IN ({placeholders})", card_ids
                ).fetchall()
            ]

        mappings_data = []
        for cid in card_ids:
            mappings_data.extend(mapping_store.snapshot_by_target(conn, "kg_entry", cid))

        reviews_data = review.snapshot(db, "knowledge", card_ids, conn=conn)

        return {
            "workspace": dict(ws_row),
            "cards": cards_data,
            "card_names": names_data,
            "card_versions": versions_data,
            "branches": branches_data,
            "branch_items": branch_items_data,
            "positions": positions_data,
            "workspace_cards": [dict(r) for r in ws_cards_rows],
            "external_references": external_refs_data,
            "mappings": mappings_data,
            "reviews": reviews_data,
        }


def delete_workspace_db_only(db: HeronDB, workspace_id: str) -> None:
    """Transactionally delete a workspace and its cards from DB without touching archive dirs.

    Promotes the first remaining workspace to default if no default remains.
    """
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        card_rows = conn.execute(
            "SELECT card_id FROM kg_workspace_cards WHERE workspace_id = ?", (workspace_id,)
        ).fetchall()
        card_ids = [str(r["card_id"]) for r in card_rows]
        if card_ids:
            placeholders = ", ".join("?" for _ in card_ids)
            conn.execute(
                f"""
                DELETE FROM kg_branch_items
                WHERE card_id IN ({placeholders})
                   OR branch_id IN (SELECT id FROM kg_branches WHERE card_id IN ({placeholders}))
                """,
                card_ids + card_ids,
            )
            conn.execute(f"DELETE FROM kg_branches WHERE card_id IN ({placeholders})", card_ids)
            conn.execute(f"DELETE FROM kg_card_names WHERE card_id IN ({placeholders})", card_ids)
            conn.execute(f"DELETE FROM kg_card_versions WHERE card_id IN ({placeholders})", card_ids)
            conn.execute(f"DELETE FROM kg_positions WHERE center_id IN ({placeholders})", card_ids)
            conn.execute(f"DELETE FROM kg_workspace_cards WHERE card_id IN ({placeholders})", card_ids)
            conn.execute(f"DELETE FROM kg_cards WHERE id IN ({placeholders})", card_ids)
            review.remove(db, "knowledge", card_ids, conn=conn)
            mapping_store.delete_by_target(db, "kg_entry", target_ids=card_ids, conn=conn)

        conn.execute("DELETE FROM kg_workspace_cards WHERE workspace_id = ?", (workspace_id,))
        conn.execute("DELETE FROM kg_workspaces WHERE id = ?", (workspace_id,))

        has_default = conn.execute(
            "SELECT 1 FROM kg_workspaces WHERE is_default = 1 LIMIT 1"
        ).fetchone()
        if not has_default:
            next_ws = conn.execute(
                "SELECT id FROM kg_workspaces ORDER BY sort_order, created_at LIMIT 1"
            ).fetchone()
            if next_ws:
                conn.execute(
                    "UPDATE kg_workspaces SET is_default = 1 WHERE id = ?",
                    (next_ws["id"],),
                )


def archive_workspace(db: HeronDB, workspace_id: str) -> dict[str, Any]:
    """Delete a workspace: archive directory to ARCHIVED/ with sidecars, remove active DB rows."""
    ensure_default_workspace_materialized(db)
    ws = get_workspace(db, workspace_id)
    if not ws:
        raise LookupError(f"Workspace {workspace_id} not found")

    ws_dir = resolve_workspace_dir(db, workspace_id, create=True)
    state = snapshot_workspace_state(db, workspace_id)
    card_ids = [str(c["id"]) for c in state.get("cards", [])]

    metadata = {
        "module_type": "knowledge",
        "original_id": workspace_id,
        "title": ws["title"],
        "slug": ws["slug"],
        "subject": ws["subject"],
        "folder_id": ws["folder_id"],
        "is_default": ws["is_default"],
        "archived_at": utc_now(),
        "extra": {
            "card_count": len(card_ids),
        },
    }

    archived_path = None
    if ws_dir is not None and ws_dir.is_dir():
        archived_path = move_to_archive(
            ws_dir,
            archive_root(db),
            metadata=metadata,
            state=state,
        )

    delete_workspace_db_only(db, workspace_id)

    return {
        "deleted": True,
        "workspace_id": workspace_id,
        "archived_to": str(archived_path) if archived_path else "",
    }


def finalize_restored_workspace(
    db: HeronDB,
    target_dir: Path,
    final_id: str,
    target_title: str,
    target_slug: str,
    meta: dict[str, Any],
    file_snapshots: dict[Path, bytes | None],
) -> dict[str, Any]:
    """Restore an archived workspace and its cards into active database."""
    ensure_default_workspace_materialized(db)

    state = meta.get("state")
    cards = state.get("cards", []) if isinstance(state, dict) else []
    names = state.get("card_names", []) if isinstance(state, dict) else []

    # Check for card name uniqueness collision against active cards in kg_card_names
    with db.connect() as conn:
        for name_entry in names:
            name_str = name_entry.get("name") or ""
            norm = name_entry.get("name_norm") or ""
            if norm:
                row = conn.execute(
                    "SELECT card_id FROM kg_card_names WHERE name_norm = ?", (norm,)
                ).fetchone()
                if row:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Card '{name_str}' already exists in knowledge graph",
                    )

    extra = meta.get("extra") if isinstance(meta.get("extra"), dict) else {}
    subject = str(meta.get("subject") or extra.get("subject") or "")
    folder_id = str(meta.get("folder_id") or extra.get("folder_id") or "")
    now = utc_now()

    # Track workspace.json
    ws_meta_path = target_dir / WORKSPACE_META_FILENAME
    if ws_meta_path.is_file():
        file_snapshots[ws_meta_path] = ws_meta_path.read_bytes()
    else:
        file_snapshots[ws_meta_path] = None

    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        next_order_row = conn.execute(
            "SELECT COALESCE(MAX(sort_order), -1) + 1 AS next_order FROM kg_workspaces"
        ).fetchone()
        next_order = next_order_row["next_order"] if next_order_row else 0

        conn.execute(
            """
            INSERT INTO kg_workspaces (id, slug, title, subject, folder_id, sort_order, is_default, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (final_id, target_slug, target_title, subject, folder_id, next_order, now, now),
        )

        if isinstance(state, dict):
            # Restore kg_cards
            for c in cards:
                conn.execute(
                    "INSERT INTO kg_cards (id, title, body_md, origin, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        c["id"],
                        c["title"],
                        c.get("body_md", ""),
                        c.get("origin", ""),
                        c.get("created_at", now),
                        c.get("updated_at", now),
                    ),
                )
            # Restore kg_card_names
            for n in names:
                conn.execute(
                    "INSERT INTO kg_card_names (name_norm, card_id, name) VALUES (?, ?, ?)",
                    (n["name_norm"], n["card_id"], n["name"]),
                )
            # Restore kg_card_versions
            for v in state.get("card_versions", []):
                conn.execute(
                    "INSERT INTO kg_card_versions (id, card_id, body_md, kind, sources_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        v["id"],
                        v["card_id"],
                        v["body_md"],
                        v["kind"],
                        v.get("sources_json", "{}"),
                        v["created_at"],
                    ),
                )
            # Restore kg_branches
            for b in state.get("branches", []):
                conn.execute(
                    "INSERT INTO kg_branches (id, card_id, title, sort_order, kind) VALUES (?, ?, ?, ?, ?)",
                    (b["id"], b["card_id"], b["title"], b.get("sort_order", 0), b.get("kind", "child")),
                )
            # Restore internal kg_branch_items
            for bi in state.get("branch_items", []):
                # Only insert if card_id exists in kg_cards
                target_card_exists = conn.execute(
                    "SELECT 1 FROM kg_cards WHERE id = ?", (bi["card_id"],)
                ).fetchone()
                if target_card_exists:
                    conn.execute(
                        "INSERT OR IGNORE INTO kg_branch_items (branch_id, card_id, sort_order) VALUES (?, ?, ?)",
                        (bi["branch_id"], bi["card_id"], bi.get("sort_order", 0)),
                    )
            # Restore external_references safely if other active workspace's branch still exists
            for er in state.get("external_references", []):
                branch_exists = conn.execute(
                    "SELECT 1 FROM kg_branches WHERE id = ?", (er["branch_id"],)
                ).fetchone()
                if branch_exists:
                    conn.execute(
                        "INSERT OR IGNORE INTO kg_branch_items (branch_id, card_id, sort_order) VALUES (?, ?, ?)",
                        (er["branch_id"], er["card_id"], er.get("sort_order", 0)),
                    )
            # Restore positions
            for pos in state.get("positions", []):
                conn.execute(
                    "INSERT OR IGNORE INTO kg_positions (center_id, node_key, dx, dy, side) VALUES (?, ?, ?, ?, ?)",
                    (pos["center_id"], pos["node_key"], pos["dx"], pos["dy"], pos["side"]),
                )
            # Restore workspace membership
            for c in cards:
                conn.execute(
                    "INSERT OR REPLACE INTO kg_workspace_cards (card_id, workspace_id) VALUES (?, ?)",
                    (c["id"], final_id),
                )
            # Restore reviews and mappings
            if state.get("reviews"):
                review.restore(db, state["reviews"], conn=conn)
            if state.get("mappings"):
                mapping_store.restore_rows(conn, state["mappings"])

    # Update or write workspace.json
    target_dir.mkdir(parents=True, exist_ok=True)
    meta_json = {
        "schema_version": SCHEMA_VERSION,
        "workspace_id": final_id,
        "slug": target_slug,
        "title": target_title,
        "subject": subject,
        "folder_id": folder_id,
        "is_default": False,
        "created_at": now,
    }
    (target_dir / WORKSPACE_META_FILENAME).write_text(
        json.dumps(meta_json, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    return {
        "id": final_id,
        "title": target_title,
        "slug": target_slug,
        "subject": subject,
        "status": "active",
    }


def move_card_conn(conn: sqlite3.Connection, card_id: str, target_workspace_id: str) -> None:
    """Move a card to ``target_workspace_id`` using an existing connection."""
    target = conn.execute(
        "SELECT id FROM kg_workspaces WHERE id = ?", (target_workspace_id,)
    ).fetchone()
    if not target:
        raise LookupError(f"Target workspace {target_workspace_id} not found")
    card = conn.execute("SELECT id FROM kg_cards WHERE id = ?", (card_id,)).fetchone()
    if not card:
        raise LookupError(f"Card {card_id} not found")
    conn.execute(
        "INSERT OR REPLACE INTO kg_workspace_cards (card_id, workspace_id) VALUES (?, ?)",
        (card_id, target_workspace_id),
    )


def move_card(db: HeronDB, card_id: str, target_workspace_id: str) -> None:
    ensure_default_workspace_materialized(db)
    with db.connect() as conn:
        move_card_conn(conn, card_id, target_workspace_id)


def move_cards_bulk_conn(conn: sqlite3.Connection, card_ids: list[str], target_workspace_id: str) -> None:
    """Bulk move cards to ``target_workspace_id`` using an existing connection."""
    target = conn.execute(
        "SELECT id FROM kg_workspaces WHERE id = ?", (target_workspace_id,)
    ).fetchone()
    if not target:
        raise LookupError(f"Target workspace {target_workspace_id} not found")
    for cid in card_ids:
        conn.execute(
            "INSERT OR REPLACE INTO kg_workspace_cards (card_id, workspace_id) VALUES (?, ?)",
            (cid, target_workspace_id),
        )


def move_cards_bulk(db: HeronDB, card_ids: list[str], target_workspace_id: str) -> None:
    ensure_default_workspace_materialized(db)
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        move_cards_bulk_conn(conn, card_ids, target_workspace_id)
