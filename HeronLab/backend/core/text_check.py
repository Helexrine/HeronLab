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

``auto`` marks a suggestion that ``accept_certain`` accepted without the user, and ``no_auto`` one of
those the user has decided since; taken back, it waits for the user like any unsure one.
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
    _set(doubt, decision, custom)
    return doubt


def _set(doubt: Doubt, decision: str, custom: str = "") -> None:
    """Write down what the user decided."""
    doubt["decision"], doubt["custom"] = decision, custom
    if doubt.pop("auto", False):
        doubt["no_auto"] = True
    if doubt.get("no_auto") and not decision:
        doubt["confident"] = False


def decide_many(doubts: list[Doubt], ids: list[str], decision: str) -> int:
    """Accept or keep the chosen doubts together, or with an empty decision take their decisions back.

    Those it cannot apply to, because nothing is suggested (for ``accept``) or their place is lost, stay as they are.
    """
    if decision not in ("", "accept", "keep"):
        raise ValueError(f"Not possible for several at once: {decision}")
    by_id = {d["id"]: d for d in doubts}
    if missing := [i for i in ids if i not in by_id]:
        raise LookupError(f"Doubt not found: {missing[0]}")
    chosen = [by_id[i] for i in ids]
    changed = [
        d for d in chosen
        if not d.get("history")
        and (d.get("decision") != decision or d.get("auto"))
        and (d["to"] or decision != "accept")
        # Keeping is for what waits: it never overrules what was accepted or written by hand.
        and (decision != "keep" or not d.get("decision"))
    ]
    for doubt in changed:
        _set(doubt, decision)
    return len(changed)


def accept_confident(doubts: list[Doubt]) -> int:
    """Accept every certain suggestion that is still undecided."""
    chosen = [d for d in doubts if d.get("confident") and d["to"] and not d.get("decision")]
    for doubt in chosen:
        doubt["decision"] = "accept"
    return len(chosen)


def turned_down(doubts: list[Doubt]) -> set[tuple[str, str]]:
    """The changes accepted without the user that the user then did not want."""
    return {(d["from"], d["to"]) for d in doubts if d.get("no_auto") and d.get("decision") != "accept"}


def accept_certain(doubts: list[Doubt], refused: set[tuple[str, str]] = frozenset()) -> int:
    """Accept the certain suggestions of a new check without asking, marked ``auto``.

    ``confident`` must say what ``is_certain`` found, not only what the model claims. ``refused`` is
    what ``turned_down`` returned for the check before: that is left to the user.
    """
    count = 0
    for doubt in doubts:
        if not doubt.get("confident") or not doubt["to"] or not doubt["places"] or doubt.get("decision"):
            continue
        if (doubt["from"], doubt["to"]) in refused:
            doubt.update(confident=False, no_auto=True)
            continue
        doubt.update(decision="accept", auto=True)
        count += 1
    return count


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
_UNIT_POWER = rf"(?:\s?(?=\^?-){_POWER}|{_POWER})"  # "mol-1", and "mol -1" as OCR writes it
_END = r"(?![A-Za-z0-9^+\-])"
_UNITS = re.compile(
    rf"{_UNIT}{_UNIT_POWER}?{_END}(?:\s?[/·×]\s?{_UNIT}{_UNIT_POWER}?{_END}|\s{_UNIT}{_UNIT_POWER}{_END})*"
)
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
        if text.startswith("}{", i):  # the two halves of a fraction are two numbers
            put(" ", i, i + 2)
            i, raised = i + 2, False
            continue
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
    for part in re.finditer(rf"([/·×\s]*)({_UNIT})({_UNIT_POWER})?", written):
        if "/" in part.group(1):
            below = -1
        power = int(part.group(3).replace("^", "").strip()) if part.group(3) else 1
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


_BEFORE_SIGN = "=(:<>≈±×≤≥/[,|;"


def _sign(folded: str, start: int) -> str | None:
    """``-`` or ``+`` for the number at ``start``; None where a dash there may be either."""
    before = folded[:start].rstrip(" ")
    if not before.endswith("-"):
        return "+"
    spaced = len(before) < start
    head = before[:-1]
    previous = head.rstrip(" ")[-1:]
    if previous == "^" or not previous:
        return None if spaced or previous else "-"
    if previous in _BEFORE_SIGN:
        return "-"
    if not head.endswith(" "):
        return "+"  # a range such as 10-20, or the hyphen of C-3
    if previous.isdigit():
        if spaced:
            return "+"  # "10 - 20"
        # "FNO2 -166" and "mol^-1 -46" end in a digit that is no quantity; "10 -20" may be either.
        return None if re.fullmatch(r"[\d.,]+", head.split()[-1]) else "-"
    return None if spaced else "-"


def _written(statement: str, known: str, kind: str) -> list[int]:
    """Where ``known`` has a statement, whatever the spaces between its characters.

    A space between two digits counts: it is how a lost superscript looks, "10 9" for 10^9.
    """
    pattern, previous, spaced = "", "", False
    for char in statement:
        if char.isspace():
            spaced = True
            continue
        if previous:
            digits = previous.isdigit() and char.isdigit()
            pattern += (r"\s+" if spaced else "") if digits else r"\s*"
        # OCR loses the raising of a charge: "HSO 4 -" is HSO4^-.
        pattern += r"\^?" if char == "^" and kind == "formula" else re.escape(char)
        previous, spaced = char, False
    first, last = statement.strip()[:1], previous
    head = r"(?<![A-Za-z])" if first.isalpha() else r"(?<![\d.^])" if first.isdigit() else ""
    tail = ""
    if last.isdigit():
        tail = r"(?!\d|\.\d)"
    elif last.isalpha():
        # CO is not the CO 2 of the book, and m is not its mol or m 2.
        tail = r"(?![a-z]|\s*\d)" if kind == "formula" else r"(?![A-Za-z^]|-\d)"
    if kind == "formula" and last.isalnum():
        # nor is the ion NH4+ the group NH4; a sign with a species after it is an addition
        tail += r"(?![+\-](?![A-Za-z0-9])|\s*\^?\d*[+\-](?!\s*[A-Za-z0-9(\[]))"
    return [m.start() for m in re.finditer(head + pattern + tail, known)]


def unstated(text: str, source: str) -> list[tuple[int, int]]:
    """Spans of ``text`` with a number, unit or chemical formula that ``source`` does not have.

    Only these are compared, because a model may split sentences and name their subject again. The
    way they are written does not matter (sub- and superscripts, spaces, the layout of formulas),
    except that a power such as 10^9 is not the number 109 and that a minus sign counts.
    """
    known = _fold(source)[0]
    formulas: set[str] = set()
    numbers: dict[str, set[Any]] = {}
    signs: dict[str, set[str | None]] = {}
    for kind, key, start, _ in _statements(known):
        if kind == "formula":
            formulas.add(key)
        else:
            numbers.setdefault(key[0], set()).add(key[1])
            signs.setdefault(key[0], set()).add(_sign(known, start))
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
        if not stated:
            stated = bool(_written(folded[start:end], known, kind))
        if stated and kind == "quantity" and (sign := _sign(folded, start)):
            there = signs.get(key[0])
            stated = not there or sign in there or None in there
        if not stated and (span := _raw_span(text, spans[start][0], spans[end - 1][1])):
            found.append(span)
    return sorted(found)


# ---- which changes need no user ----
# A model that calls a change certain is not enough. Ordinary words may be exchanged on its word;
# anything that carries a value or a formula must also stand in the text layer of the PDF.
PROTECTED = re.compile(r"!\[[^\]]*\]\([^)]*\)|</?[A-Za-z][^<>]*>|fig-[A-Za-z0-9_.-]+")
"""Images, tags and file names, which no suggestion may change."""

UNPROVEN = "改到了数字、符号、单位或公式，请对照原处"
"""Added to the reason of a change that the model was sure about and ``is_certain`` was not."""

_MATH = re.compile(r"\$\$[\s\S]+?\$\$|(?<!\\)\$[^\n$]+?(?<!\\)\$")
_RAISED_TAG = re.compile(r"<(sup|sub)>(.*?)</\1>")
_CJK = "\u3400-\u4dbf\u4e00-\u9fff"
_PIECE = re.compile(
    rf"[{_CJK}]|\d+(?:[.,]\d+)*|[^\W\d_{_CJK}]+(?:['’][^\W\d_{_CJK}]+)*|[^\s,.;:!?，。；：！？、“”‘’\"']"
)
_LATIN_WORD = re.compile(r"[A-Za-zÀ-ɏ]{2,}(?:['’][A-Za-zÀ-ɏ]+)*")
_CJK_VALUES = frozenset("零〇一二两三四五六七八九十百千万亿兆半倍点正负加减乘除度米克升秒吨")
_NUMBER_WORDS = re.compile(
    r"zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|(?:thir|four|fif|six|seven|eigh|nine)teen"
    r"|(?:twen|thir|for|fif|six|seven|eigh|nine)ty|hundreds?|thousands?|(?:m|b|tr)illions?|half|minus|plus"
    r"|(?:kilo|centi|deci|milli|micro|nano|pico)?(?:gram|met(?:er|re)|lit(?:er|re)|mole|joule|pascal|volt|watt)s?",
    re.IGNORECASE,
)
_COMMAND = re.compile(r"\\([A-Za-z]+)|\\.")
_SIGNS = {
    "times": "×", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓", "le": "≤", "leq": "≤", "ge": "≥",
    "geq": "≥", "ne": "≠", "neq": "≠", "approx": "≈", "infty": "∞", "int": "∫", "sum": "∑", "sqrt": "√",
    "to": "→", "rightarrow": "→", "circ": "°", "degree": "°", "lt": "<", "gt": ">",
}
_LAYOUT = frozenset(
    "frac dfrac tfrac left right mathrm text mathbf mathit displaystyle quad qquad limits begin end".split()
)
_DASHES = str.maketrans({
    "−": "-", "–": "-", "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u00ad": "",
})


def _script_kind(char: str) -> str:
    """``<super>`` or ``<sub>`` when ``char`` is a Unicode super- or subscript, else empty."""
    decomp = unicodedata.decomposition(char)
    if decomp.startswith("<super>"):
        return "<super>"
    if decomp.startswith("<sub>"):
        return "<sub>"
    return ""


def _command_text(name: str) -> str:
    if name in _LAYOUT:
        return ""
    if name in _SIGNS:
        return _SIGNS[name]
    try:
        case = "CAPITAL" if name[0].isupper() else "SMALL"
        return unicodedata.lookup(f"GREEK {case} LETTER {name.upper()}")
    except KeyError:
        return name  # sin, cos, ln and the like are printed as their names


def _skeleton(text: str) -> tuple[str, list[int], dict[int, str]]:
    """Digits, letters and signs without layout or markup, where each comes from, and the layout.

    The layout maps a position in the skeleton to what sets it apart from the character before:
    ``^`` or ``_`` for a super- or subscript, ``|`` between the two halves of a fraction.
    """
    chars: list[str] = []
    origins: list[int] = []
    layout: dict[int, str] = {}
    i = 0
    while i < len(text):
        if text.startswith("}{", i):
            layout[len(chars)] = "|"
            i += 2
            continue
        command = _COMMAND.match(text, i)
        if command:
            piece, end = _command_text(command.group(1)) if command.group(1) else "", command.end()
        else:
            piece, end = unicodedata.normalize("NFKC", text[i]), i + 1
            kind = _script_kind(text[i])
            if kind and not (i and _script_kind(text[i - 1]) == kind):
                layout[len(chars)] = "^" if kind == "<super>" else "_"
        for char in piece.translate(_DASHES):
            if char in "^_":
                layout[len(chars)] = char
            elif not char.isspace() and char not in "{}$&":
                if char == "°" and layout.get(len(chars)) == "^":
                    del layout[len(chars)]
                chars.append(char)
                origins.append(i)
        i = end
    return "".join(chars), origins, layout


def _set_apart(layer: str, before: int, after: int) -> bool:
    """Whether the text layer writes two neighbouring characters apart, or one of them raised."""
    return after > before + 1 or unicodedata.decomposition(layer[after]).startswith(("<super>", "<sub>"))


def _stated(needle: str, layer: str, apart: Iterable[int] = (), joined: Iterable[int] = ()) -> bool:
    """Whether the text layer has ``needle``, not as a part of a longer number.

    At the positions in ``apart`` and ``joined`` every such place must write the two neighbouring
    characters that way, because it cannot be told which place the doubt is about.
    """
    haystack, origins, _ = _skeleton(layer)
    found = False
    at = haystack.find(needle)
    while at >= 0:
        first, last = origins[at], origins[at + len(needle) - 1]
        cut_before = needle[0].isdigit() and layer[:first][-1:].isdigit()
        cut_after = needle[-1].isdigit() and layer[last + 1:][:1].isdigit()
        if not cut_before and not cut_after:
            if not all(n and _set_apart(layer, origins[at + n - 1], origins[at + n]) for n in apart):
                return False
            if any(n and _set_apart(layer, origins[at + n - 1], origins[at + n]) for n in joined):
                return False
            found = True
        at = haystack.find(needle, at + 1)
    return found


def _is_ordinary(piece: str) -> bool:
    """A word that is no number, unit, chemical formula or variable."""
    if re.fullmatch(rf"[{_CJK}]", piece):
        return piece not in _CJK_VALUES
    if not _LATIN_WORD.fullmatch(piece) or _NUMBER_WORDS.fullmatch(piece) or _UNITS.fullmatch(piece):
        return False
    symbols = re.findall(r"[A-Z][a-z]?", piece)
    return "".join(symbols) != piece or not set(symbols) <= _ELEMENTS


def _only_words(old: str, new: str) -> bool:
    """Whether only ordinary words, and the punctuation between them, are exchanged."""
    a, b = _PIECE.findall(old), _PIECE.findall(new)
    changed = [
        piece
        for tag, i1, i2, j1, j2 in SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if tag != "equal"
        for piece in (*a[i1:i2], *b[j1:j2])
    ]
    return bool(changed) and all(_is_ordinary(piece) for piece in changed)


def in_formula(text: str, spans: Iterable[tuple[int, int]]) -> bool:
    """Whether any of the spans touches a formula of the text."""
    formulas = [m.span() for m in _MATH.finditer(text)]
    return any(a < stop and start < b for a, b in spans for start, stop in formulas)


_WRAPPED_WORD = re.compile(r"([A-Za-zÀ-ɏ]{2,})[-‐‑]\s*\n\s*([A-Za-zÀ-ɏ]{2,})")


def is_certain(old: str, new: str, layer: str = "", *, in_formula: bool = False) -> bool:
    """Whether a change the model is sure about may be made without the user.

    ``layer`` is the text layer the PDF itself has for the place; leave it empty for a scan, where
    another reading of the same picture proves nothing.
    """
    old, new = (_RAISED_TAG.sub(lambda m: f"{'^' if m[1] == 'sup' else '_'}{{{m[2]}}}", t) for t in (old, new))
    if PROTECTED.findall(old) != PROTECTED.findall(new):
        return False
    old, new = PROTECTED.sub(" ", old), PROTECTED.sub(" ", new)  # unchanged, and not in the layer
    plain = not in_formula and "$" not in old + new and "\\" not in old + new
    if plain:
        old, new = (
            _WRAPPED_WORD.sub(lambda m: m[1] + m[2] if _is_ordinary(m[1] + m[2]) else m[0], t)
            for t in (old, new)
        )
        if _only_words(old, new):
            return True
    before, _, old_layout = _skeleton(old)
    after, _, new_layout = _skeleton(new)
    if before == after:
        if old_layout == new_layout:
            # Only the way it is written differs, unless a number was joined or cut.
            def _numbers(t: str) -> list[str]:
                parts: list[str] = []
                prev = ""
                for ch in t:
                    kind = _script_kind(ch)
                    if kind != prev and (kind or prev):
                        parts.append(" ")
                    parts.append(unicodedata.normalize("NFKC", ch))
                    prev = kind
                return re.findall(r"\d+(?:[.,]\d+)*", "".join(parts))

            return _numbers(old) == _numbers(new) or _stated(after, layer)
        changed = {n for n in old_layout.keys() | new_layout.keys() if old_layout.get(n) != new_layout.get(n)}
        if any(n in old_layout and n in new_layout for n in changed):
            return False  # a superscript turned into a subscript: plain text cannot tell them apart
        # "109" read as 10^9 is certain only if the text layer writes "10 9", and the other way round.
        return _stated(after, layer, changed & new_layout.keys(), changed & old_layout.keys())
    if len(after) < 2:
        return False  # a single character is found anywhere and proves nothing
    if not _stated(after, layer, new_layout if len(new_layout) > len(old_layout) else ()):
        return False
    return before in after or not _stated(before, layer)
