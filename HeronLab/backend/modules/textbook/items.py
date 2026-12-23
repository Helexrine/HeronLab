"""Turn chosen sections of a book into items with page numbers, and doubt what looks misread."""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from backend.core import mapping_store, material_items
from backend.core.db import HeronDB

CHUNK_CHARS = 9000

DEFAULT_ITEM_PROMPT = """You turn one section of a textbook into a list of self-contained items.
- One item states one thing: a fact, a reaction, a piece of data, a definition, a method or a worked example.
- Cover everything the section says. Do not summarise several statements into one and do not add knowledge of your own.
- Keep the language and the wording of the book. Name the subject in every item, so that it can be read on its own.
- Keep every number, unit, formula and condition. A table gives one item per row or per property.
- Do not say which topic or card an item belongs to."""

# Fixed here, so that editing the prompt cannot break the answer or the check of the text.
_FORMAT = """
Answer with JSON only:
{"items": [{"kind": "fact|reaction|data|definition|method|example|other", "text": "...", "page": 514}],
 "suspects": [{"from": "109 s-1", "to": "10^{9} s^{-1}", "page": 514, "confident": true, "reason": "..."}]}

`page` is the number of the [page N] marker the statement stands under.
The text comes from character recognition and may be misread, for example a lost superscript (10^9 read
as 109), a lost charge, or l read as 1. Copy the text into `items` exactly as it is given, errors
included, and report each suspected error in `suspects`: `from` is copied from the text and long
enough to be found, `to` is what it should be, `confident` is true only if the context leaves no doubt.
Write `reason` in Chinese."""


class ChatClient(Protocol):
    async def chat_json(self, profile_id: str, system_prompt: str, user_prompt: str, **kwargs: Any) -> Any: ...


def chunk_text(text: str, limit: int = CHUNK_CHARS) -> list[str]:
    """Cut at line ends; every part starts with the page it is on."""
    parts: list[str] = []
    lines: list[str] = []
    size, page = 0, ""
    for line in text.splitlines():
        if size + len(line) > limit and size:
            parts.append("\n".join(lines))
            lines, size = [page] if page else [], 0
        if re.fullmatch(r"\[page -?\d+\]", line):
            page = line
        lines.append(line)
        size += len(line) + 1
    if lines:
        parts.append("\n".join(lines))
    return parts


def _check(payload: Any) -> list[dict[str, Any]]:
    items = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(items, list) or not all(
        isinstance(i, dict) and isinstance(i.get("text"), str) for i in items
    ):
        raise ValueError("`items` must be a list of objects with `kind`, `text` and `page`.")
    return items


def _page(value: Any, section: dict[str, Any]) -> int:
    try:
        page = int(value)
    except (TypeError, ValueError):
        return section["page_start"]
    return min(max(page, section["page_start"]), section["page_end"])


def build(
    section: dict[str, Any], answers: list[dict[str, Any]], workspace_id: str, version: int
) -> dict[str, Any]:
    """The items file of a section, from the model's answers for its parts."""
    prefix = f"tbitem-{workspace_id}-{section['key']}-v{version}"
    items: list[dict[str, Any]] = []
    suspects: list[dict[str, Any]] = []
    for answer in answers:
        for raw in _check(answer):
            text = raw["text"].strip()
            if not text:
                continue
            kind = str(raw.get("kind") or "other")
            items.append(
                {
                    "id": f"{prefix}-{len(items) + 1}",
                    "kind": kind if kind in material_items.ITEM_KINDS else "other",
                    "text": text,
                    "page": _page(raw.get("page"), section),
                }
            )
        suspects += [s for s in answer.get("suspects") or [] if isinstance(s, dict)]
    if not items:
        raise ValueError(f"No items were found in the section '{section['title']}'.")

    corrections: list[dict[str, Any]] = []
    for raw in suspects:
        old, new = str(raw.get("from") or ""), str(raw.get("to") or "")
        # Only a doubt about words that really are in the book can be settled.
        if not old.strip() or not new.strip() or old == new or old not in section["text"]:
            continue
        if any(c["from"] == old and c["to"] == new for c in corrections):
            continue
        page = _page(raw.get("page"), section)
        holders = [i for i in items if old in i["text"]]
        if not holders:
            # The model already fixed it in the item: put the book's words back, so it can be refused.
            holders = [i for i in items if new in i["text"] and i["page"] == page]
            for item in holders:
                item["text"] = item["text"].replace(new, old, 1)
        corrections.append(
            {
                "id": f"c{len(corrections) + 1}",
                "from": old,
                "to": new,
                "page": page,
                "confident": raw.get("confident") is True,
                "reason": str(raw.get("reason") or "").strip(),
                "decision": "",
                "custom": "",
                "item_ids": [i["id"] for i in holders],
            }
        )
    return {
        "key": section["key"],
        "code": section["code"],
        "title": section["title"],
        "page_start": section["page_start"],
        "page_end": section["page_end"],
        "version": version,
        "items": items,
        "corrections": corrections,
    }


async def extract_sections(
    db: HeronDB,
    workspace: dict[str, Any],
    keys: list[str],
    *,
    client: ChatClient,
    profile_id: str,
    model: str = "",
    prompt: str = "",
    progress: Callable[[int, int, str], None] = lambda _done, _total, _title: None,
) -> dict[str, Any]:
    """Extract the sections one after another; each is saved as soon as it is complete."""
    workspace_dir = Path(workspace["workspace_path"])
    sections = {s["key"]: s for s in material_items.read_sections(workspace_dir)}
    targets = [sections[k] for k in keys if k in sections and sections[k]["text"]]
    if not targets:
        raise ValueError("None of the chosen sections has any text.")
    system = f"{prompt.strip() or DEFAULT_ITEM_PROMPT}\n{_FORMAT}"
    count = 0
    for index, section in enumerate(targets):
        progress(index, len(targets), section["title"])
        chunks = chunk_text(section["text"])

        async def ask(part: str) -> Any:
            user = f"Section: {section['code']} {section['title']}\n\n{part}"
            options = {"label": f"Items: {section['title']}"[:80], "module_type": "textbook"}
            answer = await client.chat_json(profile_id, system, user, **options)
            try:
                _check(answer)
            except ValueError as exc:
                answer = await client.chat_json(
                    profile_id, system, f"{user}\n\nYour previous answer was rejected: {exc}", **options
                )
                _check(answer)
            return answer

        answers = await asyncio.gather(*(ask(part) for part in chunks))
        with material_items.lock:
            old = material_items.load(workspace_dir, section["key"])
            data = build(section, list(answers), workspace["id"], (old or {}).get("version", 0) + 1)
            data["model"] = model
            data["extracted_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            material_items.save(workspace_dir, data)
        if old:
            # The mappings of the replaced items point at nothing any more.
            gone = {i["id"] for i in old["items"]}
            for row in mapping_store.list_by_source(
                db, source_type="textbook_kp", source_workspace_id=workspace["id"]
            ):
                if row["source_id"] in gone:
                    mapping_store.update_status(db, row["id"], "stale")
        count += len(data["items"])
    progress(len(targets), len(targets), "")
    return {"sections": len(targets), "items": count}
