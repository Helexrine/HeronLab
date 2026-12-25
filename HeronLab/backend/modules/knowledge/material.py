"""Everything confirmed for a card, from whichever pass, and what its text has made of it (ADR-016).

An item is named by its key, ``<container>/<item id>``. A text keeps its *sources*: the items it
was written from, as they read then. Together with the items named in its links this tells which
items are in the text, which came later and which have changed since.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from functools import cached_property
from typing import Any, Callable, Iterable

from backend.core import mapping_review, mapping_store, materials
from backend.core.db import HeronDB

from . import citations
from . import store as knowledge_store

Item = dict[str, Any]
TARGET_TYPE = "kg_entry"
WRITTEN = ("replace", "append")


def key_of(item: Item) -> str:
    return f"{item['workspace_id']}/{item['id']}"


def source_entry(item: Item, cited: bool) -> dict[str, Any]:
    """What a text remembers of an item it was written from."""
    return {
        "key": key_of(item), **item["source"], "unit": item["key"], "book": item["book"],
        "item_kind": item["kind"], "page": item["page"], "text": item["text"], "cited": cited,
    }


@dataclass
class CardText:
    body: str
    # The same text with the items named in its links as far as they are known.
    marked: str
    # What it was written from, by key; ``text`` is empty where that was not kept yet.
    known: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Blocks that stand as the program wrote them, without the items of their links.
    own: set[str] = field(default_factory=set)

    @property
    def cited(self) -> set[str]:
        return citations.cited_keys(self.marked)

    @property
    def hand(self) -> list[str]:
        """The blocks the user wrote or changed: only the user may change those again."""
        blocks = map(citations.plain, citations.split_blocks(self.marked)[0])
        return [b for b in blocks if b.strip() and b not in self.own]

    @property
    def sources(self) -> dict[str, Any]:
        kept: dict[str, Any] = {"items": list(self.known.values()), "hand": self.hand}
        return {**kept, "marked": self.marked} if self.marked != self.body else kept


class Material:
    """Reads what is needed once; make a new one after something was changed."""

    def __init__(self, db: HeronDB, runs: Callable[[], list[dict[str, Any]]]) -> None:
        self._db = db
        self._list_runs = runs
        self._scanned: dict[tuple[str, str, str], dict[str, str]] = {}

    @cached_property
    def _runs(self) -> list[dict[str, Any]]:
        return self._list_runs()

    # ---- where items are ----
    @cached_property
    def _rows(self) -> dict[str, list[dict[str, Any]]]:
        found: dict[str, list[dict[str, Any]]] = {}
        for row in mapping_store.list_by_target(self._db, target_type=TARGET_TYPE, statuses=["confirmed"]):
            found.setdefault(row["target_id"], []).append(row)
        return found

    @cached_property
    def _containers(self) -> dict[tuple[str, str], dict[str, tuple[str, str, str]]]:
        """For a kind of mapping, the containers it can come from: module, kind and title by id."""
        found: dict[tuple[str, str], dict[str, tuple[str, str, str]]] = {}
        for module, source in materials.list_sources():
            place = found.setdefault((source.mapping_source_type, source.match_level), {})
            for container in source.list_containers(self._db):
                place.setdefault(container.id, (module, source.kind, container.title))
        return found

    @cached_property
    def _run_units(self) -> dict[str, str]:
        return {
            mapping_review.item_key(ref): ref["key"]
            for run in self._runs
            for ref in [*run["items"], *run.get("others", [])]
        }

    def _scan(self, module: str, kind: str, container_id: str) -> dict[str, str]:
        """The unit of every item of a container, for mappings that do not say theirs."""
        place = (module, kind, container_id)
        if place not in self._scanned:
            source = materials.require_source(module, kind)
            try:
                keys = [
                    u.key for u in materials.walk(source.list_units(self._db, container_id))
                    if u.key and u.state == "ready"
                ]
                items = source.load_items(self._db, container_id, keys)
            except LookupError:
                items = []
            self._scanned[place] = {item.id: item.unit_key for item in items}
        return self._scanned[place]

    def _ref(self, row: dict[str, Any]) -> dict[str, Any] | None:
        container_id, item_id = row["source_workspace_id"], row["source_id"]
        place = self._containers.get((row["source_type"], row["match_level"]), {}).get(container_id)
        if place is None:
            return None
        module, kind, title = place
        unit = (
            row["evidence"].get("unit")
            or self._run_units.get(f"{container_id}/{item_id}")
            or self._scan(module, kind, container_id).get(item_id)
        )
        if not unit:
            return None
        return {
            "module": module, "kind": kind, "workspace_id": container_id, "key": unit, "item_id": item_id,
            "book": title,
        }

    def refs(self, card_id: str) -> list[dict[str, Any]]:
        """Where the confirmed items of a card are, whichever pass confirmed them, in the order of the books."""
        refs = [ref for row in self._rows.get(card_id, []) if (ref := self._ref(row))]
        return sorted(refs, key=lambda r: (r["book"].casefold(), _natural(r["item_id"])))

    def items(self, card_ids: Iterable[str]) -> dict[str, dict[str, Item]]:
        """The confirmed items of cards as they read now, by card and key."""
        refs = {card_id: self.refs(card_id) for card_id in card_ids}
        every = {mapping_review.item_key(ref): ref for of_card in refs.values() for ref in of_card}
        numbered = [{**ref, "n": n} for n, ref in enumerate(every.values(), start=1)]
        found = mapping_review.resolve_items(self._db, {"sections": [], "items": [], "others": numbered})
        by_key = {key_of(item): item for item in self.name(found).values()}
        return {
            card_id: {key: by_key[key] for key in map(mapping_review.item_key, of_card) if key in by_key}
            for card_id, of_card in refs.items()
        }

    # ---- names of books in citations ----
    @cached_property
    def _mapped_books(self) -> dict[str, str]:
        used = {row["source_workspace_id"] for rows in self._rows.values() for row in rows}
        return {
            container: title
            for places in self._containers.values()
            for container, (_, _, title) in places.items()
            if container in used
        }

    def _shorten(self, titles: dict[str, str]) -> dict[str, str]:
        """A short name for each book: the user's, else the initial if no other book has it, else the title."""
        own = book_names(self._db)
        initials = {book: title.strip()[:1].upper() for book, title in titles.items()}
        taken = [own.get(book) or initial for book, initial in initials.items()]
        return {
            book: own.get(book) or (initial if initial and taken.count(initial) == 1 else titles[book])
            for book, initial in initials.items()
        }

    def name(self, items: dict[int, Item]) -> dict[int, Item]:
        """The items with a short name of their book that no other book on the cards has."""
        short = self._shorten({**self._mapped_books, **{i["workspace_id"]: i["book"] for i in items.values()}})
        for item in items.values():
            item["short"] = short[item["workspace_id"]]
        return items

    def books(self) -> list[dict[str, str]]:
        """The books on the cards, for choosing what citations call them."""
        short = self._shorten(self._mapped_books)
        return [
            {"id": book, "title": title, "short": short[book]}
            for book, title in sorted(self._mapped_books.items(), key=lambda b: b[1].casefold())
        ]

    # ---- repeats ----
    @cached_property
    def repeats(self) -> list[dict[str, Any]]:
        """What was decided about repeated items in any pass, by item key."""
        found = list(knowledge_store.kept_repeats(self._db))
        for run in self._runs:
            found += repeats_of(run)
        return found

    @cached_property
    def _same(self) -> dict[str, set[str]]:
        """For an item, all that say the same, itself included."""
        groups: dict[str, set[str]] = {}
        for repeat in self.repeats:
            if repeat["type"] == "same" and repeat["status"] == "approved":
                joined = set(repeat["items"]).union(*(groups.get(key, ()) for key in repeat["items"]))
                groups.update(dict.fromkeys(joined, joined))
        return groups

    def same_as(self, key: str) -> set[str]:
        return self._same.get(key, {key})

    # ---- texts ----
    @cached_property
    def _bodies(self) -> dict[str, str]:
        return knowledge_store.list_bodies(self._db)

    @cached_property
    def _versions(self) -> dict[str, dict[str, Any]]:
        return knowledge_store.latest_versions(self._db)

    def _former(self, card_id: str) -> tuple[list[str], dict[str, dict[str, Any]], set[str]]:
        """Texts written before they kept their sources, from the drafts they came from, with what
        they were written from and the blocks of drafts the user had changed."""
        texts: list[str] = []
        known: dict[str, dict[str, Any]] = {}
        hand: set[str] = set()
        for run in reversed(self._runs):
            for card in run["cards"]:
                draft = run.get("drafts", {}).get(card["cid"]) or {}
                if card["card_id"] != card_id or draft.get("written") not in WRITTEN:
                    continue
                items = mapping_review.resolve_items(self._db, run)
                cited = set(citations.cited_numbers(draft["md"]))
                texts.append(citations.render(draft["md"], items))
                if draft.get("edited"):
                    hand |= _plain_blocks(texts[-1])
                for number, home in run["assignments"].items():
                    item = items.get(int(number))
                    if item and home["approved"] and card["cid"] in home["cids"]:
                        # It may have been changed since, so what it said is not known.
                        known[key_of(item)] = {**source_entry(item, item["n"] in cited), "text": ""}
        return texts, known, hand

    def text(self, card_id: str) -> CardText:
        body = self._bodies.get(card_id, "")
        if not body:
            return CardText("", "")
        latest = self._versions.get(card_id)
        if latest:
            texts = [latest["sources"].get("marked") or latest["body"]]
            known = {i["key"]: i for i in latest["sources"].get("items", [])}
            hand = set(latest["sources"].get("hand", []))
        else:
            texts, known, hand = self._former(card_id)
        blocks, gaps = citations.split_blocks(body)
        named = {citations.plain(b): b for text in texts for b in citations.split_blocks(text)[0]}
        # Links from before they named their items get them from the draft.
        marked = [
            named.get(b, b) if any(not link.items for link in citations.links(b)) else b for b in blocks
        ]
        # What the user changed since the last writing is theirs.
        own = {citations.plain(b) for b in marked if b.strip()} & (set(named) - hand)
        return CardText(body, citations.join_blocks(marked, gaps), known, own)

    # ---- the state of a card ----
    def state(self, card_id: str, items: dict[str, Item]) -> dict[str, Any]:
        """The items of a card, each with its ``state`` in the text and whether it is ``cited`` there.

        ``written`` is in the text, itself or as another item that says the same; ``changed`` too,
        but it reads differently now; ``new`` came after the text; ``unused`` was left out of it;
        ``gone`` is in the text but no longer on the card.
        """
        text = self.text(card_id)
        cited = text.cited
        in_text = {partner for key in cited for partner in self.same_as(key)}
        pages = {(x.book, x.page) for x in citations.links(text.marked) if not x.items}
        written_from = bool(text.known or cited)

        def of(key: str, item: Item) -> str:
            known = text.known.get(key)
            if key in in_text or named(key, item):
                was = known["text"] if known and named(key, item) else ""
                return "changed" if was and was != item["text"] else "written"
            return "new" if written_from and not known else "unused"

        def named(key: str, item: Item) -> bool:
            """Whether the text cites the item itself, or its page where links do not name items."""
            known = text.known.get(key)
            on_page = known and known["cited"] and (item["workspace_id"], item["page"]) in pages
            return key in cited or bool(on_page)

        shown = [{**item, "state": of(key, item), "cited": named(key, item)} for key, item in items.items()]
        for key in sorted(cited - set(items)):
            known = text.known.get(key, {})
            if known.get("ok") or any(k in items for k in self.same_as(key)):
                continue
            book, item_id = key.split("/", 1)
            if any(book in places for places in self._containers.values()):
                link = next(x for x in citations.links(text.marked) if key in x.keys())
                shown.append(
                    {
                        "id": item_id, "workspace_id": book, "state": "gone", "cited": True, "text": known.get("text", ""),
                        "kind": known.get("item_kind", "other"), "page": known.get("page") or link.page,
                        "book": known.get("book") or self._title(book), "short": link.label.split(" p. ")[0],
                    }
                )
        counts = {s: sum(i["state"] == s for i in shown) for s in ("written", "changed", "new", "unused", "gone")}
        return {"items": shown, "counts": counts}

    def _title(self, container_id: str) -> str:
        return next((p[container_id][2] for p in self._containers.values() if container_id in p), "")

    def card(self, card_id: str) -> dict[str, Any]:
        return self.state(card_id, self.items([card_id])[card_id])

    def changes(self) -> dict[str, dict[str, int]]:
        """The cards whose text is behind their material, with how many items are the reason."""
        cards = [c for c in self._bodies if c in self._rows or c in self._versions]
        items = self.items(cards)
        result = {}
        for card_id in cards:
            counts = self.state(card_id, items[card_id])["counts"]
            behind = {s: counts[s] for s in ("changed", "new", "gone")}
            if any(behind.values()):
                result[card_id] = behind
        return result

    # ---- keeping ----
    def settle(self, card_id: str) -> None:
        """Take the text as it is for up to date with the material as it is now."""
        text = self.text(card_id)
        cited, entries = text.cited, dict(text.known)
        for item in self.card(card_id)["items"]:
            key = key_of(item)
            if item["state"] == "gone":
                entries[key] = {
                    "key": key, "book": item["book"], "item_kind": item["kind"], "page": item["page"],
                    "text": item["text"], "cited": True, **entries.get(key, {}), "ok": True,
                }
            else:
                before = entries.get(key, {})
                entries[key] = {
                    **source_entry(item, key in cited or bool(before.get("cited"))),
                    **({"ok": True} if item["state"] in ("new", "unused") else {}),
                }
        sources = {**text.sources, "items": list(entries.values())}
        knowledge_store.write_text(self._db, card_id, text.body, sources, before=sources)

    def keep_sources(self, card_id: str, *, always: bool = False) -> None:
        """Store what is so far only known from drafts, before those are forgotten. With ``always``
        also a text that was changed since, or that nothing is known of."""
        text, latest = self.text(card_id), self._versions.get(card_id)
        if not text.body.strip() or (latest and (not always or latest["body"] == text.body)):
            return
        if not text.known and not always:
            return
        now = self.items([card_id])[card_id]
        for key, entry in text.known.items():
            if not entry["text"] and key in now:
                entry["text"] = now[key]["text"]
        knowledge_store.write_text(self._db, card_id, text.body, text.sources, before=text.sources)

    def keep_all_sources(self) -> None:
        """Once for every text written before this was kept."""
        written = {
            card["card_id"] for run in self._runs for card in run["cards"]
            if run.get("drafts", {}).get(card["cid"], {}).get("written") in WRITTEN
        }
        for card_id in written & set(self._bodies) - set(self._versions):
            self.keep_sources(card_id)


def _natural(text: str) -> list[tuple[int, str]]:
    """Sorts "item-2" before "item-10"."""
    return [(int(part), "") if part.isdigit() else (0, part) for part in re.split(r"(\d+)", text) if part]


def _plain_blocks(markdown: str) -> set[str]:
    return {citations.plain(b) for b in citations.split_blocks(markdown)[0]}


def repeats_of(run: dict[str, Any]) -> list[dict[str, Any]]:
    """The decided repeats of a pass, by item key instead of number."""
    keys = {ref["n"]: mapping_review.item_key(ref) for ref in [*run["items"], *run.get("others", [])]}
    return [
        {
            "id": f"{run['id']}:{d['id']}", "type": d["type"], "status": d["status"],
            "items": [keys[n] for n in d["ns"] if n in keys],
        }
        for d in run.get("duplicates") or []
        if d["status"]
    ]


def book_names(db: HeronDB) -> dict[str, str]:
    """The short names of books the user has set, by container id."""
    names = db.get_tool_settings("knowledge", {}).get("book_names")
    return {k: str(v) for k, v in names.items() if v} if isinstance(names, dict) else {}
