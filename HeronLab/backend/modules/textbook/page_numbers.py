"""Printed page numbers of a scanned book, read from the recognized pages.

A scan may gain or lose pages along the way (blank leaves, pages scanned twice),
so one offset between PDF and printed numbers does not hold for the whole book.
The offset of the first body pages is the starting guess; each chapter's first
and last page are then checked against the numbers printed on them.
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from backend.core.page_anchors import PAGE_ANCHOR_RE

# Whole numbers only: "§1.3" and "3.2.1" are section numbers, not pages.
_WHOLE_NUMBER = re.compile(r"(?<![\d.])\d{1,4}(?!\.?\d)")
# A number standing alone, as a page number does and "Ch. 6" does not.
_ALONE = re.compile(r"""^[\s|#*\["'—–\-·.]*(\d{1,4})[\s|#*\]"'—–\-·.]*$""")
_MARGIN_LABELS = ("number", "header", "footer", "page_number")

TRIES = 5


def lines(page: str) -> list[str]:
    text = PAGE_ANCHOR_RE.sub("", re.sub(r"<!--.*?-->", "", page, flags=re.DOTALL))
    return [line.strip() for line in re.sub(r"</tr>", "\n", text).splitlines() if line.strip()]


def margins(part: Path, texts: list[str]) -> list[list[str]]:
    """What stands at the edges of each page, where the page number is printed.

    PaddleOCR and MinerU keep headers and page numbers out of the text but record
    them; for other engines the first and last lines have to do.
    """
    result = [lines(t)[:2] + lines(t)[-2:] for t in texts]
    layout = part / "paddle_layout.json"
    if layout.is_file():
        for key, info in json.loads(layout.read_text(encoding="utf-8")).items():
            if 0 < int(key) <= len(result):
                result[int(key) - 1] = [
                    str(b.get("content") or "") for b in info.get("blocks", []) if b.get("label") in _MARGIN_LABELS
                ]
        return result
    for middle in part.rglob("*middle*.json"):
        data = json.loads(middle.read_text(encoding="utf-8"))
        pages = data.get("pdf_info") or data.get("pages") or [] if isinstance(data, dict) else data
        for at, page in enumerate(pages[: len(result)]):
            blocks = [*(page.get("discarded_blocks") or []), *(page.get("para_blocks") or page.get("blocks") or [])]
            found = [t for b in blocks if b.get("type") in _MARGIN_LABELS for t in _texts(b)]
            if found:
                result[at] = found
        break
    return result


def _texts(node: Any) -> list[str]:
    """The text content anywhere inside a MinerU block, without its coordinates."""
    if isinstance(node, dict):
        own = [node["content"]] if isinstance(node.get("content"), str) else []
        return own + [t for v in node.values() if isinstance(v, (dict, list)) for t in _texts(v)]
    if isinstance(node, list):
        return [t for item in node for t in _texts(item)]
    return []


def numbers(margin: list[str]) -> set[int]:
    """The page numbers a margin may carry."""
    alone = {int(m.group(1)) for m in (_ALONE.match(text) for text in margin) if m}
    return alone or {int(n) for text in margin for n in _WHOLE_NUMBER.findall(text)}


def offset_from(found: dict[int, list[str]]) -> int | None:
    """PDF page minus printed page, as most of the pages with a number agree."""
    votes: Counter[int] = Counter()
    for pdf_page, margin in found.items():
        votes.update({pdf_page - p for p in numbers(margin) if p > 0 and -5 <= pdf_page - p <= 200})
    ranked = votes.most_common(2)
    if not ranked:
        return None
    offset, count = ranked[0]
    if count < max(2, min(3, len(found))) or (len(ranked) > 1 and ranked[1][1] == count):
        return None
    return offset


async def locate(reader: Any, printed: int, guess: int, last: bool = False) -> int | None:
    """The PDF page that carries the printed number ``printed``, starting at ``guess``.

    ``last`` asks for the end of a stretch: the later of two copies of a page, and
    the page before a missing one. ``None`` when the printed numbers do not lead there.
    """
    total = reader.page_count
    at = min(max(guess, 1), total)
    tried: set[int] = set()
    for _ in range(TRIES):
        tried.add(at)
        window = [p for p in (at - 1, at, at + 1) if 1 <= p <= total]
        await reader.read(window)
        seen = {p: numbers(reader.margins.get(p, [])) for p in window}
        hits = [p for p in window if printed in seen[p]]
        if hits:
            return max(hits) if last else min(hits)
        for p in window:
            # An unnumbered page beside the one before or after it, such as a chapter opening.
            if not seen[p] and (printed - 1 in seen.get(p - 1, ()) or printed + 1 in seen.get(p + 1, ())):
                return p
            # The page itself is missing from the scan.
            if printed - 1 in seen[p] and printed + 1 in seen.get(p + 1, ()):
                return p if last else p + 1
        nearest = min(((abs(printed - n), p, n) for p in window for n in seen[p]), default=None)
        if nearest is None:
            moves = [at + 3, at - 3]
        else:
            _, p, n = nearest
            moves = [p + printed - n]
        # The book may end before the number the contents arithmetic arrived at.
        if last and at == total and nearest and all(n < printed for found in seen.values() for n in found):
            return total
        at = next((m for m in (min(max(m, 1), total) for m in moves) if m not in tried), None)
        if at is None:
            return None
    return None


def number_pages(
    first: int, last: int, start: int, end: int, found: dict[int, list[str]]
) -> dict[int, int]:
    """The printed page of every PDF page ``first``..``last``, which hold ``start``..``end``.

    Numbers follow one another unless the page shows otherwise, and a change of
    offset is believed only when the next numbered page agrees. An extra page
    without a number takes the number of the page before it.
    """
    low, high = sorted((first - start, last - end))
    shown = {
        p: {n for n in numbers(found.get(p, [])) if low - 2 <= p - n <= high + 2}
        for p in range(first, last + 1)
    }
    result: dict[int, int] = {}
    offset = first - start
    for page in range(first, last + 1):
        following = next((p for p in range(page + 1, last + 1) if shown[p]), None)
        if shown[page] and page - offset not in shown[page]:
            new = page - min(shown[page], key=lambda n: abs(page - n - offset))
            if following is None or following - new in shown[following]:
                offset = new
        number = page - offset
        if not shown[page] and following is not None and number >= min(shown[following]):
            number = min(shown[following]) - 1
        result[page] = min(max(number, start), end)
    return result
