"""Two-stage progressive Syllabus-to-Textbook Mapping engine + output/manifest.json builder."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.core.db import HeronDB, get_db
from backend.core.llm_client import LLMClient
from backend.core.vault_publisher import publish_workspace_output
from backend.modules.textbook.book_ingestor import load_toc
from backend.modules.textbook.state import load_state, save_state
from backend.modules.textbook.syllabus_parser import load_syllabus

COARSE_MAPPING_PROMPT = """You are a curriculum alignment specialist.
Map each Syllabus Point to the matching Textbook Chapters/Sections based on the textbook Table of Contents.
Return STRICT JSON:
{
  "matches": [
    {
      "syllabus_code": "1.1",
      "chapter_no": "1",
      "section_label": "§1.1 Proof by contradiction (pp. 2-5)",
      "note": "Brief alignment note"
    }
  ]
}
Rules:
- A syllabus point may map to 0, 1, or multiple chapters/sections.
- If a syllabus point does NOT appear anywhere in this textbook's TOC, omit it from `matches` (it will automatically be listed under Not Covered).
- Output ONLY valid JSON."""

CHAPTER_KP_MAPPING_PROMPT = """You are a curriculum alignment specialist.
Align the refined Knowledge Points (KPs) extracted from ONE textbook chapter against the full Syllabus Point list.
Return STRICT JSON:
{
  "alignments": [
    {
      "syllabus_code": "5.1",
      "kp_id": "KP-BOOK-5.1-1",
      "note": "Brief alignment note"
    }
  ],
  "beyond_syllabus_kp_ids": ["KP-BOOK-5.4-2"]
}
Rules:
- Map each KP to every syllabus point it genuinely addresses.
- Any KP from this chapter that is NOT required by any syllabus point MUST be listed in `beyond_syllabus_kp_ids`.
- Only use `syllabus_code` values from the provided syllabus and `kp_id` values from the provided chapter KPs.
- Output ONLY valid JSON."""


def _mapping_path(ws_dir: Path) -> Path:
    return ws_dir / "parsed" / "mapping.json"


def load_mapping(ws_dir: Path) -> dict[str, Any]:
    path = _mapping_path(ws_dir)
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {
        "coarse_by_syllabus": {},  # syllabus_code -> list[{chapter_no, section_label, note}]
        "refined_by_chapter": {},  # chapter_no -> {alignments: [{syllabus_code, kp_id, title, pages, obsidian_link, note}], beyond_syllabus: [...]}
    }


def save_mapping(ws_dir: Path, data: dict[str, Any]) -> None:
    os.makedirs(ws_dir / "parsed", exist_ok=True)
    _mapping_path(ws_dir).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def render_mapping_outline_markdown(
    workspace: dict[str, Any],
    syllabus: dict[str, Any],
    mapping: dict[str, Any],
) -> tuple[str, dict[str, int]]:
    """Render the exact 5-section Knowledge Mapping Outline with Obsidian wikilinks."""
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    points = syllabus.get("points") or []
    coarse_by_syl: dict[str, list[dict[str, Any]]] = mapping.get("coarse_by_syllabus") or {}
    refined_by_ch: dict[str, dict[str, Any]] = mapping.get("refined_by_chapter") or {}
    refined_chapters = set(refined_by_ch.keys())

    # Index refined alignments by syllabus_code
    refined_by_syl: dict[str, list[dict[str, Any]]] = {}
    beyond_kps: list[dict[str, Any]] = []
    for ch_no, ch_data in sorted(refined_by_ch.items(), key=lambda kv: (int(kv[0]) if kv[0].isdigit() else 9999, kv[0])):
        for al in ch_data.get("alignments") or []:
            refined_by_syl.setdefault(str(al["syllabus_code"]), []).append(al)
        for bk in ch_data.get("beyond_syllabus") or []:
            beyond_kps.append(bk)

    doc_id = f"doc-map-{workspace['slug']}"
    lines: list[str] = [
        "---",
        "heron_managed: true",
        f'heron_doc_id: "{doc_id}"',
        'module: "syllabus_map"',
        f'subject: "{workspace["subject"]}"',
        f'syllabus_id: "{syllabus.get("syllabus_id", "")}"',
        f'book_code: "{workspace["slug"].upper()}"',
        f'updated_at: "{now}"',
        "---",
        "",
        f"# Knowledge Mapping Outline: {syllabus.get('syllabus_title', '')} × {workspace['title']}",
        "",
        f"> **Progress:** {len(refined_chapters)} chapter(s) refined with exact KP links; remaining chapters show coarse TOC matches.",
        "",
        "## Syllabus Knowledge Points & Textbook Mapping",
        "",
    ]

    covered_count = 0
    uncovered_points: list[dict[str, Any]] = []

    idx_counter = 1
    for pt in points:
        code = str(pt["code"])
        title = str(pt["title"])
        desc = str(pt.get("description") or "").strip()

        refined_hits = refined_by_syl.get(code) or []
        # Keep coarse matches ONLY for chapters not yet refined
        coarse_hits = [
            c for c in (coarse_by_syl.get(code) or []) if str(c.get("chapter_no")) not in refined_chapters
        ]

        if not refined_hits and not coarse_hits:
            uncovered_points.append(pt)
            continue

        covered_count += 1
        lines.append(f"### {idx_counter}. [{code}] {title}")
        if desc:
            lines.append(f"*{desc}*")
        lines.append("")

        sub_idx = 1
        for hit in refined_hits:
            link = hit.get("obsidian_link") or hit.get("title") or hit.get("kp_id")
            pg = hit.get("pages_str") or ""
            pg_part = f" ({pg})" if pg else ""
            note = f" — {hit['note']}" if hit.get("note") else ""
            lines.append(f"{sub_idx}. {link}{pg_part}{note}")
            sub_idx += 1

        for hit in coarse_hits:
            sec_label = hit.get("section_label") or f"Chapter {hit.get('chapter_no')}"
            note = f" — {hit['note']}" if hit.get("note") else ""
            lines.append(f"{sub_idx}. `[Coarse TOC]` Chapter {hit.get('chapter_no')} · {sec_label}{note}")
            sub_idx += 1

        lines.append("")
        idx_counter += 1

    # Section: Syllabus topics not covered in this textbook
    lines.append("## Syllabus Content Not Covered in This Textbook")
    lines.append("")
    if uncovered_points:
        for i, pt in enumerate(uncovered_points, start=1):
            desc = f" — {pt['description']}" if pt.get("description") else ""
            lines.append(f"{i}. **[{pt['code']}] {pt['title']}**{desc}")
    else:
        lines.append("*All syllabus points have at least one textbook match.*")
    lines.append("")

    # Section: Textbook KPs beyond syllabus
    lines.append("## Textbook Knowledge Points Beyond Syllabus")
    lines.append("")
    if beyond_kps:
        for i, bk in enumerate(beyond_kps, start=1):
            link = bk.get("obsidian_link") or bk.get("title") or bk.get("kp_id")
            pg = f" ({bk['pages_str']})" if bk.get("pages_str") else ""
            lines.append(f"{i}. Chapter {bk.get('chapter_no', '?')}: {link}{pg}")
    else:
        lines.append("*No out-of-syllabus knowledge points recorded from refined chapters yet.*")
    lines.append("")

    stats = {
        "covered_points": covered_count,
        "uncovered_points": len(uncovered_points),
        "beyond_syllabus_kps": len(beyond_kps),
    }
    return "\n".join(lines).strip() + "\n", stats


def rebuild_manifest_and_publish(
    workspace: dict[str, Any],
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Build output/manifest.json from finalized artifacts and publish to Obsidian Vault if configured."""
    database = db or get_db()
    ws_dir = Path(workspace["workspace_path"])
    out_dir = ws_dir / "output"
    os.makedirs(out_dir, exist_ok=True)

    subject = workspace["subject"]
    book_code = workspace["slug"].upper()
    state = load_state(ws_dir, workspace["id"], workspace["slug"], workspace["title"], subject)
    syllabus = load_syllabus(ws_dir) or {}

    documents: list[dict[str, Any]] = []

    outline_file = out_dir / "Syllabus_Mapping_Outline.md"
    if outline_file.exists():
        documents.append(
            {
                "doc_id": f"doc-map-{workspace['slug']}",
                "doc_type": "syllabus_map",
                "source_rel_path": "Syllabus_Mapping_Outline.md",
                "vault_rel_path": f"{subject}/00_Syllabus_Maps/{book_code} - Syllabus Mapping Outline.md",
                "syllabus_refs": [pt["code"] for pt in syllabus.get("points") or []],
            }
        )

    for ch_no, ch_info in sorted(
        (state.get("chapters") or {}).items(),
        key=lambda kv: (int(kv[0]) if kv[0].isdigit() else 9999, kv[0]),
    ):
        if ch_info.get("status") != "done" or not ch_info.get("output_rel_path"):
            continue
        rel = ch_info["output_rel_path"]
        src_path = out_dir / rel
        if not src_path.exists():
            continue
        padded = ch_no.zfill(2) if ch_no.isdigit() else ch_no
        assets_dir = src_path.parent / "images"
        documents.append(
            {
                "doc_id": ch_info.get("doc_id") or f"doc-tb-{workspace['slug']}-ch{padded}",
                "doc_type": "textbook_chapter",
                "chapter_no": ch_no,
                "source_rel_path": rel,
                "vault_rel_path": f"{subject}/10_Textbooks/{book_code}/Chapter {padded}/{src_path.name}",
                "assets_rel_dir": f"{Path(rel).parent.as_posix()}/images" if assets_dir.is_dir() else None,
                "syllabus_refs": [],
            }
        )

    manifest = {
        "schema": 1,
        "workspace_id": workspace["id"],
        "module_type": "textbook",
        "slug": workspace["slug"],
        "title": workspace["title"],
        "subject": subject,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "documents": documents,
    }
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    pub_result = publish_workspace_output(out_dir, db=database)
    return {"manifest": manifest, "publish": pub_result}


async def generate_coarse_mapping(
    workspace: dict[str, Any],
    profile_id: str,
    llm_client: LLMClient | None = None,
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Stage 1: Map Syllabus Points against Textbook TOC immediately after digitization."""
    database = db or get_db()
    client = llm_client or LLMClient(db=database)
    ws_dir = Path(workspace["workspace_path"])

    syllabus = load_syllabus(ws_dir)
    toc = load_toc(ws_dir)
    if not syllabus or not syllabus.get("points"):
        raise ValueError("Syllabus points not parsed yet.")
    if not toc:
        raise ValueError("Textbook TOC not sliced yet.")

    syl_digest = [
        {"code": p["code"], "title": p["title"], "description": p.get("description", "")}
        for p in syllabus["points"]
    ]
    toc_digest = [
        {
            "chapter_no": c["chapter_no"],
            "title": c["title"],
            "pages": f"{c['start_page']}-{c['end_page']}",
            "sections": c.get("sections", []),
        }
        for c in toc
    ]
    user_prompt = (
        f"Syllabus Points:\n{json.dumps(syl_digest, ensure_ascii=False, indent=2)}\n\n"
        f"Textbook Table of Contents:\n{json.dumps(toc_digest, ensure_ascii=False, indent=2)}"
    )
    data = await client.chat_json(
        profile_id=profile_id,
        system_prompt=COARSE_MAPPING_PROMPT,
        user_prompt=user_prompt,
        temperature=0.1,
        label="Coarse Mapping",
        module_type="textbook",
        workspace_id=workspace["id"],
    )

    mapping = load_mapping(ws_dir)
    coarse_by_syl: dict[str, list[dict[str, Any]]] = {}
    for m in (data.get("matches") if isinstance(data, dict) else []) or []:
        if not isinstance(m, dict) or not m.get("syllabus_code"):
            continue
        code = str(m["syllabus_code"]).strip()
        coarse_by_syl.setdefault(code, []).append(
            {
                "chapter_no": str(m.get("chapter_no") or "").strip(),
                "section_label": str(m.get("section_label") or "").strip(),
                "note": str(m.get("note") or "").strip(),
            }
        )
    mapping["coarse_by_syllabus"] = coarse_by_syl
    save_mapping(ws_dir, mapping)

    return _finalize_mapping_outputs(workspace, syllabus, mapping, mode="coarse", db=database)


async def update_mapping_for_chapter(
    workspace: dict[str, Any],
    chapter_no: str,
    profile_id: str,
    llm_client: LLMClient | None = None,
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Stage 2: Incrementally align one refined chapter's KPs to Syllabus Points and refresh Outline."""
    database = db or get_db()
    client = llm_client or LLMClient(db=database)
    ws_dir = Path(workspace["workspace_path"])

    syllabus = load_syllabus(ws_dir)
    if not syllabus or not syllabus.get("points"):
        return {"skipped": True, "reason": "Syllabus not parsed yet."}

    padded = chapter_no.zfill(2) if chapter_no.isdigit() else chapter_no
    kp_path = ws_dir / "parsed" / "kp" / f"ch{padded}.json"
    if not kp_path.exists():
        raise FileNotFoundError(f"Refined KP JSON not found for chapter {chapter_no}: {kp_path}")

    kp_payload = json.loads(kp_path.read_text(encoding="utf-8"))
    kps = kp_payload.get("knowledge_points") or []

    state = load_state(ws_dir, workspace["id"], workspace["slug"], workspace["title"], workspace["subject"])
    out_rel = (state.get("chapters", {}).get(chapter_no) or {}).get("output_rel_path", "")
    stem = Path(out_rel).stem if out_rel else f"Chapter{padded}_Refinement"

    kp_lookup: dict[str, dict[str, Any]] = {}
    kp_digest = []
    for kp in kps:
        pages = kp.get("pages") or []
        pages_str = f"p. {pages[0]}" if len(pages) == 1 else (f"pp. {pages[0]}–{pages[-1]}" if pages else "")
        entry = {
            "kp_id": kp["id"],
            "chapter_no": chapter_no,
            "title": kp["title"],
            "pages_str": pages_str,
            "obsidian_link": f"[[{stem}#{kp['title']}|{kp['title']}]]",
        }
        kp_lookup[kp["id"]] = entry
        kp_digest.append(
            {
                "kp_id": kp["id"],
                "title": kp["title"],
                "section": kp.get("section", ""),
                "core_statement": str(kp.get("core_statement") or "")[:300],
            }
        )

    syl_digest = [
        {"code": p["code"], "title": p["title"], "description": p.get("description", "")}
        for p in syllabus["points"]
    ]
    user_prompt = (
        f"Syllabus Points:\n{json.dumps(syl_digest, ensure_ascii=False, indent=2)}\n\n"
        f"Chapter {chapter_no} Knowledge Points:\n{json.dumps(kp_digest, ensure_ascii=False, indent=2)}"
    )
    data = await client.chat_json(
        profile_id=profile_id,
        system_prompt=CHAPTER_KP_MAPPING_PROMPT,
        user_prompt=user_prompt,
        temperature=0.1,
        label=f"Map Ch.{chapter_no}",
        module_type="textbook",
        workspace_id=workspace["id"],
    )

    alignments = []
    aligned_kp_ids: set[str] = set()
    for al in (data.get("alignments") if isinstance(data, dict) else []) or []:
        if not isinstance(al, dict):
            continue
        kid = str(al.get("kp_id") or "").strip()
        code = str(al.get("syllabus_code") or "").strip()
        if kid in kp_lookup and code:
            aligned_kp_ids.add(kid)
            alignments.append(
                {
                    **kp_lookup[kid],
                    "syllabus_code": code,
                    "note": str(al.get("note") or "").strip(),
                }
            )

    explicit_beyond = {str(x).strip() for x in (data.get("beyond_syllabus_kp_ids") or [])}
    beyond_ids = explicit_beyond | (set(kp_lookup.keys()) - aligned_kp_ids)
    beyond_list = [kp_lookup[kid] for kid in kp_lookup if kid in beyond_ids]

    mapping = load_mapping(ws_dir)
    mapping.setdefault("refined_by_chapter", {})[chapter_no] = {
        "alignments": alignments,
        "beyond_syllabus": beyond_list,
    }
    save_mapping(ws_dir, mapping)

    return _finalize_mapping_outputs(workspace, syllabus, mapping, mode="progressive", db=database)


def _finalize_mapping_outputs(
    workspace: dict[str, Any],
    syllabus: dict[str, Any],
    mapping: dict[str, Any],
    mode: str,
    db: HeronDB,
) -> dict[str, Any]:
    ws_dir = Path(workspace["workspace_path"])
    outline_md, stats = render_mapping_outline_markdown(workspace, syllabus, mapping)
    out_dir = ws_dir / "output"
    os.makedirs(out_dir, exist_ok=True)
    (out_dir / "Syllabus_Mapping_Outline.md").write_text(outline_md, encoding="utf-8")

    # Sync links into SQLite syllabus_kp_links
    db_links: list[dict[str, Any]] = []
    refined_chapters = set((mapping.get("refined_by_chapter") or {}).keys())
    for code, items in (mapping.get("coarse_by_syllabus") or {}).items():
        for it in items:
            if str(it.get("chapter_no")) not in refined_chapters:
                db_links.append(
                    {
                        "syllabus_point_id": f"sp-{workspace['id']}-{code}",
                        "kp_id": "",
                        "chapter_no": it.get("chapter_no", ""),
                        "match_level": "coarse_toc",
                        "note": it.get("note", ""),
                    }
                )
    for ch_no, ch_data in (mapping.get("refined_by_chapter") or {}).items():
        for al in ch_data.get("alignments") or []:
            db_links.append(
                {
                    "syllabus_point_id": f"sp-{workspace['id']}-{al['syllabus_code']}",
                    "kp_id": al["kp_id"],
                    "chapter_no": ch_no,
                    "match_level": "refined_kp",
                    "note": al.get("note", ""),
                }
            )
    db.replace_syllabus_links(workspace["id"], db_links)

    state = load_state(ws_dir, workspace["id"], workspace["slug"], workspace["title"], workspace["subject"])
    state["mapping"] = {
        "status": mode,
        **stats,
        "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    save_state(ws_dir, state)

    pub = rebuild_manifest_and_publish(workspace, db=db)
    return {"stats": stats, "outline_md": outline_md, "publish": pub["publish"]}
