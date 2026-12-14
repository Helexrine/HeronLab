"""Textbook TOC extraction (PDF bookmarks or LLM-assisted) and deterministic chapter slicing."""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from backend.core.llm_client import LLMClient

PAGE_ANCHOR_RE = re.compile(r'<a\s+id=["\']p(\d+)["\']\s*>\s*</a>', flags=re.IGNORECASE)

TOC_SYSTEM_PROMPT = """You are a textbook structure analyzer.
Given the opening pages / headings of a textbook Markdown (with page anchors like <a id="p0012"></a>),
extract the clean chapter-level Table of Contents with subsections and printed page boundaries.
Return STRICT JSON:
{
  "chapters": [
    {
      "chapter_no": "1",
      "title": "Algebraic methods",
      "start_page": 1,
      "end_page": 26,
      "sections": [
        {"code": "1.1", "title": "Proof by contradiction", "page": 2}
      ]
    }
  ]
}
Rules:
- Exclude front matter, covers, index, glossary, and back-of-book answer keys.
- Use printed page numbers matching the <a id="pNNNN"></a> anchors.
- Ensure chapter_no is a clean string ("1", "2", ...).
- Output ONLY valid JSON."""


def slugify_title(title: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "_", title.strip()).strip("_")
    return clean[:48] or "Chapter"


def extract_toc_from_pdf_bookmarks(pdf_path: Path, page_offset: int = 0) -> list[dict[str, Any]]:
    """Extract chapter/section hierarchy directly from PDF outline bookmarks using PyMuPDF."""
    import pymupdf

    doc = pymupdf.open(str(pdf_path))
    raw_toc = doc.get_toc() or []
    total_pages = len(doc)
    doc.close()

    if not raw_toc:
        return []

    chapters: list[dict[str, Any]] = []
    chap_re = re.compile(r"^(?:chapter\s+)?(\d+)[\s:.\-]+(.+)$", flags=re.IGNORECASE)
    sec_re = re.compile(r"^(\d+\.\d+(?:\.\d+)?)\s+(.+)$")

    for level, title, pdf_page in raw_toc:
        t = str(title).strip()
        printed = max(1, int(pdf_page) - page_offset)
        low = t.lower()
        if any(skip in low for skip in ("answer", "index", "contents", "glossary", "cover", "preface")):
            continue

        m_chap = chap_re.match(t)
        m_sec = sec_re.match(t)
        if level == 1 and m_chap:
            chapters.append(
                {
                    "chapter_no": m_chap.group(1),
                    "title": m_chap.group(2).strip(),
                    "start_page": printed,
                    "end_page": max(printed, total_pages - page_offset),
                    "sections": [],
                }
            )
        elif level <= 2 and m_sec and chapters:
            chapters[-1]["sections"].append(
                {"code": m_sec.group(1), "title": m_sec.group(2).strip(), "page": printed}
            )
        elif level == 2 and chapters:
            chapters[-1]["sections"].append({"code": "", "title": t, "page": printed})

    # Compute end_page from next chapter's start_page - 1
    for i in range(len(chapters) - 1):
        chapters[i]["end_page"] = max(chapters[i]["start_page"], chapters[i + 1]["start_page"] - 1)

    return chapters


async def extract_toc_with_llm(
    book_md: str,
    profile_id: str,
    llm_client: LLMClient | None = None,
) -> list[dict[str, Any]]:
    """Use LLM to infer TOC from opening pages + markdown headings when PDF bookmarks are absent."""
    client = llm_client or LLMClient()
    # Collect opening 18k chars + all headings with nearest page anchor
    opening = book_md[:18000]
    heading_lines: list[str] = []
    current_page = "0001"
    for line in book_md.splitlines():
        m = PAGE_ANCHOR_RE.search(line)
        if m:
            current_page = m.group(1)
        elif line.startswith("#"):
            heading_lines.append(f"[p{current_page}] {line[:120]}")
    headings_digest = "\n".join(heading_lines[:400])

    user_prompt = (
        f"Opening pages of the textbook:\n{opening}\n\n"
        f"Detected headings across the book:\n{headings_digest}"
    )
    data = await client.chat_json(
        profile_id=profile_id,
        system_prompt=TOC_SYSTEM_PROMPT,
        user_prompt=user_prompt,
        temperature=0.1,
    )
    chapters = data.get("chapters") if isinstance(data, dict) else []
    normalized: list[dict[str, Any]] = []
    for ch in chapters or []:
        if not isinstance(ch, dict) or not ch.get("chapter_no"):
            continue
        normalized.append(
            {
                "chapter_no": str(ch["chapter_no"]).strip(),
                "title": str(ch.get("title") or f"Chapter {ch['chapter_no']}").strip(),
                "start_page": int(ch.get("start_page") or 1),
                "end_page": int(ch.get("end_page") or ch.get("start_page") or 1),
                "sections": ch.get("sections") or [],
            }
        )
    return normalized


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


def slice_book_by_toc(
    workspace_dir: Path,
    book_md: str,
    chapters: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Deterministically slice full-book Markdown into per-chapter files parsed/chapters/chNN.md."""
    parsed_dir = workspace_dir / "parsed"
    chap_dir = parsed_dir / "chapters"
    os.makedirs(chap_dir, exist_ok=True)

    segments = split_markdown_by_page(book_md)
    manifest_chapters: list[dict[str, Any]] = []

    for ch in chapters:
        ch_no = str(ch["chapter_no"]).strip()
        title = str(ch.get("title") or f"Chapter {ch_no}").strip()
        start_p = int(ch["start_page"])
        end_p = int(ch["end_page"])
        sections = ch.get("sections") or []

        selected = [seg_md for pnum, seg_md in segments if start_p <= pnum <= end_p]
        chapter_md = "\n\n".join(selected).strip() + "\n" if selected else ""

        padded = ch_no.zfill(2) if ch_no.isdigit() else ch_no
        rel_file = f"parsed/chapters/ch{padded}.md"
        (workspace_dir / rel_file).write_text(chapter_md, encoding="utf-8")

        manifest_chapters.append(
            {
                "chapter_no": ch_no,
                "padded_no": padded,
                "title": title,
                "slug": slugify_title(title),
                "start_page": start_p,
                "end_page": end_p,
                "sections": sections,
                "chapter_md_rel": rel_file,
                "page_count": len(selected),
                "char_count": len(chapter_md),
            }
        )

    (parsed_dir / "toc.json").write_text(
        json.dumps({"chapters": manifest_chapters}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return manifest_chapters


def load_toc(workspace_dir: Path) -> list[dict[str, Any]]:
    path = workspace_dir / "parsed" / "toc.json"
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("chapters") or []
