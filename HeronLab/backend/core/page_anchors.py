"""Page anchors (``<a id="p0012"></a>``) in digitized Markdown."""
from __future__ import annotations

import re

PAGE_ANCHOR_RE = re.compile(r'<a\s+id=["\']p(\d+)["\']\s*>\s*</a>', flags=re.IGNORECASE)


def split_markdown_by_page(book_md: str) -> list[tuple[int, str]]:
    """Split page-anchored Markdown into ordered (page_num, page_markdown) segments."""
    matches = list(PAGE_ANCHOR_RE.finditer(book_md))
    if not matches:
        return [(1, book_md)]

    segments: list[tuple[int, str]] = []
    for idx, match in enumerate(matches):
        page_num = int(match.group(1))
        start = match.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(book_md)
        segments.append((page_num, book_md[start:end].strip()))
    return segments
