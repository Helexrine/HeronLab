"""Textbook output/manifest.json builder and Obsidian Vault publisher (ADR-002)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from backend.core.db import HeronDB, get_db
from backend.core.vault_publisher import publish_workspace_output
from backend.modules.textbook.state import load_state


def rebuild_manifest_and_publish(
    workspace: dict[str, Any],
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Build output/manifest.json from refined textbook chapters and publish to Obsidian Vault."""
    database = db or get_db()
    ws_dir = Path(workspace["workspace_path"])
    out_dir = ws_dir / "output"
    os.makedirs(out_dir, exist_ok=True)

    subject = workspace["subject"]
    book_code = workspace["slug"].upper()
    state = load_state(ws_dir, workspace["id"], workspace["slug"], workspace["title"], subject)

    documents: list[dict[str, Any]] = []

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
