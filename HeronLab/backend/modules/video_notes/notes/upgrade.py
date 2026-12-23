"""Notes written before all doubts had one format (schema 1), read as the present one.

Schema 1 kept the text as it was shown and changed it with every decision. Here the original words are
put back and each decision is recorded instead. Where that cannot be done for certain, the words stay as
they are and the doubt becomes history: what is shown never changes.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from backend.core import text_check

from .contract import restore_original

SCHEMA_VERSION = 2


def upgrade(old: dict[str, Any]) -> dict[str, Any]:
    """Schema 2 of the notes; ``old`` is left unchanged."""
    if old.get("schema_version", 1) >= SCHEMA_VERSION:
        return old
    notes = deepcopy(old)
    unclear, corrections = notes.pop("unclear", []), notes.pop("corrections", [])
    blocks = {b["id"]: b for s in notes["sections"] for b in s["blocks"]}
    taken: dict[str, list[tuple[int, int]]] = {}

    def claim(block_id: str, at: int, word: str) -> bool:
        """Whether ``word`` stands there and nothing else has a mark on it."""
        end, marks = at + len(word), taken.setdefault(block_id, [])
        text = blocks[block_id]["text"] if block_id in blocks else ""
        if at < 0 or not word or text[at:end] != word or any(at < b and a < end for a, b in marks):
            return False
        marks.append((at, end))
        return True

    def places_of(item: dict[str, Any], word: str) -> list[dict[str, Any]]:
        text = blocks[item["block"]]["text"] if item["block"] in blocks else ""
        for at in range(len(text)):
            if text.startswith(word, at) and claim(item["block"], at, word):
                return [{"block": item["block"], "at": at, "start": item["start"]}]
        return []

    listed = []
    for item in unclear:
        doubt = text_check.new_doubt(
            item["id"], item["text"], item["guess"], reason=item["reason"], start=item["start"]
        )
        listed.append((item, doubt))
        if item["status"] == "open":  # first, because these are marked in the finished text
            doubt["places"] = places_of(item, item["text"])

    changes = []
    for item in corrections:
        applied = item["status"] == "applied"
        doubt = text_check.new_doubt(
            item["id"], item["from"], item["to"], confident=True, start=item["places"][0]["start"]
        )
        doubt["decision"] = "" if applied else "keep"
        word = item["to"] if applied else item["from"]
        doubt["places"] = [dict(p) for p in item["places"] if claim(p["block"], p["at"], word)]
        if not doubt["places"]:
            doubt.update(decision="accept" if applied else "keep", history=True)
        changes.append(doubt)

    for item, doubt in listed:
        if item["status"] == "open":
            continue
        replacement = item.get("replacement")
        if replacement is None:
            doubt["decision"] = "keep"
        elif replacement == item["guess"]:
            doubt["decision"] = "accept"
        else:
            doubt.update(decision="custom", custom=replacement)
        # Where it stood was not recorded, so it has to be the only one.
        word = text_check.value(doubt)
        text = blocks[item["block"]]["text"] if item["block"] in blocks else ""
        if text.count(word) == 1:
            doubt["places"] = places_of(item, word)
        if not doubt["places"]:
            doubt["history"] = True

    notes["doubts"] = [d for _, d in listed] + changes
    restore_original(list(blocks.values()), notes["doubts"])
    notes["schema_version"] = SCHEMA_VERSION
    return notes
