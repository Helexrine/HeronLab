"""One pass of mapping textbook items onto knowledge cards (ADR-011, ADR-007).

A run keeps the card list, the proposed homes and duplicates of the items and
the drafts, with what the user has decided. Items are read live through
``material_items``; approved homes go to ``mapping_store``; cards and their
text go through ``knowledge_store``. Nothing reaches the graph unapproved.
"""
from __future__ import annotations

import json
import re
import threading
import unicodedata
import uuid
from pathlib import Path
from typing import Any, Callable

from backend.core import mapping_store, material_items
from backend.core.db import HeronDB, utc_now

from . import store as knowledge_store

SOURCE_TYPE = "textbook_kp"
NEW_BRANCH = "下级"
_lock = threading.RLock()
_CJK = re.compile(r"[\u3400-\u9fff]")


# ---- storage ----
def _read(db: HeronDB, run_id: str) -> dict[str, Any]:
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM kg_runs WHERE id = ?", (run_id,)).fetchone()
    if row is None:
        raise knowledge_store.NotFoundError("Mapping run not found")
    return {**json.loads(row["state_json"]), "id": run_id, "created_at": row["created_at"]}


def get_run(db: HeronDB, run_id: str) -> dict[str, Any]:
    with _lock:
        return _read(db, run_id)


def update_run(db: HeronDB, run_id: str, change: Callable[[dict[str, Any]], Any]) -> dict[str, Any]:
    """Read, change and write one run without another change getting in between."""
    with _lock:
        run = _read(db, run_id)
        change(run)
        state = {k: v for k, v in run.items() if k not in ("id", "created_at")}
        with db.connect() as conn:
            conn.execute(
                "UPDATE kg_runs SET state_json = ?, updated_at = ? WHERE id = ?",
                (json.dumps(state, ensure_ascii=False), utc_now(), run_id),
            )
    return run


def list_runs(db: HeronDB) -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute("SELECT * FROM kg_runs ORDER BY created_at DESC, rowid DESC").fetchall()
    result = []
    for row in rows:
        state = json.loads(row["state_json"])
        result.append(
            {
                "id": row["id"],
                "created_at": row["created_at"],
                "sections": [f"{s['book']} {s['code'] or s['title']}".strip() for s in state["sections"]],
                "confirmed": state["confirmed"],
            }
        )
    return result


def delete_run(db: HeronDB, run_id: str) -> None:
    """Forget the working state; cards, text and approved mappings stay."""
    with db.connect() as conn:
        conn.execute("DELETE FROM kg_runs WHERE id = ?", (run_id,))


# ---- material ----
def _workspace_dir(db: HeronDB, workspace_id: str) -> Path:
    workspace = db.get_workspace(workspace_id)
    if not workspace:
        raise knowledge_store.NotFoundError("Textbook not found")
    return Path(workspace["workspace_path"])


def create_run(db: HeronDB, sections: list[dict[str, str]]) -> dict[str, Any]:
    chosen: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    for ref in sections:
        workspace = db.get_workspace(ref["workspace_id"])
        if not workspace:
            raise knowledge_store.NotFoundError("Textbook not found")
        data = material_items.load(Path(workspace["workspace_path"]), ref["key"])
        if data is None:
            raise ValueError("Extract every chosen section first.")
        chosen.append(
            {
                "workspace_id": workspace["id"],
                "book": workspace["title"],
                "key": data["key"],
                **{k: data[k] for k in ("code", "title", "page_start", "page_end")},
                "count": len(data["items"]),
            }
        )
        items += [
            {"n": 0, "workspace_id": workspace["id"], "key": data["key"], "item_id": i["id"]}
            for i in data["items"]
        ]
    if not items:
        raise ValueError("Choose at least one section.")
    for number, item in enumerate(items, start=1):
        item["n"] = number
    run_id = f"kgr-{uuid.uuid4().hex[:12]}"
    state = {
        "sections": chosen, "items": items, "cards": [], "chat": [], "confirmed": False,
        "assignments": {}, "duplicates": [], "assigned": False, "drafts": {},
    }
    now = utc_now()
    with db.connect() as conn:
        conn.execute(
            "INSERT INTO kg_runs (id, state_json, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (run_id, json.dumps(state, ensure_ascii=False), now, now),
        )
    return get_run(db, run_id)


def short_books(run: dict[str, Any]) -> dict[str, str]:
    """``H`` for Housecroft in citations, the full title where initials collide."""
    titles = {s["workspace_id"]: s["book"] for s in run["sections"]}
    initials = [t.strip()[:1].upper() for t in titles.values()]
    return {
        ws: t.strip()[:1].upper() if initials.count(t.strip()[:1].upper()) == 1 else t
        for ws, t in titles.items()
    }


def resolve_items(db: HeronDB, run: dict[str, Any]) -> dict[int, dict[str, Any]]:
    """The run's items as they read now, by number; replaced ones are left out."""
    books = {s["workspace_id"]: s["book"] for s in run["sections"]}
    short = short_books(run)
    cache: dict[tuple[str, str], dict[str, dict[str, Any]]] = {}
    result: dict[int, dict[str, Any]] = {}
    for ref in run["items"]:
        place = (ref["workspace_id"], ref["key"])
        if place not in cache:
            try:
                data = material_items.load(_workspace_dir(db, place[0]), place[1])
            except knowledge_store.NotFoundError:
                data = None
            cache[place] = {i["id"]: i for i in material_items.view(data)} if data else {}
        item = cache[place].get(ref["item_id"])
        if item:
            result[ref["n"]] = {
                **item,
                "n": ref["n"],
                "workspace_id": place[0],
                "book": books[place[0]],
                "short": short[place[0]],
            }
    return result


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


def store_proposal(db: HeronDB, run_id: str, answer: dict[str, Any]) -> dict[str, Any]:
    """The model's homes and duplicates. Every item is kept, with a home or without."""

    def change(run: dict[str, Any]) -> None:
        cards = _included(run)
        numbers = {i["n"] for i in run["items"]}
        homes: dict[str, dict[str, Any]] = {
            str(n): {"cids": [], "confident": False, "approved": False, "reason": "AI 没有处理", "dropped": False}
            for n in numbers
        }
        for raw in answer.get("assignments") or []:
            if not isinstance(raw, dict) or raw.get("item") not in numbers:
                continue
            cids = list(dict.fromkeys(c for c in raw.get("cards") or [] if c in cards))
            if cids:
                homes[str(raw["item"])].update(cids=cids, confident=raw.get("confident") is True, reason="")
        for raw in answer.get("unassigned") or []:
            if isinstance(raw, dict) and raw.get("item") in numbers and not homes[str(raw["item"])]["cids"]:
                homes[str(raw["item"])]["reason"] = str(raw.get("reason") or "").strip()
        duplicates, used = [], set()
        for raw in answer.get("duplicates") or []:
            if not isinstance(raw, dict):
                continue
            ns = sorted({n for n in raw.get("items") or [] if n in numbers and n not in used})
            if len(ns) < 2:
                continue
            used.update(ns)
            duplicates.append(
                {
                    "id": f"d{len(duplicates) + 1}",
                    "ns": ns,
                    "type": "differs" if raw.get("type") == "differs" else "same",
                    "confident": raw.get("confident") is True,
                    "note": str(raw.get("note") or "").strip(),
                    "status": "",
                }
            )
        run["assignments"], run["duplicates"], run["assigned"] = homes, duplicates, True
        _sync_mappings(db, run, numbers)

    return update_run(db, run_id, change)


def _sync_mappings(db: HeronDB, run: dict[str, Any], numbers: set[int]) -> None:
    """Make the shared mapping table say what was approved for these items."""
    cards = _included(run)
    refs = {i["n"]: i for i in run["items"]}
    rows: list[dict[str, Any]] = []
    for n in numbers:
        ref, home = refs[n], run["assignments"].get(str(n)) or {}
        wanted = (
            [cards[c]["card_id"] for c in home.get("cids", []) if c in cards]
            if home.get("approved") and not home.get("dropped")
            else []
        )
        for row in mapping_store.list_by_source(
            db, source_type=SOURCE_TYPE, source_id=ref["item_id"], target_type="kg_entry"
        ):
            if row["target_id"] not in wanted and row["status"] != "rejected":
                mapping_store.update_status(db, row["id"], "rejected")
        rows += [
            {
                "source_type": SOURCE_TYPE,
                "source_workspace_id": ref["workspace_id"],
                "source_id": ref["item_id"],
                "target_type": "kg_entry",
                "target_id": card_id,
                "match_level": "direct",
                "role": "primary" if order == 0 else "secondary",
                "status": "confirmed",
                "evidence": {"run_id": run["id"]},
            }
            for order, card_id in enumerate(wanted)
        ]
    mapping_store.upsert_mappings(db, rows, preserve_rejected=False)


def change_homes(
    db: HeronDB, run_id: str, action: str, numbers: list[int], cids: list[str], cid: str = ""
) -> dict[str, Any]:
    """Approve, move, take out or discard items."""

    def change(run: dict[str, Any]) -> None:
        cards = _included(run)
        chosen = {n for n in numbers if str(n) in run["assignments"]}
        for n in chosen:
            home = run["assignments"][str(n)]
            if action == "approve":
                if home["cids"]:
                    home.update(approved=True, dropped=False)
            elif action == "remove":
                home["cids"] = [c for c in home["cids"] if c != cid]
                home["approved"] = home["approved"] and bool(home["cids"])
                if not home["cids"]:
                    home["reason"] = "已移出"
            elif action == "set":
                wanted = [c for c in dict.fromkeys(cids) if c in cards]
                # A home the user chose needs no second approval.
                home.update(cids=wanted, approved=bool(wanted), dropped=False, confident=True)
            elif action == "drop":
                home.update(cids=[], approved=False, dropped=True)
            elif action == "restore":
                home.update(dropped=False)
            else:
                raise ValueError(f"Unknown action: {action}")
        _sync_mappings(db, run, chosen)

    return update_run(db, run_id, change)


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
        for n in numbers:
            home = run["assignments"].get(str(n))
            if home:
                home.update(cids=[cid], approved=True, dropped=False, confident=True)
        _sync_mappings(db, run, {n for n in numbers if str(n) in run["assignments"]})

    return update_run(db, run_id, change)


def change_duplicates(db: HeronDB, run_id: str, ids: list[str], action: str) -> dict[str, Any]:
    def change(run: dict[str, Any]) -> None:
        for duplicate in run["duplicates"]:
            if duplicate["id"] not in ids:
                continue
            if action == "approve":
                duplicate["status"] = "approved"
            elif action == "reject":
                duplicate["status"] = "rejected"
            elif action in ("same", "differs"):
                duplicate["type"], duplicate["status"] = action, ""
            else:
                raise ValueError(f"Unknown action: {action}")

    return update_run(db, run_id, change)


# ---- drafts ----
_MARK = re.compile(r"\[#\s*(\d+(?:\s*,\s*#?\s*\d+)*)\s*\]")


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


def _cited(markdown: str) -> list[int]:
    return [int(n) for group in _MARK.findall(markdown) for n in re.findall(r"\d+", group)]


def render_citations(markdown: str, items: dict[int, dict[str, Any]]) -> str:
    """``[#3,7]`` becomes links to the pages of items 3 and 7, written by the program."""

    def links(match: re.Match[str]) -> str:
        places: dict[tuple[str, int], str] = {}
        for n in map(int, re.findall(r"\d+", match.group(1))):
            item = items.get(n)
            if item:
                places.setdefault(
                    (item["workspace_id"], item["page"]),
                    f"[{item['short']} p. {item['page']}](#src/{item['workspace_id']}/{item['page']})",
                )
        return " ".join(places.values()) or match.group(0)

    return _MARK.sub(links, markdown)


_FORMULA = re.compile(r"(?<![A-Za-z])(?:\[?[A-Z][a-z]?\d*\]?){1,}(?:\d*[+\-−](?![A-Za-z0-9]))?")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _facts(text: str) -> tuple[set[str], set[str]]:
    """Numbers and chemical formulas of a text, with notation differences folded away."""
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\\(?:mathrm|text|ce|mathbf|mathit)\b", "", text)
    text = re.sub(r"\\(?:times|cdot)", "×", text)
    text = re.sub(r"\\[A-Za-z]+", " ", text)
    text = re.sub(r"[${}_^\\]", "", text).replace("−", "-")
    text = re.sub(r"(?<=\d)[ ,](?=\d{3}(?!\d))", "", text)  # 20 260 and 20,260
    formulas = set()
    for match in _FORMULA.finditer(text):
        word = match.group(0).replace("[", "").replace("]", "")
        if re.search(r"\d|[+\-]$", word) and re.search(r"[A-Z]", word):
            formulas.add(word)
    rest = _FORMULA.sub(lambda m: " " if m.group(0).replace("[", "").replace("]", "") in formulas else m.group(0), text)
    return set(_NUMBER.findall(rest)), formulas


def unsupported(markdown: str, items: list[dict[str, Any]]) -> list[str]:
    """Numbers and formulas in a draft that none of its items contains."""
    body = _MARK.sub(" ", markdown)
    body = re.sub(r"(?m)^\s*(?:#{1,6}\s*)?\d+[.)]\s", " ", body)  # list and heading numbers
    numbers, formulas = _facts(body)
    known_numbers, known_formulas = _facts("\n".join(i["text"] for i in items))
    return sorted(numbers - known_numbers) + sorted(formulas - known_formulas)


def draft_view(db: HeronDB, run: dict[str, Any], cid: str) -> dict[str, Any] | None:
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
        "rendered": render_citations(draft["md"], by_number),
        "unused": [i for i in mine if i["n"] not in cited],
        "unsupported": unsupported(draft["md"], mine),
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
        }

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


def view(db: HeronDB, run_id: str) -> dict[str, Any]:
    """Everything the page shows, with items and card texts as they are now."""
    run = get_run(db, run_id)
    items = resolve_items(db, run)
    cards = []
    for card in run["cards"]:
        body = knowledge_store.get_card_body(db, card["card_id"]) if card["card_id"] else None
        if body is None and card["existing_id"]:
            body = knowledge_store.get_card_body(db, card["existing_id"])
        cards.append({**card, "body": body or "", "draft": draft_view(db, run, card["cid"])})
    return {
        **{k: run[k] for k in ("id", "sections", "chat", "confirmed", "assignments", "duplicates", "assigned")},
        "items": [items[n] for n in sorted(items)],
        "missing": len(run["items"]) - len(items),
        "cards": cards,
    }
