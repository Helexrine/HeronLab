"""Chapter-level LLM Sub-agent Harness: structured JSON extraction, Block/Warn quality gate, and English Markdown renderer."""
from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.core import mapping_store
from backend.core.db import HeronDB, get_db
from backend.core.llm_client import LLMClient
from backend.modules.textbook.settings import get_preset
from backend.modules.textbook.state import file_sha256, load_state, save_state
from backend.modules.textbook.store import replace_chapter_kps

BLOCK_ID_RE = re.compile(r"<!--\s*blk\s+([a-zA-Z0-9_-]+)\s*-->")
IMAGE_REF_RE = re.compile(r"!\[[^\]]*\]\((images/[^)\s]+)\)")

CHAPTER_OUTPUT_SCHEMA_GUIDE = """Return STRICT JSON (no markdown fences, no commentary) with this exact structure:
{
  "chapter_no": "5",
  "chapter_title": "Radians",
  "overview": "2-4 sentences high-density overview of what this chapter establishes and how ideas connect.",
  "glossary": [
    {
      "term": "Radian",
      "symbol": "\\\\text{rad}",
      "definition": "Rigorous English definition.",
      "intuition": "Geometric, physical, or statistical interpretation.",
      "page": "114"
    }
  ],
  "themes": [
    {
      "no": 1,
      "title": "Radian measure and circular geometry",
      "guidance": "Concise synthesis explaining when and how the KPs in this theme work together.",
      "kp_ids": ["KP-BOOK-5.1-1"]
    }
  ],
  "knowledge_points": [
    {
      "id": "KP-BOOK-5.1-1",
      "section": "5.1",
      "title": "Converting degrees and radians & exact values",
      "pages": ["114", "115"],
      "block_ids": ["b0114-2"],
      "core_statement": "Rigorous statement of the theorem, definition, or method in English with LaTeX.",
      "derivation_or_proof": "Step-by-step algebraic/calculus derivation or proof chain (leave empty only if pure definition).",
      "formulas_with_examples": [
        {
          "name": "Arc length formula",
          "formula_latex": "l = r\\\\theta",
          "conditions": "$\\\\theta$ must be in radians; $r > 0$.",
          "worked_example_problem": "Find the arc length of a sector of radius $6\\\\text{ cm}$ and angle $0.8\\\\text{ rad}$.",
          "worked_example_solution": "Step 1: Confirm angle is in radians ($\\\\theta = 0.8$). Step 2: $l = r\\\\theta = 6 \\\\times 0.8 = 4.8\\\\text{ cm}$.",
          "source_page": "118"
        }
      ],
      "pitfalls": ["Using degrees directly in $l = r\\\\theta$ without converting to radians."],
      "prereq_notes": "Basic circle circumference $C = 2\\\\pi r$."
    }
  ]
}"""


def build_chapter_output_schema_guide(preset: dict[str, Any] | None = None) -> str:
    """Build the JSON schema guide and explicit toggle directives from the active preset."""
    if not preset:
        return CHAPTER_OUTPUT_SCHEMA_GUIDE

    req_glossary = bool(preset.get("require_glossary", False))
    req_derivation = bool(preset.get("require_derivation", False))
    req_examples = bool(preset.get("require_formula_examples", True))

    # Kept outside the f-strings: backslashes inside replacement fields need Python 3.12+.
    omit_string = 'OMIT — return an empty string `""`.'
    omit_both_strings = 'OMIT — return empty strings `""` for both fields.'
    directives = [
        "=== PRESET OUTPUT REQUIREMENTS (STRICTLY FOLLOW) ===",
        f"- `glossary` (Terminology & Notation Glossary): {'REQUIRED — include a comprehensive centralized glossary.' if req_glossary else 'OMIT — return an empty array `[]`.'}",
        f"- `derivation_or_proof` (Step-by-step derivation / proof): {'REQUIRED — include rigorous derivations/proofs for theorems and rules.' if req_derivation else omit_string}",
        f"- `worked_example_problem` / `worked_example_solution` (Formula worked examples): {'REQUIRED — pair every core formula with a concise worked example.' if req_examples else omit_both_strings}",
        "- Inside JSON string fields, wrap inline math in `$...$` without surrounding backticks or quotes.",
    ]
    return "\n".join(directives) + "\n\n" + CHAPTER_OUTPUT_SCHEMA_GUIDE


def _check_balanced_latex(text: str) -> bool:
    """Verify $ and $$ delimiters are balanced (ignoring escaped \\$)."""
    if not text:
        return True
    cleaned = text.replace(r"\$", "")
    # Remove balanced $$ ... $$ blocks first
    dd_count = cleaned.count("$$")
    if dd_count % 2 != 0:
        return False
    without_dd = cleaned.replace("$$", "")
    return without_dd.count("$") % 2 == 0


def validate_chapter_payload(
    payload: Any,
    chapter_md: str,
    preset: dict[str, Any],
) -> tuple[list[str], list[str]]:
    """Quality gate returning (block_errors, warnings)."""
    block_errors: list[str] = []
    warnings: list[str] = []

    if not isinstance(payload, dict):
        return ["Output payload is not a JSON object."], warnings

    kps = payload.get("knowledge_points")
    if not isinstance(kps, list) or len(kps) == 0:
        block_errors.append("`knowledge_points` must be a non-empty list.")
        return block_errors, warnings

    valid_blocks = set(BLOCK_ID_RE.findall(chapter_md))
    seen_ids: set[str] = set()

    for idx, kp in enumerate(kps):
        if not isinstance(kp, dict):
            block_errors.append(f"knowledge_points[{idx}] is not an object.")
            continue
        kid = str(kp.get("id") or "").strip()
        title = str(kp.get("title") or "").strip()
        if not kid or not title:
            block_errors.append(f"knowledge_points[{idx}] missing `id` or `title`.")
            continue
        if kid in seen_ids:
            block_errors.append(f"Duplicate KP id: {kid}")
        seen_ids.add(kid)

        # Verify block_ids exist in source markdown when source has block anchors
        bids = kp.get("block_ids") or []
        if valid_blocks and bids:
            missing = [b for b in bids if b not in valid_blocks]
            if missing:
                block_errors.append(
                    f"KP {kid} cites non-existent block_ids: {missing[:5]}"
                )

        # Check LaTeX delimiter balance across text fields
        for field_name in ("core_statement", "derivation_or_proof", "prereq_notes"):
            val = str(kp.get(field_name) or "")
            if not _check_balanced_latex(val):
                block_errors.append(f"KP {kid} has unbalanced LaTeX `$` in `{field_name}`.")

        for f_idx, fm in enumerate(kp.get("formulas_with_examples") or []):
            if not isinstance(fm, dict):
                continue
            for fn in ("conditions", "worked_example_problem", "worked_example_solution"):
                if not _check_balanced_latex(str(fm.get(fn) or "")):
                    block_errors.append(
                        f"KP {kid} formula[{f_idx}] has unbalanced LaTeX `$` in `{fn}`."
                    )
            if preset.get("require_formula_examples") and not str(
                fm.get("worked_example_solution") or ""
            ).strip():
                warnings.append(f"KP {kid} formula '{fm.get('name', f_idx)}' lacks a worked example.")

        if preset.get("require_derivation") and not str(kp.get("derivation_or_proof") or "").strip():
            warnings.append(f"KP {kid} ('{title}') has no derivation/proof under derivation preset.")

    glossary = payload.get("glossary") or []
    if preset.get("require_glossary") and len(glossary) == 0:
        warnings.append("Preset requires a centralized Terminology & Notation glossary, but `glossary` is empty.")

    return block_errors, warnings


def build_kp_source_id(workspace_id: str, chapter_no: str | int, kp_id: str) -> str:
    """Build the globally stable ADR-007 source_id for a refined textbook KP."""
    return f"tbkp-{str(workspace_id).strip()}-{str(chapter_no).strip()}-{str(kp_id).strip()}"


def format_source_version(version: int) -> str:
    return f"v{int(version)}"


def _unique_archive_path(archive_dir: Path, filename: str) -> Path:
    candidate = archive_dir / filename
    if not candidate.exists():
        return candidate
    p = Path(filename)
    ts_tag = datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S%f")
    return archive_dir / f"{p.stem}_{ts_tag}{p.suffix}"


def _format_pages(pages: list[Any]) -> str:
    clean = [str(p).strip() for p in (pages or []) if str(p).strip()]
    if not clean:
        return "N/A"
    if len(clean) == 1:
        return f"p. {clean[0]}"
    return f"pp. {clean[0]}–{clean[-1]}"


_KP_HEADINGS = {
    "core": "Core Statement & Method",
    "derivation": "Derivation / Proof",
    "formulas": "Key Formulas & Worked Examples",
    "pitfalls": "Pitfalls & Edge Cases",
}


def kp_sections(
    kp: dict[str, Any], *, include_derivation: bool = True, include_examples: bool = True
) -> list[tuple[str, list[str]]]:
    """What one knowledge point says, as Markdown lines by section, without the headings."""
    out: list[tuple[str, list[str]]] = []

    core = str(kp.get("core_statement") or "").strip()
    if core:
        out.append(("core", [core, ""]))

    deriv = str(kp.get("derivation_or_proof") or "").strip() if include_derivation else ""
    if deriv:
        out.append(("derivation", [deriv, ""]))

    formulas = kp.get("formulas_with_examples") or []
    if formulas:
        lines: list[str] = []
        for fm in formulas:
            fname = str(fm.get("name") or "Formula").strip()
            expr = str(fm.get("formula_latex") or "").strip().strip("$").strip()
            cond = str(fm.get("conditions") or "").strip()
            prob = str(fm.get("worked_example_problem") or "").strip() if include_examples else ""
            sol = str(fm.get("worked_example_solution") or "").strip() if include_examples else ""
            spg = str(fm.get("source_page") or "").strip()
            lines.append(f"- **{fname}**" + (f" *(p. {spg})*" if spg else ""))
            if expr:
                lines.extend(["", f"  $$\n  {expr}\n  $$", ""])
            if cond:
                lines.append(f"  *Conditions:* {cond}")
            if include_examples and (prob or sol):
                lines.append(f"  > **Worked Example:** {prob}")
                if sol:
                    lines.append(f"  > **Solution:** {sol}")
            lines.append("")
        out.append(("formulas", lines))

    pitfalls = kp.get("pitfalls") or []
    if pitfalls:
        out.append(("pitfalls", [*(f"- {p}" for p in pitfalls), ""]))
    return out


def render_chapter_markdown(
    payload: dict[str, Any],
    *,
    doc_id: str,
    subject: str,
    syllabus_id: str = "",
    book_code: str,
    chapter_no: str,
    preset_id: str,
    preset: dict[str, Any] | None = None,
    syllabus_refs: list[str] | None = None,
    source_version: str = "",
) -> str:
    """Deterministically render validated chapter JSON to high-density English Markdown with YAML frontmatter."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    ch_title = str(payload.get("chapter_title") or f"Chapter {chapter_no}").strip()
    overview = str(payload.get("overview") or "").strip()
    include_glossary = bool(preset.get("require_glossary", False)) if preset is not None else True
    include_derivation = bool(preset.get("require_derivation", False)) if preset is not None else True
    include_examples = bool(preset.get("require_formula_examples", True)) if preset is not None else True
    glossary = (payload.get("glossary") or []) if include_glossary else []
    kps = payload.get("knowledge_points") or []
    themes = payload.get("themes") or []

    kp_map = {str(kp["id"]): kp for kp in kps if isinstance(kp, dict) and kp.get("id")}
    refs_yaml = json.dumps(syllabus_refs or [], ensure_ascii=False)

    lines: list[str] = [
        "---",
        "heron_managed: true",
        f'heron_doc_id: "{doc_id}"',
        'module: "textbook"',
        f'subject: "{subject}"',
    ]
    if syllabus_id:
        lines.append(f'syllabus_id: "{syllabus_id}"')
    lines.extend(
        [
            f'book_code: "{book_code}"',
            f'chapter: "{chapter_no}"',
        ]
    )
    if source_version:
        lines.append(f'source_version: "{source_version}"')
    lines.extend(
        [
            f'preset: "{preset_id}"',
            f"syllabus_points: {refs_yaml}",
            f'updated_at: "{now}"',
            "---",
            "",
            f"# Chapter {chapter_no}: {ch_title}",
            "",
        ]
    )
    if overview:
        lines.extend([overview, ""])

    # 1. Original Textbook Index (rapid scan & jump back to book)
    lines.extend(
        [
            "## Original Textbook Index",
            "",
            "| KP ID | Section | Knowledge Point | Textbook Pages |",
            "| --- | --- | --- | --- |",
        ]
    )
    for kp in kps:
        kid = kp["id"]
        sec = kp.get("section") or "-"
        title = kp["title"].replace("|", "\\|")
        pg = _format_pages(kp.get("pages") or [])
        lines.append(f"| `{kid}` | {sec} | [[#{title}\\|{title}]] | {pg} |")
    lines.append("")

    # 2. Centralized Glossary (if present)
    if glossary:
        lines.extend(
            [
                "## Terminology & Notation Glossary",
                "",
                "| Term | Symbol | Formal Definition | Intuition / Role | Page |",
                "| --- | --- | --- | --- | --- |",
            ]
        )
        for item in glossary:
            term = str(item.get("term") or "").replace("|", "\\|")
            sym = str(item.get("symbol") or "-").strip()
            sym_fmt = f"${sym.strip('$')}$" if sym and sym != "-" else "-"
            defn = str(item.get("definition") or "").replace("|", "\\|")
            intu = str(item.get("intuition") or "-").replace("|", "\\|")
            pg = str(item.get("page") or "-")
            lines.append(f"| **{term}** | {sym_fmt} | {defn} | {intu} | {pg} |")
        lines.append("")

    # 3. Themes & Deep Knowledge Points
    rendered_ids: set[str] = set()
    all_formulas: list[dict[str, Any]] = []

    def _append_kp(kp: dict[str, Any]) -> None:
        rendered_ids.add(kp["id"])
        pg = _format_pages(kp.get("pages") or [])
        sec = kp.get("section") or ""
        sec_tag = f" (§{sec}, {pg})" if sec else f" ({pg})"
        lines.append(f"### {kp['title']}")
        lines.append(f"*Source: `{book_code}`{sec_tag} · ID: `{kp['id']}`*")
        lines.append("")

        for key, block in kp_sections(kp, include_derivation=include_derivation, include_examples=include_examples):
            title = _KP_HEADINGS[key]
            if key == "formulas":
                all_formulas.extend(kp.get("formulas_with_examples") or [])
                if not include_examples:
                    title = "Key Formulas"
            lines.extend([f"**{title}**", ""] if key != "pitfalls" else [f"**{title}**"])
            lines.extend(block)

        prereq = str(kp.get("prereq_notes") or "").strip()
        if prereq:
            lines.append(f"*Builds on:* {prereq}")
            lines.append("")

    if themes:
        for th in themes:
            t_no = th.get("no", "")
            t_title = str(th.get("title") or "Topic").strip()
            t_guide = str(th.get("guidance") or "").strip()
            lines.append(f"## {t_no}. {t_title}" if t_no else f"## {t_title}")
            lines.append("")
            if t_guide:
                lines.extend([t_guide, ""])
            for kid in th.get("kp_ids") or []:
                if kid in kp_map and kid not in rendered_ids:
                    _append_kp(kp_map[kid])

    # Render any KPs not assigned to a theme
    remaining = [kp for kp in kps if kp["id"] not in rendered_ids]
    if remaining:
        if themes:
            lines.extend(["## Additional Knowledge Points", ""])
        for kp in remaining:
            _append_kp(kp)

    # 4. Formula Quick Reference
    if all_formulas:
        lines.extend(
            [
                "## Formula Quick Reference",
                "",
                "| Formula | Expression | Conditions | Page |",
                "| --- | --- | --- | --- |",
            ]
        )
        for fm in all_formulas:
            fname = str(fm.get("name") or "").replace("|", "\\|")
            expr = str(fm.get("formula_latex") or "").strip().strip("$").replace("|", "\\|")
            cond = str(fm.get("conditions") or "-").replace("|", "\\|")
            spg = str(fm.get("source_page") or "-")
            lines.append(f"| {fname} | ${expr}$ | {cond} | {spg} |")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


async def run_chapter_refinement(
    workspace: dict[str, Any],
    chapter_meta: dict[str, Any],
    *,
    preset_id: str,
    profile_id: str,
    custom_feedback: str = "",
    llm_client: LLMClient | None = None,
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Execute one isolated Chapter Sub-agent pass, validate, render Markdown, and update state & SQLite."""
    database = db or get_db()
    client = llm_client or LLMClient(db=database)
    ws_dir = Path(workspace["workspace_path"])
    ch_no = str(chapter_meta["chapter_no"])
    padded = str(chapter_meta.get("padded_no") or (ch_no.zfill(2) if ch_no.isdigit() else ch_no))
    ch_md_path = ws_dir / chapter_meta["chapter_md_rel"]
    if not ch_md_path.exists():
        raise FileNotFoundError(f"Chapter Markdown not found: {ch_md_path}")

    chapter_md = ch_md_path.read_text(encoding="utf-8")
    preset = get_preset(preset_id, db=database)
    if not preset:
        raise ValueError(f"Preset '{preset_id}' not found.")

    book_code = workspace["slug"].upper()
    schema_guide = build_chapter_output_schema_guide(preset)
    system_prompt = (
        f"{preset['system_prompt']}\n\n"
        f"{preset.get('extra_instructions', '')}\n\n"
        f"{schema_guide}"
    ).strip()

    feedback_block = (
        f"\n\n=== USER REAL-TIME LEARNING FEEDBACK / OVERRIDE INSTRUCTIONS ===\n"
        f"You MUST prioritize and follow these adjustments for this chapter:\n{custom_feedback.strip()}\n"
        if custom_feedback.strip()
        else ""
    )

    user_prompt = (
        f"Book Code: {book_code}\n"
        f"Subject: {workspace['subject']}\n"
        f"Chapter: {ch_no} — {chapter_meta['title']} (pp. {chapter_meta['start_page']}–{chapter_meta['end_page']})\n"
        f"Use KP ID format `KP-{book_code}-<section>-<seq>`."
        f"{feedback_block}\n\n"
        f"=== CHAPTER SOURCE MARKDOWN ===\n{chapter_md}"
    )

    state = load_state(ws_dir, workspace["id"], workspace["slug"], workspace["title"], workspace["subject"])
    ch_state = state["chapters"].get(ch_no, {})
    prev_version = int(ch_state.get("version") or 0)
    state["chapters"][ch_no] = {
        **ch_state,
        "status": "running",
        "preset_id": preset_id,
        "custom_feedback": custom_feedback.strip(),
    }
    save_state(ws_dir, state)

    try:
        payload = await client.chat_json(
            profile_id=profile_id,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=0.15,
            label=f"Refine Ch.{ch_no}",
            module_type="textbook",
            workspace_id=workspace["id"],
        )
        block_errors, warnings = validate_chapter_payload(payload, chapter_md, preset)

        # One targeted repair pass if Block gate fails
        if block_errors:
            repair_prompt = (
                f"Your previous JSON failed validation with these blocking errors:\n"
                + "\n".join(f"- {e}" for e in block_errors)
                + "\n\nFix ALL blocking errors and return the complete corrected JSON only.\n\n"
                + f"Previous JSON:\n{json.dumps(payload, ensure_ascii=False)[:24000]}"
            )
            payload = await client.chat_json(
                profile_id=profile_id,
                system_prompt=system_prompt,
                user_prompt=repair_prompt,
                temperature=0.1,
                label=f"Repair Ch.{ch_no}",
                module_type="textbook",
                workspace_id=workspace["id"],
            )
            block_errors, warnings = validate_chapter_payload(payload, chapter_md, preset)
            if block_errors:
                raise ValueError("Chapter validation failed after repair: " + "; ".join(block_errors))

        # Archive previous refinement outputs before overwriting
        kp_dir = ws_dir / "parsed" / "kp"
        os.makedirs(kp_dir, exist_ok=True)
        kp_json_path = kp_dir / f"ch{padded}.json"

        slug = chapter_meta.get("slug") or f"Chapter_{ch_no}"
        md_filename = f"Chapter{padded}_{slug}_Refinement.md"
        out_ch_dir = ws_dir / "output" / "chapters" / f"ch{padded}"
        os.makedirs(out_ch_dir, exist_ok=True)
        out_md_path = out_ch_dir / md_filename

        versions: list[dict[str, Any]] = list(ch_state.get("versions") or [])
        max_archived_version = max((int(v.get("version") or 0) for v in versions), default=0)
        new_version = max(prev_version, max_archived_version) + 1
        source_version = format_source_version(new_version)

        if prev_version > 0 and (out_md_path.exists() or kp_json_path.exists()):
            archived_md_rel = ""
            if out_md_path.exists():
                archive_ch_dir = out_ch_dir / "archive"
                os.makedirs(archive_ch_dir, exist_ok=True)
                archived_md_path = _unique_archive_path(archive_ch_dir, f"v{prev_version}_{md_filename}")
                shutil.copy2(out_md_path, archived_md_path)
                archived_md_rel = f"chapters/ch{padded}/archive/{archived_md_path.name}"

            kp_archive_rel_path = ""
            if kp_json_path.exists():
                kp_archive_dir = kp_dir / "archive"
                os.makedirs(kp_archive_dir, exist_ok=True)
                kp_archive_path = _unique_archive_path(kp_archive_dir, f"ch{padded}_v{prev_version}.json")
                shutil.copy2(kp_json_path, kp_archive_path)
                kp_archive_rel_path = f"kp/archive/{kp_archive_path.name}"

            versions.append(
                {
                    "version": prev_version,
                    "source_version": format_source_version(prev_version),
                    "preset_id": ch_state.get("preset_id") or preset_id,
                    "custom_feedback": ch_state.get("custom_feedback") or "",
                    "kp_count": int(ch_state.get("kp_count") or 0),
                    "glossary_count": int(ch_state.get("glossary_count") or 0),
                    "output_rel_path": archived_md_rel or ch_state.get("output_rel_path") or "",
                    "kp_archive_rel_path": kp_archive_rel_path,
                    "updated_at": ch_state.get("updated_at") or "",
                    "archived_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }
            )

        # Stamp globally stable source_id / source_version and remove static is_beyond_syllabus
        payload["version"] = new_version
        payload["source_version"] = source_version
        for kp in payload.get("knowledge_points") or []:
            if isinstance(kp, dict) and kp.get("id"):
                kp["source_id"] = build_kp_source_id(workspace["id"], ch_no, kp["id"])
                kp["source_version"] = source_version
                kp.pop("is_beyond_syllabus", None)

        # Persist validated KP JSON
        kp_json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        # Render full English refinement Markdown into output/chapters/chNN/
        doc_id = f"doc-tb-{workspace['slug']}-ch{padded}"
        bound_syllabus_id = str((workspace.get("meta") or {}).get("syllabus_id") or "").strip()
        md_content = render_chapter_markdown(
            payload,
            doc_id=doc_id,
            subject=workspace["subject"],
            syllabus_id=bound_syllabus_id,
            book_code=book_code,
            chapter_no=ch_no,
            preset_id=preset_id,
            preset=preset,
            source_version=source_version,
        )
        out_md_path.write_text(md_content, encoding="utf-8")

        # Copy chapter-referenced images into output/chapters/chNN/images/
        ocr_img_dir = ws_dir / "ocr" / "images"
        if ocr_img_dir.is_dir():
            referenced = set(IMAGE_REF_RE.findall(chapter_md))
            if referenced:
                dest_img_dir = out_ch_dir / "images"
                os.makedirs(dest_img_dir, exist_ok=True)
                for ref in referenced:
                    src_img = ocr_img_dir / Path(ref).name
                    if src_img.exists():
                        shutil.copy2(src_img, dest_img_dir / src_img.name)

        # Register KPs in SQLite
        stem = Path(md_filename).stem
        kp_records = []
        for kp in payload.get("knowledge_points") or []:
            kp_records.append(
                {
                    "id": kp["id"],
                    "title": kp["title"],
                    "pages": kp.get("pages") or [],
                    "block_ids": kp.get("block_ids") or [],
                    "obsidian_link": f"[[{stem}#{kp['title']}|{kp['title']}]]",
                    "is_beyond_syllabus": False,
                    "summary_en": str(kp.get("core_statement") or "")[:300],
                }
            )
        replace_chapter_kps(database, workspace["id"], ch_no, kp_records)

        # Update atomic state.json
        state = load_state(ws_dir, workspace["id"], workspace["slug"], workspace["title"], workspace["subject"])
        state["chapters"][ch_no] = {
            "status": "done",
            "version": new_version,
            "source_version": source_version,
            "preset_id": preset_id,
            "custom_feedback": custom_feedback.strip(),
            "kp_count": len(kp_records),
            "glossary_count": len(payload.get("glossary") or []) if preset.get("require_glossary") else 0,
            "warnings": warnings,
            "input_hash": file_sha256(ch_md_path),
            "output_rel_path": f"chapters/ch{padded}/{md_filename}",
            "doc_id": doc_id,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "versions": versions,
        }
        save_state(ws_dir, state)

        stale_mappings_count = mapping_store.mark_chapter_mappings_stale(
            database,
            workspace["id"],
            ch_no,
            current_version=source_version,
            source_types=("textbook_kp",),
        )

        return {
            "chapter_no": ch_no,
            "version": new_version,
            "source_version": source_version,
            "kp_count": len(kp_records),
            "stale_mappings_count": stale_mappings_count,
            "warnings": warnings,
            "output_rel_path": f"chapters/ch{padded}/{md_filename}",
        }
    except Exception as exc:
        state = load_state(ws_dir, workspace["id"], workspace["slug"], workspace["title"], workspace["subject"])
        state["chapters"][ch_no] = {
            **state["chapters"].get(ch_no, {}),
            "status": "failed",
            "error": str(exc),
        }
        save_state(ws_dir, state)
        raise


def activate_chapter_version(
    workspace: dict[str, Any],
    chapter_no: str | int,
    version: int,
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Activate an archived chapter refinement version as current and mark old-version mappings stale."""
    database = db or get_db()
    ws_dir = Path(workspace["workspace_path"])
    ch_no = str(chapter_no).strip()
    target_version = int(version)
    padded = ch_no.zfill(2) if ch_no.isdigit() else ch_no

    state = load_state(ws_dir, workspace["id"], workspace["slug"], workspace["title"], workspace["subject"])
    ch_state = (state.get("chapters") or {}).get(ch_no)
    if not isinstance(ch_state, dict) or not int(ch_state.get("version") or 0):
        raise LookupError(f"Chapter '{ch_no}' not found or has no refined versions.")

    current_version = int(ch_state.get("version") or 0)
    if current_version == target_version:
        return {
            "chapter_no": ch_no,
            "active_version": current_version,
            "source_version": format_source_version(current_version),
            "kp_count": int(ch_state.get("kp_count") or 0),
            "stale_mappings_count": 0,
            "info": ch_state,
        }

    versions: list[dict[str, Any]] = list(ch_state.get("versions") or [])
    target_idx = next(
        (i for i, v in enumerate(versions) if int(v.get("version") or 0) == target_version),
        None,
    )
    if target_idx is None:
        raise LookupError(f"Version v{target_version} not found for chapter '{ch_no}'.")
    target_entry = versions[target_idx]

    target_md_rel = str(target_entry.get("output_rel_path") or "").strip()
    target_md_path = (ws_dir / "output" / target_md_rel) if target_md_rel else None
    if target_md_path is None or not target_md_path.exists():
        raise FileNotFoundError(f"Archived Markdown for chapter '{ch_no}' v{target_version} not found.")

    kp_dir = ws_dir / "parsed" / "kp"
    os.makedirs(kp_dir, exist_ok=True)
    active_kp_path = kp_dir / f"ch{padded}.json"

    target_kp_rel = str(target_entry.get("kp_archive_rel_path") or "").strip()
    if target_kp_rel:
        target_kp_path = ws_dir / "parsed" / target_kp_rel
    else:
        target_kp_path = kp_dir / "archive" / f"ch{padded}_v{target_version}.json"
    if not target_kp_path.exists():
        raise FileNotFoundError(f"Archived KP JSON for chapter '{ch_no}' v{target_version} not found.")

    active_md_rel = str(ch_state.get("output_rel_path") or "").strip()
    if not active_md_rel:
        raise FileNotFoundError(f"Active output path missing for chapter '{ch_no}'.")
    active_md_path = ws_dir / "output" / active_md_rel
    os.makedirs(active_md_path.parent, exist_ok=True)

    # Read target version payloads before modifying active or archive paths
    target_md_bytes = target_md_path.read_bytes()
    target_payload = json.loads(target_kp_path.read_text(encoding="utf-8"))
    target_source_version = format_source_version(target_version)
    target_payload["version"] = target_version
    target_payload["source_version"] = target_source_version
    for kp in target_payload.get("knowledge_points") or []:
        if isinstance(kp, dict) and kp.get("id"):
            kp["source_id"] = build_kp_source_id(workspace["id"], ch_no, kp["id"])
            kp["source_version"] = target_source_version
            kp.pop("is_beyond_syllabus", None)

    now_iso = datetime.now(timezone.utc).isoformat(timespec="seconds")

    # Archive current active Markdown & KP JSON
    archived_cur_md_rel = ""
    if active_md_path.exists():
        archive_ch_dir = active_md_path.parent / "archive"
        os.makedirs(archive_ch_dir, exist_ok=True)
        cur_md_dest = _unique_archive_path(archive_ch_dir, f"v{current_version}_{active_md_path.name}")
        shutil.copy2(active_md_path, cur_md_dest)
        archived_cur_md_rel = cur_md_dest.relative_to(ws_dir / "output").as_posix()

    archived_cur_kp_rel = ""
    if active_kp_path.exists():
        kp_archive_dir = kp_dir / "archive"
        os.makedirs(kp_archive_dir, exist_ok=True)
        cur_kp_dest = _unique_archive_path(kp_archive_dir, f"ch{padded}_v{current_version}.json")
        shutil.copy2(active_kp_path, cur_kp_dest)
        archived_cur_kp_rel = cur_kp_dest.relative_to(ws_dir / "parsed").as_posix()

    remaining_versions = [v for i, v in enumerate(versions) if i != target_idx]
    remaining_versions.append(
        {
            "version": current_version,
            "source_version": format_source_version(current_version),
            "preset_id": ch_state.get("preset_id") or "",
            "custom_feedback": ch_state.get("custom_feedback") or "",
            "kp_count": int(ch_state.get("kp_count") or 0),
            "glossary_count": int(ch_state.get("glossary_count") or 0),
            "output_rel_path": archived_cur_md_rel or active_md_rel,
            "kp_archive_rel_path": archived_cur_kp_rel,
            "updated_at": ch_state.get("updated_at") or "",
            "archived_at": now_iso,
        }
    )

    # Restore target Markdown & KP JSON to active paths
    active_md_path.write_bytes(target_md_bytes)
    active_kp_path.write_text(json.dumps(target_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # Refresh SQLite knowledge_points (keep DB compat field is_beyond_syllabus=False)
    stem = active_md_path.stem
    kp_records: list[dict[str, Any]] = []
    for kp in target_payload.get("knowledge_points") or []:
        if not isinstance(kp, dict) or not kp.get("id"):
            continue
        kp_records.append(
            {
                "id": kp["id"],
                "title": kp["title"],
                "pages": kp.get("pages") or [],
                "block_ids": kp.get("block_ids") or [],
                "obsidian_link": f"[[{stem}#{kp['title']}|{kp['title']}]]",
                "is_beyond_syllabus": False,
                "summary_en": str(kp.get("core_statement") or "")[:300],
            }
        )
    replace_chapter_kps(database, workspace["id"], ch_no, kp_records)

    # Atomically save updated state.json
    next_info = {
        "status": "done",
        "version": target_version,
        "source_version": target_source_version,
        "preset_id": target_entry.get("preset_id") or ch_state.get("preset_id") or "",
        "custom_feedback": target_entry.get("custom_feedback") or "",
        "kp_count": len(kp_records),
        "glossary_count": int(target_entry.get("glossary_count") or len(target_payload.get("glossary") or [])),
        "warnings": list(ch_state.get("warnings") or []),
        "input_hash": ch_state.get("input_hash") or "",
        "output_rel_path": active_md_rel,
        "doc_id": ch_state.get("doc_id") or f"doc-tb-{workspace['slug']}-ch{padded}",
        "updated_at": target_entry.get("updated_at") or now_iso,
        "activated_at": now_iso,
        "versions": remaining_versions,
    }
    state["chapters"][ch_no] = next_info
    save_state(ws_dir, state)

    # Best-effort cleanup of restored archive copies now that target is active
    for restored_path, active_path in ((target_md_path, active_md_path), (target_kp_path, active_kp_path)):
        try:
            if restored_path.resolve() != active_path.resolve() and restored_path.exists():
                restored_path.unlink()
        except OSError:
            pass

    stale_mappings_count = mapping_store.mark_chapter_mappings_stale(
        database,
        workspace["id"],
        ch_no,
        current_version=target_source_version,
        source_types=("textbook_kp",),
    )

    return {
        "chapter_no": ch_no,
        "active_version": target_version,
        "source_version": target_source_version,
        "kp_count": len(kp_records),
        "stale_mappings_count": stale_mappings_count,
        "info": next_info,
    }
