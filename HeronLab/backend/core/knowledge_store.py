"""Knowledge graph repository (ADR-011).

The graph has one kind of node, the card. A card may have a Markdown body and
named branches; a branch only lists other cards, so one card can be shared by
any number of branches. A ``child`` branch lists cards one level below its card,
a ``related`` branch lists cards without a level. All access to the ``kg_*`` tables goes through here.
"""
from __future__ import annotations

import sqlite3
import unicodedata
import uuid
from typing import Any, Iterable

from . import mapping_store
from .db import HeronDB, utc_now


class NameTakenError(ValueError):
    """A title or alias already belongs to another card."""


def normalize_name(name: str) -> str:
    """Fold width, case, spacing and subscripts, so ``PCl₃`` equals ``PCl3``."""
    return " ".join(unicodedata.normalize("NFKC", str(name or "")).casefold().split())


def _new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:12]}"


def _find_id(conn: sqlite3.Connection, name: str) -> str | None:
    row = conn.execute(
        "SELECT card_id FROM kg_card_names WHERE name_norm = ?", (normalize_name(name),)
    ).fetchone()
    return str(row["card_id"]) if row else None


def _insert_card(
    conn: sqlite3.Connection, title: str, body: str, aliases: Iterable[str], origin: str
) -> str:
    title = str(title or "").strip()
    if not normalize_name(title):
        raise ValueError("Card title is required")
    card_id, now = _new_id("kg"), utc_now()
    names: dict[str, str] = {}
    for name in (title, *aliases):
        if normalize_name(name):
            names.setdefault(normalize_name(name), str(name).strip())
    for name in names.values():
        if _find_id(conn, name):
            raise NameTakenError(f"A card named '{name}' already exists")
    conn.execute(
        "INSERT INTO kg_cards (id, title, body_md, origin, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (card_id, title, body, origin, now, now),
    )
    conn.executemany(
        "INSERT INTO kg_card_names (name_norm, card_id, name) VALUES (?, ?, ?)",
        [(norm, card_id, name) for norm, name in names.items()],
    )
    return card_id


def add_missing_cards(db: HeronDB, cards: list[dict[str, Any]], *, origin: str = "") -> int:
    """Add a set of cards that refer to each other by name; returns how many were created.

    A card whose title or alias is already known is reused and left exactly as it is.
    ``branches`` lists cards one level below, ``related`` lists cards without a level.
    """
    with db.connect() as conn:
        created: list[tuple[str, dict[str, Any]]] = []
        for card in cards:
            names = [card["title"], *card.get("aliases", [])]
            if any(_find_id(conn, name) for name in names):
                continue
            card_id = _insert_card(
                conn, card["title"], card.get("body", ""), card.get("aliases", []), origin
            )
            created.append((card_id, card))
        for card_id, card in created:
            branches = [
                (kind, title, items)
                for kind, key in (("child", "branches"), ("related", "related"))
                for title, items in card.get(key, {}).items()
            ]
            for order, (kind, title, items) in enumerate(branches):
                branch_id = _new_id("kgb")
                conn.execute(
                    "INSERT INTO kg_branches (id, card_id, title, sort_order, kind)"
                    " VALUES (?, ?, ?, ?, ?)",
                    (branch_id, card_id, title, order, kind),
                )
                for item_order, name in enumerate(items):
                    item_id = _find_id(conn, name)
                    if item_id is None:
                        raise ValueError(f"Unknown card in branch '{title}': {name}")
                    conn.execute(
                        "INSERT OR IGNORE INTO kg_branch_items (branch_id, card_id, sort_order)"
                        " VALUES (?, ?, ?)",
                        (branch_id, item_id, item_order),
                    )
    return len(created)


def get_graph(db: HeronDB) -> dict[str, Any]:
    """Every card with its branches, but without bodies, which are read one at a time."""
    with db.connect() as conn:
        items: dict[str, list[str]] = {}
        for row in conn.execute(
            "SELECT branch_id, card_id FROM kg_branch_items ORDER BY branch_id, sort_order"
        ):
            items.setdefault(row["branch_id"], []).append(row["card_id"])
        branches: dict[str, list[dict[str, Any]]] = {}
        for row in conn.execute("SELECT * FROM kg_branches ORDER BY card_id, sort_order"):
            branches.setdefault(row["card_id"], []).append(
                {
                    "id": row["id"],
                    "title": row["title"],
                    "kind": row["kind"],
                    "card_ids": items.get(row["id"], []),
                }
            )
        cards = [
            {
                "id": row["id"],
                "title": row["title"],
                "has_body": bool(row["has_body"]),
                "is_sample": row["origin"] == "sample",
                "branches": branches.get(row["id"], []),
            }
            for row in conn.execute(
                "SELECT id, title, origin, TRIM(body_md) <> '' AS has_body"
                " FROM kg_cards ORDER BY created_at, rowid"
            )
        ]
    return {"cards": cards}


def get_card_body(db: HeronDB, card_id: str) -> str | None:
    with db.connect() as conn:
        row = conn.execute("SELECT body_md FROM kg_cards WHERE id = ?", (card_id,)).fetchone()
    return str(row["body_md"]) if row else None


def save_card_body(db: HeronDB, card_id: str, body: str) -> bool:
    """Store an edited body. An edited sample card becomes the user's own."""
    with db.connect() as conn:
        cur = conn.execute(
            "UPDATE kg_cards SET body_md = ?, origin = '', updated_at = ?"
            " WHERE id = ? AND body_md <> ?",
            (body, utc_now(), card_id, body),
        )
        if cur.rowcount:
            return True
        return conn.execute("SELECT 1 FROM kg_cards WHERE id = ?", (card_id,)).fetchone() is not None


def delete_cards_by_origin(db: HeronDB, origin: str) -> int:
    """Delete the cards of one origin, their names, branches and mappings."""
    if not origin:
        raise ValueError("origin is required")
    with db.connect() as conn:
        ids = [
            str(r["id"]) for r in conn.execute("SELECT id FROM kg_cards WHERE origin = ?", (origin,))
        ]
        for card_id in ids:
            conn.execute(
                "DELETE FROM kg_branch_items WHERE card_id = ? OR branch_id IN"
                " (SELECT id FROM kg_branches WHERE card_id = ?)",
                (card_id, card_id),
            )
            conn.execute("DELETE FROM kg_branches WHERE card_id = ?", (card_id,))
            conn.execute("DELETE FROM kg_card_names WHERE card_id = ?", (card_id,))
            conn.execute("DELETE FROM kg_cards WHERE id = ?", (card_id,))
    if ids:
        mapping_store.delete_by_target(db, "kg_entry", target_ids=ids)
    return len(ids)
