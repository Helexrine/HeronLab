"""LaTeX in a model's JSON, unreadable answers, and a section that fails among others."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest
from test_textbook_to_cards import book

from backend.core import material_items
from backend.core.db import HeronDB
from backend.core.llm_client import extract_json_payload
from backend.modules.textbook.items import SectionsFailed, extract_sections


@pytest.mark.parametrize(
    "command",
    [r"\ce{N2H4}", r"\circ", r"\,", r"\text{kJ}", r"\times", r"\frac{1}{2}", r"\beta", r"\rightarrow",
     r"\rho", r"\nu", r"\neq", r"\nabla", r"\uparrow", r"\Delta"],
)
def test_a_single_backslash_of_latex_is_kept(command: str) -> None:
    assert extract_json_payload('{"text": "$%s$"}' % command) == {"text": f"${command}$"}


def test_correct_escapes_stay_as_they_are() -> None:
    raw = r'{"a": "$\\text{x} \\nu$", "b": "one\ntwo\n\nnext", "c": "\"q\" \u00b0 a\\b"}'
    assert extract_json_payload(raw) == {"a": r"$\text{x} \nu$", "b": "one\ntwo\n\nnext", "c": '"q" \u00b0 a\\b'}


class Model:
    """Answers each call with the next prepared object, or raises it."""

    def __init__(self, *answers: Any) -> None:
        self.answers = list(answers)
        self.requests: list[str] = []

    async def chat_json(self, _profile: str, _system: str, user: str, **_: Any) -> Any:
        self.requests.append(user)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


def test_a_failed_section_does_not_stop_the_others(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HERON_DATA_ROOT", str(tmp_path))
    db = HeronDB(tmp_path / "heron.db")
    workspace = book(db, tmp_path, "Housecroft")
    folder = Path(workspace["workspace_path"])
    keys = [s["key"] for s in material_items.read_sections(folder) if s["text"]]
    good = {"items": [{"text": "A fact.", "page": 513}]}
    bad = ValueError("Invalid \\escape")
    model = Model(good, bad, bad, *[good] * (len(keys) - 2))
    logged: list[str] = []
    with pytest.raises(SectionsFailed, match="1 节提取失败"):
        asyncio.run(extract_sections(db, workspace, keys, client=model, profile_id="m", failure=logged.append))
    assert [bool(material_items.load(folder, k)) for k in keys] == [i != 1 for i in range(len(keys))]
    assert len(logged) == 1 and "previous answer was rejected" in model.requests[2]

    # The failed one alone; an unreadable first answer is asked for once more.
    result = asyncio.run(extract_sections(db, workspace, [keys[1]], client=Model(bad, good), profile_id="m"))
    assert result == {"sections": 1, "items": 1}
