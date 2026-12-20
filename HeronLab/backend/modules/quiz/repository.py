"""SQLite repository and archive lifecycle for Memory Quiz decks."""
from __future__ import annotations

import json
import shutil
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from backend.core.archive import ARCHIVE_META_FILENAME, move_to_archive
from backend.core.db import utc_now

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
    "review_cards",
)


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
    workspace_path: Path | None = None,
    create_dir: bool = True,
) -> dict[str, Any]:
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("Deck title is required")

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

    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO quiz_decks (
                id, slug, title, description, question_type, source_type,
                source_ref, version, workspace_path, tags_json, status,
                meta_json, folder_id, sort_order, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', 0, ?, ?)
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


def delete_deck_row(db: "HeronDB", deck_id: str) -> bool:
    with db.connect() as conn:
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
        )

    try:
        delete_deck_row(db, deck_id)
    except Exception:
        if archived_path is not None and archived_path.is_dir():
            try:
                (archived_path / ARCHIVE_META_FILENAME).unlink(missing_ok=True)
            except OSError:
                pass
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
