"""Search the texts of knowledge cards as plain words (K9).

Formulas are flattened so that ``NH₃``, ``NH3`` and ``$\\mathrm{NH_3}$`` match alike,
while Markdown markup and citation links are ignored.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from backend.core.db import HeronDB

from . import store
from .citations import LINK as CITATION

# Parts of Markdown that are not running text. Formulas are read, never cut into.
_PART = re.compile(
    r"(?P<code>```[\s\S]*?```|`[^`\n]*`)"
    r"|(?P<math>\$\$[\s\S]+?\$\$|(?<!\\)\$[^\n$]+?(?<!\\)\$)"
    r"|(?P<link>!?\[(?:[^\[\]\n]|\[[^\[\]\n]*\])*\]\([^()\n]*(?:\([^()\n]*\)[^()\n]*)*\))"
    r"|(?P<skip><[^<>\n]+>|https?://[^\s)]+)"
)
_SYMBOLS = {
    "to": "→", "rightarrow": "→", "longrightarrow": "→", "rightleftharpoons": "⇌", "leftrightarrow": "↔",
    "cdot": "·", "times": "×", "pm": "±", "degree": "°", "circ": "°", "approx": "≈", "leq": "≤", "geq": "≥",
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "Delta": "Δ", "pi": "π", "sigma": "σ",
    "lambda": "λ", "mu": "μ",
}
_WRAPPERS = re.compile(r"\\(?:mathrm|mathbf|mathit|text|textrm|ce|operatorname|mathsf)\b")
_COMMAND = re.compile(r"\\([A-Za-z]+)")


def plain_math(tex: str) -> str:
    """A formula as one would type it: ``\\mathrm{NH_4^{+}}`` becomes ``NH4+``."""
    text = _WRAPPERS.sub("", tex.strip("$"))
    text = _COMMAND.sub(lambda m: _SYMBOLS.get(m[1], " "), text)
    text = re.sub(r"\\[,;:! ]|~", " ", text).replace("\\", "")
    return " ".join(re.sub(r"[{}_^$]", "", text).split())


def readable(markdown: str) -> str:
    """The words of a text without its markup and citations, on one line."""

    def part(match: re.Match[str]) -> str:
        whole = match.group()
        if match["math"]:
            return plain_math(whole)
        if match["link"]:
            if CITATION.fullmatch(whole) or whole.startswith("!"):
                return ""
            return whole[1 : whole.index("](")]
        if match["code"]:
            return "" if whole.startswith("```") else whole.strip("`")
        return " "

    text = _PART.sub(part, markdown)
    text = re.sub(r"(?m)^[ \t]*(?:#{1,6}|>|[-+*](?=[ \t])|\|?[-:| ]{3,}\|?)[ \t]*", " ", text)
    return " ".join(re.sub(r"\*+|\|", " ", text).split())


def fold(text: str, *, case: bool = True) -> tuple[str, list[int]]:
    """``text`` with width and subscripts folded (and case, with ``case``), plus source indices."""
    out: list[str] = []
    places: list[int] = []
    for place, char in enumerate(text):
        folded = unicodedata.normalize("NFKC", char)
        if case:
            folded = folded.casefold()
        out.append(folded)
        places += [place] * len(folded)
    return "".join(out), places


def snippet(text: str, query: str, around: int = 28) -> tuple[str, str, str, int] | None:
    """Where ``query`` first stands in ``text``: before, match, after, and total occurrences."""
    folded, places = fold(text)
    wanted = fold(query)[0]
    at = folded.find(wanted) if wanted else -1
    if at < 0:
        return None
    start, end = places[at], places[at + len(wanted) - 1] + 1
    left, right = max(0, start - around), min(len(text), end + around)
    # Do not begin or end in the middle of a word.
    if left and " " in text[left:start]:
        left = text.index(" ", left) + 1
    if right < len(text) and " " in text[end:right]:
        right = text.rindex(" ", end, right)
    before = ("…" if left else "") + text[left:start]
    after = text[end:right] + ("…" if right < len(text) else "")
    return before, text[start:end], after, folded.count(wanted)


def search_texts(db: HeronDB, query: str) -> list[dict[str, Any]]:
    """Cards whose body contains ``query``, ordered by match count descending."""
    wanted = readable(query)
    if not wanted:
        return []
    found = []
    for card_id, body in store.list_bodies(db).items():
        hit = snippet(readable(body), wanted)
        if hit:
            before, match, after, count = hit
            found.append(
                {
                    "card_id": card_id,
                    "before": before,
                    "match": match,
                    "after": after,
                    "count": count,
                }
            )
    return sorted(found, key=lambda f: -f["count"])
