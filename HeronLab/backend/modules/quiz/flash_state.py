"""Writes to ``quiz_flash_state`` inside an open transaction, shared by import and play."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING

from backend.core.db import utc_now

from .schema import FLAG_REASONS, QuizValidationError

if TYPE_CHECKING:
    import sqlite3


def ensure_row(conn: "sqlite3.Connection", deck_id: str, item_id: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO quiz_flash_state (id, deck_id) VALUES (?, ?)",
        (item_id, deck_id),
    )


def set_flag(
    conn: "sqlite3.Connection", deck_id: str, item_id: str, reasons: list[str], note: str
) -> None:
    """Flag an item. Reasons and note are both optional."""
    unknown = [r for r in reasons if r not in FLAG_REASONS]
    if unknown:
        raise QuizValidationError(f"Unknown flag reasons: {unknown}")
    ensure_row(conn, deck_id, item_id)
    conn.execute(
        "UPDATE quiz_flash_state SET flagged = 1, flag_reasons_json = ?, flag_note = ?,"
        " flagged_at = ? WHERE id = ?",
        (json.dumps(list(dict.fromkeys(reasons))), note.strip()[:2000], utc_now(), item_id),
    )


def clear_flag(conn: "sqlite3.Connection", item_id: str) -> None:
    conn.execute(
        "UPDATE quiz_flash_state SET flagged = 0, flag_reasons_json = '[]',"
        " flag_note = '', flagged_at = '' WHERE id = ?",
        (item_id,),
    )
