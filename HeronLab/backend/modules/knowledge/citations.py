"""Citations in card texts, and the blocks a text is made of.

In a draft an item is cited by its number, ``[#3,7]``. On a card this is a link to the page,
``[G p. 428](#src/<book>/428/<items>)``. The last part names the items, so that a text says
what it was written from however it is edited or moved; links from before it was added
only have the page.
"""
from __future__ import annotations

import difflib
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable
from urllib.parse import quote, unquote

MARK = re.compile(r"\[#\s*(\d+(?:\s*[,\-–—]\s*#?\s*\d+)*)\s*\]")
_RANGE = re.compile(r"(\d+)(?:\s*[\-–—]\s*#?\s*(\d+))?")
LINK = re.compile(r"\[([^\]\n]*)\]\(#src/([^/()\s]+)/(\d+)(?:/([^/()\s]*))?\)")
_GAP = re.compile(r"(\n[ \t]*(?:\n[ \t]*)+)")


# ---- numbers in drafts ----
def numbers(group: str) -> list[int]:
    """The item numbers of one citation, "3, 7" or "184–188"."""
    result: list[int] = []
    for first, last in _RANGE.findall(group):
        start, end = int(first), int(last or first)
        result += range(start, end + 1) if start <= end < start + 200 else (start, end)
    return result


def cited_numbers(markdown: str) -> list[int]:
    return [n for group in MARK.findall(markdown) for n in numbers(group)]


# ---- links on cards ----
@dataclass(frozen=True)
class Link:
    label: str
    book: str
    page: int
    items: tuple[str, ...]

    def __str__(self) -> str:
        # Most item ids repeat the id of their book.
        ids = ",".join(quote(i.replace(self.book, "~"), safe="~") for i in self.items)
        return f"[{self.label}](#src/{self.book}/{self.page}{'/' + ids if ids else ''})"

    def keys(self) -> set[str]:
        """The items as ``mapping_review.item_key`` names them."""
        return {f"{self.book}/{i}" for i in self.items}


def _read(match: re.Match[str]) -> Link:
    label, book, page, ids = match.groups()
    return Link(label, book, int(page), tuple(unquote(i).replace("~", book) for i in (ids or "").split(",") if i))


def links(markdown: str) -> list[Link]:
    return [_read(m) for m in LINK.finditer(markdown)]


def replace_links(markdown: str, change: Any) -> str:
    """The text with every link replaced by ``change(link)``."""
    return LINK.sub(lambda m: str(change(_read(m))), markdown)


def cited_keys(markdown: str) -> set[str]:
    return {key for link in links(markdown) for key in link.keys()}


def render(markdown: str, items: dict[int, dict[str, Any]]) -> str:
    """``[#3,7]`` becomes links to the pages of items 3 and 7, written by the program."""

    def pages(match: re.Match[str]) -> str:
        places: dict[tuple[str, int], list[dict[str, Any]]] = {}
        for n in dict.fromkeys(numbers(match.group(1))):
            if item := items.get(n):
                places.setdefault((item["workspace_id"], item["page"]), []).append(item)
        shown = [
            # Material without pages is only named.
            str(Link(f"{found[0]['short']} p. {page}", book, page, tuple(i["id"] for i in found if i.get("id"))))
            if page
            else f"[{found[0]['short']}]"
            for (book, page), found in places.items()
        ]
        return " ".join(shown) or match.group(0)

    return MARK.sub(pages, markdown)


def plain(markdown: str) -> str:
    """The text as it is read: which items a link names does not show."""
    return replace_links(markdown, lambda link: Link(link.label, link.book, link.page, ()))


def lost(before: str, after: str) -> list[str]:
    """The sources ``before`` cites more often than ``after``, one label for each time."""
    count = lambda text: Counter((x.book, x.page) for x in links(text))  # noqa: E731
    missing = count(before) - count(after)
    labels = {(x.book, x.page): x.label for x in links(before)}
    return [labels[place] for place in missing.elements()]


# ---- blocks ----
def split_blocks(markdown: str) -> tuple[list[str], list[str]]:
    """Paragraphs, lists and tables, and the gaps after each but the last; together they are the text."""
    parts = _GAP.split(markdown)
    blocks, gaps = [parts[0]], []
    for gap, block in zip(parts[1::2], parts[2::2]):
        # A blank line inside a formula or a code block ends nothing.
        if blocks[-1].count("$$") % 2 or blocks[-1].count("```") % 2:
            blocks[-1] += gap + block
        else:
            gaps.append(gap)
            blocks.append(block)
    return blocks, gaps


def join_blocks(blocks: list[str], gaps: Iterable[str]) -> str:
    return "".join(part for pair in zip(blocks, [*gaps, ""]) for part in pair)


def compare(before: str, after: str) -> list[dict[str, str]]:
    """The blocks of ``after`` with what happened to them: ``same``, ``added``, ``cited`` (only
    sources were added), ``changed`` or ``removed``. ``before`` is what stood there."""
    old, new = ([b for b in split_blocks(text)[0] if b.strip()] for text in (before, after))
    result: list[dict[str, str]] = []

    def put(kind: str, markdown: str = "", was: str = "") -> None:
        result.append({"kind": kind, "markdown": markdown, "before": was})

    def words(block: str) -> str:
        return " ".join(re.sub(r"\s+([.,;:])", r"\1", LINK.sub(" ", block)).split())

    def replaced(gone: list[str], came: list[str]) -> None:
        """Pairs each old block with the new one most like it, in order."""
        start = 0
        for block in came:
            scores = [
                1.0 if words(o) == words(block) else difflib.SequenceMatcher(None, words(o), words(block)).ratio()
                for o in gone[start:]
            ]
            best = max(scores, default=0.0)
            if best < 0.5:
                put("added", block)
                continue
            at = start + scores.index(best)
            for o in gone[start:at]:
                put("removed", was=o)
            put("cited" if best == 1.0 else "changed", block, gone[at])
            start = at + 1
        for o in gone[start:]:
            put("removed", was=o)

    matcher = difflib.SequenceMatcher(None, [plain(b) for b in old], [plain(b) for b in new], autojunk=False)
    for tag, a, b, c, d in matcher.get_opcodes():
        if tag == "equal":
            for block in new[c:d]:
                put("same", block)
        else:
            replaced(old[a:b], new[c:d])
    return result
