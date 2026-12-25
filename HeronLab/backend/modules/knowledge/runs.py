"""One pass of mapping material onto knowledge cards (ADR-011, ADR-014).

A run keeps the card list and the drafts, next to the homes and repeats that
``mapping_review`` looks after. Cards and their text go through ``store``.
Nothing reaches the graph unapproved.
"""
from __future__ import annotations

import re
import uuid
from typing import Any

from backend.core import mapping_review, mapping_store, text_check
from backend.core.db import HeronDB
from backend.core.mapping_review import resolve_items

from . import store as knowledge_store

NEW_BRANCH = "下级"
_CJK = re.compile(r"[\u3400-\u9fff]")
_STORE = mapping_review.RunStore("kg_runs", "kgr")

get_run = _STORE.get
update_run = _STORE.update
delete_run = _STORE.delete


def list_runs(db: HeronDB) -> list[dict[str, Any]]:
    """Every pass that was not forgotten, with how far it got and what each step did."""
    result = []
    for run in _STORE.list(db):
        homes = [h for h in run["assignments"].values() if h["cids"] and not h.get("dropped")]
        drafts = run.get("drafts", {}).values()
        result.append({
            "id": run["id"],
            "created_at": run["created_at"],
            "sections": [f"{s['book']} {s['code'] or s['title']}".strip() for s in run["sections"]],
            "confirmed": run["confirmed"],
            "items": len(run["items"]),
            "cards": sum(bool(c["include"]) for c in run["cards"]),
            "assigned": run["assigned"],
            "waiting": sum(not h["approved"] for h in homes),
            "drafts": len(drafts),
            "written": sum(d.get("written") in ("replace", "append") for d in drafts),
            "steps": run.get("steps", {}),
        })
    return result


def note_step(run: dict[str, Any], step: str, model: str, seconds: float) -> None:
    """What the last model call of a step was; drafts are written one by one, so their time adds up."""
    steps = run.setdefault("steps", {})
    before = steps.get(step, {}).get("seconds", 0) if step == "draft" else 0
    steps[step] = {"model": model, "seconds": round(before + seconds, 1)}


def create_run(db: HeronDB, sections: list[dict[str, str]]) -> dict[str, Any]:
    state = {
        **mapping_review.choose_units(db, sections), "cards": [], "chat": [], "confirmed": False,
        "assignments": {}, "duplicates": [], "assigned": False, "drafts": {},
    }
    return _STORE.create(db, state)


# ---- the card list ----
def _card_index(db: HeronDB) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Cards by id, and card ids by every normalized name."""
    cards = {c["id"]: c for c in knowledge_store.get_graph(db)["cards"]}
    names = {
        knowledge_store.normalize_name(name): card["id"]
        for card in cards.values()
        for name in (card["title"], *card["aliases"])
    }
    return cards, names


def existing_cards(db: HeronDB) -> list[dict[str, Any]]:
    cards, _ = _card_index(db)
    above: dict[str, list[str]] = {}
    for card in cards.values():
        for branch in card["branches"]:
            if branch["kind"] == "child":
                for child in branch["card_ids"]:
                    above.setdefault(child, []).append(card["title"])
    return [
        {"title": c["title"], "aliases": c["aliases"], "below": above.get(c["id"], [])}
        for c in cards.values()
    ]


def build_cards(db: HeronDB, proposal: list[dict[str, Any]], numbers: set[int]) -> list[dict[str, Any]]:
    """A card list from names the model gave: parents linked, existing cards recognized."""
    known, names = _card_index(db)
    norm = knowledge_store.normalize_name
    cards: list[dict[str, Any]] = []
    by_name: dict[str, dict[str, Any]] = {}

    def add(title: str, aliases: list[str], existing: str) -> dict[str, Any]:
        found = next((names[norm(n)] for n in (existing, title, *aliases) if n and norm(n) in names), "")
        card = {
            "cid": f"k{len(cards) + 1}", "title": title, "aliases": aliases, "parent": "",
            "existing_id": found, "existing_title": known[found]["title"] if found else "",
            "as_new": False, "covers": "", "ns": [], "include": True, "card_id": "",
        }
        cards.append(card)
        for name in (title, *aliases, card["existing_title"]):
            if name:
                by_name.setdefault(norm(name), card)
        return card

    parents: list[tuple[dict[str, Any], str]] = []
    for raw in proposal:
        title = str(raw.get("title") or "").strip() if isinstance(raw, dict) else ""
        if not title or norm(title) in by_name:
            continue
        aliases = [str(a).strip() for a in raw.get("aliases") or [] if str(a).strip()]
        card = add(title, aliases, str(raw.get("existing") or "").strip())
        card["covers"] = str(raw.get("covers") or "").strip()
        card["ns"] = sorted({n for n in raw.get("items") or [] if n in numbers})
        parents.append((card, str(raw.get("parent") or "").strip()))
    if not cards:
        raise ValueError("The model proposed no cards.")
    for card, parent in parents:
        if not parent:
            continue
        above = by_name.get(norm(parent))
        if above is None and norm(parent) in names:
            above = add(known[names[norm(parent)]]["title"], [], parent)
        if above is not None and above is not card:
            card["parent"] = above["cid"]
    _break_cycles(cards)
    return cards


def _break_cycles(cards: list[dict[str, Any]]) -> None:
    by_id = {c["cid"]: c for c in cards}
    for card in cards:
        seen, current = {card["cid"]}, card
        while current["parent"] in by_id:
            if current["parent"] in seen:
                current["parent"] = ""
                break
            seen.add(current["parent"])
            current = by_id[current["parent"]]


def save_cards(db: HeronDB, run_id: str, cards: list[dict[str, Any]]) -> dict[str, Any]:
    """The list as the user edited it."""
    cleaned: list[dict[str, Any]] = []
    _, names = _card_index(db)
    for raw in cards:
        title = str(raw.get("title") or "").strip()
        if not title:
            raise ValueError("Every card needs a title.")
        as_new = bool(raw.get("as_new"))
        existing = "" if as_new else str(raw.get("existing_id") or "")
        if not existing and not as_new:
            existing = names.get(knowledge_store.normalize_name(title), "")
        cleaned.append(
            {
                "cid": str(raw.get("cid") or f"u{uuid.uuid4().hex[:6]}"),
                "title": title,
                "aliases": [str(a).strip() for a in raw.get("aliases") or [] if str(a).strip()],
                "parent": str(raw.get("parent") or ""),
                "existing_id": existing,
                "existing_title": str(raw.get("existing_title") or "") or (title if existing else ""),
                "as_new": as_new,
                "covers": str(raw.get("covers") or ""),
                "ns": [int(n) for n in raw.get("ns") or []],
                "include": raw.get("include", True) is not False,
                "card_id": "",
            }
        )
    _break_cycles(cleaned)

    def change(run: dict[str, Any]) -> None:
        if run["confirmed"]:
            raise ValueError("The card list is already confirmed.")
        run["cards"] = cleaned

    return update_run(db, run_id, change)


def _ordered(cards: list[dict[str, Any]]) -> list[tuple[dict[str, Any], str]]:
    """Included cards, each after its nearest included card above, with that card's id."""
    by_id = {c["cid"]: c for c in cards}

    def above(card: dict[str, Any]) -> str:
        parent = card["parent"]
        while parent in by_id and not by_id[parent]["include"]:
            parent = by_id[parent]["parent"]
        return parent if parent in by_id else ""

    done: list[tuple[dict[str, Any], str]] = []
    placed: set[str] = set()
    pending = [c for c in cards if c["include"]]
    while pending:
        ready = [c for c in pending if not above(c) or above(c) in placed]
        for card in ready or pending:
            done.append((card, above(card)))
            placed.add(card["cid"])
        pending = [c for c in pending if c["cid"] not in placed]
    return done


def _add_names(db: HeronDB, card_id: str, title: str, aliases: list[str]) -> None:
    """Give a card its title and aliases, leaving out names another card already has."""
    _, names = _card_index(db)
    free = [a for a in aliases if names.get(knowledge_store.normalize_name(a), card_id) == card_id]
    knowledge_store.rename_card(db, card_id, title, free)


def confirm_cards(db: HeronDB, run_id: str) -> dict[str, Any]:
    """Create and place the cards of the list."""

    def change(run: dict[str, Any]) -> None:
        if run["confirmed"]:
            raise ValueError("The card list is already confirmed.")
        ordered = _ordered(run["cards"])
        if not ordered:
            raise ValueError("Keep at least one card.")
        known, names = _card_index(db)
        taken: set[str] = set()
        for card, _ in ordered:
            key = knowledge_store.normalize_name(card["title"])
            creates = card["as_new"] or card["existing_id"] not in known
            if creates and (key in names or key in taken):
                raise knowledge_store.NameTakenError(f"已有叫“{card['title']}”的卡片，请改名。")
            taken.add(key)
        card_ids: dict[str, str] = {}
        for card, parent in ordered:
            known, names = _card_index(db)
            old = None if card["as_new"] else known.get(card["existing_id"])
            if old:
                card_id = old["id"]
                title = old["title"]
                holder = names.get(knowledge_store.normalize_name(card["title"]), card_id)
                # A Chinese card takes the English title and keeps the Chinese name as an alias.
                if _CJK.search(title) and not _CJK.search(card["title"]) and holder == card_id:
                    title = card["title"]
                _add_names(db, card_id, title, [old["title"], *old["aliases"], card["title"], *card["aliases"]])
            else:
                card_id = knowledge_store.create_card(db, card["title"])
                if card["aliases"]:
                    _add_names(db, card_id, card["title"], card["aliases"])
            card["card_id"] = card_ids[card["cid"]] = card_id
            owner = card_ids.get(parent)
            if owner:
                _place(db, owner, card_id)
        run["confirmed"] = True

    return update_run(db, run_id, change)


def _place(db: HeronDB, owner_id: str, card_id: str) -> None:
    known, _ = _card_index(db)
    branches = [b for b in known[owner_id]["branches"] if b["kind"] == "child"]
    if any(card_id in b["card_ids"] for b in branches):
        return
    where = {"branch_id": branches[0]["id"]} if branches else {"branch_title": NEW_BRANCH}
    try:
        knowledge_store.place_card(db, owner_id, card_id=card_id, **where)
    except ValueError:
        pass  # the graph already has them the other way round; the card stays where it is


# ---- homes and duplicates ----
def _included(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {c["cid"]: c for c in run["cards"] if c["include"] and c["card_id"]}


TARGETS = mapping_review.ReviewTargets(
    target_type="kg_entry",
    ids=lambda run: {cid: card["card_id"] for cid, card in _included(run).items()},
)


def store_proposal(
    db: HeronDB, run_id: str, answer: dict[str, Any], *, auto_confirm: bool = False
) -> dict[str, Any]:
    return update_run(
        db, run_id,
        lambda run: mapping_review.store_proposal(db, run, TARGETS, answer, auto_confirm=auto_confirm),
    )


def confirm_by_rule(db: HeronDB, run_id: str) -> None:
    """Approve what is certain among the items and repeats that still wait."""
    update_run(db, run_id, lambda run: mapping_review.confirm_by_rule(db, run, TARGETS))


def confirm_settled(db: HeronDB, run_id: str) -> None:
    update_run(db, run_id, lambda run: mapping_review.confirm_settled(db, run, TARGETS))


def outcome(run: dict[str, Any]) -> str:
    """How much of a fresh proposal was confirmed automatically, and how much waits."""
    homes = [h for h in run["assignments"].values() if h["cids"]]
    text = mapping_review.outcome(sum(bool(h.get("auto")) for h in homes), sum(not h["approved"] for h in homes))
    if groups := run["duplicates"]:
        text += f"；重复：自动确认 {sum(bool(d.get('auto')) for d in groups)} 组，待审 {sum(not d['status'] for d in groups)} 组"
    return text


def change_homes(
    db: HeronDB, run_id: str, action: str, numbers: list[int], cids: list[str], cid: str = ""
) -> int:
    """Returns how many items could not be approved, see ``mapping_review.change_homes``."""
    skipped = 0

    def change(run: dict[str, Any]) -> None:
        nonlocal skipped
        skipped = mapping_review.change_homes(db, run, TARGETS, action, numbers, cids, cid)

    update_run(db, run_id, change)
    return skipped


def add_card_for_items(db: HeronDB, run_id: str, title: str, numbers: list[int]) -> dict[str, Any]:
    """A card for items that fit nowhere."""

    def change(run: dict[str, Any]) -> None:
        if not run["confirmed"]:
            raise ValueError("Confirm the card list first.")
        card_id = knowledge_store.create_card(db, title)
        cid = f"u{uuid.uuid4().hex[:6]}"
        run["cards"].append(
            {
                "cid": cid, "title": title.strip(), "aliases": [], "parent": "", "existing_id": "",
                "existing_title": "", "as_new": False, "covers": "", "ns": [], "include": True,
                "card_id": card_id,
            }
        )
        mapping_review.change_homes(db, run, TARGETS, "set", numbers, [cid])

    return update_run(db, run_id, change)


def change_duplicates(db: HeronDB, run_id: str, ids: list[str], action: str) -> dict[str, Any]:
    return update_run(db, run_id, lambda run: mapping_review.change_duplicates(run, ids, action))


# ---- drafts ----
_MARK = re.compile(r"\[#\s*(\d+(?:\s*[,\-–—]\s*#?\s*\d+)*)\s*\]")
_RANGE = re.compile(r"(\d+)(?:\s*[\-–—]\s*#?\s*(\d+))?")
_STATE = re.compile(r"(?<![A-Za-z])([A-Z][a-z]?)(\s?\((?:VIII|VII|VI|V|IV|IX|X|III|II|I)\))")


def card_material(db: HeronDB, run: dict[str, Any], cid: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The approved items of a card, and the approved duplicate groups among them."""
    items = resolve_items(db, run)
    mine = [
        items[int(n)]
        for n, home in sorted(run["assignments"].items(), key=lambda p: int(p[0]))
        if home["approved"] and cid in home["cids"] and int(n) in items
    ]
    numbers = {i["n"] for i in mine}
    groups = [
        {**d, "ns": [n for n in d["ns"] if n in numbers]}
        for d in run["duplicates"]
        if d["status"] == "approved"
    ]
    return mine, [g for g in groups if len(g["ns"]) > 1]


def _numbers(group: str) -> list[int]:
    """The item numbers of one citation, "3, 7" or "184–188"."""
    numbers: list[int] = []
    for first, last in _RANGE.findall(group):
        start, end = int(first), int(last or first)
        numbers += range(start, end + 1) if start <= end < start + 200 else (start, end)
    return numbers


def _cited(markdown: str) -> list[int]:
    return [n for group in _MARK.findall(markdown) for n in _numbers(group)]


def render_citations(markdown: str, items: dict[int, dict[str, Any]]) -> str:
    """``[#3,7]`` becomes links to the pages of items 3 and 7, written by the program."""

    def links(match: re.Match[str]) -> str:
        places: dict[tuple[str, int], str] = {}
        for n in _numbers(match.group(1)):
            item = items.get(n)
            if item:
                # Material without pages is only named.
                places.setdefault(
                    (item["workspace_id"], item["page"]),
                    f"[{item['short']} p. {item['page']}](#src/{item['workspace_id']}/{item['page']})"
                    if item["page"]
                    else f"[{item['short']}]",
                )
        return " ".join(places.values()) or match.group(0)

    return _MARK.sub(links, markdown)


def unsupported(markdown: str, items: list[dict[str, Any]]) -> list[str]:
    """Numbers and formulas in a draft that none of its items contains."""
    body = _MARK.sub(" ", markdown)
    body = re.sub(r"(?m)^\s*(?:#{1,6}\s*)?\d+[.)]\s", " ", body)  # list and heading numbers
    source = "\n".join(i["text"] for i in items)
    body = _without_new_states(body, source)
    spans = text_check.unstated(body, source)
    return list(dict.fromkeys(body[start:end] for start, end in spans))


def _without_new_states(body: str, source: str) -> str:
    """Oxidation states are not compared as formulas: "Fe(III)" is not the compound FeIII.

    One stays, and is flagged, only where the items give that element other states and never this one.
    """
    stated = {(m[1], m[2].strip()) for m in _STATE.finditer(source)}
    elements = {element for element, _ in stated}

    def state(match: re.Match[str]) -> str:
        element, written = match[1], match[2]
        if element in elements and (element, written.strip()) not in stated:
            return match[0]
        return element + " " * len(written)

    return _STATE.sub(state, body)


def material_outside(db: HeronDB, card_id: str, items: list[dict[str, Any]]) -> int:
    """How many confirmed items of a card a draft written from ``items`` does not know."""
    rows = mapping_store.list_by_target(
        db, target_type=TARGETS.target_type, target_id=card_id, statuses=["confirmed"]
    )
    return len({r["source_id"] for r in rows} - {i["id"] for i in items})


def draft_view(
    db: HeronDB, run: dict[str, Any], cid: str, card_id: str = "", body: str = ""
) -> dict[str, Any] | None:
    draft = run["drafts"].get(cid)
    if not draft:
        return None
    mine, groups = card_material(db, run, cid)
    cited = set(_cited(draft["md"]))
    for group in groups:
        if group["type"] == "same" and cited & set(group["ns"]):
            cited |= set(group["ns"])
    by_number = {i["n"]: i for i in mine}
    return {
        **draft,
        "read": bool(draft.get("read", False)),
        "rendered": render_citations(draft["md"], by_number),
        "unused": [i for i in mine if i["n"] not in cited],
        "unsupported": unsupported(draft["md"], mine),
        # What replacing the card's text could lose.
        "outside": material_outside(db, card_id, mine) if card_id and body.strip() else 0,
    }


def save_draft(db: HeronDB, run_id: str, cid: str, markdown: str, model: str | None = None) -> dict[str, Any]:
    def change(run: dict[str, Any]) -> None:
        if cid not in _included(run):
            raise knowledge_store.NotFoundError("Card not found")
        old = run["drafts"].get(cid) or {}
        run["drafts"][cid] = {
            "md": markdown,
            "model": old.get("model", "") if model is None else model,
            "written": "",
            "read": bool(old.get("read", False)) if model is None else False,
            "edited": model is None,  # by the user, until a model writes it again
        }

    return update_run(db, run_id, change)


def mark_draft_read(db: HeronDB, run_id: str, cid: str, read: bool = True) -> dict[str, Any]:
    """Mark a card draft as read or unread."""

    def change(run: dict[str, Any]) -> None:
        draft = run["drafts"].get(cid)
        if cid not in _included(run) or not draft:
            raise knowledge_store.NotFoundError("There is no draft for this card")
        draft["read"] = bool(read)

    return update_run(db, run_id, change)


def write_draft(db: HeronDB, run_id: str, cid: str, mode: str) -> dict[str, Any]:
    """Put a draft on its card: ``replace`` the text, ``append`` to it, or ``keep`` it."""

    def change(run: dict[str, Any]) -> None:
        card = _included(run).get(cid)
        draft = run["drafts"].get(cid)
        if not card or not draft:
            raise knowledge_store.NotFoundError("There is no draft for this card")
        if draft.get("written"):
            raise ValueError("This draft has already been decided.")
        current = knowledge_store.get_card_body(db, card["card_id"])
        if current is None:
            raise knowledge_store.NotFoundError("Card not found")
        if mode in ("replace", "append"):
            mine, _ = card_material(db, run, cid)
            text = render_citations(draft["md"], {i["n"]: i for i in mine})
            if mode == "append" and current.strip():
                text = f"{current.rstrip()}\n\n---\n\n{text}"
            knowledge_store.save_card_body(db, card["card_id"], text)
        elif mode != "keep":
            raise ValueError(f"Unknown mode: {mode}")
        draft["written"] = mode

    return update_run(db, run_id, change)


def write_drafts_many(db: HeronDB, run_id: str, cids: list[str]) -> tuple[int, list[str]]:
    """Write selected drafts into empty cards, skipping cards that already have text."""
    written_count = 0
    skipped_existing: list[str] = []

    def change(run: dict[str, Any]) -> None:
        nonlocal written_count
        included = _included(run)
        for cid in dict.fromkeys(cids):
            card = included.get(cid)
            draft = run["drafts"].get(cid)
            if not card or not draft or draft.get("written"):
                continue
            current = knowledge_store.get_card_body(db, card["card_id"])
            if current is None:
                continue
            if current.strip():
                skipped_existing.append(cid)
                continue
            mine, _ = card_material(db, run, cid)
            text = render_citations(draft["md"], {i["n"]: i for i in mine})
            knowledge_store.save_card_body(db, card["card_id"], text)
            draft["written"] = "replace"
            written_count += 1

    update_run(db, run_id, change)
    return written_count, skipped_existing


def view(db: HeronDB, run_id: str) -> dict[str, Any]:
    """Everything the page shows, with items and card texts as they are now."""
    run = get_run(db, run_id)
    items = resolve_items(db, run)
    cards = []
    for card in run["cards"]:
        body = knowledge_store.get_card_body(db, card["card_id"]) if card["card_id"] else None
        if body is None and card["existing_id"]:
            body = knowledge_store.get_card_body(db, card["existing_id"])
        draft = draft_view(db, run, card["cid"], card["card_id"], body or "")
        cards.append({**card, "body": body or "", "draft": draft})
    return {
        **{k: run[k] for k in ("id", "sections", "chat", "confirmed", "assignments", "duplicates", "assigned")},
        "items": [items[n] for n in sorted(items)],
        "missing": len(run["items"]) - len(items),
        "by_rule": mapping_review.count_by_rule(db, run, TARGETS, run["assignments"], items),
        "cards": cards,
    }
