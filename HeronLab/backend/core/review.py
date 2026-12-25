"""Spaced repetition shared by modules (ADR-013, ``frameworks/review.md``).

A schedule belongs to ``(module_id, item_id)``. This file knows no module: how an
item is listed comes from the module's ``ReviewSource``, and what it looks like is
drawn by the module's own page. Functions that change data take an optional
connection, so that a module can commit them together with its own change.
"""
from __future__ import annotations

import hashlib
import json
import logging
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, timezone, tzinfo
from typing import TYPE_CHECKING, Any, Iterable, Iterator

from .db import utc_now
from .module_registry import ReviewItem, ReviewSource, list_modules
from .review_fsrs import FsrsCardState, _retrievability, format_utc_iso, fsrs5_next, parse_utc_iso

if TYPE_CHECKING:
    from .db import HeronDB

logger = logging.getLogger(__name__)

# 1 forgot, 2 unsure, 3 remembered.
RATINGS = (1, 2, 3)
FORECAST_DAYS = 7
# What a rating changes, and undoing it puts back. ``status`` is not among them.
_SCHEDULE_FIELDS = (
    "state", "stability", "difficulty", "reps", "lapses", "last_review_at", "due_at",
)
_AGAIN_STATES = ("learning", "relearning")
_CHUNK = 500

Key = tuple[str, str]


class ReviewError(ValueError):
    """The request cannot be applied to this schedule."""


class ReviewNotFoundError(ReviewError):
    pass


class ReviewConflictError(ReviewError):
    """The schedule changed since it was shown, for example by a second click."""


@dataclass(frozen=True)
class ReviewOptions:
    new_per_day: int = 10
    review_per_day: int = 60
    day_start_hour: int = 4
    retention: float = 0.9
    maximum_interval: int = 180
    # Shuffle across groups; otherwise one group after another.
    mix: bool = True
    disabled: frozenset[str] = field(default_factory=frozenset)


@dataclass
class Entry:
    module_id: str
    item_id: str
    item: ReviewItem
    row: dict[str, Any]

    @property
    def key(self) -> Key:
        return (self.module_id, self.item_id)


@dataclass
class Plan:
    """Everything due today, after the daily limits."""

    queue: list[Entry]
    # Rated today and not coming back today.
    done: list[Entry]
    old_done: int
    new_done: int
    forecast: list[tuple[str, int]]
    day_start: datetime


# ---- Days ----
def day_bounds(
    now: datetime, start_hour: int, *, tz: tzinfo | None = None, offset: int = 0
) -> tuple[datetime, datetime]:
    """UTC bounds of the local day holding ``now``, ``offset`` days later.

    A day begins at ``start_hour`` on the clock of ``tz``, or of this computer.
    """
    local = now.astimezone(tz).replace(tzinfo=None)
    day = (local - timedelta(hours=start_hour)).date() + timedelta(days=offset)

    def utc(date_: Any) -> datetime:
        wall = datetime.combine(date_, time(hour=start_hour))
        # A naive time is read on the computer's own clock, summer time included.
        return (wall if tz is None else wall.replace(tzinfo=tz)).astimezone(timezone.utc)

    return utc(day), utc(day + timedelta(days=1))


# ---- Membership ----
@contextmanager
def _use(db: "HeronDB", conn: sqlite3.Connection | None) -> Iterator[sqlite3.Connection]:
    if conn is not None:
        yield conn
        return
    with db.connect() as own:
        yield own


def _chunks(values: Iterable[str]) -> Iterator[list[str]]:
    unique = list(dict.fromkeys(str(v) for v in values if str(v)))
    for start in range(0, len(unique), _CHUNK):
        yield unique[start : start + _CHUNK]


def _marks(values: list[str]) -> str:
    return ", ".join("?" for _ in values)


def statuses(
    db: "HeronDB",
    module_id: str,
    item_ids: Iterable[str] | None = None,
    *,
    conn: sqlite3.Connection | None = None,
) -> dict[str, dict[str, Any]]:
    """Schedule rows by item id, of the named items or of the whole module."""
    with _use(db, conn) as c:
        if item_ids is None:
            rows = c.execute(
                "SELECT * FROM review_schedule WHERE module_id = ?", (module_id,)
            ).fetchall()
        else:
            rows = []
            for chunk in _chunks(item_ids):
                rows += c.execute(
                    f"SELECT * FROM review_schedule WHERE module_id = ? AND item_id IN ({_marks(chunk)})",
                    (module_id, *chunk),
                ).fetchall()
    return {str(r["item_id"]): dict(r) for r in rows}


def add(
    db: "HeronDB",
    module_id: str,
    item_ids: Iterable[str],
    *,
    conn: sqlite3.Connection | None = None,
) -> dict[str, int]:
    """Put items up for review. Known ones keep their schedule; paused ones resume."""
    counts = {"added": 0, "resumed": 0, "existing": 0}
    now = utc_now()
    with _use(db, conn) as c:
        ids = [i for chunk in _chunks(item_ids) for i in chunk]
        known = statuses(db, module_id, ids, conn=c)
        for item_id in ids:
            row = known.get(item_id)
            if row is None:
                c.execute(
                    "INSERT INTO review_schedule (module_id, item_id, created_at, updated_at)"
                    " VALUES (?, ?, ?, ?)",
                    (module_id, item_id, now, now),
                )
                counts["added"] += 1
            elif row["status"] == "paused":
                _set_status(c, module_id, item_id, "active")
                counts["resumed"] += 1
            else:
                counts["existing"] += 1
    return counts


def _set_status(conn: sqlite3.Connection, module_id: str, item_id: str, status: str) -> None:
    conn.execute(
        "UPDATE review_schedule SET status = ?, updated_at = ? WHERE module_id = ? AND item_id = ?",
        (status, utc_now(), module_id, item_id),
    )


def _switch(
    db: "HeronDB",
    module_id: str,
    item_ids: Iterable[str],
    status: str,
    conn: sqlite3.Connection | None,
) -> list[str]:
    with _use(db, conn) as c:
        changed = [
            item_id
            for item_id, row in statuses(db, module_id, item_ids, conn=c).items()
            if row["status"] != status
        ]
        for item_id in changed:
            _set_status(c, module_id, item_id, status)
    return changed


def pause(
    db: "HeronDB",
    module_id: str,
    item_ids: Iterable[str],
    *,
    conn: sqlite3.Connection | None = None,
) -> list[str]:
    """Stop showing items, keeping their history. Returns the ids that changed."""
    return _switch(db, module_id, item_ids, "paused", conn)


def resume(
    db: "HeronDB",
    module_id: str,
    item_ids: Iterable[str],
    *,
    conn: sqlite3.Connection | None = None,
) -> list[str]:
    return _switch(db, module_id, item_ids, "active", conn)


def set_due(
    db: "HeronDB",
    module_id: str,
    due: dict[str, str | None],
    *,
    conn: sqlite3.Connection | None = None,
) -> None:
    """Move items to other due times (UTC, ISO), keeping the rest of their schedule."""
    with _use(db, conn) as c:
        for item_id, due_at in due.items():
            c.execute(
                "UPDATE review_schedule SET due_at = ?, updated_at = ?"
                " WHERE module_id = ? AND item_id = ?",
                (due_at, utc_now(), module_id, item_id),
            )


def remove(
    db: "HeronDB",
    module_id: str,
    item_ids: Iterable[str],
    *,
    conn: sqlite3.Connection | None = None,
) -> None:
    """Forget items for good, for when the items themselves are deleted."""
    with _use(db, conn) as c:
        for chunk in _chunks(item_ids):
            for table in ("review_schedule", "review_log"):
                c.execute(
                    f"DELETE FROM {table} WHERE module_id = ? AND item_id IN ({_marks(chunk)})",
                    (module_id, *chunk),
                )


def snapshot(
    db: "HeronDB",
    module_id: str,
    item_ids: Iterable[str],
    *,
    conn: sqlite3.Connection | None = None,
) -> dict[str, list[dict[str, Any]]]:
    """The schedules and ratings of items, as JSON-safe rows for ``restore``."""
    out: dict[str, list[dict[str, Any]]] = {"schedule": [], "log": []}
    with _use(db, conn) as c:
        for chunk in _chunks(item_ids):
            for name, table in (("schedule", "review_schedule"), ("log", "review_log")):
                out[name] += [
                    dict(r)
                    for r in c.execute(
                        f"SELECT * FROM {table} WHERE module_id = ? AND item_id IN ({_marks(chunk)})",
                        (module_id, *chunk),
                    )
                ]
    return out


def restore(
    db: "HeronDB",
    saved: dict[str, Any],
    *,
    conn: sqlite3.Connection | None = None,
    id_map: dict[str, str] | None = None,
) -> None:
    """Put back what ``snapshot`` returned, under new item ids where ``id_map`` has them."""
    with _use(db, conn) as c:
        for name, table in (("schedule", "review_schedule"), ("log", "review_log")):
            known = [r["name"] for r in c.execute(f"PRAGMA table_info({table})")]
            for raw in saved.get(name) or []:
                row = {k: v for k, v in raw.items() if k in known}
                if table == "review_log":
                    row.pop("id", None)
                row["item_id"] = (id_map or {}).get(row["item_id"], row["item_id"])
                c.execute(
                    f"INSERT OR REPLACE INTO {table} ({', '.join(row)}) VALUES ({_marks(list(row))})",
                    tuple(row.values()),
                )


def transfer(
    db: "HeronDB",
    module_id: str,
    from_id: str,
    to_id: str,
    *,
    conn: sqlite3.Connection | None = None,
) -> None:
    """Hand an item's schedule to another, which keeps its own if it has one."""
    if from_id == to_id:
        return
    with _use(db, conn) as c:
        if statuses(db, module_id, [to_id], conn=c):
            remove(db, module_id, [from_id], conn=c)
            return
        for table in ("review_schedule", "review_log"):
            c.execute(
                f"UPDATE {table} SET item_id = ? WHERE module_id = ? AND item_id = ?",
                (to_id, module_id, from_id),
            )


# ---- Rating ----
def _state(row: dict[str, Any]) -> FsrsCardState:
    return FsrsCardState(
        state=row["state"],
        stability=float(row["stability"]),
        difficulty=float(row["difficulty"]),
        reps=int(row["reps"]),
        lapses=int(row["lapses"]),
        last_review_at=row["last_review_at"],
        due_at=row["due_at"],
    )


def preview(row: dict[str, Any], options: ReviewOptions, *, now: datetime | None = None) -> dict[str, int]:
    """Seconds until each rating would show the item again."""
    now = now or datetime.now(timezone.utc)
    out: dict[str, int] = {}
    for rating in RATINGS:
        result = fsrs5_next(
            _state(row), rating, now=now,
            desired_retention=options.retention, maximum_interval=options.maximum_interval,
        )
        out[str(rating)] = round((parse_utc_iso(result.due_at) - now).total_seconds())
    return out


def rate(
    db: "HeronDB",
    module_id: str,
    item_id: str,
    rating: int,
    options: ReviewOptions,
    *,
    reps: int | None = None,
    batch: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    """Rate an item. ``reps`` is what the page showed; a different value is refused.

    Ratings given one ``batch`` name were made by one press and are taken back together.
    """
    if rating not in RATINGS:
        raise ReviewError(f"Rating must be 1, 2 or 3, got {rating!r}")
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    with db.connect() as conn:
        # Taken before reading, so that two requests cannot rate the same state.
        conn.execute("BEGIN IMMEDIATE")
        row = statuses(db, module_id, [item_id], conn=conn).get(item_id)
        if row is None:
            raise ReviewNotFoundError("This item is not up for review")
        if row["status"] != "active":
            raise ReviewError("This item is paused")
        if reps is not None and int(row["reps"]) != reps:
            raise ReviewConflictError("This item was already rated")
        result = fsrs5_next(
            _state(row), rating, now=now,
            desired_retention=options.retention, maximum_interval=options.maximum_interval,
        )
        conn.execute(
            "INSERT INTO review_log (module_id, item_id, rating, was_new, reviewed_at, previous_json)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                module_id, item_id, rating, int(row["reps"] == 0), format_utc_iso(now),
                json.dumps(
                    {name: row[name] for name in _SCHEDULE_FIELDS}
                    | ({"batch": batch} if batch else {})
                ),
            ),
        )
        conn.execute(
            f"UPDATE review_schedule SET {', '.join(f'{n} = ?' for n in _SCHEDULE_FIELDS)},"
            " updated_at = ? WHERE module_id = ? AND item_id = ?",
            (*(getattr(result, n) for n in _SCHEDULE_FIELDS), utc_now(), module_id, item_id),
        )
        return statuses(db, module_id, [item_id], conn=conn)[item_id]


def undo_last(
    db: "HeronDB",
    module_ids: Iterable[str],
    options: ReviewOptions,
    *,
    group_id: str | None = None,
    offered: dict[str, ReviewSource] | None = None,
    now: datetime | None = None,
    tz: tzinfo | None = None,
) -> list[Key]:
    """Take back today's latest rating among these modules, latest first.

    A rating made in a batch brings the rest of its batch with it. Empty when there is
    nothing to take back.

    With ``group_id`` only ratings of items in that group count; ``offered`` says
    who can tell an item's group, and defaults to the modules' own sources.
    """
    ids = list(module_ids)
    if not ids:
        return []
    start, _ = day_bounds(now or datetime.now(timezone.utc), options.day_start_hour, tz=tz)
    query = (
        f"SELECT * FROM review_log WHERE module_id IN ({_marks(ids)}) AND reviewed_at >= ?"
        " ORDER BY reviewed_at DESC, id DESC"
    )
    args = (*ids, format_utc_iso(start))
    allowed: set[Key] | None = None
    if group_id is not None:
        with db.connect() as conn:
            rated = [(r["module_id"], r["item_id"]) for r in conn.execute(query, args)]
        items = describe(db, offered if offered is not None else sources(ids), rated)
        allowed = {key for key, item in items.items() if item.group_id == group_id}
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        rows = [
            row
            for row in conn.execute(query, args)
            if allowed is None or (row["module_id"], row["item_id"]) in allowed
        ]
        if not rows:
            return []
        batch = json.loads(rows[0]["previous_json"]).get("batch")
        if batch:
            rows = [r for r in rows if json.loads(r["previous_json"]).get("batch") == batch]
        else:
            rows = rows[:1]
        # Latest first, so that the earliest state of an item is the one that stays.
        for row in rows:
            previous = json.loads(row["previous_json"])
            conn.execute(
                f"UPDATE review_schedule SET {', '.join(f'{n} = ?' for n in _SCHEDULE_FIELDS)},"
                " updated_at = ? WHERE module_id = ? AND item_id = ?",
                (*(previous[n] for n in _SCHEDULE_FIELDS), utc_now(), row["module_id"], row["item_id"]),
            )
            conn.execute("DELETE FROM review_log WHERE id = ?", (row["id"],))
    return [(str(r["module_id"]), str(r["item_id"])) for r in rows]


# ---- The day's queue ----
def sources(module_ids: Iterable[str] | None = None) -> dict[str, ReviewSource]:
    """What the modules in this build offer, limited to ``module_ids`` when given."""
    wanted = None if module_ids is None else set(module_ids)
    return {
        m.id: m.review
        for m in list_modules()
        if m.review is not None and (wanted is None or m.id in wanted)
    }


def describe(
    db: "HeronDB", offered: dict[str, ReviewSource], keys: Iterable[Key]
) -> dict[Key, ReviewItem]:
    wanted: dict[str, list[str]] = {}
    for module_id, item_id in dict.fromkeys(keys):
        if module_id in offered:
            wanted.setdefault(module_id, []).append(item_id)
    found: dict[Key, ReviewItem] = {}
    for module_id, item_ids in wanted.items():
        try:
            items = offered[module_id].describe(db, item_ids)
        except Exception:
            # One failing module must not stop the others from being reviewed.
            logger.exception("Review items of module %s could not be read", module_id)
            continue
        found.update({(module_id, item_id): item for item_id, item in items.items()})
    return found


def plan(
    db: "HeronDB",
    offered: dict[str, ReviewSource],
    options: ReviewOptions,
    *,
    now: datetime | None = None,
    tz: tzinfo | None = None,
) -> Plan:
    """Today's queue over every offered module that is not switched off in the options."""
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    offered = {k: v for k, v in offered.items() if k not in options.disabled}
    start, end = day_bounds(now, options.day_start_hour, tz=tz)
    with db.connect() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM review_schedule ORDER BY rowid")]
        log = conn.execute(
            "SELECT module_id, item_id, was_new FROM review_log WHERE reviewed_at >= ?",
            (format_utc_iso(start),),
        ).fetchall()

    # The daily limits count everything rated today, whatever is shown now.
    new_keys = {(r["module_id"], r["item_id"]) for r in log if r["was_new"]}
    old_keys = {(r["module_id"], r["item_id"]) for r in log} - new_keys

    by_key = {(r["module_id"], r["item_id"]): r for r in rows}
    active = {k: r for k, r in by_key.items() if r["status"] == "active"}
    items = describe(db, offered, [*active, *new_keys, *old_keys])

    def entry(key: Key) -> Entry:
        return Entry(key[0], key[1], items[key], by_key.get(key, {}))

    again: list[Entry] = []
    old: list[Entry] = []
    new: list[Entry] = []
    later: list[datetime] = []
    for key, row in active.items():
        if key not in items:
            continue
        due = parse_utc_iso(row["due_at"])
        today = bool(row["last_review_at"]) and parse_utc_iso(row["last_review_at"]) >= start
        if row["reps"] == 0 or due is None:
            new.append(entry(key))
        elif due >= end:
            later.append(due)
        elif row["state"] in _AGAIN_STATES and today:
            again.append(entry(key))
        # Rated today and already due again: moved there by hand.
        elif not today or due <= now:
            old.append(entry(key))

    def retrievability(e: Entry) -> float:
        elapsed = (now - parse_utc_iso(e.row["last_review_at"])).total_seconds() / 86400.0
        return _retrievability(elapsed, float(e.row["stability"]))

    # Over the limit, the ones closest to being forgotten come first.
    old.sort(key=retrievability)
    old_room = max(0, options.review_per_day - len(old_keys))
    old_shown, old_waiting = old[:old_room], len(old[old_room:])
    new_room = max(0, options.new_per_day - len(new_keys))
    new_shown, new_waiting = new[:new_room], len(new[new_room:])

    main = old_shown + new_shown
    order = {r_key: n for n, r_key in enumerate(by_key)}
    if options.mix:
        # Stable within a day, so that leaving and coming back keeps the order.
        seed = start.isoformat()
        main.sort(key=lambda e: hashlib.sha1(f"{seed}|{e.module_id}|{e.item_id}".encode()).digest())
    else:
        modules = list(offered)
        main.sort(key=lambda e: (
            modules.index(e.module_id), e.item.group_title.casefold(), e.item.group_id, order[e.key],
        ))
    again.sort(key=lambda e: e.row["due_at"])
    due_again = [e for e in again if parse_utc_iso(e.row["due_at"]) <= now]
    queue = due_again + main + [e for e in again if e not in due_again]

    queued = {e.key for e in queue}
    done = [entry(k) for k in [*new_keys, *old_keys] if k in items and k not in queued]

    forecast = [(start.astimezone(tz).date().isoformat(), len(queue))]
    carried, fresh = old_waiting, new_waiting
    for offset in range(1, FORECAST_DAYS):
        day_start, day_end = day_bounds(now, options.day_start_hour, tz=tz, offset=offset)
        carried += sum(1 for due in later if day_start <= due < day_end)
        shown_old = min(carried, options.review_per_day)
        shown_new = min(fresh, options.new_per_day)
        carried -= shown_old
        fresh -= shown_new
        forecast.append((day_start.astimezone(tz).date().isoformat(), shown_old + shown_new))

    return Plan(
        queue=queue, done=done, old_done=len(old_keys), new_done=len(new_keys),
        forecast=forecast, day_start=start,
    )
