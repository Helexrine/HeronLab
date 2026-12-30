"""Disk storage layout and deck.json ownership helpers for Memory Quiz."""
from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from backend.core.db import HeronDB

DECK_META_FILENAME = "deck.json"


def plain_slug(raw: str) -> str:
    """The safe characters of a title alone; decks made before ``slugify_deck`` kept names apart."""
    cleaned = re.sub(r"[^a-zA-Z0-9_-]+", "-", (raw or "").strip().lower()).strip("-")
    return cleaned or "quiz-deck"


def loses_letters(raw: str) -> bool:
    """Whether the folder name cannot spell the title, as with Chinese."""
    return any(ch.isalnum() and not ch.isascii() for ch in raw or "")


def slugify_deck(raw: str) -> str:
    """Normalize a deck title/slug into a filesystem-safe directory slug.

    Letters that have to be dropped are stood in for by a digest of the whole title, so that
    different titles stay different and the same title always gives the same name.
    """
    slug = plain_slug(raw)
    if not loses_letters(raw):
        return slug
    whole = " ".join(unicodedata.normalize("NFKC", raw).split()).lower()
    return f"{slug}-{hashlib.sha1(whole.encode('utf-8')).hexdigest()[:8]}"


def quiz_workspaces_root(db: "HeronDB") -> Path:
    return db.get_data_root() / "workspaces" / "quiz"


def quiz_archive_root(db: "HeronDB") -> Path:
    return quiz_workspaces_root(db) / "ARCHIVED"


def quiz_shared_assets_root(db: "HeronDB") -> Path:
    """Module-level shared assets root (outside workspaces/quiz/ per ADR-008)."""
    return db.get_data_root() / "assets" / "quiz"


def write_deck_manifest(deck_dir: Path, deck: dict[str, Any]) -> Path:
    """Write or refresh deck.json ownership file inside deck_dir."""
    deck_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": 1,
        "deck_id": str(deck.get("id") or deck.get("deck_id") or ""),
        "slug": str(deck.get("slug") or ""),
        "title": str(deck.get("title") or ""),
        "description": str(deck.get("description") or ""),
        "question_type": str(deck.get("question_type") or "text_recall"),
        "source_type": str(deck.get("source_type") or "manual"),
        "source_ref": str(deck.get("source_ref") or ""),
        "version": int(deck.get("version") or 1),
        "tags": list(deck.get("tags") or []),
        "status": str(deck.get("status") or "active"),
        "meta": deck.get("meta") if isinstance(deck.get("meta"), dict) else {},
        "workspace_path": str(deck_dir),
    }
    manifest_path = deck_dir / DECK_META_FILENAME
    manifest_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest_path


def read_deck_manifest(deck_dir: Path) -> dict[str, Any] | None:
    """Read deck.json if present and valid; never creates directories."""
    manifest_path = Path(deck_dir) / DECK_META_FILENAME
    if not manifest_path.is_file():
        return None
    try:
        parsed = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def resolve_deck_dir(
    db: "HeronDB", deck_id: str, create: bool = False
) -> Path | None:
    """Resolve the workspace directory for a quiz deck.

    Strictly obeys DATA_SCHEMA.md invariants:
    - When ``create=False``, never creates directories or files on disk.
    - When ``create=True``, creates the directory + ``assets/`` and ensures
      ``deck.json`` ownership metadata is written immediately.
    """
    from .repository import get_deck

    deck = get_deck(db, deck_id)
    if not deck:
        return None
    root = Path(deck["workspace_path"])
    if not create:
        return root if root.is_dir() else None
    os.makedirs(root, exist_ok=True)
    os.makedirs(root / "assets", exist_ok=True)
    if not (root / DECK_META_FILENAME).is_file():
        write_deck_manifest(root, deck)
    return root
