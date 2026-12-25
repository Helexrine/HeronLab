"""Every checkbox says what it is, so that no list of ticks is left without drag-picking."""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "frontend" / "src"

# data-tick="single": one switch or a select-all.
# data-tick="row": ticks a row of a list; the same file draws the box with useDragPick.
# data-tick="row:Name": the same, where the list is wired by Name.tsx beside it.
MARK = re.compile(r'data-tick="(single|row(?::\w+)?)"')


def _checkboxes() -> list[tuple[Path, str]]:
    """Each `<input ... type="checkbox" ...>` with the file it is in."""
    found = []
    for path in sorted(SRC.rglob("*.tsx")):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r'type=(?:"checkbox"|\{"checkbox"\})', text):
            start = text.rfind("<input", 0, match.start())
            end = text.find("/>", match.end())
            found.append((path, text[start:end]))
    return found


def test_every_checkbox_is_marked_and_rows_can_be_drag_picked() -> None:
    boxes = _checkboxes()
    assert boxes
    for path, tag in boxes:
        name = path.relative_to(SRC).as_posix()
        mark = MARK.search(tag)
        assert mark, f'{name}: mark the checkbox data-tick="row" or data-tick="single"'
        if mark[1] == "single":
            continue
        owner = path.with_name(f"{mark[1][4:]}.tsx") if ":" in mark[1] else path
        source = owner.read_text(encoding="utf-8")
        assert "useDragPick(" in source and "data-pick-id" in source, (
            f"{name}: a row is ticked here, so {owner.name} needs useDragPick and data-pick-id"
        )
