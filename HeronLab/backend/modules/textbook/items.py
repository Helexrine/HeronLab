"""Turn chosen sections of a book into items with page numbers, and doubt what looks misread."""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Protocol

from backend.core import mapping_store, material_items, text_check
from backend.core.db import HeronDB
from backend.core.jobs import JobError

from . import text_layer

CHUNK_CHARS = 9000

DEFAULT_ITEM_PROMPT = """You turn one section of a textbook into a list of self-contained items.
- One item states one thing: a fact, a reaction, a piece of data, a definition, a method or a worked example.
- Cover everything the section says. Do not summarise several statements into one and do not add knowledge of your own.
- Keep the language and the wording of the book. Name the subject in every item, so that it can be read on its own.
- Keep every number, unit, formula and condition. A table gives one item per row or per property.
- Do not say which topic or card an item belongs to."""

# Fixed here, so that editing the prompt cannot break the answer or the check of the text.
_FORMAT = f"""
Answer with JSON only:
{{"items": [{{"kind": "fact|reaction|data|definition|method|example|other", "text": "...", "page": 514}}],
 "suspects": [{{"from": "109 s-1", "to": "10^{{9}} s^{{-1}}", "page": 514, "confident": true, "reason": "..."}}]}}

`page` is the number of the [page N] marker the statement stands under.
The text comes from character recognition and may be misread, for example a lost superscript (10^9 read
as 109), a lost charge, or l read as 1. Copy the text into `items` exactly as it is given, errors
included, and report each suspected error in `suspects`: `from` is long enough to be found, `to` is what
it should be, `confident` is true only for a certain correction.
{text_check.GUIDE}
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


class NoItems(ValueError):
    pass


def _page(value: Any, section: dict[str, Any]) -> int:
    try:
        page = int(value)
    except (TypeError, ValueError):
        return section["page_start"]
    return min(max(page, section["page_start"]), section["page_end"])


def _doubts(
    section: dict[str, Any], items: list[dict[str, Any]], suspects: list[dict[str, Any]],
    layer: Callable[[int], str],
) -> list[text_check.Doubt]:
    """Errors the model reported, with all their places, and facts it changed without saying so.

    Words the model already corrected in an item are put back there, so that the change can be refused.
    ``layer`` gives the text layer of a printed page.
    """
    doubts: list[text_check.Doubt] = []
    for raw in suspects:
        old, new = str(raw.get("from") or ""), str(raw.get("to") or "")
        # Only a doubt about words that really are in the book can be settled.
        if not old.strip() or not new.strip() or old == new or old not in section["text"]:
            continue
        if any(d["from"] == old and d["to"] == new for d in doubts):
            continue
        doubts.append(text_check.new_doubt(
            "", old, new, reason=str(raw.get("reason") or "").strip(),
            confident=raw.get("confident") is True, page=_page(raw.get("page"), section),
        ))
    for doubt in sorted(doubts, key=lambda d: -len(d["to"])):
        old, new = doubt["from"], doubt["to"]
        # What the book never says was written by the model, wherever it stands.
        added = not text_check.find_folded(new, section["text"])
        reported_only = not any(old in i["text"] for i in items)
        for item in items:
            text, spans = item["text"], []
            if added:
                spans = text_check.find_folded(new, text)
            elif reported_only and item["page"] == doubt["page"]:
                spans = [(at, at + len(new)) for at in text_check.replaced_at(old, new, section["text"], text)]
            item["text"], _ = text_check.put_back(text, [(start, text[start:end], old) for start, end in spans])
    for doubt in doubts:  # only now, because putting words back moves the others
        doubt["places"] = [
            {"block": i["id"], "at": at} for i in items for at in text_check.occurrences(doubt["from"], i["text"])
        ]
    doubts = text_check.drop_overlaps(doubts)
    texts = {i["id"]: i["text"] for i in items}
    for doubt in doubts:
        if doubt["confident"] and not _is_certain(doubt, texts, layer):
            doubt["confident"] = False
            doubt["reason"] = "；".join(filter(None, [doubt["reason"], text_check.UNPROVEN]))
    doubts += _unreported(section, items, doubts)
    for number, doubt in enumerate(doubts, start=1):
        doubt["id"] = f"c{number}"
        doubt["item_ids"] = list(dict.fromkeys(p["block"] for p in doubt["places"]))
    return doubts


def _is_certain(doubt: text_check.Doubt, texts: dict[str, str], layer: Callable[[int], str]) -> bool:
    old, new = doubt["from"], doubt["to"]
    in_formula = any(
        text_check.in_formula(texts[p["block"]], [(p["at"], p["at"] + len(old))]) for p in doubt["places"]
    )
    return bool(doubt["places"]) and (
        text_check.is_certain(old, new, in_formula=in_formula)
        or text_check.is_certain(old, new, layer(doubt["page"]), in_formula=in_formula)
    )


def _unreported(
    section: dict[str, Any], items: list[dict[str, Any]], doubts: list[text_check.Doubt]
) -> list[text_check.Doubt]:
    """Numbers, units and formulas of the items that the section does not have.

    A reported error that stands in no item, because the model wrote it differently there, is taken
    out of ``doubts`` and explained here, where it can be settled.
    """
    source = f"{section['code']} {section['title']}\n" + re.sub(r"\[page -?\d+\]", " ", section["text"])
    found: dict[str, text_check.Doubt] = {}
    explained: list[text_check.Doubt] = []
    for item in items:
        taken = [
            (p["at"], p["at"] + len(d["from"])) for d in doubts for p in d["places"] if p["block"] == item["id"]
        ]
        for start, end in text_check.unstated(item["text"], source):
            if any(start < stop and at < end for at, stop in taken):
                continue
            words = item["text"][start:end]
            if words not in found:
                reason = "原文里找不到，可能是 AI 改动的"
                for doubt in doubts:
                    if not doubt["places"] and not text_check.unstated(words, f"{source}\n{doubt['to']}"):
                        reason = f"原文是“{doubt['from']}”，条目里已被 AI 改写。{doubt['reason']}"
                        explained.append(doubt)
                        break
                found[words] = text_check.new_doubt("", words, reason=reason, page=item["page"])
            found[words]["places"].append({"block": item["id"], "at": start})
    doubts[:] = [d for d in doubts if not any(d is e for e in explained)]
    return list(found.values())


def build(
    section: dict[str, Any], answers: list[dict[str, Any]], workspace_id: str, version: int,
    *, layer: Callable[[int], str] = lambda _page: "", before: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The items file of a section, from the model's answers for its parts.

    ``layer`` gives the text layer of a printed page, ``before`` is the file this one replaces.
    """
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
        raise NoItems(f"No items were found in the section '{section['title']}'.")

    corrections = _doubts(section, items, suspects, layer)
    text_check.accept_certain(corrections, text_check.turned_down((before or {}).get("corrections", [])))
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


class SectionsFailed(JobError):
    pass


def _reason(exc: Exception) -> str:
    if isinstance(exc, NoItems):
        return "没有提取出任何条目"
    if isinstance(exc, ValueError):
        return "模型两次返回的内容都无法读取"
    return f"调用模型出错：{str(exc)[:200]}"


async def _answers(
    client: ChatClient, profile_id: str, system: str, section: dict[str, Any]
) -> list[Any]:
    """The model's answers for the parts of a section; an unreadable one is asked for once more."""

    async def ask(part: str) -> Any:
        user = f"Section: {section['code']} {section['title']}\n\n{part}"
        options = {"label": f"Items: {section['title']}"[:80], "module_type": "textbook"}
        try:
            answer = await client.chat_json(profile_id, system, user, **options)
            _check(answer)
        except ValueError as exc:
            answer = await client.chat_json(
                profile_id, system, f"{user}\n\nYour previous answer was rejected: {exc}", **options
            )
            _check(answer)
        return answer

    # Every part is waited for, so that no call goes on after the section has failed.
    answers = await asyncio.gather(*(ask(p) for p in chunk_text(section["text"])), return_exceptions=True)
    for answer in answers:
        if isinstance(answer, BaseException):
            raise answer
    return list(answers)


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
    failure: Callable[[str], None] = lambda _message: None,
) -> dict[str, Any]:
    """Extract the sections one after another; each is saved as soon as it is complete.

    A section that fails does not stop the others. ``SectionsFailed`` names them at the end.
    """
    workspace_dir = Path(workspace["workspace_path"])
    sections = {s["key"]: s for s in material_items.read_sections(workspace_dir)}
    targets = [sections[k] for k in keys if k in sections and sections[k]["text"]]
    if not targets:
        raise ValueError("None of the chosen sections has any text.")
    system = f"{prompt.strip() or DEFAULT_ITEM_PROMPT}\n{_FORMAT}"
    layer = text_layer.of(workspace)
    count = 0
    failed: list[str] = []
    for index, section in enumerate(targets):
        progress(index, len(targets), section["title"])
        try:
            answers = await _answers(client, profile_id, system, section)
            with material_items.lock:
                old = material_items.load(workspace_dir, section["key"])
                data = build(
                    section, answers, workspace["id"], (old or {}).get("version", 0) + 1, layer=layer, before=old
                )
                data["model"] = model
                data["extracted_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                material_items.save(workspace_dir, data)
        except Exception as exc:
            name = f"{section['code']} {section['title']}".strip()
            failed.append(f"{name}（{_reason(exc)}）")
            failure(f"提取失败：{failed[-1]}")
            continue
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
    if failed:
        saved = len(targets) - len(failed)
        raise SectionsFailed(
            f"{len(failed)} 节提取失败：{'；'.join(failed)}。"
            + (f"其余 {saved} 节已保存。" if saved else "")
            + "再次提取失败的小节即可重试。"
        )
    return {"sections": len(targets), "items": count}
