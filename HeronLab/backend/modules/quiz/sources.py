"""The ways decks come into the quiz module (see ``agents_documents/frameworks/import_sources.md``)."""
from __future__ import annotations

from typing import TYPE_CHECKING

from fastapi import HTTPException

from backend.core import import_sources
from backend.core.import_sources import SourceUsage

if TYPE_CHECKING:
    from backend.core.db import HeronDB

JSON, JETPUNK, WORDBOOK, MCP = "json", "jetpunk", "wordbook", "mcp"

# What ``quiz_decks.source_type`` says for the decks of each source.
_DECK_TYPES = {"json_package": JSON, "jetpunk": JETPUNK, "wordbook_ocr": WORDBOOK}


def list_ids() -> list[str]:
    return [JSON, JETPUNK, WORDBOOK, MCP]


def usage(db: "HeronDB") -> dict[str, SourceUsage]:
    """Decks per source. A pushed deck may name any type, so the audit says which ones were pushed."""
    with db.connect() as conn:
        rows = conn.execute(
            """SELECT source_type, created_at, id IN (
                   SELECT deck_id FROM quiz_import_audits WHERE channel LIKE 'mcp%' AND deck_id != ''
               ) AS pushed
               FROM quiz_decks ORDER BY created_at"""
        ).fetchall()
    found: dict[str, SourceUsage] = {}
    for row in rows:
        source = MCP if row["pushed"] else _DECK_TYPES.get(row["source_type"])
        if source:
            count = found[source].count if source in found else 0
            found[source] = SourceUsage(count + 1, row["created_at"])
    return found


def require_enabled(db: "HeronDB", source: str) -> None:
    import_sources.require_enabled(db, "quiz", source)


def require_enabled_http(db: "HeronDB", source: str) -> None:
    try:
        require_enabled(db, source)
    except import_sources.SourceDisabledError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
