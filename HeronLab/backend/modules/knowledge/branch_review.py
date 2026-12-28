"""Put every card filed under a branch up for review at once."""

from __future__ import annotations

import sqlite3

from backend.core import review
from backend.core.db import HeronDB
from backend.modules.knowledge.store import REVIEW_ID, NotFoundError


def _cards_under(conn: sqlite3.Connection, branch_id: str) -> list[str]:
    """The branch's cards; a branch of lower cards also takes everything below them."""
    branch = conn.execute("SELECT kind FROM kg_branches WHERE id = ?", (branch_id,)).fetchone()
    if branch is None:
        raise NotFoundError("Branch not found")
    found: dict[str, None] = {}
    pending = [
        r["card_id"]
        for r in conn.execute("SELECT card_id FROM kg_branch_items WHERE branch_id = ?", (branch_id,))
    ]
    while pending:
        card_id = pending.pop()
        if card_id in found:
            continue
        found[card_id] = None
        if branch["kind"] == "child":
            pending += [
                r["card_id"]
                for r in conn.execute(
                    "SELECT i.card_id FROM kg_branch_items i JOIN kg_branches b ON b.id = i.branch_id"
                    " WHERE b.card_id = ? AND b.kind = 'child'",
                    (card_id,),
                )
            ]
    return list(found)


def add(db: HeronDB, branch_id: str) -> dict[str, object]:
    """Add the cards that have text and are not in review. Says which those were."""
    with db.connect() as conn:
        with_text: list[str] = []
        without_text = 0
        for card_id in _cards_under(conn, branch_id):
            row = conn.execute(
                "SELECT TRIM(body_md, char(9, 10, 13, 32)) <> '' AS has_body FROM kg_cards WHERE id = ?", (card_id,)
            ).fetchone()
            if row is None:
                continue
            if row["has_body"]:
                with_text.append(card_id)
            else:
                without_text += 1
        known = review.statuses(db, REVIEW_ID, with_text, conn=conn)
        added = [i for i in with_text if i not in known or known[i]["status"] != "active"]
        review.add(db, REVIEW_ID, added, conn=conn)
    return {"added": added, "without_text": without_text}


def pause(db: HeronDB, card_ids: list[str]) -> None:
    review.pause(db, REVIEW_ID, card_ids)
