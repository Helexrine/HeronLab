"""Lenient matching of person-named reactions (decks with ``meta.name_answers``).

"Buchwald" answers "Buchwald–Hartwig Amination" unless it could just as well
mean another reaction of the same deck.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from itertools import permutations

from .plugins.text_recall import _damerau_levenshtein

RIGHT, WRONG, AMBIGUOUS = "right", "wrong", "ambiguous"

# Type words that may be left out; "reaction / 反应" says nothing and stands for any of them.
_TYPES = {
    "condensation": "缩合", "amination": "胺化", "rearrangement": "重排", "reduction": "还原",
    "oxidation": "氧化", "synthesis": "合成", "coupling": "偶联", "olefination": "烯化",
    "cyclization": "环化", "annulation": "成环", "cycloaddition": "环加成", "addition": "加成",
    "elimination": "消除", "fragmentation": "裂解", "degradation": "降解",
    "epoxidation": "环氧化", "dihydroxylation": "双羟基化", "hydroboration": "硼氢化",
    "arylation": "芳基化", "alkylation": "烷基化", "acylation": "酰化",
    "esterification": "酯化", "homologation": "同系化", "metathesis": "复分解",
}
_EN_WORDS = {**{w: w for w in _TYPES}, "cyclisation": "cyclization", "reaction": ""}
_ZH_WORDS = {**{zh: en for en, zh in _TYPES.items()}, "交叉偶联": "coupling", "反应": ""}
_ZH_SUFFIXES = sorted(_ZH_WORDS, key=len, reverse=True)
# Prefixes that are joined by a hyphen but are not a person.
_PREFIXES = {"aza", "oxa", "thia", "retro", "hetero", "homo", "nitro", "氮杂", "氧杂", "逆"}
_DASHES = "-‐‑‒–—―−"
_DASH_RE = re.compile(f"[{_DASHES}]")
_HAN_RE = re.compile(r"[\u4e00-\u9fff]")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text or "")).replace("’", "'")
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = re.sub(r"'s\b", "", text, flags=re.IGNORECASE).replace("'", "").replace("·", "")
    # "Cross-Coupling" is the type word "cross coupling", however it is joined.
    text = re.sub(f"cross[{_DASHES}]coupling", "cross coupling", text, flags=re.IGNORECASE)
    return " ".join(text.split()).strip(" .,;:!?。，")


def _split_types(text: str) -> tuple[str, frozenset[str]]:
    """Cut type words off the end, never leaving the name empty."""
    types: set[str] = set()
    while True:
        lowered = text.lower()
        zh = next((w for w in _ZH_SUFFIXES if lowered.endswith(w)), None)
        if zh and len(lowered) > len(zh):
            types.add(_ZH_WORDS[zh])
            text = text[: -len(zh)].rstrip(" 的")
            continue
        head, _, last = text.rpartition(" ")
        if head and last.lower() in _EN_WORDS:
            types.add(_EN_WORDS[last.lower()])
            text = re.sub(r"[ -]cross$", "", head, flags=re.IGNORECASE) if last.lower() == "coupling" else head
            continue
        return text, frozenset(types - {""})


def _words(text: str) -> tuple[str, ...]:
    return tuple(w for w in _DASH_RE.sub(" ", text.lower()).split() if w)


@dataclass(frozen=True)
class Name:
    full: str
    people: tuple[tuple[str, ...], ...]
    rest: tuple[str, ...]
    types: frozenset[str]


def _people(token: str) -> list[str]:
    """The persons in one dash-joined word, or nothing if it is not such a list."""
    parts = _DASH_RE.split(token)
    if len(parts) < 2 or any(p.lower() in _PREFIXES for p in parts):
        return []
    hyphen_only = not re.search("[–—]", token)
    for part in parts:
        if _HAN_RE.search(part):
            if len(part) < 2:
                return []
        elif hyphen_only and (len(part) < 3 or not part[0].isupper()):
            return []
    return parts


def parse(raw: str) -> list[Name]:
    """One name, or two when it carries an abbreviation in brackets."""
    text = _fold(raw)
    extra = [m for m in re.findall(r"[(（]([^()（）]+)[)）]", text)]
    text = " ".join(re.sub(r"[(（][^()（）]*[)）]", " ", text).split())
    core, types = _split_types(text)
    head, _, tail = core.partition(" ")
    people = _people(head)
    rest = tail if people else ""
    if not people:
        people = [core]
    name = Name(
        full=" ".join(_words(text)),
        people=tuple(_words(p) for p in people if _words(p)),
        rest=_words(rest),
        types=types,
    )
    return [name] + [n for abbr in extra for n in parse(abbr)]


def _same(typed: str, person: str, typo: bool) -> bool:
    if typed == person:
        return True
    long_enough = len(person) >= (4 if _HAN_RE.search(person) else 5)
    return typo and long_enough and _damerau_levenshtein(typed, person) <= 1


def _covers(words: tuple[str, ...], people: tuple[tuple[str, ...], ...], typo: bool) -> bool:
    """Whether the words are some of the persons, in any order, each named once."""
    if not words:
        return True
    for index, person in enumerate(people):
        head = words[: len(person)]
        if len(head) == len(person) and _same(" ".join(head), " ".join(person), typo):
            if _covers(words[len(person) :], people[:index] + people[index + 1 :], typo):
                return True
    return False


class Reaction:
    """Everything one reaction of a deck may be called."""

    def __init__(self, names: list[str]) -> None:
        self.names = [n for raw in names for n in parse(raw)]
        self.types = frozenset().union(*(n.types for n in self.names)) if self.names else frozenset()
        # A name with brackets may also be typed whole, what is inside them included.
        self.full = {n.full for n in self.names} | {
            " ".join(_words(re.sub(r"[()（）]", " ", _fold(raw)))) for raw in names
        }

    def nearly(self, full: str) -> bool:
        """A whole name with one slip, the type word included."""
        return any(_same(full, name, True) for name in self.full)

    def loosely(self, typed: Name, words: tuple[str, ...], typo: bool) -> bool:
        if not typed.types <= self.types:
            return False
        for name in self.names:
            candidates = [words]
            if name.rest and words[-len(name.rest) :] == name.rest:
                candidates.append(words[: -len(name.rest)])
            if any(c and _covers(c, name.people, typo) for c in candidates):
                return True
        return False


def judge(user_input: str, target: Reaction, others: list[Reaction], *, typo: bool = True) -> str:
    """``right``, ``wrong``, or ``ambiguous`` when it may mean another reaction as well."""
    text = " ".join(re.sub(r"[()（）]", " ", _fold(user_input)).split())
    if not text:
        return WRONG
    full = " ".join(_words(text))
    if full in target.full:
        return RIGHT
    core, types = _split_types(text)
    typed = Name(full=full, people=(), rest=(), types=types)
    words = _words(core)

    def reaches(reaction: Reaction, with_typo: bool) -> bool:
        return full in reaction.full or reaction.loosely(typed, words, with_typo)

    exact = target.loosely(typed, words, False)
    if any(reaches(other, False) for other in others):
        if exact:
            return AMBIGUOUS
        # Another reaction was named; a near miss of this one must not count.
        return WRONG
    if exact:
        return RIGHT
    if typo and (target.loosely(typed, words, True) or target.nearly(full)):
        close = any(reaches(other, True) or other.nearly(full) for other in others)
        return AMBIGUOUS if close else RIGHT
    return WRONG
