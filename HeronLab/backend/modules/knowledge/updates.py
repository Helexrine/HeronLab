"""Adding new material to the text a card already has, without writing it again (ADR-016).

The program adds sources to what the text already says. A model writes only what is new, as edits to
numbered blocks. Blocks the user wrote or changed are locked: things are added around them, and
nothing in them changes but the sources behind a statement.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from . import citations
from .material import CardText

Item = dict[str, Any]


@dataclass
class Block:
    markdown: str
    gap: str
    locked: bool


def split(text: CardText) -> list[Block]:
    blocks, gaps = citations.split_blocks(text.marked)
    return [
        Block(block, gap, citations.plain(block) not in text.own) for block, gap in zip(blocks, [*gaps, ""])
    ]


def join(blocks: list[Block]) -> str:
    return "".join(b.markdown + b.gap for b in blocks)


_SOURCES = re.compile(rf"(?:{citations.LINK.pattern}|{citations.MARK.pattern})(?: ?(?:{citations.LINK.pattern}|{citations.MARK.pattern}))*")


def add_source(blocks: list[Block], same: set[str], item: Item) -> bool:
    """Name ``item`` as one more source of the first statement that cites one of the items ``same``."""
    for block in blocks:
        for sources in _SOURCES.finditer(block.markdown):
            links = citations.links(sources.group(0))
            if not any(link.keys() & same for link in links):
                continue
            on_page = next((x for x in links if (x.book, x.page) == (item["workspace_id"], item["page"])), None)
            if on_page is None:
                written = f"{sources.group(0)} [#{item['n']}]"
            else:
                more = citations.Link(on_page.label, on_page.book, on_page.page, (*on_page.items, item["id"]))
                written = citations.replace_links(sources.group(0), lambda x: more if x == on_page else x)
            block.markdown = block.markdown[:sources.start()] + written + block.markdown[sources.end():]
            return True
    return False


def shown(markdown: str, numbers: dict[str, int]) -> str:
    """A block as the model sees it: links whose items all have numbers are ``[#3,7]``."""

    def mark(link: citations.Link) -> Any:
        keys = [f"{link.book}/{i}" for i in link.items]
        return f"[#{','.join(str(numbers[k]) for k in keys)}]" if keys and all(k in numbers for k in keys) else link

    return citations.replace_links(markdown, mark)


def listing(blocks: list[Block], numbers: dict[str, int]) -> str:
    return "\n\n".join(
        f"[B{n}{', locked' if b.locked else ''}]\n{shown(b.markdown, numbers)}"
        for n, b in enumerate(blocks, start=1)
        if b.markdown.strip()
    )


def cited_keys(blocks: list[Block]) -> set[str]:
    return citations.cited_keys(join(blocks))


def check(answer: dict[str, Any], blocks: list[Block], numbers: dict[str, int], required: bool) -> str:
    """What is wrong with the edits a model proposes, or nothing."""
    edits = answer.get("edits")
    if not isinstance(edits, list) or (required and not edits):
        return "`edits` is missing."
    replaced: set[int] = set()
    for edit in edits:
        if not isinstance(edit, dict) or ("replace" in edit) == ("after" in edit):
            return "Every edit needs either `after` or `replace`."
        text, at = edit.get("markdown"), edit.get("replace", edit.get("after"))
        if not isinstance(text, str) or not text.strip():
            return "`markdown` is missing in an edit."
        if not isinstance(at, int) or isinstance(at, bool) or not ("after" in edit and at == 0 or 1 <= at <= len(blocks)):
            return f"There is no block B{at}."
        if unknown := sorted(set(citations.cited_numbers(text)) - set(numbers.values())):
            return f"There is no item {unknown[0]}."
        if "after" in edit:
            continue
        block = blocks[at - 1]
        if block.locked:
            return f"Block B{at} is locked; add a new block after it instead."
        if at in replaced:
            return f"Block B{at} is replaced twice."
        replaced.add(at)
        before = shown(block.markdown, numbers)
        if gone := set(citations.cited_numbers(before)) - set(citations.cited_numbers(text)):
            return f"The new text of block B{at} no longer cites item {min(gone)}."
        if citations.lost(before, text):
            return f"The new text of block B{at} lost a link that was in it."
    return ""


def apply(edits: list[dict[str, Any]], blocks: list[Block]) -> list[Block]:
    """The text with the edits in it."""
    after: dict[int, list[Block]] = {}
    replaced: dict[int, str] = {}
    for edit in edits:
        markdown = edit["markdown"].strip()
        if "replace" in edit:
            replaced[edit["replace"]] = markdown
        else:
            after.setdefault(edit["after"], []).append(Block(markdown, "\n\n", False))
    result = list(after.get(0, []))
    for n, block in enumerate(blocks, start=1):
        result.append(Block(replaced.get(n, block.markdown), block.gap, block.locked))
        for new in after.get(n, []):
            if not result[-1].gap.count("\n") > 1:
                result[-1].gap = "\n\n"
            result.append(new)
    result[-1].gap = blocks[-1].gap if blocks else ""
    return result


def differing(groups: list[dict[str, Any]], cited: set[int], wanted: set[int]) -> dict[str, Any]:
    """Of the groups that give different values and that ``wanted`` items are in: how many the text shows
    completely, and the numbers of the others."""
    mine = [g for g in groups if g["type"] == "differs" and wanted & set(g["ns"])]
    missing = [g["ns"] for g in mine if not set(g["ns"]) <= cited]
    return {"shown": len(mine) - len(missing), "missing": missing}

