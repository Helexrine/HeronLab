"""The text a book's own PDF states for a page, to check changes of numbers and formulas against."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

from backend.core import material_items
from backend.modules.textbook.state import load_state

_SCAN = 0.7  # a picture over this much of the page means that the page was scanned
_SUPERSCRIPT = 1  # the flag of a span in PyMuPDF


def _read(page: Any) -> str:
    area = abs(page.rect)
    if any(abs(page.rect & info["bbox"]) > _SCAN * area for info in page.get_image_info()):
        return ""  # its text, if any, is another recognition of the same picture
    lines = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            # A raised number stands apart, so that 10 9 is not read as 109.
            lines.append("".join(
                f" {span['text']} " if span["flags"] & _SUPERSCRIPT else span["text"] for span in line["spans"]
            ))
    return "\n".join(lines)


def of(workspace: dict[str, Any]) -> Callable[[int], str]:
    """Gives the text layer of a printed page; empty if there is none or the page is a scan."""
    folder = Path(workspace["workspace_path"])

    @lru_cache(maxsize=None)
    def book() -> tuple[Path, int]:
        state = load_state(folder, workspace["id"], workspace["slug"], workspace["title"], workspace["subject"])
        return Path(str((state.get("book") or {}).get("source_file") or "")), int(state.get("page_offset") or 0)

    @lru_cache(maxsize=None)
    def read(printed_page: int) -> str:
        # Looked up only when a change needs it: most sections have none that does.
        source, offset = book()
        if source.suffix.lower() != ".pdf" or not source.is_file():
            return ""
        number = material_items.pdf_page_of(folder, printed_page, offset)

        import pymupdf

        with pymupdf.open(str(source)) as doc:
            return _read(doc[number - 1]) if 1 <= number <= len(doc) else ""

    return read
