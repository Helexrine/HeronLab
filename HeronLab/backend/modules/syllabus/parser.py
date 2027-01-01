"""Syllabus ingestion and structured specification point extraction."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backend.core import legacy_links
from backend.core.db import HeronDB, get_db
from backend.core.llm_client import LLMClient, extract_json_payload
from backend.modules.syllabus.preprocessor import (
    build_stage1_signals,
    chunk_part_by_topic,
    get_pdf_page_preview,
    infer_draft_parts_deterministic,
    preprocess_part_markdown,
    sanitize_text_and_latex,
    slice_pdf_page_ranges,
)
from backend.modules.syllabus.prompts import (
    STAGE1_PARTS_SYSTEM_PROMPT,
    STAGE2_APPENDIX_CLEAN_SYSTEM_PROMPT,
    STAGE2_PART_EXTRACT_SYSTEM_PROMPT,
)
from backend.core.page_anchors import PAGE_ANCHOR_RE, split_markdown_by_page
from backend.modules.syllabus import store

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
        from backend.modules.syllabus.library import recover_raw_md_from_ocr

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
        _notify_progress(
            report,
            f"Cleaning & extracting section {idx}/{total}: {label}...",
            None,
            "parsing_syllabus",
            indeterminate=False,
            current=idx - 1,
            total=total,
            unit="sections",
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
        _notify_progress(
            report,
            f"Extracted section {idx}/{total}: {label}.",
            None,
            "parsing_syllabus",
            indeterminate=False,
            current=idx,
            total=total,
            unit="sections",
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
            module_type=legacy_links.FORMER_OWNER,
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
    store.replace_syllabus_points(
        database,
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
    store.replace_syllabus_points(
        database,
        workspace_id=workspace_id,
        syllabus_id=result["syllabus_id"],
        subject=subject,
        points=normalized,
    )
    return result


# ---------------------------------------------------------------------------
# ADR-006 v2 Two-Stage Partwise Parsing API
# ---------------------------------------------------------------------------


def _notify_progress(
    on_progress: Callable[..., Any] | None,
    message: str,
    progress: float | None = None,
    stage: str | None = None,
    *,
    indeterminate: bool | None = None,
    current: int | None = None,
    total: int | None = None,
    unit: str | None = None,
) -> None:
    if not on_progress:
        return
    try:
        on_progress(
            message,
            progress,
            stage,
            indeterminate=indeterminate,
            current=current,
            total=total,
            unit=unit,
        )
    except TypeError:
        try:
            on_progress(message, progress, stage)
        except TypeError:
            try:
                on_progress(message, progress)
            except TypeError:
                on_progress(message)


async def _call_llm_json(
    llm_profile: dict[str, Any] | str | None,
    system_prompt: str,
    user_prompt: str,
    *,
    temperature: float = 0.1,
    label: str = "",
    llm_client: LLMClient | None = None,
) -> Any:
    """Invoke LLM JSON endpoint using an injected client, DB profile_id, or inline profile dict."""
    profile_id = ""
    if isinstance(llm_profile, str):
        profile_id = llm_profile.strip()
    elif isinstance(llm_profile, dict):
        profile_id = str(llm_profile.get("id") or "").strip()

    if llm_client is not None:
        return await llm_client.chat_json(
            profile_id=profile_id or "injected",
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            label=label,
            module_type="syllabus",
        )

    if profile_id:
        client = LLMClient()
        if client.db.get_llm_profile(profile_id):
            return await client.chat_json(
                profile_id=profile_id,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                label=label,
                module_type="syllabus",
            )

    if isinstance(llm_profile, dict) and llm_profile.get("model") and llm_profile.get("base_url"):
        from openai import AsyncOpenAI

        openai_client = AsyncOpenAI(
            api_key=str(llm_profile.get("api_key") or ""),
            base_url=str(llm_profile.get("base_url") or ""),
            timeout=240.0,
        )
        resp = await openai_client.chat.completions.create(
            model=str(llm_profile["model"]),
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=temperature,
        )
        content = (resp.choices[0].message.content or "") if resp.choices else ""
        return extract_json_payload(content)

    raise ValueError("No valid LLM profile or llm_client provided.")


def _normalize_page_ranges(raw_ranges: Any, max_pdf_page: int) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    if not isinstance(raw_ranges, list):
        return normalized
    for rng in raw_ranges:
        if not isinstance(rng, dict):
            continue
        try:
            start = int(rng.get("start_pdf_page") or 0)
            end = int(rng.get("end_pdf_page") or start)
        except (TypeError, ValueError):
            continue
        if start <= 0:
            continue
        if end < start:
            start, end = end, start
        if max_pdf_page > 0:
            start = max(1, min(start, max_pdf_page))
            end = max(start, min(end, max_pdf_page))
        role = str(rng.get("role") or "content").strip().lower()
        if role not in ("content", "glossary", "reference"):
            role = "content"
        normalized.append(
            {
                "start_pdf_page": start,
                "end_pdf_page": end,
                "role": role,
            }
        )
    return normalized


def _normalize_stage1_parts(
    raw_parts: Any,
    raw_md: str,
    max_pdf_page: int,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    if not isinstance(raw_parts, list):
        return out
    for idx, item in enumerate(raw_parts, start=1):
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        part_code = str(item.get("part_code") or f"P{idx}").strip().upper()
        if not title:
            continue
        if part_code in seen_codes:
            part_code = f"{part_code}_{idx}"
        seen_codes.add(part_code)

        req = str(item.get("requirement") or "compulsory").strip().lower()
        if req not in ("compulsory", "optional", "shared_meta"):
            req = "compulsory"

        page_ranges = _normalize_page_ranges(item.get("page_ranges"), max_pdf_page)
        if not page_ranges:
            continue

        first_content = next((r for r in page_ranges if r["role"] == "content"), page_ranges[0])
        preview = get_pdf_page_preview(raw_md, first_content["start_pdf_page"], max_chars=400)

        out.append(
            {
                "part_code": part_code,
                "title": title,
                "paper_codes": [str(x).strip() for x in (item.get("paper_codes") or []) if str(x).strip()],
                "requirement": req,
                "option_group": str(item.get("option_group") or "").strip(),
                "requires_part_codes": [
                    str(x).strip().upper() for x in (item.get("requires_part_codes") or []) if str(x).strip()
                ],
                "page_ranges": page_ranges,
                "preview_text": preview["text"],
                "sort_order": idx,
            }
        )
    return out


def _detect_code_gaps(part_code: str, points: list[dict[str, Any]]) -> list[str]:
    """Emit self-check warnings for likely skipped sub-codes within a single Part (e.g. 1.1, 1.3 -> missing 1.2)."""
    by_prefix: dict[str, set[int]] = {}
    for pt in points:
        code = str(pt.get("code") or "").strip()
        m = re.match(r"^(\d+(?:\.\d+)*)\.(\d+)$", code)
        if not m:
            continue
        prefix, num = m.group(1), int(m.group(2))
        by_prefix.setdefault(prefix, set()).add(num)

    warnings: list[str] = []
    for prefix in sorted(by_prefix.keys()):
        nums = sorted(by_prefix[prefix])
        if len(nums) < 2:
            continue
        missing: list[str] = []
        for a, b in zip(nums, nums[1:]):
            gap = b - a - 1
            if 0 < gap <= 5:
                for m_num in range(a + 1, b):
                    missing.append(f"{prefix}.{m_num}")
        if missing:
            sample = ", ".join(missing[:8])
            suffix = "…" if len(missing) > 8 else ""
            warnings.append(f"Possible skipped code(s) in part {part_code}: {sample}{suffix}.")
    return warnings


async def analyze_syllabus_parts(
    raw_md: str,
    pdf_path: Path | None = None,
    llm_profile: dict[str, Any] | str | None = None,
    use_llm: bool = True,
    on_progress: Callable[..., Any] | None = None,
    llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    """Stage 1 hybrid Part detection anchored strictly to raw pdf_page."""
    _notify_progress(on_progress, "Extracting Stage 1 structural signals...", None, "stage1_signals", indeterminate=True)
    signals = build_stage1_signals(raw_md, pdf_path)
    draft = infer_draft_parts_deterministic(raw_md, pdf_path)
    warnings: list[str] = list(draft.get("warnings") or [])
    max_pdf_page = int(signals.get("total_pdf_pages") or 0)

    has_llm = bool(llm_client) or (isinstance(llm_profile, str) and bool(llm_profile.strip())) or (
        isinstance(llm_profile, dict) and bool(llm_profile.get("id") or llm_profile.get("model"))
    )
    if not use_llm or not has_llm:
        _notify_progress(on_progress, "Stage 1 deterministic draft ready.", 1.0, "stage1_done")
        return {
            "exam_board": draft.get("exam_board") or "",
            "spec_code": draft.get("spec_code") or "",
            "spec_version": draft.get("spec_version") or "",
            "route_rules": dict(draft.get("route_rules") or {}),
            "parts": list(draft.get("parts") or []),
            "excluded_sections": list(draft.get("excluded_sections") or []),
            "warnings": warnings,
        }

    # Build compact full-document digest (NOT capped at 18k raw chars!)
    _notify_progress(on_progress, "Refining Part structure with LLM...", None, "stage1_llm", indeterminate=True)
    overview_snippets: list[dict[str, Any]] = []
    for p in (signals.get("overview_pages") or [])[:4]:
        prev = get_pdf_page_preview(raw_md, p, max_chars=900)
        if prev["exists"]:
            overview_snippets.append(prev)

    digest = {
        "total_pdf_pages": max_pdf_page,
        "meta_hint": signals.get("meta_hint") or {},
        "bookmarks_multilevel": (signals.get("bookmarks") or [])[:200],
        "topic_reset_points": (signals.get("topic_resets") or [])[:80],
        "glossary_pages": signals.get("glossary_pages") or [],
        "excluded_page_hints": (signals.get("excluded_pages") or [])[:100],
        "assessment_overview_snippets": overview_snippets,
        "page_skeleton": [
            {
                "pdf_page": sk["pdf_page"],
                "lines": sk["lines"][:5],
                "paper_markers": sk["paper_markers"],
                "role_hint": sk["role_hint"],
            }
            for sk in (signals.get("page_skeleton") or [])[:160]
        ],
        "deterministic_draft_parts": [
            {k: v for k, v in p.items() if k != "preview_text"} for p in (draft.get("parts") or [])
        ],
    }

    try:
        data = await _call_llm_json(
            llm_profile,
            STAGE1_PARTS_SYSTEM_PROMPT,
            "Stage 1 structural signals (raw pdf_page anchored):\n"
            + json.dumps(digest, ensure_ascii=False, indent=2),
            temperature=0.1,
            label="Stage 1 Part Analysis",
            llm_client=llm_client,
        )
        if isinstance(data, dict):
            llm_parts = _normalize_stage1_parts(data.get("parts"), raw_md, max_pdf_page)
            if llm_parts:
                excluded = []
                for ex in data.get("excluded_sections") or []:
                    if not isinstance(ex, dict) or not ex.get("title"):
                        continue
                    try:
                        sp = int(ex.get("start_pdf_page") or 1)
                        ep = max(sp, int(ex.get("end_pdf_page") or sp))
                    except (TypeError, ValueError):
                        continue
                    excluded.append(
                        {
                            "title": str(ex["title"]).strip(),
                            "start_pdf_page": sp,
                            "end_pdf_page": ep,
                            "reason": str(ex.get("reason") or "").strip(),
                        }
                    )
                route_rules = data.get("route_rules") if isinstance(data.get("route_rules"), dict) else draft.get("route_rules") or {}
                _notify_progress(on_progress, "Stage 1 hybrid analysis complete.", 1.0, "stage1_done")
                return {
                    "exam_board": str(data.get("exam_board") or draft.get("exam_board") or "").strip(),
                    "spec_code": str(data.get("spec_code") or draft.get("spec_code") or "").strip(),
                    "spec_version": str(data.get("spec_version") or draft.get("spec_version") or "").strip(),
                    "route_rules": dict(route_rules),
                    "parts": llm_parts,
                    "excluded_sections": excluded or list(draft.get("excluded_sections") or []),
                    "warnings": warnings,
                }
            warnings.append("LLM returned no valid parts; fell back to deterministic Stage 1 draft.")
        else:
            warnings.append("LLM returned non-object Stage 1 payload; fell back to deterministic draft.")
    except Exception as exc:
        warnings.append(f"Stage 1 LLM analysis failed ({exc}); fell back to deterministic draft.")

    _notify_progress(on_progress, "Stage 1 fallback draft ready.", 1.0, "stage1_done")
    return {
        "exam_board": draft.get("exam_board") or "",
        "spec_code": draft.get("spec_code") or "",
        "spec_version": draft.get("spec_version") or "",
        "route_rules": dict(draft.get("route_rules") or {}),
        "parts": list(draft.get("parts") or []),
        "excluded_sections": list(draft.get("excluded_sections") or []),
        "warnings": warnings,
    }


async def extract_part_points(
    raw_md: str,
    part: dict[str, Any],
    llm_profile: dict[str, Any] | str | None = None,
    on_progress: Callable[..., Any] | None = None,
    llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    """Stage 2 extraction & cleaning for ONE Part.

    - Only `role="content"` ranges produce examinable points.
    - `seen_codes` is strictly scoped to THIS single Part.
    - `glossary` / `reference` ranges are cleaned into `appendix_markdown` (never into `points`).
    """
    part_id = str(part.get("id") or "").strip()
    part_code = str(part.get("part_code") or "").strip()
    part_title = str(part.get("title") or part_code or "Part").strip()
    page_ranges = list(part.get("page_ranges") or [])

    content_ranges = [r for r in page_ranges if isinstance(r, dict) and str(r.get("role") or "content") == "content"]
    appendix_ranges = [
        r for r in page_ranges if isinstance(r, dict) and str(r.get("role") or "") in ("glossary", "reference")
    ]

    warnings: list[str] = []
    part_points: list[dict[str, Any]] = []
    seen_codes: set[str] = set()  # STRICTLY scoped to this single Part!
    cleaned_md_parts: list[str] = []
    appendix_md_parts: list[str] = []

    # ---- Content extraction ----
    if content_ranges:
        sliced_md, sliced_pages = slice_pdf_page_ranges(raw_md, content_ranges)
        if not sliced_md.strip():
            warnings.append(f"Part {part_code}: content page ranges yielded empty Markdown.")
        else:
            repaired_md, prep_diags = preprocess_part_markdown(sliced_md)
            warnings.extend(prep_diags)
            sanitized_md, san_diags = sanitize_text_and_latex(repaired_md)
            warnings.extend(san_diags)

            chunks = chunk_part_by_topic(sanitized_md, max_chars=24000)
            total_chunks = max(1, len(chunks))

            for idx, chunk in enumerate(chunks, start=1):
                _notify_progress(
                    on_progress,
                    f"Extracting {part_code} chunk {idx}/{total_chunks}...",
                    None,
                    "stage2_extract",
                    indeterminate=False,
                    current=idx - 1,
                    total=len(chunks),
                    unit="chunks",
                )
                cur_topic_code = str(chunk.get("current_topic_code") or "")
                cur_topic_title = str(chunk.get("current_topic_title") or "")
                chunk_pages = [int(p) for p in (chunk.get("pdf_pages") or [])]

                user_prompt = (
                    f"Part: [{part_code}] {part_title}\n"
                    f"Chunk: {idx}/{total_chunks}\n"
                    f"current_topic_code: {cur_topic_code or '(none)'}\n"
                    f"current_topic_title: {cur_topic_title or '(none)'}\n"
                    f"pdf_pages: {chunk_pages}\n\n"
                    f"{chunk['text']}"
                )
                data = await _call_llm_json(
                    llm_profile,
                    STAGE2_PART_EXTRACT_SYSTEM_PROMPT,
                    user_prompt,
                    temperature=0.1,
                    label=f"Extract Part {part_code} ({idx}/{total_chunks})",
                    llm_client=llm_client,
                )
                _notify_progress(
                    on_progress,
                    f"Extracted {part_code} chunk {idx}/{total_chunks}.",
                    None,
                    "stage2_extract",
                    indeterminate=False,
                    current=idx,
                    total=len(chunks),
                    unit="chunks",
                )
                if not isinstance(data, dict):
                    warnings.append(f"Part {part_code} chunk {idx}: LLM returned non-object response.")
                    continue

                cleaned_chunk = str(data.get("cleaned_markdown") or "").strip()
                if cleaned_chunk:
                    cleaned_chunk, c_warns = sanitize_text_and_latex(cleaned_chunk)
                    cleaned_md_parts.append(cleaned_chunk)
                    warnings.extend(c_warns)

                for raw_pt in data.get("points") or []:
                    if not isinstance(raw_pt, dict):
                        continue
                    code = str(raw_pt.get("code") or "").strip()
                    title = str(raw_pt.get("title") or "").strip()
                    if not code or not title:
                        continue
                    if code in seen_codes:
                        warnings.append(f"Deduplicated duplicate code '{code}' within part {part_code}.")
                        continue
                    seen_codes.add(code)

                    title_clean, t_w = sanitize_text_and_latex(title)
                    desc_clean, d_w = sanitize_text_and_latex(str(raw_pt.get("description") or "").strip())
                    guid_clean, g_w = sanitize_text_and_latex(str(raw_pt.get("guidance") or "").strip())
                    warnings.extend(t_w)
                    warnings.extend(d_w)
                    warnings.extend(g_w)

                    pt_pages: list[int] = []
                    for pv in raw_pt.get("pdf_pages") or []:
                        try:
                            pi = int(pv)
                            if pi > 0 and pi not in pt_pages:
                                pt_pages.append(pi)
                        except (TypeError, ValueError):
                            continue
                    if not pt_pages:
                        pt_pages = list(chunk_pages or sliced_pages[:1])
                    pt_pages.sort()

                    topic_code = str(raw_pt.get("topic_code") or cur_topic_code or "").strip()
                    topic_title = str(raw_pt.get("topic_title") or cur_topic_title or "").strip()
                    parent_code = str(raw_pt.get("parent_code") or "").strip()
                    if not parent_code and "." in code:
                        parent_code = code.rsplit(".", 1)[0]

                    part_points.append(
                        {
                            "topic_code": topic_code,
                            "topic_title": topic_title,
                            "code": code,
                            "parent_code": parent_code,
                            "title": title_clean,
                            "description": desc_clean,
                            "guidance": guid_clean,
                            "pdf_pages": pt_pages,
                        }
                    )

            if not part_points:
                warnings.append(f"Part {part_code}: content extraction returned 0 examinable points.")
            else:
                warnings.extend(_detect_code_gaps(part_code, part_points))

    # ---- Glossary / Reference cleaning (never enters points!) ----
    if appendix_ranges:
        _notify_progress(
            on_progress,
            f"Cleaning glossary/reference for {part_code}...",
            None,
            "stage2_appendix",
            indeterminate=True,
        )
        for rng in appendix_ranges:
            role_label = str(rng.get("role") or "glossary").capitalize()
            app_md, _app_pages = slice_pdf_page_ranges(raw_md, [rng])
            if not app_md.strip():
                continue
            san_app, app_san_warns = sanitize_text_and_latex(app_md)
            warnings.extend(app_san_warns)
            cleaned_app = san_app
            try:
                app_data = await _call_llm_json(
                    llm_profile,
                    STAGE2_APPENDIX_CLEAN_SYSTEM_PROMPT,
                    f"Part: [{part_code}] {part_title} ({role_label})\n\n{san_app[:30000]}",
                    temperature=0.1,
                    label=f"Clean {role_label} ({part_code})",
                    llm_client=llm_client,
                )
                if isinstance(app_data, dict) and str(app_data.get("cleaned_markdown") or "").strip():
                    cleaned_app, c_app_w = sanitize_text_and_latex(str(app_data["cleaned_markdown"]).strip())
                    warnings.extend(c_app_w)
            except Exception as exc:
                warnings.append(f"Part {part_code} {role_label} LLM clean failed ({exc}); kept sanitized raw text.")
            if cleaned_app.strip():
                appendix_md_parts.append(f"### {role_label}\n\n{cleaned_app.strip()}")

    # Deduplicate warning messages while preserving order
    dedup_warnings: list[str] = []
    seen_w: set[str] = set()
    for w in warnings:
        if w and w not in seen_w:
            seen_w.add(w)
            dedup_warnings.append(w)

    _notify_progress(on_progress, f"Finished part {part_code} ({len(part_points)} points).", 1.0, "stage2_done")
    return {
        "part_id": part_id,
        "part_code": part_code,
        "points": part_points,
        "cleaned_markdown": "\n\n".join(cleaned_md_parts).strip(),
        "appendix_markdown": "\n\n".join(appendix_md_parts).strip(),
        "warnings": dedup_warnings,
    }


def render_syllabus_v2_markdown(
    syllabus: dict[str, Any],
    parts: list[dict[str, Any]],
    points: list[dict[str, Any]],
    part_markdowns: dict[str, dict[str, str]] | None = None,
) -> str:
    """Render readable v2 Syllabus_Points.md organized by Part, Topic, and attached glossary/reference."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    title = str(syllabus.get("title") or syllabus.get("syllabus_title") or "Syllabus").strip()
    subject = str(syllabus.get("subject") or "").strip()
    exam_board = str(syllabus.get("exam_board") or "").strip()
    spec_code = str(syllabus.get("spec_code") or "").strip()
    spec_version = str(syllabus.get("spec_version") or "").strip()

    ordered_parts = sorted(parts or [], key=lambda p: (int(p.get("sort_order") or 0), str(p.get("part_code") or "")))
    points_by_part: dict[str, list[dict[str, Any]]] = {}
    for pt in points or []:
        pid = str(pt.get("part_id") or "")
        pcode = str(pt.get("part_code") or "")
        key = pid or pcode
        points_by_part.setdefault(key, []).append(pt)
        if pid and pcode and pcode != key:
            points_by_part.setdefault(pcode, []).append(pt)

    lines = [
        "---",
        f'title: "{title}"',
        f'subject: "{subject}"',
        f'exam_board: "{exam_board}"',
        f'spec_code: "{spec_code}"',
        f'spec_version: "{spec_version}"',
        "schema_version: 2",
        f"part_count: {len(ordered_parts)}",
        f"point_count: {len(points or [])}",
        f'updated_at: "{now}"',
        "---",
        "",
        f"# {title}",
        "",
    ]

    md_lookup = part_markdowns or {}
    for part in ordered_parts:
        pid = str(part.get("id") or "")
        pcode = str(part.get("part_code") or "").strip()
        ptitle = str(part.get("title") or pcode).strip()
        req = str(part.get("requirement") or "compulsory")
        papers = ", ".join(str(x) for x in (part.get("paper_codes") or []))
        rng_labels = [
            f"p.{r.get('start_pdf_page')}–{r.get('end_pdf_page')} ({r.get('role', 'content')})"
            for r in (part.get("page_ranges") or [])
            if isinstance(r, dict)
        ]

        heading = f"## [{pcode}] {ptitle}" if pcode else f"## {ptitle}"
        lines.append(heading)
        meta_bits = [f"Requirement: `{req}`"]
        if papers:
            meta_bits.append(f"Papers: {papers}")
        if rng_labels:
            meta_bits.append("PDF Pages: " + ", ".join(rng_labels))
        lines.append("")
        lines.append("> " + " | ".join(meta_bits))
        lines.append("")

        pm = md_lookup.get(pid) or md_lookup.get(pcode) or {}
        cleaned_md = str(pm.get("cleaned_markdown") or "").strip()
        appendix_md = str(pm.get("appendix_markdown") or "").strip()

        if cleaned_md:
            lines.append(cleaned_md)
            lines.append("")
        else:
            pts = points_by_part.get(pid) if pid in points_by_part else points_by_part.get(pcode, [])
            cur_topic_key = None
            for pt in pts:
                tcode = str(pt.get("topic_code") or "").strip()
                ttitle = str(pt.get("topic_title") or "").strip()
                tkey = (tcode, ttitle)
                if (tcode or ttitle) and tkey != cur_topic_key:
                    cur_topic_key = tkey
                    t_label = f"Topic {tcode}: {ttitle}".strip(": ") if tcode else ttitle
                    lines.append(f"### {t_label}")
                    lines.append("")
                code = str(pt.get("code") or "").strip()
                pt_title = str(pt.get("title") or "").strip()
                pages_str = ", ".join(str(x) for x in (pt.get("pdf_pages") or []))
                page_suffix = f" *(PDF p.{pages_str})*" if pages_str else ""
                lines.append(f"#### [{code}] {pt_title}{page_suffix}")
                if pt.get("description"):
                    lines.append("")
                    lines.append(str(pt["description"]).strip())
                if pt.get("guidance"):
                    lines.append("")
                    lines.append(f"**Guidance:** {str(pt['guidance']).strip()}")
                lines.append("")

        if appendix_md:
            lines.append(appendix_md)
            lines.append("")

    return "\n".join(lines).strip() + "\n"
