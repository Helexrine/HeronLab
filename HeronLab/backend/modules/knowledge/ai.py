"""The model calls of a mapping run, their editable prompts and their settings.

The prompts say what to do; the answer format is appended here, so that editing
a prompt cannot break the program's reading or checking of the answer.
"""
from __future__ import annotations

import asyncio
import json
import time
from typing import Any, Callable, Protocol

from backend.core.db import HeronDB
from backend.core.jobs import JobError
from backend.core.text_models import text_model_name

from . import runs as kg_runs
from . import store as knowledge_store
from . import updates
from .material import book_names

MODULE_ID = "knowledge"
STEPS = ("card", "assign", "draft")
_BOOL_DEFAULTS = {
    "review_unsure_duplicates": False,
    "prompt_write_all_after_review": True,
}
_ENUM_DEFAULTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "related_display_mode": ("auto", ("auto", "direct", "branch")),
    "reader_header_style": ("two-row", ("two-row", "single-row")),
}
_INT_DEFAULTS: dict[str, tuple[int, int, int]] = {
    "related_collapse_threshold": (6, 1, 50),
}
DEFAULT_AGENT_GUARDRAILS: dict[str, Any] = {
    "cross_workspace_search_enabled": True,
    "cross_workspace_search_limit": 10,
    "cross_workspace_read_mode": "capped_auto",
    "cross_workspace_read_max_cards": 3,
    "cross_workspace_read_max_chars": 4000,
    "cross_workspace_write_mode": "ask",
    "material_search_limit": 12,
    "material_read_max_chars": 4000,
    "focus_max_open_cards": 4,
}
_GUARDRAIL_BOOLS = ("cross_workspace_search_enabled",)
_GUARDRAIL_ENUMS: dict[str, tuple[str, tuple[str, ...]]] = {
    "cross_workspace_read_mode": ("capped_auto", ("capped_auto", "always_ask", "disabled")),
    "cross_workspace_write_mode": ("ask", ("ask", "disabled", "auto")),
}
_GUARDRAIL_INTS: dict[str, tuple[int, int, int]] = {
    "cross_workspace_search_limit": (10, 1, 50),
    "cross_workspace_read_max_cards": (3, 1, 20),
    "cross_workspace_read_max_chars": (4000, 500, 10000),
    "material_search_limit": (12, 1, 50),
    "material_read_max_chars": (4000, 500, 10000),
    "focus_max_open_cards": (4, 1, 6),
}

DEFAULT_PROMPTS = {
    "card": """You plan knowledge cards for the items below, which come from one or more textbooks.
- A card is one subject a learner would look up, such as a substance, a process or a general rule.
- Give a subject its own card when it has its own logic or other cards will refer to it; otherwise keep it inside the card it belongs to.
- Card titles are in English. Arrange cards in levels with `parent`.
- Reuse an existing card instead of making a second one for the same subject, also when it is named in another language.
- A comparison across a group belongs to the group card, not to each member.""",
    "assign": """Assign every item to one or more cards from the approved list.
- A comparison across the group belongs to the group card, not to each substance.
- Do not drop an item. If no card fits, list it as unassigned and say why.

Then point out items that state the same thing.
- "same": equal meaning, also when the units differ.
- "differs": same quantity, different value.
- Only return item numbers. Never rewrite an item.""",
    "draft": """Write the text of one knowledge card in English from its items.
- Organise by theme with short paragraphs, lists and tables; lead each paragraph with a bold keyword.
- Use only what the items say. Do not add facts, numbers or formulas of your own.
- State things that are the same once. Where books give different values, show them side by side and do not choose.
- Use every item.
- For chemical structural formulas or reaction schemes, you may use ```smiles or ```chem code blocks when chemical structures are described.""",
}

_FORMATS = {
    "card": """
Answer with JSON only:
{"cards": [{"title": "Ammonia", "aliases": ["NH3"], "parent": "Group 15 hydrides", "existing": "氨",
            "covers": "structure, basicity", "items": [1, 2]}],
 "reply": "..."}
`existing` is the title of the existing card this one is, or null. `parent` is the title of a card in
this list or of an existing card, or null. `items` are the numbers of the items the card would hold.
`reply` explains the choice of granularity in two sentences, in Chinese.""",
    "assign": """
Answer with JSON only:
{"assignments": [{"item": 1, "cards": ["k2"], "confident": true}],
 "unassigned": [{"item": 9, "reason": "..."}],
 "duplicates": [{"items": [3, 17], "type": "same|differs", "confident": true, "note": "..."}]}
`cards` are card ids from the list, the main one first. `confident` is true only if there is no doubt.
Write `reason` and `note` in Chinese.""",
    "draft": """
Answer with JSON only: {"markdown": "..."}
After every sentence, list entry or table cell, cite the items it comes from as [#3] or [#3,17], with the
item numbers given. Do not write page numbers or book names as citations; the program adds them.
Write formulas in LaTeX between $ signs. When chemical structures or reactions are present, you may include ```smiles or ```chem code blocks. Do not repeat the card title as a heading.""",
}

# Steps the user does not set up: the step whose model they take, and their prompt.
_WITHIN = {
    "compare": ("assign", """For each card you get items from the card's older material (OLD) and items that are about to join
it (NEW), mostly from another book. Find the NEW items that repeat OLD ones.
- "same": every fact in the NEW item is also in the OLD items it is matched with, also when units, notation or
  wording differ. If the NEW item says anything more, it is not the same.
- "differs": both give the same quantity for the same thing, but the values disagree beyond rounding.
- Most items repeat nothing; leave those out."""),
    "update": ("draft", """You add new material to a knowledge card that already has a text. Do not rewrite it.
- The text is given in numbered blocks. Your answer is a list of edits; blocks you do not mention stay as they are.
- Put new statements into new blocks at the place where they belong by theme, or replace a block if the new
  statement belongs inside it, such as a new row of a table.
- A replaced block keeps everything it said and every citation it had, literally. Blocks marked as locked were
  written by the user: never replace them.
- Do not repeat what the text already says.
- Where a new item gives another value than the text, state both side by side with their sources and do not choose.
- Where an item in the text was corrected, correct the statement, unless its block is locked.
- Use every new item. Use only what the items say; do not add facts, numbers or formulas of your own.
- Write in the language and style of the text, with short paragraphs, lists, tables, and ```smiles / ```chem code blocks for chemical structures when applicable."""),
}
_FORMATS |= {
    "compare": """
Answer with JSON only:
{"repeats": [{"items": [3, 17], "type": "same|differs", "confident": true, "note": "..."}]}
Every entry names at least one NEW and one OLD item of the same card. `confident` is true only if there is no
doubt. If nothing repeats, the list is empty. Write `note` in Chinese.""",
    "update": """
Answer with JSON only:
{"edits": [{"after": 3, "markdown": "..."}, {"replace": 5, "markdown": "..."}]}
`after` puts a new block below block B3, and 0 puts it at the top; `replace` exchanges block B5. Do not write the
block numbers into the text. After every sentence, list entry or table cell, cite the items it comes from as [#3]
or [#3,17]. Do not write page numbers or book names as citations; the program adds them. Links that are already in
a block stay as they are. Write formulas in LaTeX between $ signs. You may use ```smiles or ```chem code blocks for chemical structures.""",
}


class ChatClient(Protocol):
    async def chat_json(self, profile_id: str, system_prompt: str, user_prompt: str, **kwargs: Any) -> Any: ...


def normalize_agent_guardrails(raw: Any) -> dict[str, Any]:
    """Normalize and clamp knowledge Agent guardrail settings with defaults for missing keys."""
    src = raw if isinstance(raw, dict) else {}
    out: dict[str, Any] = dict(DEFAULT_AGENT_GUARDRAILS)
    for key in _GUARDRAIL_BOOLS:
        if key not in src:
            continue
        val = src[key]
        if isinstance(val, str):
            out[key] = val.strip().lower() in ("on", "true", "1")
        else:
            out[key] = bool(val)
    for key, (default, allowed) in _GUARDRAIL_ENUMS.items():
        if key not in src:
            continue
        val = str(src[key] or "").strip()
        out[key] = val if val in allowed else default
    for key, (default, lo, hi) in _GUARDRAIL_INTS.items():
        if key not in src:
            continue
        try:
            num = int(src[key])
        except (TypeError, ValueError):
            num = default
        out[key] = max(lo, min(hi, num))
    return out


def get_agent_guardrails(db: HeronDB) -> dict[str, Any]:
    saved = db.get_tool_settings(MODULE_ID, {})
    return normalize_agent_guardrails(saved.get("agent_guardrails"))


def get_settings(db: HeronDB) -> dict[str, Any]:
    defaults: dict[str, Any] = {f"{step}_{key}": "" for step in STEPS for key in ("profile_id", "prompt")}
    defaults["auto_confirm"] = "on"
    defaults.update(_BOOL_DEFAULTS)
    defaults.update({k: v[0] for k, v in _ENUM_DEFAULTS.items()})
    defaults.update({k: v[0] for k, v in _INT_DEFAULTS.items()})
    defaults["agent_guardrails"] = dict(DEFAULT_AGENT_GUARDRAILS)
    settings = db.get_tool_settings(MODULE_ID, defaults)
    for key in _BOOL_DEFAULTS:
        raw = settings.get(key)
        if isinstance(raw, str):
            settings[key] = raw.strip().lower() in ("on", "true", "1")
        else:
            settings[key] = bool(raw)
    for key, (default, allowed) in _ENUM_DEFAULTS.items():
        val = str(settings.get(key) or "").strip()
        settings[key] = val if val in allowed else default
    for key, (default, lo, hi) in _INT_DEFAULTS.items():
        try:
            num = int(settings.get(key))
        except (TypeError, ValueError):
            num = default
        settings[key] = max(lo, min(hi, num))
    settings["agent_guardrails"] = normalize_agent_guardrails(settings.get("agent_guardrails"))
    settings["book_names"] = book_names(db)
    return settings


def save_settings(db: HeronDB, patch: dict[str, Any]) -> dict[str, Any]:
    current = get_settings(db)
    for key, value in patch.items():
        if key == "book_names" and isinstance(value, dict):
            current[key] = _checked_names(value)
            continue
        if key == "agent_guardrails" and isinstance(value, dict):
            merged = {**current["agent_guardrails"], **value}
            current[key] = normalize_agent_guardrails(merged)
            continue
        if key not in current:
            continue
        if key in _BOOL_DEFAULTS:
            if isinstance(value, bool):
                current[key] = value
            elif isinstance(value, str) and value.strip().lower() in ("on", "off", "true", "false"):
                current[key] = value.strip().lower() in ("on", "true")
            continue
        if key in _ENUM_DEFAULTS:
            default, allowed = _ENUM_DEFAULTS[key]
            val = str(value).strip() if value is not None else default
            if val in allowed:
                current[key] = val
            continue
        if key in _INT_DEFAULTS:
            _, lo, hi = _INT_DEFAULTS[key]
            try:
                num = int(value)
            except (TypeError, ValueError):
                continue
            current[key] = max(lo, min(hi, num))
            continue
        if isinstance(value, str):
            step, _, field = key.partition("_")
            value = value.strip()
            # The built-in text is not stored, so that later improvements to it still arrive.
            current[key] = "" if field == "prompt" and value == DEFAULT_PROMPTS[step] else value
    return db.save_tool_settings(MODULE_ID, current)


def _checked_names(names: dict[str, Any]) -> dict[str, str]:
    """Short names of books for citations; two books cannot share one."""
    kept = {str(book): " ".join(str(name or "").split()) for book, name in names.items()}
    kept = {book: name for book, name in kept.items() if name}
    seen: set[str] = set()
    for name in kept.values():
        if any(c in name for c in "[]()#"):
            raise ValueError("书名缩写里不能有括号和 #。")
        if name.casefold() in seen:
            raise ValueError(f"有两本书的缩写都是“{name}”，请改成不同的。")
        seen.add(name.casefold())
    return kept


def model_for(db: HeronDB, step: str) -> tuple[str, str]:
    """The model of a step: the chosen one, else the first of the pool."""
    profiles = db.list_llm_profiles()
    model_id = get_settings(db)[f"{step}_profile_id"] or (profiles[0]["id"] if profiles else "")
    name = text_model_name(db, model_id)
    if not name:
        raise ValueError("请先在映射设置里选择模型。")
    return model_id, name


async def _ask(
    db: HeronDB, client: ChatClient, step: str, user_prompt: str, label: str,
    check: Callable[[Any], str],
) -> tuple[dict[str, Any], str, float]:
    """One call plus at most one repair."""
    chosen, own_prompt = _WITHIN.get(step, (step, ""))
    model_id, name = model_for(db, chosen)
    prompt = own_prompt or get_settings(db)[f"{step}_prompt"] or DEFAULT_PROMPTS[step]
    system = f"{prompt}\n{_FORMATS[step]}"
    request = user_prompt
    started = time.monotonic()
    for attempt in range(2):
        try:
            answer = await client.chat_json(model_id, system, request, label=label, module_type=MODULE_ID)
        except ValueError as exc:  # the answer is not readable JSON
            problem = str(exc)[:300]
            request = f"{user_prompt}\n\nYour previous answer was rejected: {problem}"
            continue
        problem = check(answer) if isinstance(answer, dict) else "The answer must be a JSON object."
        if not problem:
            return answer, name, time.monotonic() - started
        request = f"{user_prompt}\n\nYour previous answer was rejected: {problem}"
    raise ValueError(f"模型的回答两次都不合要求：{problem}")


def _item_lines(items: list[dict[str, Any]]) -> str:
    return "\n".join(f"[{i['n']}] ({i['book']} p.{i['page']}, {i['kind']}) {i['text']}" for i in items)


def _has_list(key: str) -> Callable[[Any], str]:
    return lambda answer: "" if isinstance(answer.get(key), list) and answer[key] else f"`{key}` is missing."


async def propose_cards(db: HeronDB, client: ChatClient, run_id: str) -> None:
    run = kg_runs.get_run(db, run_id)
    items = kg_runs.resolve_items(db, run)
    existing = json.dumps(kg_runs.existing_cards(db), ensure_ascii=False)
    user = f"=== EXISTING CARDS ===\n{existing}\n\n=== ITEMS ===\n{_item_lines(list(items.values()))}"
    answer, model, seconds = await _ask(db, client, "card", user, "Card list", _has_list("cards"))
    cards = kg_runs.build_cards(db, answer["cards"], set(items))

    def change(state: dict[str, Any]) -> None:
        if not state["confirmed"]:
            kg_runs.note_step(state, "card", model, seconds)
            state["cards"] = cards
            state["chat"] = [{"role": "ai", "text": str(answer.get("reply") or "").strip()}]

    kg_runs.update_run(db, run_id, change)


async def discuss_cards(db: HeronDB, client: ChatClient, run_id: str, message: str) -> None:
    """Answer a wish about granularity with a changed list, which the user may apply."""
    run = kg_runs.get_run(db, run_id)
    items = kg_runs.resolve_items(db, run)
    by_id = {c["cid"]: c for c in run["cards"]}
    current = [
        {
            "title": c["title"], "aliases": c["aliases"],
            "parent": by_id[c["parent"]]["title"] if c["parent"] in by_id else None,
            "existing": c["existing_title"] or None, "covers": c["covers"], "items": c["ns"],
        }
        for c in run["cards"]
    ]
    talk = "\n".join(f"{m['role']}: {m['text']}" for m in run["chat"])
    user = (
        f"=== ITEMS ===\n{_item_lines(list(items.values()))}\n\n"
        f"=== CURRENT CARD LIST ===\n{json.dumps(current, ensure_ascii=False)}\n\n"
        f"=== CONVERSATION ===\n{talk}\n\n=== REQUEST ===\n{message}\n\n"
        "Return the whole changed list, and in `reply` say briefly what changes."
    )
    answer, _, _ = await _ask(db, client, "card", user, "Card list: discussion", _has_list("cards"))
    proposal = kg_runs.build_cards(db, answer["cards"], set(items))

    def change(state: dict[str, Any]) -> None:
        if not state["confirmed"]:
            state["chat"] += [
                {"role": "user", "text": message},
                {"role": "ai", "text": str(answer.get("reply") or "").strip(), "cards": proposal, "applied": None},
            ]

    kg_runs.update_run(db, run_id, change)


async def assign_items(db: HeronDB, client: ChatClient, run_id: str) -> str:
    """Homes and repeats for all items. Returns what to tell the user."""
    run = kg_runs.get_run(db, run_id)
    items = kg_runs.resolve_items(db, run)
    cards = [c for c in run["cards"] if c["include"] and c["card_id"]]
    by_id = {c["cid"]: c for c in cards}
    listing = "\n".join(
        f"{c['cid']}: {c['title']}"
        + (f" (below {by_id[c['parent']]['title']})" if c["parent"] in by_id else "")
        + (f" - {c['covers']}" if c["covers"] else "")
        for c in cards
    )
    user = f"=== CARDS ===\n{listing}\n\n=== ITEMS ===\n{_item_lines(list(items.values()))}"
    answer, model, seconds = await _ask(
        db, client, "assign", user, "Homes and duplicates", _has_list("assignments")
    )
    auto_confirm = get_settings(db)["auto_confirm"] != "off"
    result = kg_runs.outcome(kg_runs.store_proposal(db, run_id, answer, auto_confirm=auto_confirm))
    kg_runs.update_run(db, run_id, lambda state: kg_runs.note_step(state, "assign", model, seconds))
    try:
        await compare_with_cards(db, client, run_id, [c["cid"] for c in cards])
    except Exception as exc:
        # The homes are done; the comparison is made up for before a text is written.
        return f"{result}；和卡片原有条目的查重没有完成，写短文时会再做（{exc}）"
    return kg_runs.outcome(kg_runs.get_run(db, run_id))


async def compare_with_cards(db: HeronDB, client: ChatClient, run_id: str, cids: list[str]) -> None:
    """Find what the items of this pass repeat of the items these cards already had."""
    run = kg_runs.refresh_beside(db, run_id, cids)
    items = kg_runs.resolve_items(db, run)
    pairs = kg_runs.to_compare(run, items, cids)
    if not pairs:
        return
    groups = kg_runs.identical(pairs, items)
    settled = {n for g in groups for n in g["items"]}
    titles = {c["cid"]: c["title"] for c in run["cards"]}
    parts = []
    for pair in pairs:
        if new := [items[n] for n in pair["new"] if n not in settled]:
            old = _item_lines([items[n] for n in pair["old"]])
            parts.append(f"=== CARD: {titles[pair['cid']]} ===\nNEW:\n{_item_lines(new)}\n\nOLD:\n{old}")
    if parts:
        answer, _, _ = await _ask(
            db, client, "compare", "\n\n".join(parts), "Repeats of older items",
            lambda a: "" if isinstance(a.get("repeats"), list) else "`repeats` is missing.",
        )
        groups += answer["repeats"]
    auto_confirm = get_settings(db)["auto_confirm"] != "off"
    kg_runs.store_repeats(db, run_id, pairs, groups, auto_confirm=auto_confirm)


async def write_card(db: HeronDB, client: ChatClient, run_id: str, cid: str, feedback: str = "") -> None:
    run = kg_runs.get_run(db, run_id)
    card = next((c for c in run["cards"] if c["cid"] == cid and c["card_id"]), None)
    if card is None or not kg_runs.has_material(run, cid):
        raise ValueError("这张卡片还没有批准过的条目。")
    await compare_with_cards(db, client, run_id, [cid])
    run = kg_runs.get_run(db, run_id)
    if (knowledge_store.get_card_body(db, card["card_id"]) or "").strip():
        await _update_card(db, client, run, card, feedback)
        return
    mine, groups = kg_runs.card_material(db, run, cid)
    if not mine:
        raise ValueError("这张卡片还没有批准过的条目。")
    parts = [f"Card title: {card['title']}"]
    if feedback.strip():
        parts.append(f"=== REQUESTS FROM THE USER ===\n{feedback.strip()}")
    if groups:
        parts.append(f"=== REPEATED ITEMS ===\n{_group_lines(groups)}")
    parts.append(f"=== ITEMS ===\n{_item_lines(mine)}")
    answer, model, seconds = await _ask(
        db, client, "draft", "\n\n".join(parts), f"Draft: {card['title']}"[:80],
        lambda a: "" if isinstance(a.get("markdown"), str) and a["markdown"].strip() else "`markdown` is missing.",
    )
    kg_runs.save_draft(db, run_id, cid, answer["markdown"].strip(), model)
    kg_runs.update_run(db, run_id, lambda state: kg_runs.note_step(state, "draft", model, seconds))


def _group_lines(groups: list[dict[str, Any]]) -> str:
    return "\n".join(
        f"- {'Same, state once' if g['type'] == 'same' else 'Differ, show side by side'}: "
        + ", ".join(map(str, g["ns"]))
        for g in groups
    )


async def _update_card(
    db: HeronDB, client: ChatClient, run: dict[str, Any], card: dict[str, Any], feedback: str
) -> None:
    """A draft that adds to the text the card has. Without anything to say, no model is asked."""
    plan = kg_runs.plan_update(db, run, card["cid"])
    items, numbers = plan["items"], plan["numbers"]
    blocks = kept = plan["blocks"]
    hand = [b.markdown for b in blocks if b.locked]
    model, seconds = "", 0.0
    # A source that was only added needs no words, but another value has to be stated.
    differing = [g for g in plan["groups"] if g["type"] == "differs" and set(g["ns"]) & {*plan["to_add"], *plan["merged"]}]
    if plan["to_add"] or plan["changed"] or differing or feedback.strip():
        parts = [f"Card title: {card['title']}"]
        if feedback.strip():
            parts.append(f"=== REQUESTS FROM THE USER ===\n{feedback.strip()}")
        if style := get_settings(db)["draft_prompt"]:
            parts.append(f"=== HOW THE USER WANTS CARD TEXTS, AS FAR AS IT FITS AN EDIT ===\n{style}")
        parts.append(f"=== CARD TEXT ===\n{updates.listing(blocks, numbers)}")
        if plan["to_add"]:
            parts.append(f"=== NEW ITEMS ===\n{_item_lines([items[n] for n in plan['to_add']])}")
        if plan["changed"]:
            lines = [f"[{c['n']}] was: {c['was']}\n     now: {items[c['n']]['text']}" for c in plan["changed"]]
            parts.append("=== CORRECTED ITEMS ===\n" + "\n".join(lines))
        new = set(plan["to_add"])
        groups = [g for g in plan["groups"] if set(g["ns"]) & new or g in differing]
        if groups:
            parts.append(f"=== REPEATED ITEMS ===\n{_group_lines(groups)}")
        cited = {numbers[k] for k in updates.cited_keys(kept) if k in numbers}
        beside = (cited if feedback.strip() else {n for g in groups for n in g["ns"]}) - new
        if beside:
            parts.append(f"=== ITEMS ALREADY IN THE TEXT ===\n{_item_lines([items[n] for n in sorted(beside)])}")
        answer, model, seconds = await _ask(
            db, client, "update", "\n\n".join(parts), f"Update: {card['title']}"[:80],
            lambda a: updates.check(a, blocks, numbers, required=bool(plan["to_add"])),
        )
        kept = updates.apply(answer["edits"], blocks)
    update = {"base": plan["base"], "hand": hand, **{k: plan[k] for k in ("to_add", "merged", "changed")}}
    kg_runs.save_draft(db, run["id"], card["cid"], updates.join(kept), model, update)
    if model:
        kg_runs.update_run(db, run["id"], lambda state: kg_runs.note_step(state, "draft", model, seconds))


async def write_cards_batch(
    db: HeronDB,
    client: ChatClient,
    run_id: str,
    cids: list[str] | None = None,
    feedback: str = "",
    only_missing: bool = False,
    report: Callable[..., None] | None = None,
    cancel_event: asyncio.Event | None = None,
) -> str:
    """Write drafts sequentially for selected cards (or all approved cards in the run)."""
    run = kg_runs.get_run(db, run_id)
    included = [c for c in run["cards"] if c["include"] and c["card_id"]]
    if cids:
        wanted = set(cids)
        targets = [
            c for c in included
            if c["cid"] in wanted and (not only_missing or not run["drafts"].get(c["cid"]))
        ]
    else:
        targets = [
            c for c in included
            if kg_runs.has_material(run, c["cid"])
            and (not only_missing or not run["drafts"].get(c["cid"]))
        ]
    total = len(targets)
    if not total:
        return "没有需要写短文的卡片。"
    ok = 0
    errors: list[str] = []
    for i, card in enumerate(targets, start=1):
        if cancel_event is not None and cancel_event.is_set():
            raise asyncio.CancelledError()
        if report:
            report(
                f"正在写第 {i}/{total} 张：{card['title']}",
                stage="kg_draft",
                current=i - 1,
                total=total,
                unit="cards",
            )
        try:
            await write_card(db, client, run_id, card["cid"], feedback)
            ok += 1
            if report:
                report(
                    f"已写完第 {i}/{total} 张：{card['title']}",
                    stage="kg_draft",
                    current=i,
                    total=total,
                    unit="cards",
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            errors.append(f"{card['title']}：{exc}")
            if report:
                report(
                    f"第 {i}/{total} 张失败（{card['title']}）：{exc}",
                    stage="kg_draft",
                    current=i,
                    total=total,
                    unit="cards",
                )
    if not errors:
        return f"已写完 {ok}/{total} 张短文。"
    summary = f"已写完 {ok}/{total} 张，失败 {len(errors)} 张：" + "；".join(errors[:3]) + ("…" if len(errors) > 3 else "")
    if ok == 0:
        raise JobError(summary)
    return summary
