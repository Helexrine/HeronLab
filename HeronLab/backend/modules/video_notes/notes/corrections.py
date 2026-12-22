"""Find the words a model changed, so that each change can be shown and taken back.

The model lists its corrections, but not reliably. The text is therefore also compared with the
transcript: a listed entry that matches nothing is ignored, and a change nobody listed is added.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

_TOKEN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]|[^\W_\u3400-\u4dbf\u4e00-\u9fff]+")
_CONTEXT = 8  # characters looked at on each side to tell equal words apart
_MAX_TOKENS = 8  # a longer difference is rewritten or lost text; other checks report that
_TRIVIAL = set("的地得他她它")


def _occurrences(word: str, text: str) -> list[int]:
    return [m.start() for m in re.finditer(re.escape(word), text)]


def _same(a: str, b: str) -> int:
    """How many leading characters agree."""
    count = 0
    for x, y in zip(a, b):
        if x != y:
            break
        count += 1
    return count


def _places(old: str, new: str, source: str, text: str) -> list[int]:
    """Offsets of ``new`` in ``text`` that stand where ``source`` has ``old``."""
    pairs = []
    for i in _occurrences(old, source):
        for j in _occurrences(new, text):
            after = _same(source[i + len(old):][:_CONTEXT], text[j + len(new):][:_CONTEXT])
            before = _same(source[max(0, i - _CONTEXT):i][::-1], text[max(0, j - _CONTEXT):j][::-1])
            distance = abs(i / len(source) - j / len(text))
            pairs.append((-(after + before), distance, i, j))
    used: set[int] = set()
    found: set[int] = set()
    for _, _, i, j in sorted(pairs):
        if i not in used and j not in found:
            used.add(i)
            found.add(j)
    return sorted(found)


def _substitutions(source: str, text: str) -> list[tuple[str, str, int]]:
    """``(old, new, offset of new in text)`` for short words that were exchanged."""
    a, b = list(_TOKEN.finditer(source)), list(_TOKEN.finditer(text))
    matcher = SequenceMatcher(
        None, [m.group().lower() for m in a], [m.group().lower() for m in b], autojunk=False
    )
    result = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "replace" or i2 - i1 > _MAX_TOKENS or j2 - j1 > _MAX_TOKENS:
            continue
        if {m.group() for m in (*a[i1:i2], *b[j1:j2])} <= _TRIVIAL:
            continue
        # One character says little on its own, so the characters just before it are shown too.
        for _ in range(2):
            joined = i1 and j1 and a[i1 - 1].end() == a[i1].start() and b[j1 - 1].end() == b[j1].start()
            if j2 - j1 > 2 or not joined or a[i1 - 1].group() != b[j1 - 1].group():
                break
            i1, j1 = i1 - 1, j1 - 1
        old, new = source[a[i1].start():a[i2 - 1].end()], text[b[j1].start():b[j2 - 1].end()]
        result.append((old, new, b[j1].start()))
    return result


def find_corrections(
    listed: list[tuple[str, str]], blocks: list[dict[str, Any]], source: dict[str, str]
) -> list[dict[str, Any]]:
    """Corrections with every place they were made in; ``source`` maps paragraph ids to text."""
    found: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for block in blocks:
        original, text = "\n".join(source[r] for r in block["refs"]), block["text"]
        taken: list[tuple[int, int]] = []

        def add(old: str, new: str, at: int) -> None:
            end = at + len(new)
            if any(at < stop and start < end for start, stop in taken):
                return
            taken.append((at, end))
            found.setdefault((old, new), []).append(
                {"block": block["id"], "at": at, "start": block["start"]}
            )

        for old, new in sorted(listed, key=lambda pair: -len(pair[1])):
            for at in _places(old, new, original, text):
                add(old, new, at)
        for old, new, at in _substitutions(original, text):
            add(old, new, at)
    return [{"from": old, "to": new, "places": places} for (old, new), places in found.items()]
