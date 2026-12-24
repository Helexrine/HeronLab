"""Settings, the home summary and the queue, on top of ``backend.core.review``."""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field

from backend.core import review
from backend.core.module_registry import ModuleAttention
from backend.core.review_fsrs import format_utc_iso, parse_utc_iso

if TYPE_CHECKING:
    from backend.core.db import HeronDB

SETTINGS_ID = "review"


class Settings(BaseModel):
    new_per_day: int = Field(10, ge=0, le=999)
    review_per_day: int = Field(60, ge=0, le=9999)
    day_start_hour: int = Field(4, ge=0, le=23)
    retention_percent: int = Field(90, ge=70, le=99)
    maximum_interval: int = Field(180, ge=1, le=36500)
    reminder_enabled: bool = True
    mix: bool = True
    show_suggested_scoring: bool = True
    suggest_on_correct: Literal["good", "hard"] = "good"
    suggest_on_wrong: Literal["again", "hard"] = "again"
    disabled_sources: list[str] = []


def get_settings(db: "HeronDB") -> Settings:
    saved = db.get_tool_settings(SETTINGS_ID, {})
    values: dict[str, Any] = {}
    for name in Settings.model_fields:
        if name not in saved:
            continue
        try:
            Settings(**{name: saved[name]})
        except ValueError:
            continue  # a value from another version falls back to its default
        values[name] = saved[name]
    return Settings(**values)


def save_settings(db: "HeronDB", settings: Settings) -> Settings:
    db.save_tool_settings(SETTINGS_ID, settings.model_dump())
    return settings


def options(settings: Settings) -> review.ReviewOptions:
    return review.ReviewOptions(
        new_per_day=settings.new_per_day,
        review_per_day=settings.review_per_day,
        day_start_hour=settings.day_start_hour,
        retention=settings.retention_percent / 100,
        maximum_interval=settings.maximum_interval,
        mix=settings.mix,
        disabled=frozenset(settings.disabled_sources),
    )


def attention(db: "HeronDB") -> ModuleAttention:
    settings = get_settings(db)
    plan = review.plan(db, review.sources(), options(settings))
    parts = Counter(e.module_id for e in plan.queue)
    return ModuleAttention(
        count=len(plan.queue), remind=settings.reminder_enabled, parts=dict(parts)
    )


def overview(db: "HeronDB", module_ids: list[str]) -> dict[str, Any]:
    """Home page: what is due by group, today's progress and the days ahead."""
    settings = get_settings(db)
    offered = review.sources(module_ids)
    opts = options(settings)
    plan = review.plan(db, offered, opts)

    groups: dict[tuple[str, str], dict[str, Any]] = {}
    for entry in plan.queue:
        group = groups.setdefault(
            (entry.module_id, entry.item.group_id),
            {
                "module_id": entry.module_id,
                "group_id": entry.item.group_id,
                "title": entry.item.group_title,
                "mode": offered[entry.module_id].mode,
                "titles": [],
                "details": [],
                "due": 0,
                "new": 0,
            },
        )
        group["new" if entry.row["reps"] == 0 else "due"] += 1
        group["titles"].append(entry.item.title)
        if entry.item.detail and entry.item.detail not in group["details"]:
            group["details"].append(entry.item.detail)
    order = list(offered)
    rows = sorted(groups.values(), key=lambda g: (order.index(g["module_id"]), g["title"].casefold()))
    for row in rows:
        row["titles"] = sorted(row["titles"], key=str.casefold)[:4]
        row["details"] = row["details"][:4]

    # What each source has joined, switched off or not.
    enrolled = []
    for module_id, source in offered.items():
        active = [i for i, r in review.statuses(db, module_id).items() if r["status"] == "active"]
        items = review.describe(db, {module_id: source}, [(module_id, i) for i in active])
        enrolled.append(
            {
                "module_id": module_id,
                "mode": source.mode,
                "items": len(items),
                "groups": len({item.group_id for item in items.values()}),
                "enabled": module_id not in settings.disabled_sources,
            }
        )

    new_queued = sum(1 for e in plan.queue if e.row["reps"] == 0)
    return {
        "total": len(plan.queue),
        "groups": rows,
        "old": {"done": plan.old_done, "total": plan.old_done + len(plan.queue) - new_queued},
        "new": {
            "done": plan.new_done,
            "total": plan.new_done + new_queued,
            "limit": settings.new_per_day,
        },
        "forecast": [{"date": date, "count": count} for date, count in plan.forecast],
        "sources": enrolled,
    }


def queue(
    db: "HeronDB", module_ids: list[str], *, module_id: str = "", group_id: str | None = None
) -> dict[str, Any]:
    """Everything left for today, or one group of it, with what each rating would do."""
    opts = options(get_settings(db))
    offered = review.sources(module_ids)
    plan = review.plan(db, offered, opts)

    def wanted(entry: review.Entry) -> bool:
        if module_id and entry.module_id != module_id:
            return False
        return group_id is None or entry.item.group_id == group_id

    return {
        "items": [
            {
                "module_id": e.module_id,
                "item_id": e.item_id,
                "mode": offered[e.module_id].mode,
                "title": e.item.title,
                "group_id": e.item.group_id,
                "group_title": e.item.group_title,
                "detail": e.item.detail,
                "listable": e.item.listable,
                "tile": e.item.tile,
                "reps": e.row["reps"],
                "intervals": review.preview(e.row, opts),
            }
            for e in plan.queue
            if wanted(e)
        ],
        "done": sum(1 for e in plan.done if wanted(e)),
    }


# ---- The management page ----
def items(db: "HeronDB", module_ids: list[str]) -> list[dict[str, Any]]:
    """Every scheduled item of these modules, with its title, soonest due first."""
    offered = review.sources(module_ids)
    hour = get_settings(db).day_start_hour
    now = datetime.now(timezone.utc)
    today, _ = review.day_bounds(now, hour)
    rows = {
        (module_id, item_id): row
        for module_id in offered
        for item_id, row in review.statuses(db, module_id).items()
    }
    found = review.describe(db, offered, rows)

    out = []
    for key, item in found.items():
        row = rows[key]
        due = parse_utc_iso(row["due_at"]) if row["reps"] else None
        # Whole review days from today; below zero is overdue.
        due_in = None
        if due is not None:
            day, _ = review.day_bounds(due, hour)
            due_in = round((day - today).total_seconds() / 86400)
        out.append({
            "module_id": key[0],
            "item_id": key[1],
            "title": item.title,
            "group_id": item.group_id,
            "group_title": item.group_title,
            "status": row["status"],
            "due_at": row["due_at"] if due else None,
            "due_in": due_in,
            "reps": row["reps"],
            "lapses": row["lapses"],
        })
    out.sort(key=lambda i: (i["due_in"] is None, i["due_in"] or 0, i["group_title"].casefold()))
    return out


class Undo(BaseModel):
    """What puts a batch change back, as ``batch`` returned it."""

    action: Literal["pause", "resume", "remove", "due_today"]
    ids: dict[str, list[str]] = {}
    due: dict[str, dict[str, str | None]] = {}
    removed: dict[str, dict[str, list[dict[str, Any]]]] = {}


def batch(
    db: "HeronDB",
    action: Literal["pause", "resume", "remove", "due_today"],
    wanted: list[tuple[str, str]],
) -> dict[str, Any]:
    """Change the schedules of several items in one transaction. Items are not touched."""
    by_module: dict[str, list[str]] = {}
    for module_id, item_id in wanted:
        by_module.setdefault(module_id, []).append(item_id)
    undo = Undo(action=action)
    changed = 0
    now = format_utc_iso(datetime.now(timezone.utc))
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for module_id, item_ids in by_module.items():
            if action in ("pause", "resume"):
                switch = review.pause if action == "pause" else review.resume
                ids = switch(db, module_id, item_ids, conn=conn)
                undo.ids[module_id] = ids
            else:
                rows = review.statuses(db, module_id, item_ids, conn=conn)
                if action == "remove":
                    ids = list(rows)
                    undo.removed[module_id] = review.snapshot(db, module_id, ids, conn=conn)
                    review.remove(db, module_id, ids, conn=conn)
                else:
                    # A new item has no due time: the daily limit decides when it comes.
                    ids = [i for i, r in rows.items() if r["reps"]]
                    undo.due[module_id] = {i: rows[i]["due_at"] for i in ids}
                    review.set_due(db, module_id, dict.fromkeys(ids, now), conn=conn)
            changed += len(ids)
    return {"changed": changed, "undo": undo.model_dump()}


def undo_batch(db: "HeronDB", undo: Undo) -> None:
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for module_id, ids in undo.ids.items():
            back = review.resume if undo.action == "pause" else review.pause
            back(db, module_id, ids, conn=conn)
        for module_id, due in undo.due.items():
            review.set_due(db, module_id, due, conn=conn)
        for saved in undo.removed.values():
            review.restore(db, saved, conn=conn)
