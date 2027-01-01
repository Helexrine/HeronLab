"""Materials: what one module offers for mapping and another maps (ADR-014).

A source module lists one ``MaterialSource`` per kind of material in its manifest;
a target module lists a ``MappingTarget`` with the kinds it accepts. Neither knows
the other. The framework finds the source by module and kind, serves it under
``/api/materials`` and builds the pages' buttons and the picker from it.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Literal

from . import module_registry

if TYPE_CHECKING:
    from .db import HeronDB

UnitState = Literal["ready", "not_prepared", "unavailable"]


@dataclass
class Container:
    """What holds the material, such as a book."""

    id: str
    title: str
    folder_id: str = ""


@dataclass
class Unit:
    """A row of a container's contents. A row with an empty ``key`` is only a heading."""

    key: str
    label: str
    page: int = 0
    # ``unavailable`` marks content that is known but cannot be used yet.
    state: UnitState = "ready"
    item_count: int = 0
    pending: int = 0
    children: list["Unit"] = field(default_factory=list)
    # What a review remembers of the unit; without them it remembers ``label`` and ``page``.
    code: str = ""
    title: str = ""
    page_end: int = 0


@dataclass
class MaterialItem:
    """One statement, question or the like, as it reads now."""

    id: str
    container_id: str
    container_title: str
    unit_key: str
    item_kind: str
    text: str
    page: int = 0
    # Written to the mapping table as they are.
    version: str = ""
    chapter_no: str = ""
    evidence: dict[str, Any] = field(default_factory=dict)
    # What else a target may tell a model about the item; not written anywhere.
    details: dict[str, Any] = field(default_factory=dict)
    # The doubts about this item's text: ``id``, ``from``, ``to``, ``reason``,
    # ``confident``, ``decision``, ``custom``, and ``page`` if known.
    doubts: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class MaterialSource:
    """One kind of material a module offers.

    Functions raise ``LookupError`` for something that does not exist and
    ``ValueError``, with a message for the user, for something that cannot be done.
    """

    kind: str
    # ``source_type`` and ``match_level`` of the rows in the mapping table.
    mapping_source_type: str
    match_level: str
    list_containers: Callable[["HeronDB"], list[Container]]
    list_units: Callable[["HeronDB", str], list[Unit]]
    # (db, container, unit keys); leaves out what does not exist any more.
    load_items: Callable[["HeronDB", str, list[str]], list[MaterialItem]]
    # What one item says in full, as (section, Markdown): ``core``, ``derivation``,
    # ``formulas``, ``pitfalls``. Without it, a fine item is shown by its ``text``.
    item_detail: Callable[[MaterialItem], list[tuple[str, str]]] | None = None
    # Starts turning units into items and returns the job; needs a running event loop.
    prepare: Callable[["HeronDB", str, list[str]], dict[str, Any]] | None = None
    # (db, container, page, text to outline) -> ``page``, ``image``, ``boxes``.
    page_image: Callable[["HeronDB", str, int, str], dict[str, Any]] | None = None
    # (db, container, unit key, doubt id, decision, own text)
    decide_doubt: Callable[["HeronDB", str, str, str, str, str], None] | None = None
    # ``model``, ``prompt`` and ``default_prompt`` of ``prepare``; saving takes the first two.
    get_settings: Callable[["HeronDB"], dict[str, str]] | None = None
    save_settings: Callable[["HeronDB", dict[str, str]], None] | None = None
    # Wording for the picker as (Chinese, English): the name of this kind where a module
    # offers several, what a row that cannot be used is, and what the user can do about it.
    label: tuple[str, str] = ("", "")
    unavailable_label: tuple[str, str] = ("", "")
    hint: tuple[str, str] = ("", "")


@dataclass
class MappingTarget:
    """What a module maps material onto."""

    target_type: str
    accepts: tuple[str, ...] = ()
    # ``title`` and ``subject`` of what holds the targets (``target_scope_id``), by id.
    describe_scopes: Callable[["HeronDB", list[str]], dict[str, dict[str, str]]] | None = None


def list_sources() -> list[tuple[str, MaterialSource]]:
    return [(m.id, source) for m in module_registry.list_modules() for source in m.materials]


def get_source(module: str, kind: str) -> MaterialSource | None:
    manifest = module_registry.get_module(module)
    return next((s for s in manifest.materials if s.kind == kind), None) if manifest else None


def require_source(module: str, kind: str) -> MaterialSource:
    source = get_source(module, kind)
    if source is None:
        raise LookupError("这种材料现在不可用。")
    return source


def public_sources() -> list[dict[str, Any]]:
    return [
        {
            "module": module,
            "kind": source.kind,
            "can_prepare": source.prepare is not None,
            "has_settings": source.get_settings is not None and source.save_settings is not None,
            "label": list(source.label),
            "unavailable_label": list(source.unavailable_label),
            "hint": list(source.hint),
        }
        for module, source in list_sources()
    ]


def list_containers(db: "HeronDB", module: str, kind: str) -> dict[str, Any]:
    """The containers and the folders the user sorted them into."""
    containers = require_source(module, kind).list_containers(db)
    return {
        "groups": [{"id": f["id"], "name": f["name"]} for f in db.list_folders(module)],
        "containers": [asdict(c) for c in containers],
    }


def find_page_source(db: "HeronDB", container_id: str) -> MaterialSource:
    """The source with page images that holds a container; citations only name the container."""
    for _, source in list_sources():
        if source.page_image and any(c.id == container_id for c in source.list_containers(db)):
            return source
    raise LookupError("材料已失效，没有可显示的原书页。")


def item_detail(
    db: "HeronDB", source_type: str, match_level: str, container_id: str, item_id: str
) -> dict[str, Any]:
    """One item as it reads now, found by what a row of the mapping table says about it."""
    for module, source in list_sources():
        if source.mapping_source_type != source_type or source.match_level != match_level:
            continue
        if not any(c.id == container_id for c in source.list_containers(db)):
            continue
        keys = [u.key for u in walk(source.list_units(db, container_id)) if u.key and u.state == "ready"]
        item = next((i for i in source.load_items(db, container_id, keys) if i.id == item_id), None)
        if item is None:
            continue
        # A rough mapping points at a whole chapter: there is nothing to quote.
        if source.match_level == "coarse":
            sections = []
        elif source.item_detail:
            sections = source.item_detail(item)
        else:
            sections = [("core", item.text)]
        return {
            "module": module,
            "version": item.version,
            "page": item.page,
            "chapter_no": item.chapter_no,
            "title": str(item.details.get("title") or ""),
            "container_title": item.container_title,
            "sections": [{"key": key, "markdown": markdown} for key, markdown in sections],
        }
    raise LookupError("教材里已经没有这条内容。")


def walk(units: list[Unit]) -> list[Unit]:
    """The units and everything below them, in order."""
    return [found for unit in units for found in (unit, *walk(unit.children))]
