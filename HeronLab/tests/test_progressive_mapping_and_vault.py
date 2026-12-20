"""Tests for Textbook chapter manifest builder and safe Obsidian Vault publishing (ADR-002)."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from backend.core.db import HeronDB
from backend.modules.textbook.mapper import rebuild_manifest_and_publish
from backend.modules.textbook.state import load_state, save_state


def _fresh_dir(name: str) -> Path:
    root = Path(__file__).resolve().parent / ".test_tmp" / name
    if root.exists():
        shutil.rmtree(root)
    os.makedirs(root, exist_ok=True)
    return root


def test_textbook_chapter_manifest_and_safe_obsidian_publish() -> None:
    tmp = _fresh_dir("mapping_vault")
    db = HeronDB(db_path=tmp / "heron.db")
    vault_dir = tmp / "ObsidianVault"
    os.makedirs(vault_dir, exist_ok=True)
    db.set_global_setting("data_root", str(tmp / "heron_data"))
    db.set_global_setting("obsidian_vault_path", str(vault_dir))

    ws_dir = tmp / "heron_data" / "workspaces" / "textbook" / "al-math-p2"
    ch_dir = ws_dir / "output" / "chapters" / "ch05"
    os.makedirs(ch_dir, exist_ok=True)
    ws = db.create_workspace(
        module_type="textbook",
        slug="al-math-p2",
        title="Pure Mathematics Year 2",
        subject="AL-Mathematics",
        workspace_path=ws_dir,
        output_path=ws_dir / "output",
    )

    ch_md = (
        "---\n"
        "heron_managed: true\n"
        'heron_doc_id: "doc-tb-al-math-p2-ch05"\n'
        'module: "textbook"\n'
        "---\n\n"
        "# Chapter 5: Radians\n\n"
        "## Arc length & sector area\n"
    )
    (ch_dir / "Chapter05_Radians_Refinement.md").write_text(ch_md, encoding="utf-8")

    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    state["chapters"]["5"] = {
        "status": "done",
        "version": 1,
        "kp_count": 1,
        "output_rel_path": "chapters/ch05/Chapter05_Radians_Refinement.md",
        "doc_id": "doc-tb-al-math-p2-ch05",
    }
    save_state(ws_dir, state)

    # Pre-create a user handwritten note in Obsidian Vault to verify it is NEVER overwritten
    user_note = vault_dir / "AL-Mathematics" / "20_Media_Notes" / "My_Video_Note.md"
    os.makedirs(user_note.parent, exist_ok=True)
    user_note.write_text("# My Handwritten Video Note\nLinked to [[5.1]]", encoding="utf-8")

    pub = rebuild_manifest_and_publish(ws, db=db)
    assert pub["publish"]["published"] is True
    assert pub["publish"]["synced_count"] == 1
    assert len(pub["manifest"]["documents"]) == 1
    assert pub["manifest"]["documents"][0]["doc_type"] == "textbook_chapter"

    published_ch = (
        vault_dir
        / "AL-Mathematics"
        / "10_Textbooks"
        / "AL-MATH-P2"
        / "Chapter 05"
        / "Chapter05_Radians_Refinement.md"
    )
    assert published_ch.exists()
    assert "heron_managed: true" in published_ch.read_text(encoding="utf-8")
    assert user_note.read_text(encoding="utf-8") == "# My Handwritten Video Note\nLinked to [[5.1]]"
