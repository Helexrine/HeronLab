"""Knowledge graph repository (ADR-011).

The graph has one kind of node, the card. A card may have a Markdown body and
named branches; a branch only lists other cards, so one card can be shared by
any number of branches. A ``child`` branch lists cards one level below its card,
a ``related`` branch lists cards without a level. All access to the ``kg_*`` tables goes through here.
"""
from __future__ import annotations

import json
import sqlite3
import unicodedata
import uuid
from collections import OrderedDict
from typing import Any, Callable, Iterable

from backend.core import mapping_store, review
from backend.core.db import HeronDB, utc_now
from backend.core.module_registry import ReviewItem


BRANCH_KINDS = frozenset({"child", "related"})
# The id this module's cards go by in the shared review tables.
REVIEW_ID = "knowledge"


class NameTakenError(ValueError):
    """A title or alias already belongs to another card."""


class RestoreBlockedError(ValueError):
    """A deleted card cannot come back as it was; the message is a code for the interface."""


class NotFoundError(LookupError):
    """A card or branch does not exist (any more)."""


class PlanStaleError(ValueError):
    """Graph or material state changed since dry-run."""


class BodyConflictError(ValueError):
    """Card body changed since the client last loaded it."""

    def __init__(self, current_body: str, message: str = "BODY_CONFLICT") -> None:
        super().__init__(message)
        self.current_body = current_body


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
    conn: sqlite3.Connection,
    title: str,
    body: str,
    aliases: Iterable[str],
    origin: str,
    workspace_id: str | None = None,
) -> str:
    title = _require_title(title)
    card_id, now = _new_id("kg"), utc_now()
    conn.execute(
        "INSERT INTO kg_cards (id, title, body_md, origin, created_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (card_id, title, body, origin, now, now),
    )
    _set_names(conn, card_id, title, aliases)
    if workspace_id:
        conn.execute(
            "INSERT OR REPLACE INTO kg_workspace_cards (card_id, workspace_id) VALUES (?, ?)",
            (card_id, workspace_id),
        )
    else:
        ws_row = conn.execute(
            "SELECT id FROM kg_workspaces ORDER BY is_default DESC, sort_order, created_at LIMIT 1"
        ).fetchone()
        if ws_row:
            conn.execute(
                "INSERT OR REPLACE INTO kg_workspace_cards (card_id, workspace_id) VALUES (?, ?)",
                (card_id, ws_row["id"]),
            )
    return card_id


def _require_title(title: str) -> str:
    title = str(title or "").strip()
    if not normalize_name(title):
        raise ValueError("Title is required")
    return title


def _set_names(conn: sqlite3.Connection, card_id: str, title: str, aliases: Iterable[str]) -> None:
    names: dict[str, str] = {}
    for name in (title, *aliases):
        if normalize_name(name):
            names.setdefault(normalize_name(name), str(name).strip())
    for name in names.values():
        if _find_id(conn, name) not in (None, card_id):
            raise NameTakenError(f"A card named '{name}' already exists")
    conn.execute("DELETE FROM kg_card_names WHERE card_id = ?", (card_id,))
    conn.executemany(
        "INSERT INTO kg_card_names (name_norm, card_id, name) VALUES (?, ?, ?)",
        [(norm, card_id, name) for norm, name in names.items()],
    )


def _get_row(conn: sqlite3.Connection, table: str, row_id: str) -> sqlite3.Row:
    row = conn.execute(f"SELECT * FROM {table} WHERE id = ?", (row_id,)).fetchone()
    if row is None:
        raise NotFoundError("Card not found" if table == "kg_cards" else "Branch not found")
    return row


def _mark_edited(conn: sqlite3.Connection, card_id: str) -> None:
    """A changed sample card becomes the user's own, so removing the sample keeps it."""
    conn.execute(
        "UPDATE kg_cards SET origin = '', updated_at = ? WHERE id = ?", (utc_now(), card_id)
    )


def add_missing_cards(db: HeronDB, cards: list[dict[str, Any]], *, origin: str = "", workspace_id: str | None = None) -> int:
    """Add a set of cards that refer to each other by name; returns how many were created.

    A card whose title or alias is already known is reused and left exactly as it is.
    ``branches`` lists cards one level below, ``related`` lists cards without a level.
    """
    from . import workspaces
    workspaces.ensure_default_workspace_materialized(db)
    target_ws = workspace_id or workspaces.get_card_workspace_id(db, "")
    with db.connect() as conn:
        created: list[tuple[str, dict[str, Any]]] = []
        for card in cards:
            names = [card["title"], *card.get("aliases", [])]
            if any(_find_id(conn, name) for name in names):
                continue
            card_id = _insert_card(
                conn, card["title"], card.get("body", ""), card.get("aliases", []), origin, workspace_id=target_ws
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


def get_graph(db: HeronDB, workspace_id: str | None = None) -> dict[str, Any]:
    """Every card with its branches, and where nodes were dragged. Bodies are read one at a time."""
    from . import workspaces
    all_workspaces = workspaces.list_workspaces(db)
    with db.connect() as conn:
        ws_by_card = {
            r["card_id"]: r["workspace_id"]
            for r in conn.execute("SELECT card_id, workspace_id FROM kg_workspace_cards")
        }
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
        aliases: dict[str, list[str]] = {}
        for row in conn.execute(
            "SELECT n.card_id, n.name, n.name_norm, c.title FROM kg_card_names n"
            " JOIN kg_cards c ON c.id = n.card_id ORDER BY n.rowid"
        ):
            if row["name_norm"] != normalize_name(row["title"]):
                aliases.setdefault(row["card_id"], []).append(row["name"])
        cards = [
            {
                "id": row["id"],
                "title": row["title"],
                "aliases": aliases.get(row["id"], []),
                "has_body": bool(row["has_body"]),
                "is_sample": row["origin"] == "sample",
                "branches": branches.get(row["id"], []),
                "workspace_id": ws_by_card.get(row["id"]) or workspaces.DEFAULT_WORKSPACE_ID,
            }
            for row in conn.execute(
                "SELECT id, title, origin, TRIM(body_md, char(9, 10, 13, 32)) <> '' AS has_body"
                " FROM kg_cards ORDER BY created_at, rowid"
            )
        ]
        positions: dict[str, dict[str, list[Any]]] = {}
        for row in conn.execute("SELECT * FROM kg_positions"):
            positions.setdefault(row["center_id"], {})[row["node_key"]] = [
                row["dx"],
                row["dy"],
                row["side"],
            ]
        schedules = review.statuses(db, REVIEW_ID, conn=conn)
        for card in cards:
            # None, "active" or "paused".
            card["review"] = (schedules.get(card["id"]) or {}).get("status")
    return {"cards": cards, "positions": positions, "workspaces": all_workspaces}


def save_position(
    db: HeronDB, center_id: str, node_key: str, dx: float, dy: float, side: str
) -> None:
    """Remember where a node was dragged to on the map of ``center_id``."""
    with db.connect() as conn:
        _get_row(conn, "kg_cards", center_id)
        conn.execute(
            "INSERT OR REPLACE INTO kg_positions (center_id, node_key, dx, dy, side)"
            " VALUES (?, ?, ?, ?, ?)",
            (center_id, node_key, dx, dy, side),
        )


def reset_positions(db: HeronDB, center_id: str, keep_sides: bool = False) -> None:
    with db.connect() as conn:
        if not keep_sides:
            conn.execute("DELETE FROM kg_positions WHERE center_id = ?", (center_id,))
            return
        conn.execute(
            "DELETE FROM kg_positions WHERE center_id = ? AND NOT ("
            "  ("
            "    (node_key LIKE 'root/%' AND node_key NOT LIKE 'root/%/%' AND node_key NOT LIKE 'root/parents/%')"
            "    OR (node_key LIKE 'root/related/%' AND node_key NOT LIKE 'root/related/%/%')"
            "  )"
            "  AND side IN ('left', 'right', 'down')"
            ")",
            (center_id,),
        )
        conn.execute(
            "UPDATE kg_positions SET dx = 0, dy = 0 WHERE center_id = ?",
            (center_id,),
        )


def _forget_positions(conn: sqlite3.Connection, key_part: str) -> None:
    """Drop positions of nodes that are gone; keys are paths made of branch and card ids."""
    conn.execute(
        "DELETE FROM kg_positions WHERE center_id = ? OR INSTR(node_key, ?) > 0",
        (key_part, key_part),
    )


def get_card_body(db: HeronDB, card_id: str) -> str | None:
    with db.connect() as conn:
        row = conn.execute("SELECT body_md FROM kg_cards WHERE id = ?", (card_id,)).fetchone()
    return str(row["body_md"]) if row else None


def list_bodies(db: HeronDB) -> dict[str, str]:
    """The texts of all cards that have one."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT id, body_md FROM kg_cards WHERE TRIM(body_md, char(9, 10, 13, 32)) <> ''"
        ).fetchall()
    return {row["id"]: row["body_md"] for row in rows}


def save_card_body_conn(
    conn: sqlite3.Connection,
    card_id: str,
    body: str,
    *,
    expected_body: str | None = None,
) -> bool:
    """Store an edited body on an existing connection. An edited sample card becomes the user's own."""
    if expected_body is not None:
        row = conn.execute("SELECT body_md FROM kg_cards WHERE id = ?", (card_id,)).fetchone()
        if row is None:
            return False
        current = str(row["body_md"])
        if current != expected_body:
            raise BodyConflictError(current)
    cur = conn.execute(
        "UPDATE kg_cards SET body_md = ?, origin = '', updated_at = ?"
        " WHERE id = ? AND body_md <> ?",
        (body, utc_now(), card_id, body),
    )
    if cur.rowcount:
        return True
    return conn.execute("SELECT 1 FROM kg_cards WHERE id = ?", (card_id,)).fetchone() is not None


def save_card_body(
    db: HeronDB,
    card_id: str,
    body: str,
    *,
    expected_body: str | None = None,
) -> bool:
    """Store an edited body. An edited sample card becomes the user's own."""
    with db.connect() as conn:
        if expected_body is not None:
            conn.execute("BEGIN IMMEDIATE")
        return save_card_body_conn(conn, card_id, body, expected_body=expected_body)


# ---- the texts a card has had ----
# ``sources`` of a text: ``items``, a list of the items it was written from (see ``material``),
# ``hand``, the blocks the user wrote or changed, and ``marked``, the same text with items named in
# its links, where the text itself lacks them.
def _version(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"], "body": row["body_md"], "kind": row["kind"], "created_at": row["created_at"],
        "sources": json.loads(row["sources_json"]),
    }


def _latest(conn: sqlite3.Connection, card_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM kg_card_versions WHERE card_id = ? ORDER BY rowid DESC LIMIT 1", (card_id,)
    ).fetchone()
    return _version(row) if row else None


def _add_version(conn: sqlite3.Connection, card_id: str, body: str, kind: str, sources: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO kg_card_versions (id, card_id, body_md, kind, sources_json, created_at)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        (_new_id("kgv"), card_id, body, kind, json.dumps(sources, ensure_ascii=False), utc_now()),
    )


def latest_versions(db: HeronDB) -> dict[str, dict[str, Any]]:
    """The last kept text of every card that has one."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM kg_card_versions WHERE rowid IN"
            " (SELECT MAX(rowid) FROM kg_card_versions GROUP BY card_id)"
        ).fetchall()
    return {row["card_id"]: _version(row) for row in rows}


def list_versions(db: HeronDB, card_id: str) -> list[dict[str, Any]]:
    """The earlier texts of a card, the newest first; the text it has now is not among them."""
    with db.connect() as conn:
        body = _get_row(conn, "kg_cards", card_id)["body_md"]
        rows = conn.execute(
            "SELECT * FROM kg_card_versions WHERE card_id = ? ORDER BY rowid DESC", (card_id,)
        ).fetchall()
    versions, seen = [], {body}
    for version in map(_version, rows):
        if version["body"] not in seen and version["body"].strip():
            versions.append(version)
        seen.add(version["body"])
    return versions


def get_version(db: HeronDB, card_id: str, version_id: str) -> dict[str, Any] | None:
    """Return one historical version row for ``(card_id, version_id)``, or None if missing."""
    cid = str(card_id or "").strip()
    vid = str(version_id or "").strip()
    if not cid or not vid:
        return None
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM kg_card_versions WHERE id = ? AND card_id = ?",
            (vid, cid),
        ).fetchone()
    return _version(row) if row else None


def list_card_snapshots(db: HeronDB, card_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    """Fetch lightweight card snapshots in chunks of 500 for stats and external-change tracking."""
    unique_ids = list(dict.fromkeys(str(cid or "").strip() for cid in card_ids if str(cid or "").strip()))
    if not unique_ids:
        return {}
    out: dict[str, dict[str, Any]] = {}
    with db.connect() as conn:
        for i in range(0, len(unique_ids), 500):
            chunk = unique_ids[i : i + 500]
            placeholders = ", ".join("?" for _ in chunk)
            rows = conn.execute(
                f"SELECT id, title, body_md, updated_at FROM kg_cards WHERE id IN ({placeholders})",
                chunk,
            ).fetchall()
            for r in rows:
                cid = str(r["id"])
                out[cid] = {
                    "id": cid,
                    "title": str(r["title"]),
                    "body_md": str(r["body_md"]),
                    "updated_at": str(r["updated_at"]),
                }
    return out


def write_text_conn(
    conn: sqlite3.Connection, card_id: str, body: str, sources: dict[str, Any], *, before: dict[str, Any],
    expected: str | None = None, kind: str = "written",
) -> None:
    """Give a card a new text and keep the one it had, using an existing connection."""
    current = str(_get_row(conn, "kg_cards", card_id)["body_md"])
    if expected is not None and current != expected:
        raise ValueError("这张卡片的短文在草稿写好之后改过，请重写草稿。")
    latest = _latest(conn, card_id)
    if current.strip() and current != body and (latest is None or latest["body"] != current):
        _add_version(conn, card_id, current, "edited", before)
    elif latest and latest["body"] == body == current:
        # The same text again: only what it is known to be written from is new.
        conn.execute(
            "UPDATE kg_card_versions SET sources_json = ? WHERE id = ?",
            (json.dumps(sources, ensure_ascii=False), latest["id"]),
        )
        return
    _add_version(conn, card_id, body, kind, sources)
    if current != body:
        conn.execute("UPDATE kg_cards SET body_md = ? WHERE id = ?", (body, card_id))
        _mark_edited(conn, card_id)


def write_text(
    db: HeronDB, card_id: str, body: str, sources: dict[str, Any], *, before: dict[str, Any],
    expected: str | None = None, kind: str = "written",
) -> None:
    """Give a card a new text and keep the one it had.

    ``before`` are the sources of the text it has now. With ``expected``, nothing is written
    if the card has another text than that by now.
    """
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        write_text_conn(conn, card_id, body, sources, before=before, expected=expected, kind=kind)


def restore_version(db: HeronDB, card_id: str, version_id: str, *, before: dict[str, Any]) -> str:
    """Put an earlier text back, exactly as it was. The text it replaces is kept as well."""
    version = next((v for v in list_versions(db, card_id) if v["id"] == version_id), None)
    if version is None:
        raise NotFoundError("This version does not exist (any more)")
    write_text(db, card_id, version["body"], version["sources"], before=before, kind="restored")
    return version["body"]


# ---- repeated items of forgotten passes ----
def keep_repeats(db: HeronDB, repeats: list[dict[str, Any]]) -> None:
    with db.connect() as conn:
        conn.executemany(
            "INSERT OR REPLACE INTO kg_repeats (id, type, status, items_json, created_at) VALUES (?, ?, ?, ?, ?)",
            [(r["id"], r["type"], r["status"], json.dumps(r["items"]), utc_now()) for r in repeats],
        )


def kept_repeats(db: HeronDB) -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM kg_repeats ORDER BY rowid").fetchall()
    return [
        {"id": r["id"], "type": r["type"], "status": r["status"], "items": json.loads(r["items_json"])} for r in rows
    ]


def get_card(db: HeronDB, card_id: str) -> dict[str, Any] | None:
    """One card with its other names and text, for reading it outside the map."""
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM kg_cards WHERE id = ?", (card_id,)).fetchone()
        if row is None:
            return None
        aliases = [
            r["name"]
            for r in conn.execute(
                "SELECT name, name_norm FROM kg_card_names WHERE card_id = ? ORDER BY rowid", (card_id,)
            )
            if r["name_norm"] != normalize_name(row["title"])
        ]
    return {"id": card_id, "title": row["title"], "aliases": aliases, "body": row["body_md"]}


def set_review(db: HeronDB, card_id: str, action: str) -> None:
    """``add`` a card to review or ``pause`` it. Only a card with text can be added."""
    with db.connect() as conn:
        card = _get_row(conn, "kg_cards", card_id)
        if action == "add":
            if not str(card["body_md"]).strip():
                raise ValueError("A card without text cannot be reviewed")
            review.add(db, REVIEW_ID, [card_id], conn=conn)
        elif action == "pause":
            review.pause(db, REVIEW_ID, [card_id], conn=conn)
        else:
            raise ValueError(f"Unknown review action: {action}")


def describe_for_review(db: HeronDB, card_ids: list[str]) -> dict[str, ReviewItem]:
    """A card with text is listed under the card furthest above it."""
    with db.connect() as conn:
        cards = {
            r["id"]: (r["title"], bool(r["has_body"]))
            for r in conn.execute(
                "SELECT id, title, TRIM(body_md, char(9, 10, 13, 32)) <> '' AS has_body FROM kg_cards"
            )
        }
        above: dict[str, list[str]] = {}
        for row in conn.execute(
            "SELECT b.card_id AS upper, i.card_id AS lower FROM kg_branch_items i"
            " JOIN kg_branches b ON b.id = i.branch_id WHERE b.kind = 'child'"
        ):
            if row["upper"] in cards:
                above.setdefault(row["lower"], []).append(row["upper"])

    def path_above(card_id: str) -> list[str]:
        """Ids from the top down to the card's upper card; the first title wins at each step."""
        path: list[str] = []
        seen = {card_id}
        current = card_id
        while True:
            upper = [u for u in above.get(current, []) if u not in seen]
            if not upper:
                return path[::-1]
            current = min(upper, key=lambda u: (cards[u][0].casefold(), u))
            seen.add(current)
            path.append(current)

    out: dict[str, ReviewItem] = {}
    for card_id in card_ids:
        if card_id not in cards or not cards[card_id][1]:
            continue
        path = path_above(card_id)
        group = path[0] if path else card_id
        out[card_id] = ReviewItem(
            title=cards[card_id][0],
            group_id=group,
            group_title=cards[group][0],
            detail=" › ".join(cards[c][0] for c in path[1:]),
        )
    return out


def create_card_conn(
    conn: sqlite3.Connection,
    title: str,
    workspace_id: str | None = None,
    *,
    body: str = "",
    aliases: Iterable[str] = (),
    origin: str = "",
) -> str:
    """Insert a card using an existing connection without materializing workspaces."""
    return _insert_card(conn, title, body, aliases, origin, workspace_id=workspace_id)


def create_card(db: HeronDB, title: str, workspace_id: str | None = None) -> str:
    from . import workspaces
    workspaces.ensure_default_workspace_materialized(db)
    target_ws = workspace_id or workspaces.get_card_workspace_id(db, "")
    with db.connect() as conn:
        return create_card_conn(conn, title, workspace_id=target_ws)


def rename_card_conn(
    conn: sqlite3.Connection, card_id: str, title: str, aliases: Iterable[str]
) -> None:
    """Rename a card and replace its aliases using an existing connection."""
    title = _require_title(title)
    _get_row(conn, "kg_cards", card_id)
    _set_names(conn, card_id, title, aliases)
    conn.execute("UPDATE kg_cards SET title = ? WHERE id = ?", (title, card_id))
    _mark_edited(conn, card_id)


def rename_card(db: HeronDB, card_id: str, title: str, aliases: Iterable[str]) -> None:
    with db.connect() as conn:
        rename_card_conn(conn, card_id, title, aliases)


def _is_above(conn: sqlite3.Connection, upper_id: str, lower_id: str) -> bool:
    """Whether ``upper_id`` is ``lower_id`` or any number of levels above it."""
    row = conn.execute(
        "WITH RECURSIVE above(id) AS (SELECT ? UNION"
        " SELECT b.card_id FROM above JOIN kg_branch_items i ON i.card_id = above.id"
        " JOIN kg_branches b ON b.id = i.branch_id AND b.kind = 'child')"
        " SELECT 1 FROM above WHERE id = ?",
        (lower_id, upper_id),
    ).fetchone()
    return row is not None


def place_card_conn(
    conn: sqlite3.Connection,
    owner_id: str,
    *,
    card_id: str = "",
    title: str = "",
    branch_id: str = "",
    branch_title: str = "",
    kind: str = "child",
    from_branch_id: str = "",
    workspace_id: str | None = None,
) -> str:
    """List a card in a branch of ``owner_id`` using an existing connection and return its id."""
    if kind not in BRANCH_KINDS:
        raise ValueError(f"Unknown branch kind: {kind}")
    _get_row(conn, "kg_cards", owner_id)
    if card_id:
        _get_row(conn, "kg_cards", card_id)
    else:
        owner_ws_row = conn.execute(
            "SELECT workspace_id FROM kg_workspace_cards WHERE card_id = ?", (owner_id,)
        ).fetchone()
        target_ws = workspace_id or (str(owner_ws_row["workspace_id"]) if owner_ws_row else None)
        card_id = _find_id(conn, title) or _insert_card(conn, title, "", (), "", workspace_id=target_ws)
    if branch_id:
        branch = _get_row(conn, "kg_branches", branch_id)
        if branch["card_id"] != owner_id:
            raise ValueError("The branch belongs to another card")
        kind = branch["kind"]
    else:
        branch_title = _require_title(branch_title)
        known = conn.execute(
            "SELECT id, kind FROM kg_branches WHERE card_id = ? AND title = ?",
            (owner_id, branch_title),
        ).fetchone()
        if known and known["kind"] != kind:
            raise ValueError(f"The branch '{branch_title}' is of another kind")
        branch_id = known["id"] if known else _new_id("kgb")
        if not known:
            conn.execute(
                "INSERT INTO kg_branches (id, card_id, title, sort_order, kind) VALUES (?, ?, ?,"
                " (SELECT COALESCE(MAX(sort_order), -1) + 1 FROM kg_branches WHERE card_id = ?), ?)",
                (branch_id, owner_id, branch_title, owner_id, kind),
            )
    if from_branch_id and from_branch_id != branch_id:
        _remove_item(conn, from_branch_id, card_id)
    if card_id == owner_id:
        raise ValueError("A card cannot be placed in itself")
    if kind == "child" and _is_above(conn, card_id, owner_id):
        raise ValueError("That card is already above this one")
    _append_item(conn, branch_id, card_id)
    _mark_edited(conn, owner_id)
    return card_id


def place_card(
    db: HeronDB,
    owner_id: str,
    *,
    card_id: str = "",
    title: str = "",
    branch_id: str = "",
    branch_title: str = "",
    kind: str = "child",
    from_branch_id: str = "",
    workspace_id: str | None = None,
) -> str:
    """List a card in a branch of ``owner_id`` and return its id.

    ``title`` stands for an existing card of that name, or else for a new card.
    The branch is ``branch_id``, or the one called ``branch_title``, created if missing.
    With ``from_branch_id`` the card moves here instead of being listed in both places.
    """
    from . import workspaces
    if kind not in BRANCH_KINDS:
        raise ValueError(f"Unknown branch kind: {kind}")
    workspaces.ensure_default_workspace_materialized(db)
    with db.connect() as conn:
        return place_card_conn(
            conn,
            owner_id,
            card_id=card_id,
            title=title,
            branch_id=branch_id,
            branch_title=branch_title,
            kind=kind,
            from_branch_id=from_branch_id,
            workspace_id=workspace_id,
        )


def _append_item(conn: sqlite3.Connection, branch_id: str, card_id: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO kg_branch_items (branch_id, card_id, sort_order) VALUES (?, ?,"
        " (SELECT COALESCE(MAX(sort_order), -1) + 1 FROM kg_branch_items WHERE branch_id = ?))",
        (branch_id, card_id, branch_id),
    )


def _remove_item(conn: sqlite3.Connection, branch_id: str, card_id: str) -> None:
    branch = _get_row(conn, "kg_branches", branch_id)
    conn.execute(
        "DELETE FROM kg_branch_items WHERE branch_id = ? AND card_id = ?", (branch_id, card_id)
    )
    _forget_positions(conn, f"{branch_id}/{card_id}")
    _mark_edited(conn, branch["card_id"])


def remove_from_branch_conn(conn: sqlite3.Connection, branch_id: str, card_id: str) -> None:
    """Take a card out of one branch using an existing connection; the card itself stays."""
    _remove_item(conn, branch_id, card_id)


def remove_from_branch(db: HeronDB, branch_id: str, card_id: str) -> None:
    """Take a card out of one branch; the card itself stays."""
    with db.connect() as conn:
        remove_from_branch_conn(conn, branch_id, card_id)


def create_branch_conn(conn: sqlite3.Connection, card_id: str, title: str, kind: str = "child") -> str:
    """Create a branch on ``card_id`` using an existing connection."""
    if kind not in BRANCH_KINDS:
        raise ValueError(f"Unknown branch kind: {kind}")
    title = _require_title(title)
    _get_row(conn, "kg_cards", card_id)
    if conn.execute(
        "SELECT 1 FROM kg_branches WHERE card_id = ? AND title = ?",
        (card_id, title),
    ).fetchone():
        raise NameTakenError(f"This card already has a branch named '{title}'")
    branch_id = _new_id("kgb")
    conn.execute(
        "INSERT INTO kg_branches (id, card_id, title, sort_order, kind) VALUES (?, ?, ?,"
        " (SELECT COALESCE(MAX(sort_order), -1) + 1 FROM kg_branches WHERE card_id = ?), ?)",
        (branch_id, card_id, title, card_id, kind),
    )
    _mark_edited(conn, card_id)
    return branch_id


def create_branch(db: HeronDB, card_id: str, title: str, kind: str = "child") -> str:
    with db.connect() as conn:
        return create_branch_conn(conn, card_id, title, kind)


def update_branch_conn(
    conn: sqlite3.Connection, branch_id: str, *, title: str | None = None, kind: str | None = None
) -> None:
    """Update a branch's title and/or kind using an existing connection."""
    if title is None and kind is None:
        raise ValueError("Nothing to update")
    if kind is not None and kind not in BRANCH_KINDS:
        raise ValueError(f"Unknown branch kind: {kind}")
    if title is not None:
        title = _require_title(title)
    branch = _get_row(conn, "kg_branches", branch_id)
    owner_id = str(branch["card_id"])
    if title is not None:
        if conn.execute(
            "SELECT 1 FROM kg_branches WHERE card_id = ? AND title = ? AND id <> ?",
            (owner_id, title, branch_id),
        ).fetchone():
            raise NameTakenError(f"This card already has a branch named '{title}'")
    if kind == "child" and branch["kind"] != "child":
        for row in conn.execute(
            "SELECT card_id FROM kg_branch_items WHERE branch_id = ?", (branch_id,)
        ).fetchall():
            item_id = str(row["card_id"])
            if item_id == owner_id or _is_above(conn, item_id, owner_id):
                raise ValueError("That card is already above this one")
    conn.execute(
        "UPDATE kg_branches SET title = ?, kind = ? WHERE id = ?",
        (
            title if title is not None else branch["title"],
            kind if kind is not None else branch["kind"],
            branch_id,
        ),
    )
    _mark_edited(conn, owner_id)


def update_branch(
    db: HeronDB, branch_id: str, *, title: str | None = None, kind: str | None = None
) -> None:
    with db.connect() as conn:
        update_branch_conn(conn, branch_id, title=title, kind=kind)


def rename_branch_conn(conn: sqlite3.Connection, branch_id: str, title: str) -> None:
    update_branch_conn(conn, branch_id, title=title)


def rename_branch(db: HeronDB, branch_id: str, title: str) -> None:
    update_branch(db, branch_id, title=title)


def reorder_branches_conn(conn: sqlite3.Connection, card_id: str, branch_ids: list[str]) -> None:
    """Reorder a card's branches using an existing connection."""
    _get_row(conn, "kg_cards", card_id)
    existing = [
        str(r["id"])
        for r in conn.execute(
            "SELECT id FROM kg_branches WHERE card_id = ?", (card_id,)
        ).fetchall()
    ]
    if len(branch_ids) != len(set(branch_ids)) or set(branch_ids) != set(existing):
        raise ValueError("Branch ids must match the card's branches")
    for order, bid in enumerate(branch_ids):
        conn.execute(
            "UPDATE kg_branches SET sort_order = ? WHERE id = ? AND card_id = ?",
            (order, bid, card_id),
        )
    _mark_edited(conn, card_id)


def reorder_branches(db: HeronDB, card_id: str, branch_ids: list[str]) -> None:
    with db.connect() as conn:
        reorder_branches_conn(conn, card_id, branch_ids)


def delete_branch_conn(conn: sqlite3.Connection, branch_id: str) -> None:
    """Delete a branch using an existing connection; the cards it lists stay."""
    branch = _get_row(conn, "kg_branches", branch_id)
    conn.execute("DELETE FROM kg_branch_items WHERE branch_id = ?", (branch_id,))
    conn.execute("DELETE FROM kg_branches WHERE id = ?", (branch_id,))
    _forget_positions(conn, branch_id)
    _mark_edited(conn, branch["card_id"])


def delete_branch(db: HeronDB, branch_id: str) -> None:
    """Delete a branch; the cards it lists stay."""
    with db.connect() as conn:
        delete_branch_conn(conn, branch_id)


def plan_merge_dedup(
    source_id: str,
    target_id: str,
    *,
    card_titles: dict[str, str],
    branches: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute merge deduplication, emptied-branch pruning, and same-title branch rename plan.

    Shared by dry-run previews and ``merge_cards_conn``. Only resolves duplicates introduced
    by folding ``source_id`` into ``target_id``; pre-existing duplicates are untouched.
    Rule: ``child`` beats ``related``; same kind keeps ``target_id``'s placement.
    """
    source_title = card_titles.get(source_id, source_id)
    source_branches = [b for b in branches if b["card_id"] == source_id]
    target_branches = [b for b in branches if b["card_id"] == target_id]
    other_branches = [b for b in branches if b["card_id"] not in (source_id, target_id)]

    parent_remove_source: list[str] = []
    parent_remove_target: list[str] = []
    deduped_parent_branches: list[dict[str, Any]] = []

    by_owner: dict[str, list[dict[str, Any]]] = {}
    for br in other_branches:
        by_owner.setdefault(br["card_id"], []).append(br)

    for owner_id, owner_branches in by_owner.items():
        src_brs = [b for b in owner_branches if source_id in b["card_ids"]]
        dst_brs = [b for b in owner_branches if target_id in b["card_ids"]]
        if not src_brs or not dst_brs:
            continue
        owner_title = card_titles.get(owner_id, owner_id)
        src_child = [b for b in src_brs if b["kind"] == "child"]
        dst_child = [b for b in dst_brs if b["kind"] == "child"]

        if src_child and not dst_child:
            kept_b = src_child[0]
            for rb in src_brs:
                if rb["kind"] != "child":
                    parent_remove_source.append(rb["id"])
                    if rb["id"] != kept_b["id"]:
                        deduped_parent_branches.append(
                            {
                                "parent_id": owner_id,
                                "parent_title": owner_title,
                                "removed_branch_id": rb["id"],
                                "removed_branch_title": rb["title"],
                                "removed_kind": rb["kind"],
                                "removed_from": "source",
                                "kept_branch_id": kept_b["id"],
                                "kept_branch_title": kept_b["title"],
                                "kept_kind": kept_b["kind"],
                            }
                        )
            for rb in dst_brs:
                parent_remove_target.append(rb["id"])
                if rb["id"] != kept_b["id"]:
                    deduped_parent_branches.append(
                        {
                            "parent_id": owner_id,
                            "parent_title": owner_title,
                            "removed_branch_id": rb["id"],
                            "removed_branch_title": rb["title"],
                            "removed_kind": rb["kind"],
                            "removed_from": "target",
                            "kept_branch_id": kept_b["id"],
                            "kept_branch_title": kept_b["title"],
                            "kept_kind": kept_b["kind"],
                        }
                    )
        else:
            kept_b = dst_child[0] if dst_child else dst_brs[0]
            for rb in src_brs:
                parent_remove_source.append(rb["id"])
                if rb["id"] != kept_b["id"]:
                    deduped_parent_branches.append(
                        {
                            "parent_id": owner_id,
                            "parent_title": owner_title,
                            "removed_branch_id": rb["id"],
                            "removed_branch_title": rb["title"],
                            "removed_kind": rb["kind"],
                            "removed_from": "source",
                            "kept_branch_id": kept_b["id"],
                            "kept_branch_title": kept_b["title"],
                            "kept_kind": kept_b["kind"],
                        }
                    )

    # Step 2: Shared children/related items between source and target (excluding self-loops)
    src_item_set = {cid for b in source_branches for cid in b["card_ids"]}
    dst_item_set = {cid for b in target_branches for cid in b["card_ids"]}
    shared_items = sorted((src_item_set & dst_item_set) - {source_id, target_id})

    child_item_removals: list[tuple[str, str]] = []
    child_item_removals_set: set[tuple[str, str]] = set()
    deduped_child_items: list[dict[str, Any]] = []

    for child_cid in shared_items:
        src_brs = [b for b in source_branches if child_cid in b["card_ids"]]
        dst_brs = [b for b in target_branches if child_cid in b["card_ids"]]
        src_child = [b for b in src_brs if b["kind"] == "child"]
        dst_child = [b for b in dst_brs if b["kind"] == "child"]
        child_title = card_titles.get(child_cid, child_cid)

        if src_child and not dst_child:
            kept_b = src_child[0]
            for rb in src_brs:
                if rb["kind"] != "child":
                    pair = (rb["id"], child_cid)
                    child_item_removals.append(pair)
                    child_item_removals_set.add(pair)
                    deduped_child_items.append(
                        {
                            "card_id": child_cid,
                            "card_title": child_title,
                            "removed_branch_id": rb["id"],
                            "removed_branch_title": rb["title"],
                            "removed_kind": rb["kind"],
                            "removed_from": "source",
                            "kept_branch_id": kept_b["id"],
                            "kept_branch_title": kept_b["title"],
                            "kept_kind": kept_b["kind"],
                        }
                    )
            for rb in dst_brs:
                pair = (rb["id"], child_cid)
                child_item_removals.append(pair)
                child_item_removals_set.add(pair)
                deduped_child_items.append(
                    {
                        "card_id": child_cid,
                        "card_title": child_title,
                        "removed_branch_id": rb["id"],
                        "removed_branch_title": rb["title"],
                        "removed_kind": rb["kind"],
                        "removed_from": "target",
                        "kept_branch_id": kept_b["id"],
                        "kept_branch_title": kept_b["title"],
                        "kept_kind": kept_b["kind"],
                    }
                )
        else:
            kept_b = dst_child[0] if dst_child else dst_brs[0]
            for rb in src_brs:
                pair = (rb["id"], child_cid)
                child_item_removals.append(pair)
                child_item_removals_set.add(pair)
                # Same-title + same-kind branches merge naturally; do not report as removed duplicate.
                if rb["title"] == kept_b["title"] and rb["kind"] == kept_b["kind"]:
                    continue
                deduped_child_items.append(
                    {
                        "card_id": child_cid,
                        "card_title": child_title,
                        "removed_branch_id": rb["id"],
                        "removed_branch_title": rb["title"],
                        "removed_kind": rb["kind"],
                        "removed_from": "source",
                        "kept_branch_id": kept_b["id"],
                        "kept_branch_title": kept_b["title"],
                        "kept_kind": kept_b["kind"],
                    }
                )

    # Step 3: Prune source branches that were non-empty and became empty due to dedup / self-loop removal
    pruned_source_branch_ids: list[str] = []
    remaining_by_branch: dict[str, list[str]] = {}
    for sb in source_branches:
        remaining = [
            c
            for c in sb["card_ids"]
            if (sb["id"], c) not in child_item_removals_set and c not in (source_id, target_id)
        ]
        remaining_by_branch[sb["id"]] = remaining
        if sb["card_ids"] and not remaining:
            pruned_source_branch_ids.append(sb["id"])
    pruned_set = set(pruned_source_branch_ids)

    # Step 4: Same-title branch merge (same kind) or rename (different kind)
    taken_titles = {tb["title"] for tb in target_branches}
    target_by_title = {tb["title"]: tb for tb in target_branches}
    branch_actions: list[dict[str, Any]] = []
    renamed_branches: list[dict[str, Any]] = []

    for sb in source_branches:
        if sb["id"] in pruned_set:
            continue
        remaining = remaining_by_branch[sb["id"]]
        same = target_by_title.get(sb["title"])
        if same is not None and same["kind"] == sb["kind"]:
            branch_actions.append(
                {
                    "action": "merge_into",
                    "source_branch_id": sb["id"],
                    "target_branch_id": same["id"],
                    "remaining_card_ids": remaining,
                }
            )
        elif (same is not None and same["kind"] != sb["kind"]) or sb["title"] in taken_titles:
            base = f"{sb['title']}（{source_title}）"
            new_title = base
            seq = 2
            while new_title in taken_titles:
                new_title = f"{base} {seq}"
                seq += 1
            taken_titles.add(new_title)
            branch_actions.append(
                {
                    "action": "transfer",
                    "source_branch_id": sb["id"],
                    "new_title": new_title,
                    "remaining_card_ids": remaining,
                }
            )
            renamed_branches.append(
                {
                    "branch_id": sb["id"],
                    "old_title": sb["title"],
                    "new_title": new_title,
                    "kind": sb["kind"],
                    "conflict_branch_id": same["id"] if same is not None else "",
                    "conflict_kind": same["kind"] if same is not None else "",
                }
            )
        else:
            taken_titles.add(sb["title"])
            branch_actions.append(
                {
                    "action": "transfer",
                    "source_branch_id": sb["id"],
                    "new_title": sb["title"],
                    "remaining_card_ids": remaining,
                }
            )

    return {
        "parent_remove_source": parent_remove_source,
        "parent_remove_target": parent_remove_target,
        "child_item_removals": child_item_removals,
        "pruned_source_branch_ids": pruned_source_branch_ids,
        "branch_actions": branch_actions,
        "deduped_parent_branches": deduped_parent_branches,
        "deduped_child_items": deduped_child_items,
        "renamed_branches": renamed_branches,
        "transferred_branches": len(branch_actions),
    }


def merge_cards_conn(
    conn: sqlite3.Connection, source_id: str, target_id: str, *, db: HeronDB | None = None
) -> dict[str, Any]:
    """Fold one card into another using an existing connection and return a structured summary."""
    if source_id == target_id:
        raise ValueError("A card cannot be merged with itself")
    source = _get_row(conn, "kg_cards", source_id)
    target = _get_row(conn, "kg_cards", target_id)

    card_titles = {
        str(r["id"]): str(r["title"])
        for r in conn.execute("SELECT id, title FROM kg_cards").fetchall()
    }
    branch_rows = conn.execute(
        "SELECT id, card_id, title, kind FROM kg_branches ORDER BY sort_order, rowid"
    ).fetchall()
    items_by_branch: dict[str, list[str]] = {}
    for ir in conn.execute(
        "SELECT branch_id, card_id FROM kg_branch_items ORDER BY sort_order, rowid"
    ).fetchall():
        items_by_branch.setdefault(str(ir["branch_id"]), []).append(str(ir["card_id"]))
    branches_snapshot = [
        {
            "id": str(br["id"]),
            "card_id": str(br["card_id"]),
            "title": str(br["title"]),
            "kind": str(br["kind"]),
            "card_ids": items_by_branch.get(str(br["id"]), []),
        }
        for br in branch_rows
    ]

    plan = plan_merge_dedup(
        source_id, target_id, card_titles=card_titles, branches=branches_snapshot
    )

    # 1. Deduplicate parent placements before retargeting remaining source placements
    for bid in plan["parent_remove_source"]:
        conn.execute("DELETE FROM kg_branch_items WHERE branch_id = ? AND card_id = ?", (bid, source_id))
    for bid in plan["parent_remove_target"]:
        conn.execute("DELETE FROM kg_branch_items WHERE branch_id = ? AND card_id = ?", (bid, target_id))
    conn.execute(
        "UPDATE OR IGNORE kg_branch_items SET card_id = ? WHERE card_id = ?",
        (target_id, source_id),
    )

    # 2. Deduplicate shared child/related items and prune emptied source branches
    for bid, cid in plan["child_item_removals"]:
        conn.execute("DELETE FROM kg_branch_items WHERE branch_id = ? AND card_id = ?", (bid, cid))
    for bid in plan["pruned_source_branch_ids"]:
        conn.execute("DELETE FROM kg_branch_items WHERE branch_id = ?", (bid,))
        conn.execute("DELETE FROM kg_branches WHERE id = ?", (bid,))
        _forget_positions(conn, bid)

    # 3. Merge same-title same-kind branches, rename conflicting-kind branches, transfer remaining
    for act in plan["branch_actions"]:
        sbid = act["source_branch_id"]
        if act["action"] == "merge_into":
            tbid = act["target_branch_id"]
            for cid in act["remaining_card_ids"]:
                _append_item(conn, tbid, cid)
            conn.execute("DELETE FROM kg_branch_items WHERE branch_id = ?", (sbid,))
            conn.execute("DELETE FROM kg_branches WHERE id = ?", (sbid,))
        else:
            conn.execute(
                "UPDATE kg_branches SET card_id = ?, title = ?, sort_order ="
                " (SELECT COALESCE(MAX(sort_order), -1) + 1 FROM kg_branches WHERE card_id = ?)"
                " WHERE id = ?",
                (target_id, act["new_title"], target_id, sbid),
            )

    # 4. Remove any self-loops
    conn.execute(
        "DELETE FROM kg_branch_items WHERE card_id = ? AND branch_id IN"
        " (SELECT id FROM kg_branches WHERE card_id = ?)",
        (target_id, target_id),
    )

    # 5. Cycle check on final child edges
    for item in conn.execute(
        "SELECT i.card_id FROM kg_branch_items i JOIN kg_branches b ON b.id = i.branch_id"
        " WHERE b.card_id = ? AND b.kind = 'child'",
        (target_id,),
    ).fetchall():
        if _is_above(conn, item["card_id"], target_id):
            raise ValueError("These cards are on different levels of one line")

    merged_aliases = [
        str(r["name"])
        for r in conn.execute("SELECT name FROM kg_card_names WHERE card_id = ? ORDER BY rowid", (source_id,)).fetchall()
    ]
    bodies = [str(row["body_md"]).strip() for row in (target, source)]
    if bodies[0] and bodies[1] and bodies[1] != bodies[0]:
        text_action = "concatenated"
    elif bodies[0]:
        text_action = "kept_target"
    elif bodies[1]:
        text_action = "kept_source"
    else:
        text_action = "both_empty"
    merged = "\n\n---\n\n".join(b for b in bodies if b) if bodies[1] and bodies[1] != bodies[0] else ""
    _merge_versions(conn, source, target, merged)
    if merged:
        conn.execute("UPDATE kg_cards SET body_md = ? WHERE id = ?", (merged, target_id))
    final_body = merged if merged else str(target["body_md"])
    ver_rows = conn.execute(
        "SELECT body_md FROM kg_card_versions WHERE card_id = ? ORDER BY rowid DESC", (target_id,)
    ).fetchall()
    seen_bodies = {final_body}
    preserved_versions_count = 0
    for vr in ver_rows:
        vb = str(vr["body_md"])
        if vb not in seen_bodies and vb.strip():
            preserved_versions_count += 1
        seen_bodies.add(vb)

    conn.execute("UPDATE kg_card_names SET card_id = ? WHERE card_id = ?", (target_id, source_id))
    review.transfer(db, REVIEW_ID, source_id, target_id, conn=conn)  # type: ignore[arg-type]
    _mark_edited(conn, target_id)
    _delete_rows(conn, source_id)
    mig_stats = mapping_store.migrate_target_conn(conn, "kg_entry", source_id, target_id)

    return {
        "text_action": text_action,
        "merged_aliases": merged_aliases,
        "transferred_branches": plan["transferred_branches"],
        "deduped_parent_branches": plan["deduped_parent_branches"],
        "deduped_child_items": plan["deduped_child_items"],
        "renamed_branches": plan["renamed_branches"],
        "migrated_mappings": mig_stats["migrated"],
        "deduplicated_mappings": mig_stats["deduplicated"],
        "preserved_versions_count": preserved_versions_count,
    }


def merge_cards(db: HeronDB, source_id: str, target_id: str) -> dict[str, Any]:
    """Fold one card into another: names, text, branches, places and mappings are all kept."""
    if source_id == target_id:
        raise ValueError("A card cannot be merged with itself")
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return merge_cards_conn(conn, source_id, target_id, db=db)



def _merge_versions(conn: sqlite3.Connection, source: sqlite3.Row, target: sqlite3.Row, merged: str) -> None:
    """Both cards' texts become earlier texts of ``target``; the merged one knows the items of both.

    What a text was written from is known if it was kept before (``Material.keep_sources``).
    """
    latest = {card["id"]: _latest(conn, card["id"]) for card in (source, target)}
    conn.execute("UPDATE kg_card_versions SET card_id = ? WHERE card_id = ?", (target["id"], source["id"]))
    if not merged:
        # The text stays as it is. It has to be the last one again.
        last = latest[target["id"]] or (latest[source["id"]] if source["body_md"] == target["body_md"] else None)
        if last and latest[source["id"]]:
            _add_version(conn, target["id"], target["body_md"], "merged", last["sources"])
        return
    sources: dict[str, list[Any]] = {"items": [], "hand": []}
    marked = []
    for card in (target, source):
        body, last = str(card["body_md"]), latest[card["id"]]
        if body.strip() and (last is None or last["body"] != body):
            _add_version(conn, target["id"], body, "edited", last["sources"] if last else {})
        kept = last["sources"] if last else {}
        known = {item["key"] for item in sources["items"]}
        sources["items"] += [item for item in kept.get("items", []) if item["key"] not in known]
        sources["hand"] += kept.get("hand", [])
        marked.append(kept.get("marked") or body)
    _add_version(conn, target["id"], merged, "merged", {**sources, "marked": "\n\n".join(marked)})


# Just-deleted cards, kept in memory so that the delete can be undone.
_DELETED_CARDS: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
_DELETED_CARDS_LIMIT = 100

# Everything ``_delete_rows`` removes, in the order it has to come back.
_CARD_ROWS = (
    ("kg_cards", "id = :id"),
    ("kg_card_names", "card_id = :id ORDER BY rowid"),
    ("kg_branches", "card_id = :id"),
    (
        "kg_branch_items",
        "card_id = :id OR branch_id IN (SELECT id FROM kg_branches WHERE card_id = :id)",
    ),
    ("kg_positions", "center_id = :id OR INSTR(node_key, :id) > 0"),
    ("kg_card_versions", "card_id = :id ORDER BY rowid"),
    ("kg_workspace_cards", "card_id = :id"),
)


def delete_card_conn(
    conn: sqlite3.Connection, card_id: str, *, db: HeronDB | None = None
) -> dict[str, Any]:
    """Delete a card using an existing connection and return its undo snapshot without storing it.

    Call ``register_deleted_card(saved)`` only after the enclosing transaction commits.
    """
    _get_row(conn, "kg_cards", card_id)
    saved = {
        "rows": {
            table: [
                dict(r)
                for r in conn.execute(f"SELECT * FROM {table} WHERE {where}", {"id": card_id})
            ]
            for table, where in _CARD_ROWS
        },
        "review": review.snapshot(db, REVIEW_ID, [card_id], conn=conn),  # type: ignore[arg-type]
        "mappings": mapping_store.snapshot_by_target(conn, "kg_entry", card_id),
    }
    _delete_rows(conn, card_id)
    review.remove(db, REVIEW_ID, [card_id], conn=conn)  # type: ignore[arg-type]
    mapping_store.delete_by_target(db, "kg_entry", target_ids=[card_id], conn=conn)  # type: ignore[arg-type]
    return saved


def register_deleted_card(saved: dict[str, Any]) -> str:
    """Register a committed delete snapshot in memory and return its undo token."""
    token = uuid.uuid4().hex
    _DELETED_CARDS[token] = saved
    while len(_DELETED_CARDS) > _DELETED_CARDS_LIMIT:
        _DELETED_CARDS.popitem(last=False)
    return token


def delete_card(db: HeronDB, card_id: str) -> str:
    """Delete a card everywhere it is listed; the cards in its branches stay.

    Returns a token with which ``restore_card`` brings the card back, its places,
    mappings and review schedule included, for as long as the app keeps running.
    """
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        saved = delete_card_conn(conn, card_id, db=db)
    return register_deleted_card(saved)


def _insert_row(conn: sqlite3.Connection, table: str, row: dict[str, Any], verb: str = "INSERT") -> None:
    conn.execute(
        f"{verb} INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' for _ in row)})",
        tuple(row.values()),
    )


def restore_card(db: HeronDB, undo_token: str) -> str:
    """Bring a deleted card back as it was, or not at all.

    A branch or a listed card that has been deleted since is left out, because
    there is nothing to put the card back into.
    """
    saved = _DELETED_CARDS.get(undo_token)
    if saved is None:
        raise NotFoundError("Nothing left to undo for this card")
    rows = saved["rows"]
    card_id = str(rows["kg_cards"][0]["id"])
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for name in rows["kg_card_names"]:
            if _find_id(conn, name["name"]) is not None:
                raise RestoreBlockedError(f"name_taken:{name['name']}")
        for table in ("kg_cards", "kg_card_names", "kg_branches", "kg_card_versions", "kg_workspace_cards"):
            for row in rows.get(table, []):
                _insert_row(conn, table, row)
        children = []
        for item in rows["kg_branch_items"]:
            branch = conn.execute(
                "SELECT card_id, kind FROM kg_branches WHERE id = ?", (item["branch_id"],)
            ).fetchone()
            listed = conn.execute(
                "SELECT 1 FROM kg_cards WHERE id = ?", (item["card_id"],)
            ).fetchone()
            if branch is None or listed is None:
                continue
            place = (item["branch_id"], item["sort_order"])
            if conn.execute(
                "SELECT 1 FROM kg_branch_items WHERE branch_id = ? AND sort_order = ?", place
            ).fetchone():
                conn.execute(
                    "UPDATE kg_branch_items SET sort_order = sort_order + 1"
                    " WHERE branch_id = ? AND sort_order >= ?",
                    place,
                )
            _insert_row(conn, "kg_branch_items", item, "INSERT OR IGNORE")
            if branch["kind"] == "child":
                children.append((item["card_id"], branch["card_id"]))
        if any(_is_above(conn, child, owner) for child, owner in children):
            raise RestoreBlockedError("rearranged")
        for row in rows["kg_positions"]:
            _insert_row(conn, "kg_positions", row, "INSERT OR IGNORE")
        review.restore(db, saved["review"], conn=conn)
        mapping_store.restore_rows(conn, saved["mappings"])
    _DELETED_CARDS.pop(undo_token, None)
    return card_id


def _delete_rows(conn: sqlite3.Connection, card_id: str) -> None:
    conn.execute(
        "DELETE FROM kg_branch_items WHERE card_id = ? OR branch_id IN"
        " (SELECT id FROM kg_branches WHERE card_id = ?)",
        (card_id, card_id),
    )
    conn.execute("DELETE FROM kg_branches WHERE card_id = ?", (card_id,))
    conn.execute("DELETE FROM kg_card_names WHERE card_id = ?", (card_id,))
    conn.execute("DELETE FROM kg_card_versions WHERE card_id = ?", (card_id,))
    conn.execute("DELETE FROM kg_workspace_cards WHERE card_id = ?", (card_id,))
    conn.execute("DELETE FROM kg_cards WHERE id = ?", (card_id,))
    _forget_positions(conn, card_id)


def delete_cards_by_origin(db: HeronDB, origin: str) -> int:
    """Delete the cards of one origin, their names, branches and mappings."""
    if not origin:
        raise ValueError("origin is required")
    with db.connect() as conn:
        ids = [
            str(r["id"]) for r in conn.execute("SELECT id FROM kg_cards WHERE origin = ?", (origin,))
        ]
        for card_id in ids:
            _delete_rows(conn, card_id)
        review.remove(db, REVIEW_ID, ids, conn=conn)
        if ids:
            mapping_store.delete_by_target(db, "kg_entry", target_ids=ids, conn=conn)
    return len(ids)


def apply_batch_changes(
    db: HeronDB,
    operations: list[dict[str, Any]],
    *,
    default_workspace_id: str | None = None,
    verify_basis: Callable[[sqlite3.Connection], None] | None = None,
) -> dict[str, Any]:
    """Execute a sequence of graph mutations in one SQLite ``BEGIN IMMEDIATE`` transaction.

    All writes go through ``*_conn`` helpers so nothing opens a second connection inside
    the transaction. Undo tokens for deleted cards are registered only after commit.
    """
    if not operations:
        raise ValueError("operations must be a non-empty list")

    from . import workspaces

    workspaces.ensure_default_workspace_materialized(db)

    temp_cards: dict[str, str] = {}
    temp_branches: dict[str, str] = {}
    results: list[dict[str, Any]] = []
    pending_deletes: list[tuple[int, str, str, dict[str, Any]]] = []

    def _res_card(raw: Any) -> str:
        val = str(raw or "").strip()
        if not val:
            raise ValueError("Card id is required")
        return temp_cards.get(val, val)

    def _res_branch(raw: Any) -> str:
        val = str(raw or "").strip()
        if not val:
            raise ValueError("Branch id is required")
        return temp_branches.get(val, val)

    def _require_workspace(conn: sqlite3.Connection, ws_id: str) -> str:
        row = conn.execute("SELECT id FROM kg_workspaces WHERE id = ?", (ws_id,)).fetchone()
        if row is None:
            raise LookupError(f"Workspace {ws_id} not found")
        return str(row["id"])

    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if verify_basis is not None:
            verify_basis(conn)

        default_ws = default_workspace_id
        if not default_ws:
            ws_row = conn.execute(
                "SELECT id FROM kg_workspaces ORDER BY is_default DESC, sort_order, created_at LIMIT 1"
            ).fetchone()
            default_ws = str(ws_row["id"]) if ws_row else workspaces.DEFAULT_WORKSPACE_ID

        for idx, op in enumerate(operations):
            kind = str(op.get("op") or "").strip()
            if kind == "create_card":
                target_ws = _require_workspace(conn, str(op.get("workspace_id") or default_ws).strip())
                aliases = [str(a) for a in (op.get("aliases") or []) if str(a).strip()]
                cid = create_card_conn(
                    conn,
                    str(op.get("title") or ""),
                    workspace_id=target_ws,
                    body="",
                    aliases=aliases,
                )
                body_md = str(op.get("body_md") or op.get("body") or "")
                if body_md.strip():
                    write_text_conn(
                        conn,
                        cid,
                        body_md,
                        op.get("sources") if isinstance(op.get("sources"), dict) else {"items": [], "hand": []},
                        before={},
                        kind=str(op.get("version_kind") or "written"),
                    )
                temp_id = str(op.get("temp_id") or "").strip()
                if temp_id:
                    if temp_id in temp_cards:
                        raise ValueError(f"Duplicate temp_id '{temp_id}'")
                    temp_cards[temp_id] = cid
                results.append({"op": kind, "card_id": cid, "workspace_id": target_ws})
            elif kind == "update_card_meta":
                cid = _res_card(op.get("card_id"))
                aliases = [str(a) for a in (op.get("aliases") or [])]
                rename_card_conn(conn, cid, str(op.get("title") or ""), aliases)
                results.append({"op": kind, "card_id": cid})
            elif kind == "write_card_body":
                cid = _res_card(op.get("card_id"))
                body_md = str(op.get("body_md") or "")
                sources = op.get("sources") if isinstance(op.get("sources"), dict) else {"items": [], "hand": []}
                before = op.get("before") if isinstance(op.get("before"), dict) else {}
                version_kind = str(op.get("version_kind") or "written")
                write_text_conn(conn, cid, body_md, sources, before=before, kind=version_kind)
                results.append({"op": kind, "card_id": cid})
            elif kind == "create_branch":
                owner_id = _res_card(op.get("card_id") or op.get("owner_id"))
                b_kind = str(op.get("kind") or "child")
                bid = create_branch_conn(conn, owner_id, str(op.get("title") or ""), b_kind)
                temp_id = str(op.get("temp_id") or "").strip()
                if temp_id:
                    if temp_id in temp_branches:
                        raise ValueError(f"Duplicate temp_id '{temp_id}'")
                    temp_branches[temp_id] = bid
                results.append({"op": kind, "card_id": owner_id, "branch_id": bid})
            elif kind == "update_branch":
                bid = _res_branch(op.get("branch_id"))
                update_branch_conn(
                    conn,
                    bid,
                    title=op.get("title") if "title" in op and op.get("title") is not None else None,
                    kind=str(op["kind"]) if "kind" in op and op.get("kind") is not None else None,
                )
                results.append({"op": kind, "branch_id": bid})
            elif kind == "reorder_branches":
                owner_id = _res_card(op.get("card_id") or op.get("owner_id"))
                resolved_ids = [_res_branch(bid) for bid in (op.get("branch_ids") or [])]
                reorder_branches_conn(conn, owner_id, resolved_ids)
                results.append({"op": kind, "card_id": owner_id, "branch_ids": resolved_ids})
            elif kind == "delete_branch":
                bid = _res_branch(op.get("branch_id"))
                delete_branch_conn(conn, bid)
                results.append({"op": kind, "branch_id": bid})
            elif kind == "place_card":
                owner_id = _res_card(op.get("owner_id"))
                raw_cid = str(op.get("card_id") or "").strip()
                cid = _res_card(raw_cid) if raw_cid else ""
                raw_bid = str(op.get("branch_id") or "").strip()
                bid = _res_branch(raw_bid) if raw_bid else ""
                raw_from = str(op.get("from_branch_id") or "").strip()
                from_bid = _res_branch(raw_from) if raw_from else ""
                ws_opt = str(op.get("workspace_id") or "").strip() or None
                if ws_opt is not None:
                    ws_opt = _require_workspace(conn, ws_opt)
                placed_id = place_card_conn(
                    conn,
                    owner_id,
                    card_id=cid,
                    title=str(op.get("title") or ""),
                    branch_id=bid,
                    branch_title=str(op.get("branch_title") or ""),
                    kind=str(op.get("kind") or "child"),
                    from_branch_id=from_bid,
                    workspace_id=ws_opt,
                )
                results.append({"op": kind, "owner_id": owner_id, "card_id": placed_id})
            elif kind == "remove_from_branch":
                bid = _res_branch(op.get("branch_id"))
                cid = _res_card(op.get("card_id"))
                remove_from_branch_conn(conn, bid, cid)
                results.append({"op": kind, "branch_id": bid, "card_id": cid})
            elif kind == "move_card_workspace":
                cid = _res_card(op.get("card_id"))
                target_ws = _require_workspace(conn, str(op.get("target_workspace_id") or "").strip())
                workspaces.move_card_conn(conn, cid, target_ws)
                results.append({"op": kind, "card_id": cid, "workspace_id": target_ws})
            elif kind == "merge_cards":
                source_id = _res_card(op.get("source_id"))
                target_id = _res_card(op.get("target_id"))
                keep_sources = op.get("keep_sources")
                if isinstance(keep_sources, dict):
                    for mid in (source_id, target_id):
                        kept = keep_sources.get(mid)
                        if not isinstance(kept, dict):
                            continue
                        row = _get_row(conn, "kg_cards", mid)
                        cur_body = str(row["body_md"])
                        latest = _latest(conn, mid)
                        if cur_body.strip() and (latest is None or latest["body"] != cur_body):
                            write_text_conn(conn, mid, cur_body, kept, before=kept)
                merge_summary = merge_cards_conn(conn, source_id, target_id, db=db)
                results.append(
                    {"op": kind, "source_id": source_id, "target_id": target_id, **merge_summary}
                )
            elif kind == "transfer_materials":
                from_id = _res_card(op.get("from_card_id"))
                to_id = _res_card(op.get("to_card_id"))
                if from_id == to_id:
                    raise ValueError("Cannot transfer materials from a card to itself")
                _get_row(conn, "kg_cards", from_id)
                _get_row(conn, "kg_cards", to_id)
                keep_keys = [str(k) for k in (op.get("keep_keys_on_source") or []) if str(k).strip()]
                target_keys = [str(k) for k in (op.get("target_keys") or []) if str(k).strip()]
                dist_stats = mapping_store.distribute_mappings_conn(
                    conn,
                    target_type="kg_entry",
                    from_target_id=from_id,
                    keep_keys_on_source=keep_keys,
                    assignments={to_id: target_keys} if target_keys else {},
                )
                has_body_move = bool(op.get("has_body_move"))
                if has_body_move:
                    from_body = str(op.get("from_body_md") or "")
                    from_sources = op.get("from_sources") if isinstance(op.get("from_sources"), dict) else {"items": [], "hand": []}
                    from_before = op.get("from_before") if isinstance(op.get("from_before"), dict) else {}
                    to_body = str(op.get("to_body_md") or "")
                    to_sources = op.get("to_sources") if isinstance(op.get("to_sources"), dict) else {"items": [], "hand": []}
                    to_before = op.get("to_before") if isinstance(op.get("to_before"), dict) else {}
                    write_text_conn(conn, from_id, from_body, from_sources, before=from_before, kind="transfer")
                    write_text_conn(conn, to_id, to_body, to_sources, before=to_before, kind="transfer")
                results.append(
                    {
                        "op": kind,
                        "from_card_id": from_id,
                        "to_card_id": to_id,
                        "transferred_count": dist_stats["migrated"],
                        "copied_count": dist_stats["copied"],
                        "deduplicated_count": dist_stats["deduplicated"],
                        "has_body_move": has_body_move,
                    }
                )
            elif kind == "delete_card":
                cid = _res_card(op.get("card_id"))
                title = str(_get_row(conn, "kg_cards", cid)["title"])
                saved = delete_card_conn(conn, cid, db=db)
                res_entry: dict[str, Any] = {"op": kind, "card_id": cid, "title": title}
                pending_deletes.append((len(results), cid, title, saved))
                results.append(res_entry)
            else:
                raise ValueError(f"Unsupported batch operation at index {idx}: '{kind}'")

    deleted_cards: list[dict[str, str]] = []
    for result_idx, cid, title, saved in pending_deletes:
        token = register_deleted_card(saved)
        results[result_idx]["undo_token"] = token
        deleted_cards.append({"card_id": cid, "title": title, "undo_token": token})

    return {
        "ok": True,
        "applied_count": len(results),
        "created_cards": temp_cards,
        "created_branches": temp_branches,
        "deleted_cards": deleted_cards,
        "results": results,
    }
