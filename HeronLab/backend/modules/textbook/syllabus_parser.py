"""Syllabus ingestion and structured specification point extraction."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backend.core.db import HeronDB, get_db
from backend.core.llm_client import LLMClient
from backend.modules.textbook.book_ingestor import PAGE_ANCHOR_RE, split_markdown_by_page

SYLLABUS_TOC_SYSTEM_PROMPT = """You are an academic exam syllabus structure analyzer.
Given the opening pages and headings of a syllabus Markdown (with page anchors like <a id="p0012"></a>),
extract its top-level Table of Contents sections with printed page ranges, and mark whether each section
contains actual examinable subject content / specification points (`is_exam_content: true`) vs administrative
or auxiliary content such as cover, introduction, exam rules, assessment overview, command words, grade boundaries,
or contact info (`is_exam_content: false`).
Return STRICT JSON:
{
  "sections": [
    {
      "section_no": "1",
      "title": "Subject content - Pure Mathematics",
      "start_page": 10,
      "end_page": 32,
      "is_exam_content": true,
      "reason": "Core examinable specification topics"
    }
  ]
}
Rules:
- Use printed page numbers matching the <a id="pNNNN"></a> anchors.
- Ensure every major section of the document is listed in order without missing examinable content.
- Output ONLY valid JSON."""

SYLLABUS_TOC_CLASSIFY_PROMPT = """You are an academic exam syllabus structure analyzer.
Classify each Table of Contents section as examinable subject content (`is_exam_content: true`)
or non-examinable administrative/auxiliary material (`is_exam_content: false`, e.g., overview, assessment rules,
glossary, appendices, grade descriptors, copyright).
Return STRICT JSON:
{
  "classifications": [
    {"section_no": "1", "is_exam_content": false, "reason": "Overview and administration"},
    {"section_no": "2", "is_exam_content": true, "reason": "Core syllabus specification points"}
  ]
}
Output ONLY valid JSON."""

SYLLABUS_CLEAN_EXTRACT_PROMPT = """You are an academic curriculum parser and technical editor.
You are given ONE sliced section of an exam syllabus in raw OCR Markdown.
Your job is TWO-FOLD:
1. Extract every distinct examinable syllabus specification point into `points`.
2. Clean and rewrite this section's examinable content into crisp, human-readable Markdown (`cleaned_markdown`)
   suitable for studying: remove OCR noise, administrative disclaimers, repeated headers/footers; organize with
   clear `###` / `####` headings, bulleted learning objectives, clean LaTeX math ($...$ and $$...$$), and
   GitHub-flavored Markdown tables where appropriate.

Return STRICT JSON matching this schema:
{
  "syllabus_title": "string (official syllabus title if visible, else empty)",
  "section_heading": "string (clean heading for this section)",
  "cleaned_markdown": "string (clean, human-readable Markdown for this section)",
  "points": [
    {
      "code": "string (e.g. 1.1, 2.3.1, A1)",
      "parent_code": "string (e.g. 1 or empty)",
      "title": "concise topic/subtopic title",
      "description": "specific examinable learning objectives and scope"
    }
  ]
}
Rules:
- Preserve official numbering/coding verbatim.
- Do NOT skip sub-points; keep each examinable unit distinct and atomic.
- Output ONLY valid JSON, no outer markdown fences or commentary."""


def _is_likely_admin_title(title: str) -> bool:
    low = title.lower()
    admin_kw = (
        "copyright", "contents", "table of contents", "introduction", "why choose",
        "assessment overview", "administration", "grade", "appendix", "glossary",
        "command word", "contact", "accessibility", "equality", "entries", "retake",
        "changes to this", "how to use", "support and resources", "qualification at a glance",
    )
    return any(k in low for k in admin_kw)


def _extract_pdf_bookmarks_raw(pdf_path: Path, page_offset: int = 0) -> list[dict[str, Any]]:
    import pymupdf

    doc = pymupdf.open(str(pdf_path))
    raw_toc = doc.get_toc() or []
    total_pages = len(doc)
    doc.close()
    if not raw_toc:
        return []

    top_level = [item for item in raw_toc if item[0] == 1]
    chosen = top_level if len(top_level) >= 2 else raw_toc
    sections: list[dict[str, Any]] = []
    for idx, (_lvl, title, pdf_page) in enumerate(chosen, start=1):
        t = str(title).strip()
        if not t:
            continue
        printed = max(1, int(pdf_page) - page_offset)
        sections.append(
            {
                "section_no": str(idx),
                "title": t,
                "start_page": printed,
                "end_page": max(printed, total_pages - page_offset),
                "is_exam_content": not _is_likely_admin_title(t),
                "reason": "",
            }
        )
    for i in range(len(sections) - 1):
        sections[i]["end_page"] = max(sections[i]["start_page"], sections[i + 1]["start_page"] - 1)
    return sections


def render_toc_raw_markdown(sections: list[dict[str, Any]], title: str = "Syllabus Table of Contents") -> str:
    lines = [f"# {title}", "", "| # | Exam Content | Section | Pages | Note |", "| --- | :---: | --- | --- | --- |"]
    for s in sections:
        mark = "✓" if s.get("is_exam_content") else "—"
        pages = f"{s.get('start_page', 1)}–{s.get('end_page', s.get('start_page', 1))}"
        reason = str(s.get("reason") or "").replace("|", "/")
        sec_title = str(s.get("title") or "").replace("|", "/")
        lines.append(f"| {s.get('section_no', '')} | {mark} | {sec_title} | {pages} | {reason} |")
    return "\n".join(lines) + "\n"


async def extract_syllabus_toc(
    src_path: Path | None,
    raw_md: str,
    profile_id: str = "",
    page_offset: int = 0,
    llm_client: LLMClient | None = None,
) -> tuple[list[dict[str, Any]], str]:
    """Extract syllabus TOC (PDF bookmarks first, else LLM) and classify examinable content sections."""
    sections: list[dict[str, Any]] = []
    if src_path and src_path.suffix.lower() == ".pdf" and src_path.exists():
        sections = _extract_pdf_bookmarks_raw(src_path, page_offset=page_offset)

    client = llm_client or LLMClient()
    if sections and profile_id:
        try:
            digest = [
                {"section_no": s["section_no"], "title": s["title"], "pages": f"{s['start_page']}-{s['end_page']}"}
                for s in sections
            ]
            cls_data = await client.chat_json(
                profile_id=profile_id,
                system_prompt=SYLLABUS_TOC_CLASSIFY_PROMPT,
                user_prompt=f"Syllabus TOC:\n{json.dumps(digest, ensure_ascii=False, indent=2)}",
                temperature=0.1,
            )
            by_no = {
                str(c.get("section_no", "")).strip(): c
                for c in (cls_data.get("classifications") if isinstance(cls_data, dict) else []) or []
                if isinstance(c, dict)
            }
            for s in sections:
                hit = by_no.get(s["section_no"])
                if hit is not None:
                    s["is_exam_content"] = bool(hit.get("is_exam_content", s["is_exam_content"]))
                    s["reason"] = str(hit.get("reason") or "").strip()
        except Exception:
            pass  # keep heuristic classification if LLM call fails

    if not sections and profile_id:
        opening = raw_md[:18000]
        heading_lines: list[str] = []
        current_page = "0001"
        for line in raw_md.splitlines():
            m = PAGE_ANCHOR_RE.search(line)
            if m:
                current_page = m.group(1)
            elif line.startswith("#"):
                heading_lines.append(f"[p{current_page}] {line[:120]}")
        user_prompt = (
            f"Opening pages of the syllabus:\n{opening}\n\n"
            f"Detected headings across the syllabus:\n" + "\n".join(heading_lines[:400])
        )
        data = await client.chat_json(
            profile_id=profile_id,
            system_prompt=SYLLABUS_TOC_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.1,
        )
        for idx, s in enumerate((data.get("sections") if isinstance(data, dict) else []) or [], start=1):
            if not isinstance(s, dict) or not s.get("title"):
                continue
            sp = int(s.get("start_page") or 1)
            ep = int(s.get("end_page") or sp)
            sections.append(
                {
                    "section_no": str(s.get("section_no") or idx).strip(),
                    "title": str(s["title"]).strip(),
                    "start_page": sp,
                    "end_page": max(sp, ep),
                    "is_exam_content": bool(s.get("is_exam_content", True)),
                    "reason": str(s.get("reason") or "").strip(),
                }
            )

    if not sections:
        # Fallback single full-document section so Step 2/3 can always proceed cleanly
        segments = split_markdown_by_page(raw_md)
        max_p = max((p for p, _ in segments), default=1)
        sections = [
            {
                "section_no": "1",
                "title": "Full Syllabus Content",
                "start_page": 1,
                "end_page": max_p,
                "is_exam_content": True,
                "reason": "Full document",
            }
        ]

    toc_md = render_toc_raw_markdown(sections)
    return sections, toc_md


def slice_syllabus_sections(
    sdir: Path,
    raw_md: str,
    sections: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Deterministically slice raw_md into sections/secNN.md for all checked exam-content sections."""
    sec_dir = sdir / "sections"
    if sec_dir.exists():
        for old in sec_dir.glob("*.md"):
            old.unlink()
    os.makedirs(sec_dir, exist_ok=True)

    segments = split_markdown_by_page(raw_md)
    has_anchors = bool(PAGE_ANCHOR_RE.search(raw_md))
    out_sections: list[dict[str, Any]] = []

    for idx, s in enumerate(sections, start=1):
        sno = str(s.get("section_no") or idx).strip()
        title = str(s.get("title") or f"Section {sno}").strip()
        sp = int(s.get("start_page") or 1)
        ep = max(sp, int(s.get("end_page") or sp))
        is_exam = bool(s.get("is_exam_content", True))
        reason = str(s.get("reason") or "").strip()

        rel_file = ""
        char_count = 0
        page_count = 0
        if is_exam:
            if has_anchors:
                selected = [seg_md for pnum, seg_md in segments if sp <= pnum <= ep]
            else:
                selected = [raw_md]
            sec_md = "\n\n".join(selected).strip() + "\n" if selected else ""
            safe_no = re.sub(r"[^a-zA-Z0-9_-]", "_", sno).zfill(2)
            rel_file = f"sections/sec{safe_no}.md"
            (sdir / rel_file).write_text(sec_md, encoding="utf-8")
            char_count = len(sec_md)
            page_count = len(selected)

        out_sections.append(
            {
                "section_no": sno,
                "title": title,
                "start_page": sp,
                "end_page": ep,
                "is_exam_content": is_exam,
                "reason": reason,
                "section_md_rel": rel_file,
                "page_count": page_count,
                "char_count": char_count,
            }
        )

    (sdir / "toc.json").write_text(json.dumps({"sections": out_sections}, ensure_ascii=False, indent=2), encoding="utf-8")
    (sdir / "toc_raw.md").write_text(render_toc_raw_markdown(out_sections), encoding="utf-8")
    return out_sections


def render_readable_syllabus_markdown(
    syllabus_title: str,
    subject: str,
    section_mds: list[tuple[str, str]],
    points: list[dict[str, Any]],
) -> str:
    """Assemble cleaned human-readable Syllabus_Points.md."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    lines = [
        "---",
        f'title: "{syllabus_title}"',
        f'subject: "{subject}"',
        f"point_count: {len(points)}",
        f'updated_at: "{now}"',
        "---",
        "",
        f"# {syllabus_title}",
        "",
    ]
    if section_mds:
        for heading, body in section_mds:
            clean_body = body.strip()
            if not clean_body:
                continue
            if heading and not clean_body.startswith("#"):
                lines.append(f"## {heading}")
                lines.append("")
            lines.append(clean_body)
            lines.append("")
    else:
        for pt in points:
            lines.append(f"### [{pt['code']}] {pt['title']}")
            if pt.get("description"):
                lines.append("")
                lines.append(pt["description"])
            lines.append("")
    return "\n".join(lines).strip() + "\n"


async def clean_and_extract_syllabus(
    sdir: Path,
    subject: str,
    syllabus_title: str,
    profile_id: str,
    llm_client: LLMClient | None = None,
    report: Callable[..., None] | None = None,
) -> tuple[str, list[dict[str, Any]], str]:
    """Clean sliced syllabus exam-content sections and extract structured points + human-readable Markdown."""
    notify = report or (lambda _m, progress=None, stage=None: None)
    client = llm_client or LLMClient()

    # Collect sliced exam-content section files first; fall back to raw.md if not yet sliced
    chunks: list[tuple[str, str]] = []
    toc_path = sdir / "toc.json"
    if toc_path.exists():
        toc_data = json.loads(toc_path.read_text(encoding="utf-8"))
        for sec in toc_data.get("sections") or []:
            if not sec.get("is_exam_content"):
                continue
            rel = sec.get("section_md_rel") or ""
            p = sdir / rel if rel else None
            if p and p.exists():
                text = p.read_text(encoding="utf-8").strip()
                if text:
                    # Sub-chunk overly long sections (~40k chars)
                    for i in range(0, len(text), 40000):
                        part = text[i : i + 40000]
                        suffix = f" (Part {i // 40000 + 1})" if len(text) > 40000 else ""
                        chunks.append((f"{sec.get('title', 'Section')}{suffix}", part))

    if not chunks:
        from backend.modules.textbook.syllabus_library import recover_raw_md_from_ocr

        raw_path = sdir / "raw.md"
        raw_md = raw_path.read_text(encoding="utf-8").strip() if raw_path.exists() else ""
        if not raw_md:
            raw_md = recover_raw_md_from_ocr(sdir).strip()
        if not raw_md:
            if not raw_path.exists():
                raise FileNotFoundError("raw.md not found. Please digitize the syllabus in Step 1 first.")
            raise ValueError("raw.md is empty.")
        for i in range(0, len(raw_md), 40000):
            chunks.append((f"Part {i // 40000 + 1}", raw_md[i : i + 40000]))

    all_points: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    section_mds: list[tuple[str, str]] = []
    detected_title = syllabus_title.strip()
    total = len(chunks)

    for idx, (label, chunk_text) in enumerate(chunks, start=1):
        notify(
            f"Cleaning & extracting section {idx}/{total}: {label}...",
            0.10 + 0.80 * (idx - 1) / max(total, 1),
            "parsing_syllabus",
        )
        data = await client.chat_json(
            profile_id=profile_id,
            system_prompt=SYLLABUS_CLEAN_EXTRACT_PROMPT,
            user_prompt=(
                f"Subject: {subject}\n"
                f"Section {idx}/{total}: {label}\n\n"
                f"{chunk_text}"
            ),
            temperature=0.1,
            label=f"Extract Syllabus ({idx}/{total})",
            module_type="syllabus",
            workspace_id=sdir.name,
        )
        if not isinstance(data, dict):
            continue
        if not detected_title and data.get("syllabus_title"):
            detected_title = str(data["syllabus_title"]).strip()
        heading = str(data.get("section_heading") or label).strip()
        cleaned = str(data.get("cleaned_markdown") or "").strip()
        if cleaned:
            section_mds.append((heading, cleaned))
        for pt in data.get("points") or []:
            if not isinstance(pt, dict) or not pt.get("code") or not pt.get("title"):
                continue
            code = str(pt["code"]).strip()
            if code in seen_codes:
                continue
            seen_codes.add(code)
            all_points.append(
                {
                    "code": code,
                    "parent_code": str(pt.get("parent_code") or "").strip(),
                    "title": str(pt["title"]).strip(),
                    "description": str(pt.get("description") or "").strip(),
                }
            )

    if not all_points:
        raise RuntimeError(
            "LLM returned 0 examinable syllabus points. Check that the selected TOC sections contain syllabus content or try another LLM model."
        )

    final_title = detected_title or f"{subject} Syllabus"
    readable_md = render_readable_syllabus_markdown(final_title, subject, section_mds, all_points)
    (sdir / "Syllabus_Points.md").write_text(readable_md, encoding="utf-8")
    return final_title, all_points, readable_md


SYLLABUS_SYSTEM_PROMPT = """You are an academic curriculum parser.
Extract every examinable syllabus specification point from the provided syllabus text.
Return STRICT JSON matching this schema:
{
  "syllabus_title": "string",
  "points": [
    {
      "code": "string (e.g. 1.1, 2.3.1, A1)",
      "parent_code": "string (e.g. 1 or empty)",
      "title": "concise English topic/subtopic title",
      "description": "specific examinable learning objectives and scope in English"
    }
  ]
}
Rules:
- Preserve the official numbering/coding from the syllabus verbatim.
- Do NOT skip sub-points; keep each examinable unit distinct and atomic.
- Exclude administrative pages (exam rules, copyright, grade boundaries, contact info).
- Output ONLY valid JSON, no markdown fences or commentary."""


async def extract_syllabus_points(
    syllabus_md: str,
    subject: str,
    profile_id: str,
    llm_client: LLMClient | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Pure LLM extraction (no persistence): returns (syllabus_title, points[code,parent_code,title,description])."""
    client = llm_client or LLMClient()
    chunk_size = 45000
    chunks = [syllabus_md[i : i + chunk_size] for i in range(0, len(syllabus_md), chunk_size)] or [""]
    points: list[dict[str, Any]] = []
    seen: set[str] = set()
    title = ""
    for idx, chunk in enumerate(chunks, start=1):
        data = await client.chat_json(
            profile_id=profile_id,
            system_prompt=SYLLABUS_SYSTEM_PROMPT,
            user_prompt=f"Subject: {subject}\nChunk {idx}/{len(chunks)} of the syllabus Markdown:\n\n{chunk}",
            temperature=0.1,
        )
        if not title and isinstance(data, dict) and data.get("syllabus_title"):
            title = str(data["syllabus_title"]).strip()
        for pt in (data.get("points") if isinstance(data, dict) else []) or []:
            if not isinstance(pt, dict) or not pt.get("code") or not pt.get("title"):
                continue
            code = str(pt["code"]).strip()
            if code in seen:
                continue
            seen.add(code)
            points.append(
                {
                    "code": code,
                    "parent_code": str(pt.get("parent_code") or "").strip(),
                    "title": str(pt["title"]).strip(),
                    "description": str(pt.get("description") or "").strip(),
                }
            )
    return title, points


async def parse_syllabus_markdown(
    workspace_id: str,
    workspace_dir: Path,
    subject: str,
    syllabus_md: str,
    profile_id: str,
    llm_client: LLMClient | None = None,
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Extract structured syllabus points from syllabus Markdown and persist to workspace & SQLite."""
    client = llm_client or LLMClient(db=db)
    database = db or get_db()

    # Chunk long syllabi safely by character count (~45k chars per call)
    chunk_size = 45000
    chunks = [syllabus_md[i : i + chunk_size] for i in range(0, len(syllabus_md), chunk_size)] or [""]

    all_points: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    syllabus_title = ""

    for idx, chunk in enumerate(chunks, start=1):
        user_prompt = (
            f"Subject: {subject}\n"
            f"Chunk {idx}/{len(chunks)} of the syllabus Markdown:\n\n{chunk}"
        )
        data = await client.chat_json(
            profile_id=profile_id,
            system_prompt=SYLLABUS_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.1,
            label=f"Parse Syllabus ({idx}/{len(chunks)})",
            module_type="textbook",
            workspace_id=workspace_id,
        )
        if not syllabus_title and isinstance(data, dict) and data.get("syllabus_title"):
            syllabus_title = str(data["syllabus_title"]).strip()
        pts = data.get("points") if isinstance(data, dict) else []
        for pt in pts or []:
            if not isinstance(pt, dict) or not pt.get("code") or not pt.get("title"):
                continue
            code = str(pt["code"]).strip()
            if code in seen_codes:
                continue
            seen_codes.add(code)
            all_points.append(
                {
                    "id": f"sp-{workspace_id}-{code}",
                    "code": code,
                    "parent_code": str(pt.get("parent_code") or "").strip(),
                    "title": str(pt["title"]).strip(),
                    "description": str(pt.get("description") or "").strip(),
                }
            )

    parsed_dir = workspace_dir / "parsed"
    os.makedirs(parsed_dir, exist_ok=True)
    result = {
        "syllabus_id": f"syl-{workspace_id}",
        "syllabus_title": syllabus_title or f"{subject} Syllabus",
        "subject": subject,
        "points": all_points,
    }
    (parsed_dir / "syllabus.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    database.replace_syllabus_points(
        workspace_id=workspace_id,
        syllabus_id=result["syllabus_id"],
        subject=subject,
        points=all_points,
    )
    return result


def load_syllabus(workspace_dir: Path) -> dict[str, Any] | None:
    path = workspace_dir / "parsed" / "syllabus.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_syllabus_manual(
    workspace_id: str,
    workspace_dir: Path,
    subject: str,
    syllabus_title: str,
    points: list[dict[str, Any]],
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Allow the user to edit/confirm the syllabus points directly in the UI."""
    database = db or get_db()
    normalized = []
    for pt in points:
        code = str(pt.get("code", "")).strip()
        title = str(pt.get("title", "")).strip()
        if not code or not title:
            continue
        normalized.append(
            {
                "id": pt.get("id") or f"sp-{workspace_id}-{code}",
                "code": code,
                "parent_code": str(pt.get("parent_code", "")).strip(),
                "title": title,
                "description": str(pt.get("description", "")).strip(),
            }
        )
    parsed_dir = workspace_dir / "parsed"
    os.makedirs(parsed_dir, exist_ok=True)
    result = {
        "syllabus_id": f"syl-{workspace_id}",
        "syllabus_title": syllabus_title or f"{subject} Syllabus",
        "subject": subject,
        "points": normalized,
    }
    (parsed_dir / "syllabus.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    database.replace_syllabus_points(
        workspace_id=workspace_id,
        syllabus_id=result["syllabus_id"],
        subject=subject,
        points=normalized,
    )
    return result
