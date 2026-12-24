"""Doubts about a text that a model read, heard or tidied up, and what the user decided about them.

Shared by the modules whose text comes from recognition and is then edited by a model. It works on
data in memory only; every module keeps its own files. A doubt is a dict::

    {"id": "c1", "from": "109 s-1", "to": "10^9 s-1",   # `to` is empty if nothing is suggested
     "reason": "...", "confident": True,
     "places": [{"block": "b0001", "at": 12}],          # code points in the ORIGINAL text of a block
     "decision": "" | "accept" | "keep" | "custom", "custom": ""}

The original text is never changed: what is shown is worked out from it and the decisions, so every
decision can be taken back. Modules may add fields of their own. ``history`` marks a doubt whose
places are lost: it is shown, but can no longer be decided.
"""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any, Iterable

Doubt = dict[str, Any]

DECISIONS = ("", "accept", "keep", "custom")

GUIDE = """- Report wording as doubtful only if the context shows that it was misread or misheard. Never correct what
  the author says, even if it is wrong.
- A correction is certain only if the context leaves no doubt about it. If several readings are
  possible, or none makes sense, it is not certain.
- Copy the doubtful wording into `from` exactly as it stands in the text you were given, errors included."""
"""What counts as a doubt, for the prompts of all modules. It is added to the fixed part, not to the
instructions the user can edit; each module adds what is typical of its material."""


# ---- decisions ----
def new_doubt(doubt_id: str, old: str, new: str = "", *, reason: str = "", confident: bool = False,
              places: list[dict[str, Any]] | None = None, **extra: Any) -> Doubt:
    return {"id": doubt_id, "from": old, "to": new, "reason": reason, "confident": confident and bool(new),
            "places": places or [], "decision": "", "custom": "", **extra}


def value(doubt: Doubt) -> str:
    """What stands in the text for a doubt, decided or not."""
    decision = doubt.get("decision") or ""
    if decision == "custom":
        return doubt.get("custom") or doubt["from"]
    if decision == "accept" or (not decision and doubt.get("confident")):
        return doubt["to"] or doubt["from"]
    return doubt["from"]


def decide(doubts: list[Doubt], doubt_id: str, decision: str, custom: str = "") -> Doubt:
    """Set or, with an empty decision, take back what the user decided."""
    if decision not in DECISIONS:
        raise ValueError(f"Unknown decision: {decision}")
    custom = custom.strip() if decision == "custom" else ""
    if decision == "custom" and not custom:
        raise ValueError("The replacement text is empty")
    doubt = next((d for d in doubts if d["id"] == doubt_id), None)
    if doubt is None:
        raise LookupError("Doubt not found")
    if doubt.get("history"):
        raise ValueError("This decision can no longer be changed")
    if decision == "accept" and not doubt["to"]:
        raise ValueError("There is no suggestion to accept")
    doubt["decision"], doubt["custom"] = decision, custom
    return doubt


def decide_many(doubts: list[Doubt], ids: list[str], decision: str) -> int:
    """Accept the chosen suggestions together, or with an empty decision take their decisions back.

    Those it cannot apply to, because nothing is suggested or their place is lost, stay as they are.
    """
    if decision not in ("", "accept"):
        raise ValueError(f"Not possible for several at once: {decision}")
    by_id = {d["id"]: d for d in doubts}
    if missing := [i for i in ids if i not in by_id]:
        raise LookupError(f"Doubt not found: {missing[0]}")
    chosen = [by_id[i] for i in ids]
    changed = [
        d for d in chosen
        if not d.get("history") and d.get("decision") != decision and (d["to"] or not decision)
    ]
    for doubt in changed:
        doubt["decision"], doubt["custom"] = decision, ""
    return len(changed)


def accept_confident(doubts: list[Doubt]) -> int:
    """Accept every certain suggestion that is still undecided."""
    chosen = [d for d in doubts if d.get("confident") and d["to"] and not d.get("decision")]
    for doubt in chosen:
        doubt["decision"] = "accept"
    return len(chosen)


def pending(doubts: list[Doubt]) -> dict[str, int]:
    """Undecided doubts, counted apart: certain ones already show the suggestion."""
    is_open = [bool(d.get("confident")) for d in doubts if not d.get("decision")]
    return {"confident": sum(is_open), "unsure": len(is_open) - sum(is_open)}


# ---- context ----
_CONTEXT_FORMULA = re.compile(r"\$\$[^$]+\$\$|\$[^$\n]+\$")
_AROUND = 60  # characters of the line shown on each side of a doubt


def excerpt(text: str, start: int, end: int, width: int = _AROUND) -> dict[str, str]:
    """The words at ``start:end`` with what stands around them on their line. Formulas stay whole."""
    formulas = [m.span() for m in _CONTEXT_FORMULA.finditer(text)]

    def widen(a: int, b: int) -> tuple[int, int]:
        for left, right in formulas:
            if left < b and a < right:
                a, b = min(a, left), max(b, right)
        return a, b

    start, end = widen(start, end)
    first = text.rfind("\n", 0, start) + 1
    last = len(text) if (found := text.find("\n", end)) < 0 else found
    a, b = max(first, start - width), min(last, end + width)
    for left, right in formulas:
        if left < a < right:
            a = left
        if left < b < right:
            b = right
    return {
        "before": ("…" if a > first else "") + text[a:start],
        "word": text[start:end],
        "after": text[end:b] + ("…" if b < last else ""),
    }


def in_context(doubts: list[Doubt], texts: dict[str, str]) -> list[Doubt]:
    """Copies of the doubts, each with the ``context`` of its first place, to be shown but not stored.

    ``texts`` maps block ids to their original text. A doubt whose place is not known gets none.
    """
    found: dict[str, dict[str, str]] = {}
    for block, original in texts.items():
        text, marks = shown(block, original, doubts)
        for mark in marks:
            if mark["id"] not in found:
                found[mark["id"]] = excerpt(text, mark["from"], mark["to"])
    return [{**d, "context": found[d["id"]]} if d["id"] in found else dict(d) for d in doubts]


# ---- places ----
def _overlap_free(places: Iterable[tuple[int, Doubt]]) -> list[tuple[int, Doubt]]:
    """Of overlapping places the first one stays, and of those starting together the longest."""
    kept: list[tuple[int, Doubt]] = []
    end = 0
    for at, doubt in sorted(places, key=lambda p: (p[0], -len(p[1]["from"]))):
        if at >= end:
            kept.append((at, doubt))
            end = at + len(doubt["from"])
    return kept


def shown(block: str, original: str, doubts: list[Doubt]) -> tuple[str, list[dict[str, Any]]]:
    """The text of a block as it reads now, and ``{"id", "from", "to"}`` offsets of every doubt in it."""
    places = [
        (p["at"], d) for d in doubts for p in d.get("places") or []
        if p["block"] == block and d["from"] and original[p["at"]:p["at"] + len(d["from"])] == d["from"]
    ]
    text, marks, done = "", [], 0
    for at, doubt in _overlap_free(places):
        text += original[done:at]
        marks.append({"id": doubt["id"], "from": len(text), "to": len(text) + len(value(doubt))})
        text += value(doubt)
        done = at + len(doubt["from"])
    return text + original[done:], marks


def drop_overlaps(doubts: list[Doubt]) -> list[Doubt]:
    """Take away the places that ``shown`` would skip, and the doubts that have none left."""
    had = {id(d) for d in doubts if d["places"]}
    by_block: dict[str, list[tuple[int, Doubt]]] = {}
    for doubt in doubts:
        for place in doubt["places"]:
            by_block.setdefault(place["block"], []).append((place["at"], doubt))
    kept = {(b, at, id(d)) for b, places in by_block.items() for at, d in _overlap_free(places)}
    for doubt in doubts:
        doubt["places"] = [p for p in doubt["places"] if (p["block"], p["at"], id(doubt)) in kept]
    return [d for d in doubts if d["places"] or id(d) not in had]


def occurrences(word: str, text: str) -> list[int]:
    """Where ``word`` stands in ``text``, not counting a number that is only a part of another."""
    found = [m.start() for m in re.finditer(re.escape(word), text)] if word else []
    whole = [
        i for i in found
        if not (word[0].isdigit() and text[:i][-1:].isdigit())
        and not (word[-1].isdigit() and text[i + len(word):][:1].isdigit())
    ]
    return whole or found[:1]


def put_back(text: str, changes: list[tuple[int, str, str]]) -> tuple[str, list[int]]:
    """Undo edits: ``changes`` are ``(offset, words there now, original words)`` that do not overlap.

    Returns the original text and the offset of each change in it, in the order given.
    """
    result, done = "", 0
    offsets = [0] * len(changes)
    for n in sorted(range(len(changes)), key=lambda i: changes[i][0]):
        at, now, original = changes[n]
        if at < done or text[at:at + len(now)] != now:
            raise ValueError("The changes do not match the text")
        result += text[done:at]
        offsets[n] = len(result)
        result += original
        done = at + len(now)
    return result + text[done:], offsets


# ---- changes of wording that nobody reported ----
# The model lists its corrections, but not reliably. The text is therefore also compared with the
# transcript: a listed entry that matches nothing is ignored, and a change nobody listed is added.
_TOKEN = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]|[^\W_\u3400-\u4dbf\u4e00-\u9fff]+")
_CONTEXT = 8  # characters looked at on each side to tell equal words apart
_MAX_TOKENS = 8  # a longer difference is rewritten or lost text; other checks report that
_TRIVIAL = set("的地得他她它")


def _anywhere(word: str, text: str) -> list[int]:
    return [m.start() for m in re.finditer(re.escape(word), text)]


def _same(a: str, b: str) -> int:
    """How many leading characters agree."""
    count = 0
    for x, y in zip(a, b):
        if x != y:
            break
        count += 1
    return count


def replaced_at(old: str, new: str, source: str, text: str) -> list[int]:
    """Offsets of ``new`` in ``text`` that stand where ``source`` has ``old``."""
    pairs = []
    for i in _anywhere(old, source):
        for j in _anywhere(new, text):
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
            for at in replaced_at(old, new, original, text):
                add(old, new, at)
        for old, new, at in _substitutions(original, text):
            add(old, new, at)
    return [{"from": old, "to": new, "places": places} for (old, new), places in found.items()]


# ---- changes of facts that nobody reported ----
_FORMULA = re.compile(r"(?<![A-Za-z])(?:\[?[A-Z][a-z]?\d*\]?){1,}(?:\d*[+\-−](?![A-Za-z0-9]))?")
_NUMBER = re.compile(r"\d+(?:\.\d+)?")


def facts(text: str) -> tuple[set[str], set[str]]:
    """Numbers and chemical formulas of a text, with notation differences folded away.

    A lost superscript is folded away too; use ``unstated`` where 109 and 10^9 must differ.
    """
    text = unicodedata.normalize("NFKC", text)
    text = re.sub(r"\\(?:mathrm|text|ce|mathbf|mathit)\b", "", text)
    text = re.sub(r"\\(?:times|cdot)", "×", text)
    text = re.sub(r"\\[A-Za-z]+", " ", text)
    text = re.sub(r"[${}_^\\]", "", text).replace("−", "-")
    text = re.sub(r"(?<=\d)[ ,](?=\d{3}(?!\d))", "", text)  # 20 260 and 20,260
    formulas = set()
    for match in _FORMULA.finditer(text):
        word = match.group(0).replace("[", "").replace("]", "")
        if re.search(r"\d|[+\-]$", word) and re.search(r"[A-Z]", word):
            formulas.add(word)
    rest = _FORMULA.sub(lambda m: " " if m.group(0).replace("[", "").replace("]", "") in formulas else m.group(0), text)
    return set(_NUMBER.findall(rest)), formulas


_MARKUP = re.compile(
    r"\\(?P<cmd>[A-Za-z]+) ?|\\(?P<space>[,;:! ])|<(?P<sup>/?sup)>|</?(?:sub|b|i|em|strong)>|[$_{}\\*]"
)
_SYMBOLS = {"times": "×", "cdot": "·", "circ": "°", "degree": "°", "mu": "μ", "Omega": "Ω", "pm": "±"}
_FONTS = {"mathrm", "text", "ce", "mathbf", "mathit", "rm", "left", "right"}
_ELEMENTS = frozenset(
    "H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr Rb "
    "Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu "
    "Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr".split()
)
_UNIT = (
    r"(?:%|°\s?[CF]|°|(?:[TGMkhdcmμnpf]|da)?(?:mol|cal|bar|eV|Hz|Pa|Wb|rad|m|g|s|A|K|J|W|V|N|C|Ω|S|T|L|l|M)"
    r"|min|h|atm|Torr|mmHg|ppm|ppb|Å|amu)"
)
_POWER = r"(?:\^?-\d|\^\d|(?<=m)[23])"
_END = r"(?![A-Za-z0-9^+\-])"
_UNITS = re.compile(rf"{_UNIT}{_POWER}?{_END}(?:\s?[/·×]\s?{_UNIT}{_POWER}?{_END}|\s{_UNIT}{_POWER}{_END})*")
_LONE_POWER = re.compile(rf"(?<![A-Za-z0-9]){_UNIT}{_POWER}{_END}")
_QUANTITY = re.compile(r"(?<![\d.])(\d{1,3}(?:[ ,]\d{3})+(?!\d)(?:\.\d+)?|\d+(?:\.\d+)?)(\^[+\-]?\d+)?")
_COMPOUND = re.compile(r"(?<![A-Za-z])(?:[A-Z][a-z]?\d*|[\[\]()](?=[A-Z\[\]()\d^+\-])\d*)+(?:\^?\d*[+\-](?![A-Za-z0-9]))?")


def _fold(text: str) -> tuple[str, list[tuple[int, int]]]:
    """Text without markup, with ``^`` before superscripts, and where each character comes from."""
    chars: list[str] = []
    spans: list[tuple[int, int]] = []

    def put(folded: str, start: int, end: int) -> None:
        for char in folded:
            if char == "°" and chars[-1:] == ["^"]:
                chars.pop()
                spans.pop()
            chars.append(char)
            spans.append((start, end))

    i, raised = 0, False
    while i < len(text):
        if match := _MARKUP.match(text, i):
            command, end = match.group("cmd"), match.end()
            if command and command not in _FONTS:
                put(_SYMBOLS.get(command, " "), i, end)
            elif match.group("space"):
                put(" ", i, end)
            elif match.group("sup") == "sup":
                put("^", i, end)
            i, raised = end, False
            continue
        char = text[i]
        is_raised = unicodedata.decomposition(char).startswith("<super>")
        if is_raised and not raised:
            put("^", i, i)
        raised = is_raised
        put(unicodedata.normalize("NFKC", char).replace("−", "-").replace("–", "-"), i, i + 1)
        i += 1
    return "".join(chars), spans


def _raw_span(text: str, start: int, end: int) -> tuple[int, int] | None:
    """The span, widened so that it does not cut a brace, a formula or a tag in half."""
    while text[start:end].count("{") > text[start:end].count("}") and text[end:end + 1] == "}":
        end += 1
    if text[start:end].count("<sup>") > text[start:end].count("</sup>") and text.startswith("</sup>", end):
        end += len("</sup>")
    if text[start:end].count("$") % 2:
        if text[end:end + 1] == "$":
            end += 1
        elif start and text[start - 1] == "$":
            start -= 1
    elif "$" in text[start:end] and start and text[start - 1] == "$" == text[end:end + 1]:
        start, end = start - 1, end + 1
    part = text[start:end]
    return (start, end) if part.count("{") == part.count("}") and part.count("$") % 2 == 0 else None


def find_folded(word: str, text: str) -> list[tuple[int, int]]:
    """Spans of ``text`` that say ``word``, whichever way sub- and superscripts are written."""
    needle = _fold(word)[0].strip()
    folded, spans = _fold(text)
    found = []
    for at in occurrences(needle, folded):
        span = _raw_span(text, spans[at][0], spans[at + len(needle) - 1][1])
        if span and (not found or span[0] >= found[-1][1]):
            found.append(span)
    return found


def _unit_key(written: str) -> frozenset[tuple[str, int]]:
    """``kJ/mol``, ``kJ mol-1`` and ``kJ mol^-1`` are the same unit."""
    key, below = set(), 1
    for part in re.finditer(rf"([/·×\s]*)({_UNIT})({_POWER})?", written):
        if "/" in part.group(1):
            below = -1
        power = int(part.group(3).replace("^", "")) if part.group(3) else 1
        key.add((re.sub(r"\s", "", part.group(2)), below * power))
    return frozenset(key)


def _is_compound(word: str) -> bool:
    symbols = re.findall(r"[A-Z][a-z]?", word)
    if not symbols or not all(s in _ELEMENTS for s in symbols):
        return False
    return bool(re.search(r"\d|[+\-]$", word)) or len(symbols) > 1


def _statements(folded: str) -> list[tuple[str, Any, int, int]]:
    """``(kind, key, start, end)`` of the formulas and of the numbers with their units."""
    result: list[tuple[str, Any, int, int]] = []
    rest = folded

    def blank(start: int, end: int) -> None:
        nonlocal rest
        rest = rest[:start] + " " * (end - start) + rest[end:]

    for match in _QUANTITY.finditer(folded):
        before = folded[match.start() - 1:match.start()]
        if before.isalpha() or before in (")", "]", "^"):
            continue  # the 3 of NH3, the 2 of (NH4)2SO4, a charge
        unit = _UNITS.match(folded, match.end() + (folded[match.end():match.end() + 1] == " "))
        number = re.sub("[ ,]", "", match.group(1)) + (match.group(2) or "").replace("+", "")
        end = unit.end() if unit else match.end()
        result.append(("quantity", (number, _unit_key(unit.group()) if unit else None), match.start(), end))
        blank(match.start(), end)
    for match in _LONE_POWER.finditer(rest):
        blank(*match.span())
    for match in _COMPOUND.finditer(rest):
        word = re.sub(r"[\[\]()^]", "", match.group())
        if _is_compound(word):
            result.append(("formula", word, *match.span()))
            blank(*match.span())
    result += [("quantity", (m.group(), None), *m.span()) for m in _NUMBER.finditer(rest)]
    return result


def unstated(text: str, source: str) -> list[tuple[int, int]]:
    """Spans of ``text`` with a number, unit or chemical formula that ``source`` does not have.

    Only these are compared, because a model may split sentences and name their subject again. The
    way they are written does not matter, except that a power such as 10^9 is not the number 109.
    """
    known = _fold(source)[0]
    formulas: set[str] = set()
    numbers: dict[str, set[Any]] = {}
    for kind, key, _, _ in _statements(known):
        if kind == "formula":
            formulas.add(key)
        else:
            numbers.setdefault(key[0], set()).add(key[1])
    # "between 10 and 20 kJ" and a table heading "E / kJ" give a unit to numbers that stand apart from it.
    units = {_unit_key(m.group()) for m in re.finditer(rf"(?<![A-Za-z]){_UNITS.pattern}", known)}

    folded, spans = _fold(text)
    found = []
    for kind, key, start, end in _statements(folded):
        if kind == "formula":
            stated = key in formulas
        else:
            number, unit = key
            grouped = re.match(r"\d{1,3}(?:[ ,]\d{3})+(?![\d.^])", folded[start:end])
            stated = number in numbers or bool(grouped) and all(  # "20 200" may be two numbers
                part in numbers for part in re.split("[ ,]", grouped.group())
            )
            if stated and unit:
                beside = numbers.get(number, set()) - {None}
                stated = unit in beside or (not beside and unit in units)
        if not stated and (span := _raw_span(text, spans[start][0], spans[end - 1][1])):
            found.append(span)
    return sorted(found)
