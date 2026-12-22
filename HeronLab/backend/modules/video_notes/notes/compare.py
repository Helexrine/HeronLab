"""Find passages that an edit lost, or that it added.

Removing fillers and repeats keeps most of the wording, so short word sequences survive. A longer
run in which none survives is a sentence that went missing or was made up. Changed single words are
too short to be found this way.
"""
from __future__ import annotations

import re

_CJK = r"\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff"
_TOKEN = re.compile(rf"[{_CJK}]|(?:(?![{_CJK}])[^\W_])+(?:['’](?:(?![{_CJK}])[^\W_])+)?")
_FILLERS = frozenset("呃嗯啊哦唉呢吧嘛呀") | {"um", "uh"}


def _tokens(text: str) -> list[tuple[str, int, int]]:
    found = ((m.group().lower().replace("’", "'"), m.start(), m.end()) for m in _TOKEN.finditer(text))
    return [t for t in found if t[0] not in _FILLERS]


def missing_runs(text: str, reference: str) -> list[str]:
    """Longer passages of ``text`` of which nothing appears in ``reference``."""
    tokens = _tokens(text)
    chinese = sum(1 for t in tokens if re.match(f"[{_CJK}]", t[0])) * 2 > len(tokens)
    # A Chinese character says less than a word: compare three of them, but two words.
    # The lengths were set on real drafts: tidied stutters gave runs of up to 14 characters.
    size, min_run = (3, 15) if chinese else (2, 12)
    words = [t[0] for t in _tokens(reference)]
    known = {tuple(words[i:i + size]) for i in range(len(words) - size + 1)}
    kept = [False] * len(tokens)
    for i in range(len(tokens) - size + 1):
        if tuple(t[0] for t in tokens[i:i + size]) in known:
            kept[i:i + size] = [True] * size
    runs: list[str] = []
    start = 0
    for i in range(len(tokens) + 1):
        if i == len(tokens) or kept[i]:
            if i - start >= min_run:
                runs.append(text[tokens[start][1]:tokens[i - 1][2]])
            start = i + 1
    return runs
