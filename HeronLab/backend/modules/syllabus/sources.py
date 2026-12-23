"""The material a syllabus accepts, whichever module offers it.

The syllabus only knows the kinds it declares in its manifest: a kind of
``refined`` material is asked about row by row, one of ``coarse`` material a
whole container at a time.
"""
from __future__ import annotations

from backend.core import materials, module_registry
from backend.core.db import HeronDB

MODULE_ID = "syllabus"
TARGET_TYPE = "syllabus_point"

Accepted = list[tuple[str, materials.MaterialSource]]


def accepted() -> Accepted:
    """The sources of the accepted kinds, in the order the manifest declares the kinds."""
    manifest = module_registry.get_module(MODULE_ID)
    kinds = manifest.mapping_target.accepts if manifest and manifest.mapping_target else ()
    return [
        (module, source)
        for kind in kinds
        for module, source in materials.list_sources()
        if source.kind == kind
    ]


def ready_keys(db: HeronDB, source: materials.MaterialSource, container_id: str) -> list[str]:
    return [u.key for u in materials.walk(source.list_units(db, container_id)) if u.key and u.state == "ready"]


def chapter_titles(db: HeronDB, container_id: str) -> dict[str, str]:
    """``Chapter 3: Title`` by chapter number, as far as some source still holds the container."""
    titles: dict[str, str] = {}
    for _, source in accepted():
        if source.match_level != "coarse":
            continue
        try:
            items = source.load_items(db, container_id, ready_keys(db, source, container_id))
        except LookupError:
            continue
        for item in items:
            name = str(item.evidence.get("chapter_title") or "")
            number = item.chapter_no
            if name:
                titles[number] = name if name.lower().startswith("chapter ") else f"Chapter {number}: {name}"
    return titles
