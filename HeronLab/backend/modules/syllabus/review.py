"""Reviewing which point each piece of material belongs to.

The mapping table is the record: ``mapping_review.HomesInTable`` reads and
writes it. A review only needs to say which items and points it looks at, which
this module works out again each time, because both can change elsewhere.
"""
from __future__ import annotations

from typing import Any

from backend.core import mapping_review, mapping_store, materials
from backend.core.db import HeronDB
from backend.modules.syllabus import records, sources, store

Run = dict[str, Any]
Place = tuple[str, str, str]  # module, kind, container

TARGETS = mapping_review.HomesInTable(
    sources.TARGET_TYPE,
    ids=lambda run: {point: point for point in run["points"]},
    scope_id=lambda run: run["syllabus_id"],
).targets


def _points(db: HeronDB, syllabus_id: str, route_id: str) -> list[dict[str, Any]]:
    """The points of a route in the syllabus's order, each under its part and topic."""
    part_ids: list[str] | None = None
    if route_id:
        route = store.get_syllabus_route(db, route_id)
        if not route or route.get("syllabus_id") != syllabus_id:
            raise LookupError("Syllabus route not found")
        part_ids = list(route.get("part_ids") or [])
    parts = store.list_syllabus_parts(db, syllabus_id)
    several = len(parts) > 1
    names = {p["id"]: " · ".join(x for x in (p.get("part_code"), p.get("title")) if x) for p in parts}
    result = []
    for point in store.list_syllabus_library_points(db, syllabus_id, part_ids=part_ids):
        if not point.get("point_id"):
            continue
        topic = " ".join(x for x in (point.get("topic_code"), point.get("topic_title")) if x)
        part = names.get(point.get("part_id"), "") if several else ""
        code = str(point.get("code") or "")
        if several and code and point.get("part_code"):
            code = f"{point['part_code']}:{code}"
        result.append(
            {
                "id": str(point["point_id"]),
                "title": f"{code} {point.get('title') or ''}".strip(),
                "parent": "",
                "group": " / ".join(x for x in (part, topic) if x),
            }
        )
    return result


def _material(db: HeronDB, places: set[Place]) -> dict[Place, tuple[str, dict[str, materials.MaterialItem]]]:
    """The title and everything usable of each container that still exists."""
    result = {}
    for module, kind, container_id in places:
        source = materials.get_source(module, kind)
        if source is None:
            continue
        container = next((c for c in source.list_containers(db) if c.id == container_id), None)
        if container is None:
            continue
        items = source.load_items(db, container_id, sources.ready_keys(db, source, container_id))
        result[module, kind, container_id] = container.title, {item.id: item for item in items}
    return result


def _gone(row: dict[str, Any]) -> dict[str, Any]:
    """What a mapping still says about material that is not there any more."""
    evidence = row["evidence"]
    pages = evidence.get("pages") or []
    first = str(pages[0]) if pages else ""
    title = evidence.get("kp_title") or evidence.get("section_label") or evidence.get("chapter_title")
    return {
        "kind": "kp" if evidence.get("kp_id") else "chapter",
        "text": str(title or row["source_id"]),
        "page": int(first) if first.isdigit() else 0,
        "version": row["source_version"],
        "chapter_no": row["source_chapter_no"],
        "evidence": evidence,
    }


def _order(ref: dict[str, Any]) -> tuple[Any, ...]:
    number = str(ref.get("chapter_no") or "")
    return (ref["book"], ref["level"] != "refined", not number.isdigit(), int(number) if number.isdigit() else 0, number)


def _sync(db: HeronDB, run: Run) -> None:
    """Bring the run's points and items up to what exists now; numbers stay with their items."""
    syllabus_id = run["syllabus_id"]
    run["points"] = [p["id"] for p in _points(db, syllabus_id, run["route_id"])]
    points = set(run["points"])
    rows = [
        r for r in mapping_store.list_by_target(db, target_type=sources.TARGET_TYPE, target_scope_id=syllabus_id)
        if r["target_id"] in points
    ]
    chosen: dict[Place, set[str]] = {}
    for unit in run["units"]:
        chosen.setdefault((unit["module"], unit["kind"], unit["workspace_id"]), set()).add(unit["key"])
    accepted = sources.accepted()

    def holds(row: dict[str, Any]) -> list[tuple[str, materials.MaterialSource]]:
        return [
            (m, s) for m, s in accepted
            if s.mapping_source_type == row["source_type"] and s.match_level == row["match_level"]
        ]

    containers = {place[2] for place in chosen}
    places = set(chosen) | {
        (module, source.kind, row["source_workspace_id"])
        for row in rows
        if run["everything"] or row["source_workspace_id"] in containers
        for module, source in holds(row)
    }
    material = _material(db, places)
    found: dict[tuple[str, str], dict[str, Any]] = {}

    def add(place: Place, item: materials.MaterialItem, book: str) -> None:
        source = materials.require_source(place[0], place[1])
        found.setdefault(
            (source.mapping_source_type, item.id),
            {
                "module": place[0], "kind": place[1], "workspace_id": place[2], "key": item.unit_key,
                "item_id": item.id, "source_type": source.mapping_source_type, "book": book,
                "level": source.match_level, "chapter_no": item.chapter_no,
            },
        )

    for place, keys in chosen.items():
        if place in material:
            title, items = material[place]
            for item in items.values():
                if item.unit_key in keys:
                    add(place, item, title)
    for row in rows:
        ident = (row["source_type"], row["source_id"])
        if ident in found:
            continue
        container_id = row["source_workspace_id"]
        holders = holds(row)
        present = next(
            (
                (place, material[place])
                for module, source in holders
                if (place := (module, source.kind, container_id)) in material
                and row["source_id"] in material[place][1]
            ),
            None,
        )
        if present:
            # Items of units that were not chosen wait for a review that looks at them.
            if run["everything"]:
                place, (title, items) = present
                add(place, items[row["source_id"]], title)
            continue
        module, source = holders[0] if holders else ("", None)
        kind = source.kind if source else ""
        keys = chosen.get((module, kind, container_id))
        if not run["everything"] and (
            keys is None or (row["match_level"] == "refined" and row["source_chapter_no"] not in keys)
        ):
            continue
        book = str(row["evidence"].get("workspace_title") or container_id)
        found[ident] = {
            "module": module, "kind": kind, "workspace_id": container_id, "key": "",
            "item_id": row["source_id"], "source_type": row["source_type"], "book": book,
            "level": row["match_level"], "chapter_no": row["source_chapter_no"], "gone": _gone(row),
        }

    numbers = {(ref["source_type"], ref["item_id"]): ref["n"] for ref in run["items"]}
    top = max(numbers.values(), default=0)
    refs = []
    for ident, ref in sorted(found.items(), key=lambda pair: _order(pair[1])):
        number = numbers.get(ident)
        if number is None:
            top = number = top + 1
        refs.append({"n": number, **ref})
    run["items"] = refs
    books = {ref["workspace_id"]: ref["book"] for ref in refs}
    run["sections"] = [{"workspace_id": ws, "book": title} for ws, title in books.items()]


def _view(db: HeronDB, run: Run) -> dict[str, Any]:
    items = mapping_review.resolve_items(db, run)
    homes = TARGETS.homes.read(db, run)
    order = [ref["n"] for ref in run["items"]]
    return {
        "id": run["id"],
        "syllabus_id": run["syllabus_id"],
        "everything": run["everything"],
        "books": [s["book"] for s in run["sections"]],
        "targets": _points(db, run["syllabus_id"], run["route_id"]),
        "items": [items[n] for n in order if n in items],
        "assignments": {str(n): homes[str(n)] for n in order if n in items},
        "by_rule": mapping_review.count_by_rule(db, run, TARGETS, homes, items),
    }


def _refresh(db: HeronDB, syllabus_id: str, change: Any = None) -> Run:
    def update(run: Run) -> None:
        _sync(db, run)
        if change:
            change(run)

    return records.STORE.update(db, records.ensure(db, syllabus_id)["id"], update)


def open_review(
    db: HeronDB, syllabus_id: str, *, units: list[dict[str, str]], everything: bool, route_id: str = ""
) -> dict[str, Any]:
    """Review the chosen units, or with ``everything`` all mappings the syllabus has. Asks no model."""
    def choose(run: Run) -> None:
        run.update(units=[] if everything else units, everything=everything, route_id="" if everything else route_id)

    records.STORE.update(db, records.ensure(db, syllabus_id)["id"], choose)
    return _view(db, _refresh(db, syllabus_id))


def view(db: HeronDB, syllabus_id: str) -> dict[str, Any]:
    return _view(db, _refresh(db, syllabus_id))


def change_homes(
    db: HeronDB, syllabus_id: str, action: str, numbers: list[int], cids: list[str], cid: str = ""
) -> dict[str, Any]:
    """The review as it is afterwards, with ``skipped`` as ``mapping_review.change_homes`` counts it."""
    skipped = 0

    def change(run: Run) -> None:
        nonlocal skipped
        skipped = mapping_review.change_homes(db, run, TARGETS, action, numbers, cids, cid)

    run = _refresh(db, syllabus_id, change)
    return {**_view(db, run), "skipped": skipped}


def confirm_by_rule(db: HeronDB, syllabus_id: str) -> dict[str, Any]:
    """Confirm what is certain among the mappings of the open review that still wait."""
    run = _refresh(db, syllabus_id, lambda run: mapping_review.confirm_by_rule(db, run, TARGETS))
    return _view(db, run)


def _mapped_rows(db: HeronDB, syllabus_id: str) -> list[dict[str, Any]]:
    return mapping_store.list_by_target(db, target_type=sources.TARGET_TYPE, target_scope_id=syllabus_id)


def summary(db: HeronDB, syllabus_id: str, route_id: str = "") -> dict[str, Any]:
    """How much each unit of the accepted material is mapped, for choosing what to map."""
    points = {p["id"] for p in _points(db, syllabus_id, route_id)}
    rows = _mapped_rows(db, syllabus_id)
    live = [r for r in rows if r["status"] != "rejected"]
    of_route: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in rows:
        if row["target_id"] in points:
            of_route.setdefault((row["source_type"], row["source_id"]), []).append(row)
    record = records.find(db, syllabus_id)
    asked = set(record["asked"]) if record else set()
    units = []
    for module, source in sources.accepted():
        for container in source.list_containers(db):
            keys = sources.ready_keys(db, source, container.id)
            by_unit: dict[str, list[dict[str, Any]]] = {key: [] for key in keys}
            for item in source.load_items(db, container.id, keys):
                by_unit.setdefault(item.unit_key, []).extend(
                    of_route.get((source.mapping_source_type, item.id), [])
                )
            for key, mine in by_unit.items():
                kept = [r for r in mine if r["status"] != "rejected"]
                units.append(
                    {
                        "module": module,
                        "kind": source.kind,
                        "workspace_id": container.id,
                        "key": key,
                        "mapped": len(kept),
                        "pending": sum(r["status"] != "confirmed" for r in kept),
                        "stale": sum(r["status"] == "stale" for r in kept),
                        "asked": bool(mine)
                        or records.unit_mark(module, source.kind, container.id, key, route_id) in asked,
                    }
                )
    return {
        "total": len(live),
        "pending": sum(r["status"] != "confirmed" for r in live),
        "stale": sum(r["status"] == "stale" for r in live),
        "units": units,
    }


def unasked(db: HeronDB, syllabus_id: str, units: list[dict[str, str]], route_id: str) -> list[dict[str, str]]:
    """The chosen units a model has not been asked about yet, for this route."""
    known = {
        (u["module"], u["kind"], u["workspace_id"], u["key"])
        for u in summary(db, syllabus_id, route_id)["units"]
        if u["asked"]
    }
    return [u for u in units if (u["module"], u["kind"], u["workspace_id"], u["key"]) not in known]


def confirm_current(db: HeronDB, row: dict[str, Any]) -> None:
    """Note on a mapping confirmed outside a review that it is about the material as it is now."""
    for module, source in sources.accepted():
        if source.mapping_source_type != row["source_type"] or source.match_level != row["match_level"]:
            continue
        try:
            items = source.load_items(
                db, row["source_workspace_id"], sources.ready_keys(db, source, row["source_workspace_id"])
            )
        except LookupError:
            continue
        if item := next((i for i in items if i.id == row["source_id"]), None):
            mapping_store.upsert_mappings(
                db,
                [{**row, "source_version": item.version, "status": "confirmed"}],
                preserve_rejected=False,
                preserve_confirmed=False,
            )
            return
