"""Settings, the home summary and the queue, on top of ``backend.core.review``."""
from __future__ import annotations

from collections import Counter
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from backend.core import review
from backend.core.module_registry import ModuleAttention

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
