"""Notes kept in memory, offered as material: a second source beside the textbooks."""
from __future__ import annotations

from typing import Any

from backend.core import text_check
from backend.core.jobs import JobRecord, job_manager
from backend.core.materials import Container, MaterialItem, MaterialSource, Unit

NOTE = {"id": "note-1", "title": "Lab notes"}
UNITS = {"day1": "Day 1", "day2": "Day 2"}
TEXTS = {"day1": ["Ammonia smells at 5 ppm.", "It boi1s at -33 C."], "day2": ["Phosphine is toxic."]}

prepared: set[str] = set()
doubts: list[dict[str, Any]] = []


def reset() -> None:
    prepared.clear()
    doubts[:] = [
        text_check.new_doubt("n1", "boi1s", "boils", reason="l 读成 1", places=[{"block": "note-1-day1-2", "at": 3}])
    ]


reset()


def _list_units(_db: Any, _container: str) -> list[Unit]:
    return [Unit(key="", label="July", children=[
        Unit(key=key, label=label, state="ready" if key in prepared else "not_prepared",
             item_count=len(TEXTS[key]) if key in prepared else 0)
        for key, label in UNITS.items()
    ])]


def _load_items(_db: Any, container: str, keys: list[str]) -> list[MaterialItem]:
    items = []
    for key in keys:
        for n, text in enumerate(TEXTS.get(key, []) if key in prepared else [], start=1):
            item_id = f"{container}-{key}-{n}"
            mine = [d for d in doubts if any(p["block"] == item_id for p in d["places"])]
            items.append(MaterialItem(
                id=item_id, container_id=container, container_title=NOTE["title"], unit_key=key,
                item_kind="fact", text=text_check.shown(item_id, text, mine)[0], version="v7",
                evidence={"note": NOTE["title"]}, doubts=mine,
            ))
    return items


def _prepare(_db: Any, container: str, keys: list[str]) -> dict[str, Any]:
    async def _run(_job: JobRecord) -> dict[str, Any]:
        prepared.update(keys)
        return {"units": len(keys)}

    return job_manager.submit("example_prepare", container, "Prepare notes", _run).to_dict()


def _decide(_db: Any, _container: str, _key: str, doubt_id: str, decision: str, custom: str) -> None:
    text_check.decide(doubts, doubt_id, decision, custom)


NOTES = MaterialSource(
    kind="text_item",
    mapping_source_type="example_note",
    match_level="direct",
    list_containers=lambda _db: [Container(id=NOTE["id"], title=NOTE["title"])],
    list_units=_list_units,
    load_items=_load_items,
    prepare=_prepare,
    decide_doubt=_decide,
)
