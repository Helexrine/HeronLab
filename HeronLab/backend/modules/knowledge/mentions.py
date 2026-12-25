"""Which cards a card text names, and what a text says when read as plain words.

Card names are links in the reader, the suggested connections and the search all read a
text through here, so that ``NH₃``, ``NH3`` and ``$\\mathrm{NH_3}$`` are one thing everywhere.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Iterable, Iterator

from .citations import LINK as CITATION

# Parts of Markdown that are not running text. Formulas are read, but never cut into.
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
    """A formula as one would type it: ``\\mathrm{NH_4^{+}}`` is ``NH4+``."""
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
    """``text`` with width and subscripts folded (and case, with ``case``), and for every
    character of the result the place in ``text`` it came from."""
    out: list[str] = []
    places: list[int] = []
    for place, char in enumerate(text):
        folded = unicodedata.normalize("NFKC", char)
        if case:
            folded = folded.casefold()
        out.append(folded)
        places += [place] * len(folded)
    return "".join(out), places


def _exact_case(name: str) -> bool:
    """Formulas and symbols keep their case: ``CO`` is not ``Co``, and ``NO`` is not "no"."""
    return name.isascii() and (len(name) <= 2 or any(c.isdigit() for c in name) or name[1:].lower() != name[1:])


def _pattern(name: str) -> str:
    pattern = re.escape(name)
    if name[0].isascii() and name[0].isalnum():
        pattern = r"(?<![A-Za-z0-9])" + pattern
    if name[-1].isascii() and name[-1].isalnum():
        # A word may be in the plural; a formula may not.
        if len(name) >= 4 and name[-1].isalpha() and not _exact_case(name):
            pattern += r"(?:e?s)?"
        pattern += r"(?![A-Za-z0-9])"
    return pattern


class Names:
    """The names of the cards, ready to be found in texts. The longest name wins."""

    def __init__(self, names: Iterable[tuple[str, str]]) -> None:
        """``names``: (name, card id), titles and aliases alike."""
        self._finders: list[tuple[bool, re.Pattern[str], dict[str, str]]] = []
        groups: dict[bool, dict[str, str]] = {True: {}, False: {}}
        for name, card_id in names:
            name = " ".join(unicodedata.normalize("NFKC", name).split())
            if not name:
                continue
            exact = _exact_case(name)
            groups[exact].setdefault(name if exact else name.casefold(), card_id)
        for exact, found in groups.items():
            if found:
                longest = sorted(found, key=len, reverse=True)
                pattern = "|".join(f"({_pattern(n)})" for n in longest)
                self._finders.append((exact, re.compile(pattern), {str(i): found[n] for i, n in enumerate(longest, 1)}))

    def find(self, text: str) -> Iterator[tuple[int, int, str]]:
        """(start, end, card id) of every name in ``text``, none overlapping another."""
        hits: list[tuple[int, int, str]] = []
        for exact, pattern, cards in self._finders:
            folded, places = fold(text, case=not exact)
            for match in pattern.finditer(folded):
                start, end = places[match.start()], places[match.end() - 1] + 1
                hits.append((start, end, cards[str(match.lastindex)]))
        taken = 0
        for start, end, card_id in sorted(hits, key=lambda h: (h[0], h[0] - h[1])):
            if start >= taken:
                taken = end
                yield start, end, card_id

    def only(self, text: str) -> str | None:
        """The card ``text`` is the name of, and nothing else."""
        for start, end, card_id in self.find(text):
            return card_id if (start, end) == (0, len(text)) else None
        return None


def mentions(markdown: str, names: Names, own_id: str) -> dict[str, int]:
    """How often a text names each other card."""
    counts: dict[str, int] = {}
    for _, _, card_id in names.find(readable(markdown)):
        if card_id != own_id:
            counts[card_id] = counts.get(card_id, 0) + 1
    return counts


def link_cards(markdown: str, names: Names, own_id: str) -> str:
    """The text with every name of another card made a link, ``(#card/<id>)``, for reading only."""

    def link(label: str, card_id: str) -> str:
        return f"[{label}](#card/{card_id})"

    def words(segment: str) -> str:
        out, done = [], 0
        for start, end, card_id in names.find(segment):
            if card_id != own_id:
                out += [segment[done:start], link(segment[start:end], card_id)]
                done = end
        return "".join(out) + segment[done:]

    out, done = [], 0
    for match in _PART.finditer(markdown):
        out.append(words(markdown[done : match.start()]))
        part = match.group()
        if match["math"] and not part.startswith("$$"):
            card_id = names.only(plain_math(part))
            if card_id and card_id != own_id:
                part = link(part, card_id)
        out.append(part)
        done = match.end()
    out.append(words(markdown[done:]))
    # "![" would make a picture of a link.
    return re.sub(r"!(?=\[(?:[^\[\]\n]|\[[^\[\]\n]*\])*\]\(#card/)", r"\\!", "".join(out))


def snippet(text: str, query: str, around: int = 28) -> tuple[str, str, str, int] | None:
    """Where ``query`` first stands in ``text``: what is before, itself, what follows, and how often it occurs."""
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
