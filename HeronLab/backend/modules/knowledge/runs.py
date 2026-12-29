"""One pass of mapping material onto knowledge cards (ADR-011, ADR-014).

A run keeps the card list and the drafts, next to the homes and repeats that
``mapping_review`` looks after. Cards and their text go through ``store``.
Nothing reaches the graph unapproved.
"""
from __future__ import annotations

import logging
import re
import uuid
from typing import Any, Iterable

from backend.core import mapping_review, mapping_store, text_check
from backend.core.db import HeronDB

logger = logging.getLogger(__name__)

from . import citations, updates
from . import store as knowledge_store
from .material import TARGET_TYPE, WRITTEN, Material, key_of, repeats_of, source_entry

NEW_BRANCH = "下级"
_CJK = re.compile(r"[\u3400-\u9fff]")
_STORE = mapping_review.RunStore("kg_runs", "kgr")

get_run = _STORE.get
update_run = _STORE.update


def material_of(db: HeronDB) -> Material:
    """What is confirmed for the cards now, over all passes."""
    return Material(db, lambda: _STORE.list(db))


def resolve_items(db: HeronDB, run: dict[str, Any], material: Material | None = None) -> dict[int, dict[str, Any]]:
    """The items of a run and those beside them, by number, with names no other book on the cards has."""
    return (material or material_of(db)).name(mapping_review.resolve_items(db, run))


def delete_run(db: HeronDB, run_id: str) -> None:
    """Forget a pass. What it confirmed stays, and so does what only it still knew about that."""
    try:
        run = get_run(db, run_id)
    except mapping_review.RunNotFoundError:
        return
    material = material_of(db)
    units = {mapping_review.item_key(ref): ref["key"] for ref in run["items"]}
    for row in mapping_store.list_by_target(db, target_type=TARGET_TYPE):
        unit = units.get(f"{row['source_workspace_id']}/{row['source_id']}")
        if unit and not row["evidence"].get("unit"):
            mapping_store.update_status(db, row["id"], row["status"], evidence_patch={"unit": unit})
    for card in run["cards"]:
        if card["card_id"] and run["drafts"].get(card["cid"], {}).get("written") in WRITTEN:
            material.keep_sources(card["card_id"])
    knowledge_store.keep_repeats(db, repeats_of(run))
    _STORE.delete(db, run_id)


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
            "written": sum(d.get("written") in WRITTEN for d in drafts),
            # Set for a pass that only brings the text of one card up to date.
            "update_of": run["cards"][0]["title"] if run.get("update_of") else "",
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


def rename_card_in_run(db: HeronDB, run_id: str, cid: str, new_title: str) -> None:
    """Rename a card in a mapping run and in kg_cards, checking for global duplicate names."""
    title = new_title.strip()
    if not title:
        raise ValueError("Card title cannot be empty")

    run = get_run(db, run_id)
    card_entry = next((c for c in run.get("cards", []) if c.get("cid") == cid), None)
    if card_entry is None:
        raise LookupError(f"Card '{cid}' not found in run '{run_id}'")

    card_id = card_entry.get("card_id")
    if card_id:
        knowledge_store.rename_card(db, card_id, title, card_entry.get("aliases") or [])
    else:
        norm = knowledge_store.normalize_name(title)
        with db.connect() as conn:
            conflict = conn.execute(
                "SELECT card_id FROM kg_card_names WHERE name_norm = ?", (norm,)
            ).fetchone()
            if conflict:
                raise knowledge_store.NameTakenError(f"Card name '{title}' already taken")

    def change(r: dict[str, Any]) -> None:
        target = next((c for c in r.get("cards", []) if c.get("cid") == cid), None)
        if target:
            target["title"] = title

    update_run(db, run_id, change)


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


# ---- what the cards already had ----
def refresh_beside(db: HeronDB, run_id: str, cids: Iterable[str]) -> dict[str, Any]:
    """Number what other passes confirmed for these cards, and what their texts still cite of it.

    Such items go to ``run["others"]``, with numbers that follow those of the run and never change;
    ``run["beside"]`` lists them by card.
    """
    material = material_of(db)

    def change(run: dict[str, Any]) -> None:
        others = run.setdefault("others", [])
        numbers = {mapping_review.item_key(ref): ref["n"] for ref in [*run["items"], *others]}
        others_by_n = {ref["n"]: ref for ref in others}

        def number(ref: dict[str, Any]) -> int:
            key = mapping_review.item_key(ref)
            if key not in numbers:
                numbers[key] = max(numbers.values(), default=0) + 1
                others.append({"n": numbers[key], **ref})
            elif numbers[key] in others_by_n and "gone" not in ref:
                others_by_n[numbers[key]].pop("gone", None)
            return numbers[key]

        for cid in cids:
            card = _included(run).get(cid)
            if card is None:
                continue
            refs = material.refs(card["card_id"])
            known = material.text(card["card_id"]).known
            for item in material.card(card["card_id"])["items"]:
                if item["state"] != "gone" or not item["text"]:
                    continue
                source = known[key_of(item)]
                refs.append(
                    {
                        "module": source.get("module", ""), "kind": source.get("kind", ""),
                        "workspace_id": item["workspace_id"], "key": source.get("unit", ""),
                        "item_id": item["id"], "book": item["book"],
                        "gone": {"kind": item["kind"], "text": item["text"], "page": item["page"]},
                    }
                )
            own = {
                n for n, home in run["assignments"].items() if cid in home["cids"] and not home.get("dropped")
            }
            found = [number(ref) for ref in refs]
            run.setdefault("beside", {})[cid] = [n for n in found if str(n) not in own]

    return update_run(db, run_id, change)


def _own_numbers(run: dict[str, Any], cid: str, *, approved: bool) -> list[int]:
    return sorted(
        int(n) for n, home in run["assignments"].items()
        if cid in home["cids"] and not home.get("dropped") and (home["approved"] or not approved)
    )


def _same_words(text: str) -> str:
    return knowledge_store.normalize_name(text).rstrip(".。 ")


def to_compare(run: dict[str, Any], items: dict[int, dict[str, Any]], cids: Iterable[str]) -> list[dict[str, Any]]:
    """For each card with both, its items of this pass and those it had, as far as not compared yet."""
    result = []
    for cid in cids:
        old = [n for n in run.get("beside", {}).get(cid, []) if n in items]
        done = run.get("compared", {}).get(cid, [])
        rest: dict[int, set[int]] = {}
        for n in _own_numbers(run, cid, approved=False):
            if n in run.get("in_text", []):
                continue
            left = set(old) - {o for batch in done if n in batch["new"] for o in batch["old"]}
            if n in items and left:
                rest[n] = left
        if rest:
            result.append({"cid": cid, "new": list(rest), "old": sorted(set().union(*rest.values()))})
    return result


def identical(pairs: list[dict[str, Any]], items: dict[int, dict[str, Any]]) -> list[dict[str, Any]]:
    """The repeats that need no model: the same words."""
    groups = []
    for pair in pairs:
        by_words: dict[str, list[int]] = {}
        for n in pair["old"]:
            by_words.setdefault(_same_words(items[n]["text"]), []).append(n)
        groups += [
            {"items": [n, *found], "type": "same", "confident": True, "note": "原文相同"}
            for n in pair["new"]
            if (found := by_words.get(_same_words(items[n]["text"])))
        ]
    return groups


def store_repeats(
    db: HeronDB, run_id: str, pairs: list[dict[str, Any]], groups: list[Any], *, auto_confirm: bool
) -> None:
    """Keep the repeats found between the pass and what its cards had, for review with the others."""
    material = material_of(db)

    def change(run: dict[str, Any]) -> None:
        items = resolve_items(db, run, material)
        names = {c["cid"]: "\n".join([c["title"], *c["aliases"]]) for c in run["cards"]}
        decided = [(r["type"], r["status"], set(r["items"])) for r in material.repeats]
        found = run.setdefault("duplicates", [])
        seen = [set(d["ns"]) for d in found]
        for raw in groups:
            if not isinstance(raw, dict) or not isinstance(raw.get("items"), list):
                continue
            named = {n for n in raw["items"] if isinstance(n, int)}
            for pair in pairs:
                new, old = named & set(pair["new"]), named & set(pair["old"])
                ns = new | old
                if not new or not old or any(ns <= s for s in seen):
                    continue
                keys = {key_of(items[n]) for n in ns}
                kind = "differs" if raw.get("type") == "differs" else "same"
                if any(keys <= k and (status == "rejected" or t == kind) for t, status, k in decided):
                    continue
                # What one of them says beyond the others would be lost if they counted as the same.
                # The formula of the card's own subject is no more than its name.
                before = "\n".join([names[pair["cid"]], *(items[n]["text"] for n in old)])
                more = kind == "same" and any(text_check.unstated(items[n]["text"], before) for n in new)
                seen.append(ns)
                found.append(
                    {
                        "id": f"x{1 + sum(d['id'].startswith('x') for d in found)}", "ns": sorted(ns), "type": kind,
                        "confident": raw.get("confident") is True and not more, "cross": True,
                        "note": str(raw.get("note") or "").strip(), "status": "",
                    }
                )
        for pair in pairs:
            run.setdefault("compared", {}).setdefault(pair["cid"], []).append({"new": pair["new"], "old": pair["old"]})
        if auto_confirm:
            mapping_review.confirm_repeats_by_rule(db, run)

    update_run(db, run_id, change)


# ---- drafts ----
_STATE = re.compile(r"(?<![A-Za-z])([A-Z][a-z]?)(\s?\((?:VIII|VII|VI|V|IV|IX|X|III|II|I)\))")
render_citations = citations.render
_cited = citations.cited_numbers


def _groups(
    run: dict[str, Any], material: Material, items: dict[int, dict[str, Any]], among: Iterable[int]
) -> list[dict[str, Any]]:
    """The repeats among some items: what is confirmed to be the same, in this pass or another, and
    different values unless they were turned down."""
    numbers = {key_of(items[n]): n for n in among if n in items}
    found: dict[tuple[str, tuple[int, ...]], None] = {}
    for key in numbers:
        found["same", tuple(sorted(numbers[k] for k in material.same_as(key) if k in numbers))] = None
    for repeat in material.repeats:
        if repeat["type"] == "differs" and repeat["status"] == "approved":
            found["differs", tuple(sorted(numbers[k] for k in repeat["items"] if k in numbers))] = None
    for d in run.get("duplicates") or []:
        if d["type"] == "differs" and d.get("cross") and not d["status"]:
            found["differs", tuple(n for n in d["ns"] if n in numbers.values())] = None
    return [{"type": kind, "ns": list(ns)} for kind, ns in found if len(ns) > 1]


def card_material(
    db: HeronDB, run: dict[str, Any], cid: str, material: Material | None = None
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The approved items of a card with what other passes gave it, and the repeats among them."""
    material = material or material_of(db)
    items = resolve_items(db, run, material)
    numbers = [*_own_numbers(run, cid, approved=True), *run.get("beside", {}).get(cid, [])]
    mine = [items[n] for n in numbers if n in items and not items[n].get("gone")]
    return mine, _groups(run, material, items, [i["n"] for i in mine])


def has_material(run: dict[str, Any], cid: str) -> bool:
    return bool(_own_numbers(run, cid, approved=True))


def unsupported(markdown: str, items: list[dict[str, Any]]) -> list[str]:
    """Numbers and formulas in a draft that none of its items contains."""
    body = citations.LINK.sub(" ", citations.MARK.sub(" ", markdown))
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


def plan_update(db: HeronDB, run: dict[str, Any], cid: str) -> dict[str, Any]:
    """What the text of a card lacks, with the sources the program can add already in its blocks."""
    material = material_of(db)
    card_id = _included(run)[cid]["card_id"]
    text = material.text(card_id)
    items = resolve_items(db, run, material)
    numbers = {key_of(i): n for n, i in items.items()}
    known = {key_of(i): i for i in material.card(card_id)["items"]}
    states = {key: i["state"] for key, i in known.items()}

    def came_later(key: str) -> bool:
        return states.get(key) == "new" or (states.get(key) == "written" and key not in text.known)

    own = _own_numbers(run, cid, approved=True)
    beside = [n for n in run.get("beside", {}).get(cid, []) if n in items]
    # What this pass approved goes in even if it was left out before.
    wanted = [n for n in own if n in items]
    wanted += [n for n in beside if n not in own and came_later(key_of(items[n]))]
    wanted = [n for n in wanted if not known.get(key_of(items[n]), {}).get("cited")]
    blocks = updates.split(text)
    to_add, merged = [], []
    for n in wanted:
        same = material.same_as(key_of(items[n])) & text.cited
        (merged if same and updates.add_source(blocks, same, items[n]) else to_add).append(n)
    changed = [
        {"n": numbers[k], "was": text.known[k]["text"]}
        for k, state in states.items() if state == "changed" and k in numbers
    ]
    return {
        "base": text.body, "blocks": blocks, "items": items, "numbers": numbers, "to_add": to_add, "merged": merged,
        "changed": changed, "groups": _groups(run, material, items, {*own, *beside}),
    }


def _view_update(
    run: dict[str, Any], cid: str, draft: dict[str, Any], card_id: str, body: str, material: Material,
    items: dict[int, dict[str, Any]],
) -> dict[str, Any]:
    """What an update would do to the text, and what the program checked."""
    rendered = citations.render(draft["md"], items)
    segments = citations.compare(draft["base"], rendered)
    cited = citations.cited_keys(rendered)
    numbers = {key_of(i): n for n, i in items.items()}
    in_text = {numbers[k] for key in cited for k in material.same_as(key) if k in numbers}
    new = [n for n in [*draft["to_add"], *draft["merged"]] if n in items]
    touched = [s for s in segments if s["kind"] in ("added", "changed")]
    known = "\n".join([*(i["text"] for i in items.values()), *(s["before"] for s in touched)])
    unsupported_now = unsupported("\n\n".join(s["markdown"] for s in touched), [{"text": known}])
    groups = _groups(run, material, items, {*new, *(numbers[k] for k in cited if k in numbers)})
    settled = {k for s in touched for k in citations.cited_keys(s["markdown"])}
    books: dict[str, dict[str, Any]] = {}
    on_card = {*_own_numbers(run, cid, approved=True), *run.get("beside", {}).get(cid, [])}
    for n in sorted(on_card):
        item = items.get(n)
        if item and not item.get("gone"):
            count = books.setdefault(item["workspace_id"], {"book": item["book"], "total": 0, "new": 0, "same": 0})
            count["total"] += 1
            count["new"] += n in new
            count["same"] += n in draft["merged"]
    return {
        "segments": segments,
        "kept": {"total": len(citations.links(draft["base"])), "lost": citations.lost(draft["base"], rendered)},
        "added": {"total": len(new), "used": sum(n in in_text for n in new)},
        "unused": [items[n] for n in new if n not in in_text],
        "unsupported": unsupported_now,
        "differs": updates.differing(groups, in_text, set(new)),
        "changed_left": [
            {**items[c["n"]], "was": c["was"]} for c in draft["changed"]
            if c["n"] in items and key_of(items[c["n"]]) in cited - settled
        ],
        "books": sorted(books.values(), key=lambda b: b["new"] > 0),  # what was there first
        "outdated": not draft.get("written") and body != draft["base"],
    }


def draft_view(
    db: HeronDB, run: dict[str, Any], cid: str, card_id: str = "", body: str = "",
    material: Material | None = None,
) -> dict[str, Any] | None:
    draft = run["drafts"].get(cid)
    if not draft:
        return None
    material = material or material_of(db)
    shown = {k: v for k, v in draft.items() if k not in ("base", "hand", "ai", "to_add", "merged", "changed")}
    if "base" in draft:
        items = resolve_items(db, run, material)
        return {
            **shown, "read": bool(draft.get("read", False)), "update": True, "outside": 0,
            "rendered": citations.render(draft["md"], items), "before": draft["base"],
            **_view_update(run, cid, draft, card_id, body, material, items),
        }
    mine, groups = card_material(db, run, cid, material)
    cited = set(_cited(draft["md"]))
    for group in groups:
        if group["type"] == "same" and cited & set(group["ns"]):
            cited |= set(group["ns"])
    return {
        **shown,
        "read": bool(draft.get("read", False)),
        "update": False,
        "rendered": citations.render(draft["md"], {i["n"]: i for i in mine}),
        "unused": [i for i in mine if i["n"] not in cited],
        "unsupported": unsupported(draft["md"], mine),
        "differs": updates.differing(groups, cited, {i["n"] for i in mine}),
        # What replacing the card's text could lose.
        "outside": material_outside(db, card_id, mine) if card_id and body.strip() else 0,
    }


def save_draft(
    db: HeronDB, run_id: str, cid: str, markdown: str, model: str | None = None,
    update: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Keep a draft a model wrote, or without ``model`` the user's changes to one. ``update`` is what
    a draft knows that changes an existing text: ``base``, ``hand``, ``to_add``, ``merged``, ``changed``."""

    def change(run: dict[str, Any]) -> None:
        if cid not in _included(run):
            raise knowledge_store.NotFoundError("Card not found")
        old = run["drafts"].get(cid) or {}
        if model is None:
            run["drafts"][cid] = {
                "model": "", "read": False, **old, "md": markdown, "written": "",
                "edited": True,  # by the user, until a model writes it again
                "ai": old.get("ai", old.get("md", "")),
            }
        else:
            run["drafts"][cid] = {
                "md": markdown, "model": model, "written": "", "read": False, "edited": False, **(update or {}),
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


def _put_on_card(
    db: HeronDB, run: dict[str, Any], cid: str, card_id: str, draft: dict[str, Any], mode: str
) -> None:
    """Write a draft to its card, with what it was written from. The text it replaces is kept."""
    material = material_of(db)
    text = material.text(card_id)
    items = resolve_items(db, run, material)
    rendered = citations.render(draft["md"], items)
    body = f"{text.marked.rstrip()}\n\n---\n\n{rendered}" if mode == "append" and text.body.strip() else rendered
    cited = citations.cited_keys(body)
    updating = "base" in draft
    entries = dict(text.known) if updating or mode == "append" else {}
    left = (
        {key_of(i) for i in _view_update(run, cid, draft, card_id, text.body, material, items)["changed_left"]}
        if updating else set()
    )
    for n in dict.fromkeys([*_own_numbers(run, cid, approved=True), *run.get("beside", {}).get(cid, [])]):
        item = items.get(n)
        # An item that reads differently now but was not taken over still counts as changed.
        if item and not item.get("gone") and key_of(item) not in left:
            entries[key_of(item)] = source_entry(item, key_of(item) in cited)

    def blocks(markdown: str) -> list[str]:
        return [b for b in map(citations.plain, citations.split_blocks(citations.render(markdown, items))[0]) if b.strip()]

    hand = [b for block in draft.get("hand", []) for b in blocks(block)]
    if draft.get("edited"):
        by_model = set(blocks(draft.get("ai", "")))
        hand += [b for b in blocks(draft["md"]) if b not in by_model]
    if mode == "append":
        hand += text.hand
    knowledge_store.write_text(
        db, card_id, body, {"items": list(entries.values()), "hand": list(dict.fromkeys(hand))},
        before=text.sources, expected=draft["base"] if updating else text.body,
    )


def write_draft(db: HeronDB, run_id: str, cid: str, mode: str) -> dict[str, Any]:
    """Put a draft on its card: ``replace`` the text, ``append`` to it, or ``keep`` it."""

    def change(run: dict[str, Any]) -> None:
        card = _included(run).get(cid)
        draft = run["drafts"].get(cid)
        if not card or not draft:
            raise knowledge_store.NotFoundError("There is no draft for this card")
        if draft.get("written"):
            raise ValueError("This draft has already been decided.")
        if knowledge_store.get_card_body(db, card["card_id"]) is None:
            raise knowledge_store.NotFoundError("Card not found")
        if mode not in (*WRITTEN, "keep") or (mode == "append" and "base" in draft):
            raise ValueError(f"Unknown mode: {mode}")
        if mode != "keep":
            _put_on_card(db, run, cid, card["card_id"], draft, mode)
        draft["written"] = mode

    return update_run(db, run_id, change)


def write_drafts_many(db: HeronDB, run_id: str, cids: list[str]) -> tuple[int, list[str]]:
    """Write selected drafts. Left out are those that would replace a text they do not know."""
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
            if current != draft["base"] if "base" in draft else current.strip():
                skipped_existing.append(cid)
                continue
            _put_on_card(db, run, cid, card["card_id"], draft, "replace")
            draft["written"] = "replace"
            written_count += 1

    update_run(db, run_id, change)
    return written_count, skipped_existing


# ---- bringing a text up to date ----
def create_update(db: HeronDB, card_id: str) -> dict[str, Any]:
    """A pass that starts at its last step: one card with what its text lacks, all confirmed before."""
    card = knowledge_store.get_card(db, card_id)
    if card is None:
        raise knowledge_store.NotFoundError("Card not found")
    material = material_of(db)
    keys = {
        key_of(i): i["state"] for i in material.card(card_id)["items"]
        if i["state"] in ("new", "changed", "unused") and not i["blocked"]
    }
    refs = [ref for ref in material.refs(card_id) if mapping_review.item_key(ref) in keys]
    if not refs:
        raise ValueError("这张卡片没有可以补进短文的材料。")
    units = {
        (r["module"], r["kind"], r["workspace_id"], r["key"]): {k: r[k] for k in ("module", "kind", "workspace_id", "key")}
        for r in refs
    }
    state = mapping_review.choose_units(db, list(units.values()))
    items = [ref for ref in state["items"] if mapping_review.item_key(ref) in keys]
    items = [{**ref, "n": n} for n, ref in enumerate(items, start=1)]
    home = {"cids": ["k1"], "confident": True, "approved": True, "reason": "", "dropped": False}
    return _STORE.create(
        db,
        {
            "sections": state["sections"], "items": items, "chat": [], "confirmed": True, "assigned": True,
            "cards": [
                {
                    "cid": "k1", "title": card["title"], "aliases": card["aliases"], "parent": "",
                    "existing_id": card_id, "existing_title": card["title"], "as_new": False, "covers": "",
                    "ns": [], "include": True, "card_id": card_id,
                }
            ],
            "assignments": {str(ref["n"]): dict(home) for ref in items},
            "duplicates": [], "drafts": {}, "update_of": card_id,
            # These were compared with the rest of the text before they went into it.
            "in_text": [ref["n"] for ref in items if keys[mapping_review.item_key(ref)] == "changed"],
        },
    )


def view(db: HeronDB, run_id: str) -> dict[str, Any]:
    """Everything the page shows, with items and card texts as they are now."""
    run = get_run(db, run_id)
    material = material_of(db)
    items = resolve_items(db, run, material)
    own = {ref["n"] for ref in run["items"]}
    cards = []
    for card in run["cards"]:
        body = knowledge_store.get_card_body(db, card["card_id"]) if card["card_id"] else None
        if body is None and card["existing_id"]:
            body = knowledge_store.get_card_body(db, card["existing_id"])
        draft = draft_view(db, run, card["cid"], card["card_id"], body or "", material)
        cards.append({**card, "body": body or "", "draft": draft})
    return {
        **{k: run[k] for k in ("id", "sections", "chat", "confirmed", "assignments", "duplicates", "assigned")},
        "update_of": run.get("update_of", ""),
        "items": [items[n] for n in sorted(items) if n in own],
        # What the cards had before, for the repeats that name it.
        "others": [items[n] for n in sorted(items) if n not in own],
        "missing": len(own - set(items)),
        "by_rule": mapping_review.count_by_rule(db, run, TARGETS, run["assignments"], items),
        "cards": cards,
    }


def sync_runs_on_transfer(
    db: HeronDB,
    from_card_id: str,
    to_card_id: str,
    to_card_title: str,
    moved_keys: Iterable[str],
    copied_keys: Iterable[str],
) -> list[str]:
    """Sync kg_runs records after material transfer without modifying drafts."""
    copied_set = {str(k).strip() for k in copied_keys if str(k).strip()}
    moved_set = {str(k).strip() for k in moved_keys if str(k).strip()} - copied_set
    if not moved_set and not copied_set:
        return []

    warnings: list[str] = []
    try:
        runs = _STORE.list(db)
    except Exception as exc:
        logger.warning("Failed to list kg_runs while syncing transfer %s -> %s: %s", from_card_id, to_card_id, exc)
        return [f"映射记录同步失败：{exc}"]

    for run_snapshot in runs:
        run_id = run_snapshot["id"]

        def change_run(run: dict[str, Any]) -> None:
            from_entry = next((c for c in run.get("cards", []) if c.get("card_id") == from_card_id), None)
            if not from_entry:
                return
            key_to_run_n = {
                mapping_review.item_key(ref): ref["n"]
                for ref in [*run.get("items", []), *run.get("others", [])]
            }
            moved_ns = {key_to_run_n[k] for k in moved_set if k in key_to_run_n}
            copied_ns = {key_to_run_n[k] for k in copied_set if k in key_to_run_n}
            affected_ns = moved_ns | copied_ns
            if not affected_ns:
                return

            from_cid = from_entry["cid"]
            to_entry = next((c for c in run.get("cards", []) if c.get("card_id") == to_card_id), None)
            if to_entry is None:
                existing_cids = {c["cid"] for c in run["cards"]}
                to_cid = f"{from_cid}_t1"
                seq = 1
                while to_cid in existing_cids:
                    seq += 1
                    to_cid = f"{from_cid}_t{seq}"
                to_entry = {
                    "cid": to_cid,
                    "title": to_card_title,
                    "aliases": [],
                    "parent": from_entry.get("parent") or "",
                    "existing_id": to_card_id,
                    "existing_title": to_card_title,
                    "as_new": False,
                    "covers": "",
                    "ns": [],
                    "include": True,
                    "card_id": to_card_id,
                }
                run["cards"].append(to_entry)
            to_cid = to_entry["cid"]

            assignments = run.setdefault("assignments", {})
            for run_n in sorted(affected_ns):
                n_str = str(run_n)
                if n_str not in assignments:
                    continue
                h = assignments[n_str]
                cur_cids = list(h.get("cids") or [])
                if from_cid not in cur_cids:
                    continue
                if run_n in copied_ns:
                    h["cids"] = list(dict.fromkeys([*cur_cids, to_cid]))
                else:
                    h["cids"] = list(dict.fromkeys([*(cid for cid in cur_cids if cid != from_cid), to_cid]))

            if isinstance(from_entry.get("ns"), list) and moved_ns:
                from_entry["ns"] = [n for n in from_entry["ns"] if n not in moved_ns]
            to_ns = list(to_entry.get("ns") or [])
            to_entry["ns"] = list(dict.fromkeys([*to_ns, *sorted(affected_ns)]))

        try:
            update_run(db, run_id, change_run)
        except Exception as exc:
            logger.warning("Failed to sync kg_run %s after transfer %s -> %s: %s", run_id, from_card_id, to_card_id, exc)
            warnings.append(f"映射记录 {run_id} 同步失败：{exc}")

    return warnings


def sync_runs_on_merge(
    db: HeronDB,
    source_id: str,
    target_id: str,
    target_title: str,
) -> list[str]:
    """Sync kg_runs records after merging ``source_id`` into ``target_id`` without modifying drafts."""
    warnings: list[str] = []
    try:
        runs = _STORE.list(db)
    except Exception as exc:
        logger.warning("Failed to list kg_runs while syncing merge %s -> %s: %s", source_id, target_id, exc)
        return [f"映射记录同步失败：{exc}"]

    for run_snapshot in runs:
        run_id = run_snapshot["id"]

        def change_run(run: dict[str, Any]) -> None:
            cards = run.get("cards", [])
            src_entries = [
                c for c in cards if c.get("card_id") == source_id or c.get("existing_id") == source_id
            ]
            if not src_entries:
                return
            dst_entries = [
                c for c in cards if c.get("card_id") == target_id or c.get("existing_id") == target_id
            ]
            if not dst_entries:
                for se in src_entries:
                    if se.get("card_id") == source_id:
                        se["card_id"] = target_id
                    se["existing_id"] = target_id
                    se["existing_title"] = target_title
                return

            dst_entry = next((c for c in dst_entries if c.get("include", True)), dst_entries[0])
            dst_cid = dst_entry["cid"]
            if any(c.get("include", True) for c in src_entries):
                dst_entry["include"] = True
            if any(c.get("card_id") == source_id for c in src_entries) and not dst_entry.get("card_id"):
                dst_entry["card_id"] = target_id
            if dst_entry.get("existing_id") == target_id or dst_entry.get("card_id") == target_id:
                dst_entry["existing_id"] = target_id
                dst_entry["existing_title"] = target_title

            assignments = run.setdefault("assignments", {})
            beside = run.get("beside")
            src_cids = {se["cid"] for se in src_entries if se["cid"] != dst_cid}
            if src_cids:
                for h in assignments.values():
                    for field_name in ("cids", "approved_cids", "stale_cids", "rejected_cids", "confident_cids", "auto_cids"):
                        raw_list = h.get(field_name)
                        if isinstance(raw_list, list) and any(c in src_cids for c in raw_list):
                            h[field_name] = list(
                                dict.fromkeys(dst_cid if c in src_cids else c for c in raw_list)
                            )
                    notes = h.get("notes")
                    if isinstance(notes, dict):
                        for scid in src_cids:
                            if scid in notes:
                                note_val = notes.pop(scid)
                                if dst_cid not in notes and note_val:
                                    notes[dst_cid] = note_val

                for se in src_entries:
                    scid = se["cid"]
                    if scid == dst_cid:
                        continue
                    dst_ns = list(dst_entry.get("ns") or [])
                    dst_entry["ns"] = list(dict.fromkeys([*dst_ns, *(se.get("ns") or [])]))
                    if isinstance(beside, dict) and scid in beside:
                        src_beside = beside.pop(scid)
                        dst_beside = list(beside.get(dst_cid) or [])
                        beside[dst_cid] = list(dict.fromkeys([*dst_beside, *(src_beside or [])]))
                    for other_c in cards:
                        if other_c.get("parent") == scid:
                            other_c["parent"] = "" if other_c["cid"] == dst_cid else dst_cid
                    se["include"] = False
                    se["card_id"] = ""
                    se["existing_id"] = target_id
                    se["existing_title"] = target_title

        try:
            update_run(db, run_id, change_run)
        except Exception as exc:
            logger.warning("Failed to sync kg_run %s after merging %s -> %s: %s", run_id, source_id, target_id, exc)
            warnings.append(f"映射记录 {run_id} 同步失败：{exc}")

    return warnings

