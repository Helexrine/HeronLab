"""Tests for Two-stage Progressive Syllabus Mapping and safe Obsidian Vault publishing."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from backend.core.db import HeronDB
from backend.modules.textbook.mapper import (
    rebuild_manifest_and_publish,
    render_mapping_outline_markdown,
)


def _fresh_dir(name: str) -> Path:
    root = Path(__file__).resolve().parent / ".test_tmp" / name
    if root.exists():
        shutil.rmtree(root)
    os.makedirs(root, exist_ok=True)
    return root


def test_progressive_mapping_outline_and_safe_obsidian_publish() -> None:
    tmp = _fresh_dir("mapping_vault")
    db = HeronDB(db_path=tmp / "heron.db")
    vault_dir = tmp / "ObsidianVault"
    os.makedirs(vault_dir, exist_ok=True)
    db.set_global_setting("data_root", str(tmp / "heron_data"))
    db.set_global_setting("obsidian_vault_path", str(vault_dir))

    ws_dir = tmp / "heron_data" / "workspaces" / "textbook" / "al-math-p2"
    os.makedirs(ws_dir / "output", exist_ok=True)
    ws = db.create_workspace(
        module_type="textbook",
        slug="al-math-p2",
        title="Pure Mathematics Year 2",
        subject="AL-Mathematics",
        workspace_path=ws_dir,
        output_path=ws_dir / "output",
    )

    syllabus = {
        "syllabus_id": "syl-9ma0",
        "syllabus_title": "Edexcel 9MA0 Pure Math",
        "points": [
            {"code": "5.1", "title": "Radian measure", "description": "Use radians for arcs and sectors."},
            {"code": "6.1", "title": "Secant and cosecant", "description": "Reciprocal trig functions."},
            {"code": "9.9", "title": "Hyperbolic functions", "description": "Not in standard P2 book."},
        ],
    }

    # Stage 1: Coarse TOC matches for ch5 and ch6; 9.9 uncovered
    mapping = {
        "coarse_by_syllabus": {
            "5.1": [{"chapter_no": "5", "section_label": "§5.1 Radians (pp. 114-120)", "note": "Intro"}],
            "6.1": [{"chapter_no": "6", "section_label": "§6.1 Sec/Cosec (pp. 142-148)", "note": "Core"}],
        },
        "refined_by_chapter": {},
    }
    md_stage1, stats1 = render_mapping_outline_markdown(ws, syllabus, mapping)
    assert stats1["covered_points"] == 2
    assert stats1["uncovered_points"] == 1
    assert "`[Coarse TOC]` Chapter 5" in md_stage1
    assert "**[9.9] Hyperbolic functions**" in md_stage1

    # Stage 2: Chapter 5 refined -> upgrades 5.1 to exact wikilink, keeps 6.1 coarse, adds beyond-syllabus KP
    mapping["refined_by_chapter"]["5"] = {
        "alignments": [
            {
                "syllabus_code": "5.1",
                "kp_id": "KP-P2-5.1-1",
                "chapter_no": "5",
                "title": "Arc length & sector area",
                "pages_str": "pp. 118–120",
                "obsidian_link": "[[Chapter05_Radians_Refinement#Arc length & sector area|Arc length & sector area]]",
                "note": "Exact match",
            }
        ],
        "beyond_syllabus": [
            {
                "kp_id": "KP-P2-5.5-1",
                "chapter_no": "5",
                "title": "Small-angle Taylor series error bound",
                "pages_str": "p. 135",
                "obsidian_link": "[[Chapter05_Radians_Refinement#Small-angle Taylor series error bound|Small-angle Taylor series error bound]]",
            }
        ],
    }
    md_stage2, stats2 = render_mapping_outline_markdown(ws, syllabus, mapping)
    assert stats2["covered_points"] == 2
    assert stats2["uncovered_points"] == 1
    assert stats2["beyond_syllabus_kps"] == 1
    assert "`[Coarse TOC]` Chapter 5" not in md_stage2
    assert "[[Chapter05_Radians_Refinement#Arc length & sector area|Arc length & sector area]]" in md_stage2
    assert "`[Coarse TOC]` Chapter 6" in md_stage2
    assert "Small-angle Taylor series error bound" in md_stage2

    # Write outline into output/ and verify VaultPublisher sync + human-note protection
    (ws_dir / "output" / "Syllabus_Mapping_Outline.md").write_text(md_stage2, encoding="utf-8")

    # Pre-create a user handwritten note in Obsidian Vault to verify it is NEVER overwritten
    user_note = vault_dir / "AL-Mathematics" / "20_Media_Notes" / "My_Video_Note.md"
    os.makedirs(user_note.parent, exist_ok=True)
    user_note.write_text("# My Handwritten Video Note\nLinked to [[5.1]]", encoding="utf-8")

    pub = rebuild_manifest_and_publish(ws, db=db)
    assert pub["publish"]["published"] is True
    assert pub["publish"]["synced_count"] == 1

    published_map = vault_dir / "AL-Mathematics" / "00_Syllabus_Maps" / "AL-MATH-P2 - Syllabus Mapping Outline.md"
    assert published_map.exists()
    assert "heron_managed: true" in published_map.read_text(encoding="utf-8")
    assert user_note.read_text(encoding="utf-8") == "# My Handwritten Video Note\nLinked to [[5.1]]"
