"""SQLite repository and archive lifecycle for Memory Quiz decks."""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from backend.core import review
from backend.core.archive import move_to_archive, remove_archive_sidecars
from backend.core.db import utc_now

from .review_items import REVIEW_ID
from .storage import (
    quiz_archive_root,
    quiz_workspaces_root,
    slugify_deck,
    write_deck_manifest,
)

if TYPE_CHECKING:
    from backend.core.db import HeronDB

_QUIZ_DECK_CHILD_TABLES = (
    "quiz_items",
    "quiz_attempts",
    "quiz_flash_state",
)


class DuplicateDeckTitleError(ValueError):
    """Raised when creating or renaming a deck collides with an existing deck title."""


def find_deck_by_title(
    db: "HeronDB", title: str, *, exclude_id: str | None = None
) -> dict[str, Any] | None:
    clean = (title or "").strip().lower()
    if not clean:
        return None
    with db.connect() as conn:
        if exclude_id:
            row = conn.execute(
                """
                SELECT * FROM quiz_decks
                WHERE LOWER(TRIM(title)) = ? AND id != ?
                LIMIT 1
                """,
                (clean, exclude_id),
            ).fetchone()
        else:
            row = conn.execute(
                """
                SELECT * FROM quiz_decks
                WHERE LOWER(TRIM(title)) = ?
                LIMIT 1
                """,
                (clean,),
            ).fetchone()
    return _row_to_deck(row) if row else None


def _loads_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def _loads_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _row_to_deck(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["tags"] = _loads_list(d.pop("tags_json", "[]"))
    d["meta"] = _loads_dict(d.pop("meta_json", "{}"))
    d["folder_id"] = str(d.get("folder_id") or "")
    d["sort_order"] = int(d.get("sort_order") or 0)
    return d


def list_decks(db: "HeronDB") -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM quiz_decks
            ORDER BY sort_order ASC, updated_at DESC, created_at DESC
            """
        ).fetchall()
    return [_row_to_deck(r) for r in rows]


def get_deck(db: "HeronDB", deck_id: str) -> dict[str, Any] | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM quiz_decks WHERE id = ?", (deck_id,)
        ).fetchone()
    return _row_to_deck(row) if row else None


def get_deck_by_slug(db: "HeronDB", slug: str) -> dict[str, Any] | None:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM quiz_decks WHERE slug = ?", (slug,)
        ).fetchone()
    return _row_to_deck(row) if row else None


def count_deck_items(db: "HeronDB", deck_id: str) -> int:
    with db.connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS cnt FROM quiz_items WHERE deck_id = ?", (deck_id,)
        ).fetchone()
    return int(row["cnt"]) if row else 0


def ensure_unique_slug(db: "HeronDB", raw_slug_or_title: str) -> str:
    base = slugify_deck(raw_slug_or_title)
    root = quiz_workspaces_root(db)
    candidate = base
    suffix = 2
    while get_deck_by_slug(db, candidate) is not None or (root / candidate).exists():
        candidate = f"{base}-{suffix}"
        suffix += 1
    return candidate


def create_deck(
    db: "HeronDB",
    *,
    title: str,
    description: str = "",
    question_type: str = "text_recall",
    source_type: str = "manual",
    source_ref: str = "",
    version: int = 1,
    tags: list[str] | None = None,
    status: str = "active",
    meta: dict[str, Any] | None = None,
    slug: str | None = None,
    deck_id: str | None = None,
    folder_id: str = "",
    workspace_path: Path | None = None,
    create_dir: bool = True,
) -> dict[str, Any]:
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("Deck title is required")
    if find_deck_by_title(db, clean_title) is not None:
        raise DuplicateDeckTitleError(f"Deck title already exists: {clean_title}")

    final_id = (deck_id or "").strip() or f"deck-{uuid.uuid4().hex[:8]}"
    final_slug = (
        slugify_deck(slug)
        if slug and slug.strip()
        else ensure_unique_slug(db, clean_title)
    )
    final_path = (
        Path(workspace_path)
        if workspace_path is not None
        else quiz_workspaces_root(db) / final_slug
    )
    now = utc_now()
    tags_list = [str(t).strip() for t in (tags or []) if str(t).strip()]
    meta_dict = dict(meta) if isinstance(meta, dict) else {}
    clean_folder_id = (folder_id or "").strip()

    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO quiz_decks (
                id, slug, title, description, question_type, source_type,
                source_ref, version, workspace_path, tags_json, status,
                meta_json, folder_id, sort_order, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (
                final_id,
                final_slug,
                clean_title,
                (description or "").strip(),
                (question_type or "text_recall").strip() or "text_recall",
                (source_type or "manual").strip() or "manual",
                (source_ref or "").strip(),
                int(version or 1),
                str(final_path),
                json.dumps(tags_list, ensure_ascii=False),
                (status or "active").strip() or "active",
                json.dumps(meta_dict, ensure_ascii=False),
                clean_folder_id,
                now,
                now,
            ),
        )

    deck = get_deck(db, final_id)
    assert deck is not None

    if create_dir:
        try:
            final_path.mkdir(parents=True, exist_ok=True)
            (final_path / "assets").mkdir(parents=True, exist_ok=True)
            write_deck_manifest(final_path, deck)
        except Exception:
            delete_deck_row(db, final_id)
            raise

    return deck


def _item_ids(conn: Any, deck_id: str) -> list[str]:
    return [
        str(r["id"])
        for r in conn.execute("SELECT id FROM quiz_items WHERE deck_id = ?", (deck_id,))
    ]


def delete_deck_row(db: "HeronDB", deck_id: str) -> bool:
    with db.connect() as conn:
        review.remove(db, REVIEW_ID, _item_ids(conn, deck_id), conn=conn)
        for table in _QUIZ_DECK_CHILD_TABLES:
            conn.execute(f"DELETE FROM {table} WHERE deck_id = ?", (deck_id,))
        cur = conn.execute("DELETE FROM quiz_decks WHERE id = ?", (deck_id,))
        return cur.rowcount > 0


def snapshot_deck_children(
    db: "HeronDB", deck_id: str
) -> dict[str, list[dict[str, Any]]]:
    snapshot: dict[str, list[dict[str, Any]]] = {}
    with db.connect() as conn:
        for table in _QUIZ_DECK_CHILD_TABLES:
            rows = conn.execute(
                f"SELECT * FROM {table} WHERE deck_id = ?", (deck_id,)
            ).fetchall()
            snapshot[table] = [dict(r) for r in rows]
        snapshot["review"] = review.snapshot(db, REVIEW_ID, _item_ids(conn, deck_id), conn=conn)
    return snapshot


def restore_deck_row_and_children(
    db: "HeronDB",
    row: dict[str, Any],
    children: dict[str, list[dict[str, Any]]] | None = None,
) -> None:
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO quiz_decks (
                id, slug, title, description, question_type, source_type,
                source_ref, version, workspace_path, tags_json, status,
                meta_json, folder_id, sort_order, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(row.get("id") or ""),
                str(row.get("slug") or ""),
                str(row.get("title") or ""),
                str(row.get("description") or ""),
                str(row.get("question_type") or "text_recall"),
                str(row.get("source_type") or "manual"),
                str(row.get("source_ref") or ""),
                int(row.get("version") or 1),
                str(row.get("workspace_path") or ""),
                json.dumps(row.get("tags") or [], ensure_ascii=False),
                str(row.get("status") or "active"),
                json.dumps(row.get("meta") or {}, ensure_ascii=False),
                str(row.get("folder_id") or ""),
                int(row.get("sort_order") or 0),
                str(row.get("created_at") or utc_now()),
                str(row.get("updated_at") or utc_now()),
            ),
        )
        if children:
            for table, rows in children.items():
                if not rows or table not in _QUIZ_DECK_CHILD_TABLES:
                    continue
                cols = list(rows[0].keys())
                col_sql = ", ".join(cols)
                placeholders = ", ".join("?" for _ in cols)
                for child_row in rows:
                    conn.execute(
                        f"INSERT OR IGNORE INTO {table} ({col_sql}) VALUES ({placeholders})",
                        tuple(child_row[c] for c in cols),
                    )
            review.restore(db, children.get("review") or {}, conn=conn)


def _replace_ids(value: Any, id_map: dict[str, str]) -> Any:
    if isinstance(value, str):
        return id_map.get(value, value)
    if isinstance(value, list):
        return [_replace_ids(v, id_map) for v in value]
    if isinstance(value, dict):
        return {id_map.get(k, k): _replace_ids(v, id_map) for k, v in value.items()}
    return value


def restore_deck_children(
    db: "HeronDB", deck_id: str, children: dict[str, Any]
) -> None:
    """Insert archived items, attempts and review schedules under ``deck_id``.

    Original ids are kept when free. An id already used by a live row (for
    example the same deck was re-imported from JSON) gets a new one, and review
    schedules and attempt details are re-pointed to it. All rows go in together
    or not at all. Archives from before ADR-013 also hold ``review_cards``,
    which are left out.
    """
    id_prefixes = {"quiz_items": "item", "quiz_attempts": "att"}
    item_id_map: dict[str, str] = {}
    with db.connect() as conn:
        for table in _QUIZ_DECK_CHILD_TABLES:
            rows = children.get(table) or []
            known_cols = {
                r["name"] for r in conn.execute(f"PRAGMA table_info({table})")
            }
            for raw in rows:
                row = {k: v for k, v in raw.items() if k in known_cols}
                row["deck_id"] = deck_id
                old_id = str(row["id"])
                if table == "quiz_flash_state":
                    # Its id is the item's, which may just have been renumbered.
                    row["id"] = item_id_map.get(old_id, old_id)
                    conn.execute(
                        f"INSERT OR REPLACE INTO {table} ({', '.join(row)}) "
                        f"VALUES ({', '.join('?' for _ in row)})",
                        tuple(row.values()),
                    )
                    continue
                taken = conn.execute(
                    f"SELECT 1 FROM {table} WHERE id = ?", (old_id,)
                ).fetchone()
                if taken is not None:
                    row["id"] = f"{id_prefixes[table]}-{uuid.uuid4().hex[:12]}"
                    if table == "quiz_items":
                        item_id_map[old_id] = row["id"]
                if table == "quiz_attempts" and item_id_map:
                    detail = _replace_ids(
                        _loads_dict(row.get("detail_json")), item_id_map
                    )
                    row["detail_json"] = json.dumps(detail, ensure_ascii=False)
                cols = list(row)
                conn.execute(
                    f"INSERT INTO {table} ({', '.join(cols)}) "
                    f"VALUES ({', '.join('?' for _ in cols)})",
                    tuple(row[c] for c in cols),
                )
        review.restore(
            db, children.get("review") or {}, conn=conn, id_map=item_id_map
        )


def build_deck_archive_metadata(deck: dict[str, Any]) -> dict[str, Any]:
    return {
        "module_type": "quiz",
        "original_id": str(deck.get("id") or ""),
        "title": str(deck.get("title") or ""),
        "slug": str(deck.get("slug") or ""),
        "subject": "",
        "description": str(deck.get("description") or ""),
        "question_type": str(deck.get("question_type") or "text_recall"),
        "source_type": str(deck.get("source_type") or "manual"),
        "source_ref": str(deck.get("source_ref") or ""),
        "version": int(deck.get("version") or 1),
        "tags": list(deck.get("tags") or []),
        "status": str(deck.get("status") or "active"),
        "meta": deck.get("meta") if isinstance(deck.get("meta"), dict) else {},
    }


def archive_deck(db: "HeronDB", deck_id: str) -> dict[str, Any]:
    """Archive a quiz deck directory and remove its active DB record.

    Follows DATA_SCHEMA.md invariant 3:
    - Moves existing directory into ``workspaces/quiz/ARCHIVED/`` with ``.heron_archive.json``.
    - Saves items, attempts and review schedules in ``.heron_archive_state.json`` for restore.
    - If directory is missing on disk, deletes only the DB row without creating an empty archive.
    - Rolls back the archive move if DB deletion fails.
    - Preserves ``chat_sessions``.
    """
    deck = get_deck(db, deck_id)
    if deck is None:
        raise KeyError(f"Quiz deck not found: {deck_id}")

    deck_dir = Path(deck["workspace_path"])
    archived_path: Path | None = None
    if deck_dir.is_dir():
        archived_path = move_to_archive(
            deck_dir,
            quiz_archive_root(db),
            metadata=build_deck_archive_metadata(deck),
            state=snapshot_deck_children(db, deck_id),
        )

    try:
        delete_deck_row(db, deck_id)
    except Exception:
        if archived_path is not None and archived_path.is_dir():
            remove_archive_sidecars(archived_path)
            try:
                shutil.move(str(archived_path), str(deck_dir))
            except Exception:
                pass
        raise

    return {
        "deleted": True,
        "id": deck_id,
        "archived_to": str(archived_path) if archived_path is not None else "",
    }


def update_deck(
    db: "HeronDB",
    deck_id: str,
    *,
    title: str | None = None,
    description: str | None = None,
    tags: list[str] | None = None,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Update a quiz deck's title, description, tags, and/or meta without changing its slug or directory."""
    deck = get_deck(db, deck_id)
    if deck is None:
        raise KeyError(f"Quiz deck not found: {deck_id}")

    next_title = deck["title"]
    if title is not None:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Deck title is required")
        if find_deck_by_title(db, clean_title, exclude_id=deck_id) is not None:
            raise DuplicateDeckTitleError(f"Deck title already exists: {clean_title}")
        next_title = clean_title

    next_description = deck["description"]
    if description is not None:
        next_description = description.strip()

    next_tags = list(deck.get("tags") or [])
    if tags is not None:
        next_tags = [str(t).strip() for t in tags if str(t).strip()]

    next_meta = dict(deck.get("meta") or {})
    if meta is not None:
        if not isinstance(meta, dict):
            raise ValueError("Deck meta must be an object")
        for k, v in meta.items():
            if v is None:
                next_meta.pop(k, None)
            else:
                next_meta[k] = v

    now = utc_now()
    with db.connect() as conn:
        conn.execute(
            """
            UPDATE quiz_decks
            SET title = ?, description = ?, tags_json = ?, meta_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                next_title,
                next_description,
                json.dumps(next_tags, ensure_ascii=False),
                json.dumps(next_meta, ensure_ascii=False),
                now,
                deck_id,
            ),
        )

    updated = get_deck(db, deck_id)
    assert updated is not None
    deck_dir = Path(updated["workspace_path"])
    if deck_dir.is_dir():
        write_deck_manifest(deck_dir, updated)
    return updated


def move_decks_to_folder(
    db: "HeronDB", deck_ids: list[str], folder_id: str = ""
) -> dict[str, Any]:
    """Move one or more quiz decks into a quiz folder (or top-level when folder_id='')."""
    cleaned_ids = list(
        dict.fromkeys(str(did).strip() for did in (deck_ids or []) if str(did).strip())
    )
    target_folder = str(folder_id or "").strip()
    if target_folder:
        folder = db.get_folder(target_folder)
        if folder is None or folder.get("module_type") != "quiz":
            raise KeyError(f"Quiz folder not found: {target_folder}")

    if not cleaned_ids:
        return {"moved": 0, "deck_ids": [], "folder_id": target_folder}

    now = utc_now()
    placeholders = ", ".join("?" for _ in cleaned_ids)
    with db.connect() as conn:
        found_rows = conn.execute(
            f"SELECT id FROM quiz_decks WHERE id IN ({placeholders})",
            tuple(cleaned_ids),
        ).fetchall()
        found_ids = [str(r["id"]) for r in found_rows]
        if found_ids:
            found_ph = ", ".join("?" for _ in found_ids)
            conn.execute(
                f"UPDATE quiz_decks SET folder_id = ?, updated_at = ? WHERE id IN ({found_ph})",
                (target_folder, now, *found_ids),
            )

    return {
        "moved": len(found_ids),
        "deck_ids": found_ids,
        "folder_id": target_folder,
    }


def batch_archive_decks(db: "HeronDB", deck_ids: list[str]) -> dict[str, Any]:
    """Safely archive multiple quiz decks reusing ``archive_deck``."""
    cleaned_ids = list(
        dict.fromkeys(str(did).strip() for did in (deck_ids or []) if str(did).strip())
    )
    archived: list[dict[str, Any]] = []
    not_found: list[str] = []
    errors: list[dict[str, str]] = []

    for did in cleaned_ids:
        try:
            res = archive_deck(db, did)
            archived.append(
                {"id": did, "archived_to": str(res.get("archived_to") or "")}
            )
        except KeyError:
            not_found.append(did)
        except OSError as exc:
            errors.append({"id": did, "error": str(exc)})

    return {
        "archived_count": len(archived),
        "archived": archived,
        "not_found": not_found,
        "errors": errors,
    }
