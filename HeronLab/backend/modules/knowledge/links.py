"""What the card texts say about other cards: names to click, connections to suggest, and search."""
from __future__ import annotations

from typing import Any

from backend.core.db import HeronDB

from . import store
from .mentions import Names, link_cards, mentions, readable, snippet


def linked_body(db: HeronDB, card_id: str) -> dict[str, str] | None:
    """A card's text as it is, and with the names of other cards linked."""
    body = store.get_card_body(db, card_id)
    if body is None:
        return None
    names, _ = store.names_and_texts(db)
    return {"body": body, "linked": link_cards(body, Names(names), card_id)}


def suggestions(db: HeronDB) -> list[dict[str, Any]]:
    """Cards whose texts name each other, or one the other, and that the map does not connect.

    ``from_id`` is the card whose text names the other more often; the connection is filed there.
    """
    names, bodies = store.names_and_texts(db)
    finder = Names(names)
    said = {card_id: mentions(body, finder, card_id) for card_id, body in bodies.items()}
    known = store.connected_pairs(db) | store.dismissed_links(db)
    out, seen = [], set()
    for card_id, counts in said.items():
        for other, count in counts.items():
            pair = frozenset((card_id, other))
            if pair in seen or pair in known:
                continue
            seen.add(pair)
            back = said.get(other, {}).get(card_id, 0)
            first, second = (card_id, other) if count >= back else (other, card_id)
            out.append(
                {"from_id": first, "to_id": second, "count": max(count, back), "mutual": back > 0}
            )
    return out


def search_texts(db: HeronDB, query: str) -> list[dict[str, Any]]:
    """The cards whose text has ``query`` in it, the ones that say it most first."""
    wanted = readable(query)
    if not wanted:
        return []
    found = []
    for card_id, body in store.list_bodies(db).items():
        hit = snippet(readable(body), wanted)
        if hit:
            before, match, after, count = hit
            found.append({"card_id": card_id, "before": before, "match": match, "after": after, "count": count})
    return sorted(found, key=lambda f: -f["count"])
