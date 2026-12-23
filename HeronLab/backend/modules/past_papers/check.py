"""Let a model look for transcription errors in a question and its mark scheme.

The model only lists what looks wrong, it never returns a rewritten text, so nothing can change
without being listed. The doubts and the user's decisions are handled by ``core.text_check``; what
is particular to exam papers is here: the prompt, and what the program does not take on trust.

Each side of a question keeps ``{"base", "doubts", "checked_at", "model", "discarded"}``. Places
are offsets in ``base``; the text shown is always ``text_check.shown(side, base, doubts)``.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

from backend.core import text_check
from backend.core.db import HeronDB

from . import store

_SYSTEM = f"""You proofread the transcription of one question, or its mark scheme, of an Edexcel A level
Mathematics paper. It was read from the printed page by character recognition.
Typical errors: a lost superscript or subscript; a misplaced fraction, root or integral limit; l/1, O/0 or
x/× confused; a lost minus sign; a misread M1/A1/B1 in a mark scheme; a table whose columns ran into each
other; a missing line.
Only correct transcription errors. Do not solve the question, polish the wording or change what it asks.
If the question itself looks wrong, you may report it, but never as certain.
Never change image references, HTML tags or file names that start with fig-.
You also get the text layer of the PDF. Its formulas are laid out badly; use it only to check numbers
and words.
{text_check.GUIDE}
- Give `from` enough of the surrounding text that it occurs only once. `to` replaces all of `from`; leave it
  empty only if you cannot suggest anything. To delete words, include their neighbours in `from` and `to`.
- Do not report anything you would not change.

Answer with JSON only, with every backslash doubled as JSON requires:
{{"doubts": [{{"from": "$x2$", "to": "$x^{{2}}$", "confident": true, "reason": "..."}}]}}
An empty list is a good answer. Write `reason` in Chinese."""


class ChatClient(Protocol):
    async def chat_json(self, profile_id: str, system_prompt: str, user_prompt: str, **kwargs: Any) -> Any: ...


def reference_text(question: dict[str, Any], side: str) -> str:
    """The text layer of the PDF for one side of a question."""
    if side == "ms_markdown":
        return question.get("ms_text") or ""
    lines = [question.get("stem") or ""]
    lines += [f"{part['label']} {part['text']}".strip() for part in question.get("parts") or []]
    return "\n".join(line for line in lines if line)


# ---- what the program does not take on trust ----
_PROTECTED = re.compile(r"!\[[^\]]*\]\([^)]*\)|</?[A-Za-z][^<>]*>|fig-[A-Za-z0-9_.-]+")
_MATH = re.compile(r"\$\$[\s\S]+?\$\$|(?<!\\)\$[^\n$]+?(?<!\\)\$")
_PLAIN_WORDS = re.compile(r"(?:[A-Za-z]{2,}|['’ ,.;:!?\n])+")
_COMMAND = re.compile(r"\\([A-Za-z]+)|\\.")
_SYMBOLS = {
    "times": "×", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓", "le": "≤", "leq": "≤", "ge": "≥",
    "geq": "≥", "ne": "≠", "neq": "≠", "approx": "≈", "infty": "∞", "int": "∫", "sum": "∑", "sqrt": "√",
    "to": "→", "rightarrow": "→", "circ": "°",
}
_LAYOUT = frozenset(
    "frac dfrac tfrac left right mathrm text mathbf mathit displaystyle quad qquad limits begin end".split()
)


def _command_text(name: str) -> str:
    if name in _LAYOUT:
        return ""
    if name in _SYMBOLS:
        return _SYMBOLS[name]
    try:
        case = "CAPITAL" if name[0].isupper() else "SMALL"
        return unicodedata.lookup(f"GREEK {case} LETTER {name.upper()}")
    except KeyError:
        return name  # sin, cos, ln and the like are printed as their names


def _skeleton(text: str, structure: bool = False) -> tuple[str, list[int]]:
    """Digits, letters and signs without layout or markup, and where each comes from.

    With ``structure`` the marks of super- and subscripts are kept.
    """
    chars: list[str] = []
    origins: list[int] = []
    drop = "{}$&" if structure else "{}$&^_"
    i = 0
    while i < len(text):
        command = _COMMAND.match(text, i)
        if command:
            piece, end = _command_text(command.group(1)) if command.group(1) else "", command.end()
        else:
            piece, end = unicodedata.normalize("NFKC", text[i]), i + 1
        for char in piece.replace("−", "-").replace("–", "-"):
            if not char.isspace() and char not in drop:
                chars.append(char)
                origins.append(i)
        i = end
    return "".join(chars), origins


def _stated(needle: str, layer: str) -> bool:
    """Whether the text layer has ``needle``, not as a part of a longer number."""
    haystack, origins = _skeleton(layer)
    at = haystack.find(needle)
    while at >= 0:
        first, last = origins[at], origins[at + len(needle) - 1]
        cut_before = needle[0].isdigit() and layer[:first][-1:].isdigit()
        cut_after = needle[-1].isdigit() and layer[last + 1:][:1].isdigit()
        if not cut_before and not cut_after:
            return True
        at = haystack.find(needle, at + 1)
    return False


def _supported(old: str, new: str, in_math: bool, layer: str) -> bool:
    """A change of a number, sign, variable or mark is only certain if the text layer says so too."""
    old, new = _PROTECTED.sub(" ", old), _PROTECTED.sub(" ", new)  # unchanged, and not in the layer
    if not in_math and _PLAIN_WORDS.fullmatch(old) and _PLAIN_WORDS.fullmatch(new):
        return True
    if _skeleton(old, True)[0] == _skeleton(new, True)[0]:
        return True  # only the way it is written differs
    before, after = _skeleton(old)[0], _skeleton(new)[0]
    if len(after) < 2 or not _stated(after, layer):
        return False  # a single character is found anywhere and proves nothing
    return before == after or before in after or not _stated(before, layer)


def _control_to_latex(value: str) -> str:
    r"""Undo ``\frac`` or ``\times`` written with one backslash, which JSON reads as control characters."""
    value = re.sub("[\x08\x0c\t\r](?=[A-Za-z])", lambda m: {"\x08": "\\b", "\x0c": "\\f", "\t": "\\t", "\r": "\\r"}[m[0]], value)
    return re.sub(r"\n(?=(?:eq|abla|otin)\b)", r"\\n", value)


def build_doubts(text: str, layer: str, listed: list[dict[str, Any]]) -> tuple[list[text_check.Doubt], int]:
    """Doubts about ``text`` from the model's list, and how many entries were thrown away."""
    protected = [m.span() for m in _PROTECTED.finditer(text)]
    math = [m.span() for m in _MATH.finditer(text)]
    doubts: list[text_check.Doubt] = []
    discarded = 0
    for raw in listed:
        old = _control_to_latex(str(raw.get("from") or ""))
        new = _control_to_latex(str(raw.get("to") or ""))
        if any(d["from"] == old for d in doubts):
            discarded += 1
            continue
        places = text_check.occurrences(old, text) if old.strip() else []
        spans = [(at, at + len(old)) for at in places]
        cuts = any(
            a < stop and start < b and not (a <= start and stop <= b)
            for a, b in spans for start, stop in protected
        )
        if not places or old == new or cuts or (new and _PROTECTED.findall(old) != _PROTECTED.findall(new)):
            discarded += 1
            continue
        in_math = any(a < stop and start < b for a, b in spans for start, stop in math)
        # A change that would be made in several places without asking is not certain.
        confident = raw.get("confident") is True and len(places) == 1 and _supported(old, new, in_math, layer)
        doubts.append(text_check.new_doubt(
            "", old, new, reason=str(raw.get("reason") or "").strip(), confident=confident,
            places=[{"block": "", "at": at} for at in places],
        ))
    kept = text_check.drop_overlaps(doubts)
    discarded += len(doubts) - len(kept)
    for number, doubt in enumerate(kept, start=1):
        doubt["id"] = f"c{number}"
    return kept, discarded


def side_state(side: str, text: str, layer: str, listed: list[dict[str, Any]], model: str) -> dict[str, Any]:
    doubts, discarded = build_doubts(text, layer, listed)
    for doubt in doubts:
        for place in doubt["places"]:
            place["block"] = side
    return {
        "base": text, "doubts": doubts, "model": model, "discarded": discarded,
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }


# ---- after the user changed the whole text ----
def rebase(state: dict[str, Any], side: str, text: str) -> int:
    """Make the user's text the base; returns how many open doubts no longer have a place in it.

    Decided doubts, and certain suggestions that already stood in the text, are part of it now. An
    open doubt stays if its words can be found exactly once.
    """
    kept: list[text_check.Doubt] = []
    lost = 0
    for doubt in state["doubts"]:
        if doubt.get("decision") or doubt.get("confident"):
            continue
        found = text_check.occurrences(doubt["from"], text)
        # Without a whole match ``occurrences`` settles for the first of several parts of numbers.
        if len(found) == 1:
            kept.append({**doubt, "places": [{"block": side, "at": found[0]}]})
        else:
            lost += 1
    state["base"] = text
    state["doubts"] = text_check.drop_overlaps(kept)
    return lost + len(kept) - len(state["doubts"])


# ---- asking the model ----
def unchecked_sides(question: dict[str, Any], checks: dict[str, Any]) -> list[str]:
    return [side for side in store.SIDES if question.get(side) and side not in checks]


def _listed(answer: Any) -> list[dict[str, Any]]:
    doubts = answer.get("doubts") if isinstance(answer, dict) else None
    if not isinstance(doubts, list) or not all(isinstance(d, dict) and isinstance(d.get("from"), str) for d in doubts):
        raise ValueError("`doubts` must be a list of objects with `from`, `to`, `confident` and `reason`.")
    return doubts


async def _ask(client: ChatClient, profile_id: str, side: str, text: str, layer: str, label: str) -> list[dict[str, Any]]:
    what = "Question" if side == "markdown" else "Mark scheme"
    user = f"=== {what}: transcription ===\n{text}\n\n=== PDF text layer, for reference only ===\n{layer}"
    options = {"label": label[:80], "module_type": "past_papers"}
    try:
        return _listed(await client.chat_json(profile_id, _SYSTEM, user, **options))
    except ValueError as exc:
        again = f"{user}\n\nYour previous answer was rejected: {exc}"
        return _listed(await client.chat_json(profile_id, _SYSTEM, again, **options))


async def run(
    db: HeronDB, pid: str, *, client: ChatClient, profile_id: str, model: str, question_id: str = "",
    progress: Callable[[int, int, int], None] = lambda _done, _total, _number: None,
) -> dict[str, Any]:
    """Check what has not been checked yet, one question at a time; each is saved as it is done."""
    todo = []
    for qid in [question_id] if question_id else store.question_ids(db, pid):
        question = store.get_question(db, qid)
        if question and question["paper_id"] == pid and unchecked_sides(question, question["checks"]):
            todo.append(qid)
    checked, failed, error = 0, [], ""
    for index, qid in enumerate(todo):
        question = store.get_question(db, qid)
        if not question:
            continue
        progress(index, len(todo), question["number"])
        try:
            for side in unchecked_sides(question, question["checks"]):
                layer = reference_text(question, side)
                listed = await _ask(
                    client, profile_id, side, question[side], layer, f"Check: {qid} {side}"
                )

                def save(current: dict[str, Any], checks: dict[str, Any]) -> None:
                    # Against the text as it is now: it may have been changed while the model was busy.
                    if side in unchecked_sides(current, checks):
                        checks[side] = side_state(side, current[side], layer, listed, model)

                store.change_text(db, qid, save)
            checked += 1
        except Exception as exc:  # one question must not stop the paper
            failed.append(question["number"])
            error = error or str(exc)
    note = ""
    if failed:
        note = f"第 {'、'.join(map(str, failed))} 题没有检查成功：{error}"
    return {"paper_id": pid, "checked": checked, "failed": failed, "note": note}
