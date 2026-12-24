"""How quiz items are listed when they are under review."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING

from backend.core.module_registry import ReviewItem

if TYPE_CHECKING:
    from backend.core.db import HeronDB

# The id this module's items go by in the shared review tables.
REVIEW_ID = "quiz"
_CHUNK = 500


def _has_picture(asset_ref: str, payload_json: str) -> bool:
    if asset_ref.strip():
        return True
    try:
        payload = json.loads(payload_json or "{}")
    except ValueError:
        return False
    return isinstance(payload, dict) and bool(payload.get("chem") or payload.get("smiles"))


def describe(db: "HeronDB", item_ids: list[str]) -> dict[str, ReviewItem]:
    """A deck is a group. Map items need the map, so they are not shown as list rows."""
    out: dict[str, ReviewItem] = {}
    with db.connect() as conn:
        for start in range(0, len(item_ids), _CHUNK):
            chunk = item_ids[start : start + _CHUNK]
            rows = conn.execute(
                "SELECT i.id, i.prompt, i.section_title, i.asset_ref, i.payload_json, d.id AS deck_id, d.title, d.question_type"
                " FROM quiz_items i JOIN quiz_decks d ON d.id = i.deck_id"
                f" WHERE i.id IN ({', '.join('?' for _ in chunk)})",
                tuple(chunk),
            ).fetchall()
            for row in rows:
                listable = row["question_type"] != "svg_map_click"
                out[str(row["id"])] = ReviewItem(
                    title=str(row["prompt"]),
                    group_id=str(row["deck_id"]),
                    group_title=str(row["title"]),
                    detail=str(row["section_title"] or ""),
                    listable=listable,
                    tile=listable
                    and _has_picture(str(row["asset_ref"] or ""), str(row["payload_json"] or "")),
                )
    return out
