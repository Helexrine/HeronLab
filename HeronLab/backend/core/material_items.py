"""Sections of a digitized book and the page-numbered items extracted from them.

This is the contract between material modules and the targets that map them: the
textbook module writes the items, the knowledge graph only reads them, and neither
imports the other. An item is neutral, it does not say which card it belongs to.

``<workspace>/parsed/items/<section key>.json`` holds the items of one section and
the recognition errors suspected in them. Item texts are stored as recognized; a
suspected error changes what is shown until the user decides otherwise.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import threading
from pathlib import Path
from typing import Any, Callable

from . import text_check
from .page_anchors import PAGE_ANCHOR_RE

ITEM_KINDS = ("fact", "reaction", "data", "definition", "method", "example", "other")

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_NUMBERED = re.compile(r"^(\d+(?:\.\d+)+)\.?\s+(.+)$")
_CHAPTER = re.compile(r"^(?:chapter\s+)?\d+[.:]?\s+\D", re.IGNORECASE)
_PDF_PAGE = re.compile(r"<!--\s*pdf_page\s+(\d+)\s+printed_page\s+(-?\d+)\s*-->")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)

SECTION_BREAK = "<!-- section break -->"
"""Ends the section before it: written where a chapter starts or pages are missing."""

CHECK_RULES = 2
"""The version of the rules that compare items with their section; files of an older one are compared again."""

lock = threading.RLock()
"""Guards every read-change-write of an items file."""


def split_sections(book_md: str) -> list[dict[str, Any]]:
    """The book cut at its headings, each section with its own text only.

    A numbered heading such as ``15.5.1`` gives the level by its dots. Headings
    without a number inside a numbered section are one level below it, because the
    heading levels of recognized text are not reliable.
    """
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    page = 1
    numbered_level = 0

    for line in book_md.splitlines():
        if line.strip() == SECTION_BREAK:
            current, numbered_level = None, 0
            continue
        anchor = PAGE_ANCHOR_RE.search(line)
        if anchor:
            page = int(anchor.group(1))
            if current is not None:
                current["lines"].append(f"[page {page}]")
            continue
        heading = _HEADING.match(line)
        if heading:
            title = re.sub(r"<[^>]+>|\$|\*\*", "", heading.group(2)).strip()
            numbered = _NUMBERED.match(title)
            if numbered:
                code, title = numbered.group(1), numbered.group(2).strip()
                level = numbered_level = code.count(".")
            elif _CHAPTER.match(title):
                code, level, numbered_level = "", 0, 0
            else:
                code, level = "", numbered_level + 1 if numbered_level else 1
            current = {
                "code": code, "title": title, "level": level,
                "page_start": page, "page_end": page, "lines": [],
            }
            sections.append(current)
            continue
        line = _COMMENT.sub("", line).rstrip()
        if not line:
            continue
        if current is None:
            current = {
                "code": "", "title": "(before the first heading)", "level": 0,
                "page_start": page, "page_end": page, "lines": [],
            }
            sections.append(current)
        current["lines"].append(line)
        current["page_end"] = page

    seen: dict[str, int] = {}
    for section in sections:
        lines = section.pop("lines")
        while lines and lines[-1].startswith("[page "):
            lines.pop()
        body = "\n".join(lines).strip()
        section["text"] = f"[page {section['page_start']}]\n{body}" if body else ""
        base = hashlib.sha1(
            f"{section['page_start']}|{section['code']}|{section['title']}".encode("utf-8")
        ).hexdigest()[:10]
        seen[base] = seen.get(base, 0) + 1
        section["key"] = base if seen[base] == 1 else f"{base}-{seen[base]}"
    return sections


def read_sections(workspace_dir: Path) -> list[dict[str, Any]]:
    path = workspace_dir / "parsed" / "book_full.md"
    if not path.is_file():
        return []
    return split_sections(path.read_text(encoding="utf-8"))


def pdf_page_of(workspace_dir: Path, printed_page: int, page_offset: int = 0) -> int:
    """The 1-based page of the source PDF that carries a printed page number."""
    path = workspace_dir / "parsed" / "book_full.md"
    if path.is_file():
        for match in _PDF_PAGE.finditer(path.read_text(encoding="utf-8")):
            if int(match.group(2)) == printed_page:
                return int(match.group(1))
    return printed_page + page_offset


def _path(workspace_dir: Path, key: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{10}(-\d+)?", key or ""):
        raise ValueError("Unknown section")
    return workspace_dir / "parsed" / "items" / f"{key}.json"


def section_source(section: dict[str, Any]) -> str:
    """What the items of a section are compared with."""
    return f"{section['code']} {section['title']}\n" + re.sub(r"\[page -?\d+\]", " ", section["text"])


def recheck(data: dict[str, Any], source: str) -> None:
    """Take away the doubts "not in the book" that today's rules no longer raise.

    Only those the user has not decided, and none is added.
    """
    wrong = {
        item["id"]: text_check.unstated(item["text"], source) for item in data.get("items", [])
    }
    kept = []
    for doubt in data.get("corrections", []):
        if not (doubt.get("to") or doubt.get("decision") or doubt.get("history")) and doubt.get("places"):
            doubt["places"] = [
                p for p in doubt["places"]
                if any(a < p["at"] + len(doubt["from"]) and p["at"] < b for a, b in wrong.get(p["block"], []))
            ]
            if not doubt["places"]:
                continue
            doubt["item_ids"] = list(dict.fromkeys(p["block"] for p in doubt["places"]))
        kept.append(doubt)
    data["corrections"] = kept


def load(workspace_dir: Path, key: str) -> dict[str, Any] | None:
    path = _path(workspace_dir, key)
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("rules", 1) < CHECK_RULES:
        with lock:
            data = json.loads(path.read_text(encoding="utf-8"))
            section = next((s for s in read_sections(workspace_dir) if s["key"] == key), None)
            if section:
                recheck(data, section_source(section))
                data["rules"] = CHECK_RULES
                save(workspace_dir, data)
    return data


def save(workspace_dir: Path, data: dict[str, Any]) -> None:
    path = _path(workspace_dir, data["key"])
    os.makedirs(path.parent, exist_ok=True)
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(temp, path)


def view(data: dict[str, Any]) -> list[dict[str, Any]]:
    """The items as they are shown and passed on; ``flagged`` until every doubt is settled."""
    result = []
    for item in data.get("items", []):
        doubts = [c for c in data.get("corrections", []) if item["id"] in c.get("item_ids", [])]
        text = item["text"]
        if all("places" in c for c in doubts):
            text, _ = text_check.shown(item["id"], text, doubts)
        else:
            # Files from before places were kept. The words are exchanged one after another, once
            # each, exactly as then: places worked out now could read differently where they overlap.
            for doubt in doubts:
                text = text.replace(doubt["from"], text_check.value(doubt), 1)
        result.append({**item, "text": text, "flagged": any(not c.get("decision") for c in doubts)})
    return result


def corrections_in_context(data: dict[str, Any]) -> list[text_check.Doubt]:
    """The doubts of a section, each with the words around it, for showing."""
    texts = {item["id"]: item["text"] for item in data.get("items", [])}
    result = text_check.in_context(data.get("corrections", []), texts)
    # Files from before places were kept: the words are looked up in the items as they read now.
    shown_items = {item["id"]: item["text"] for item in view(data)}
    for doubt in result:
        if "places" in doubt:
            continue
        for item_id in doubt.get("item_ids", []):
            text = shown_items.get(item_id, "")
            word = text_check.value(doubt)
            if (at := text.find(word)) >= 0:
                doubt["context"] = text_check.excerpt(text, at, at + len(word))
                break
    return result


def pending_count(data: dict[str, Any]) -> int:
    return sum(text_check.pending(data.get("corrections", [])).values())


def _change(workspace_dir: Path, key: str, change: Callable[[list[text_check.Doubt]], Any]) -> dict[str, Any]:
    with lock:
        data = load(workspace_dir, key)
        if data is None:
            raise LookupError("This section has not been extracted")
        change(data["corrections"])
        save(workspace_dir, data)
    return data


def decide(
    workspace_dir: Path, key: str, correction_id: str, decision: str, custom: str = ""
) -> dict[str, Any]:
    return _change(workspace_dir, key, lambda c: text_check.decide(c, correction_id, decision, custom))


def decide_many(workspace_dir: Path, key: str, ids: list[str], decision: str) -> dict[str, Any]:
    return _change(workspace_dir, key, lambda c: text_check.decide_many(c, ids, decision))


def accept_confident(workspace_dir: Path, key: str) -> dict[str, Any]:
    return _change(workspace_dir, key, text_check.accept_confident)


def plain_text(text: str) -> str:
    """Text without markup, for searching it on a page."""
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    text = re.sub(r"\\(?:mathrm|text|ce|mathbf)\b|\\[,;! ]|[${}^_\\]", "", text)
    return " ".join(text.split())
