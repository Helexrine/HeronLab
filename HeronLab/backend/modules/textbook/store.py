"""Writes the textbook module's own table."""
from __future__ import annotations

import json
from typing import Any

from backend.core.db import HeronDB


def replace_chapter_kps(
    db: HeronDB, workspace_id: str, chapter_no: str, kps: list[dict[str, Any]]
) -> None:
    with db.connect() as conn:
        conn.execute(
            "DELETE FROM knowledge_points WHERE workspace_id = ? AND chapter_no = ?",
            (workspace_id, str(chapter_no)),
        )
        for kp in kps:
            conn.execute(
                """
                INSERT INTO knowledge_points (id, workspace_id, chapter_no, title, pages_json, block_ids_json, obsidian_link, is_beyond_syllabus, summary_en)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    kp["id"],
                    workspace_id,
                    str(chapter_no),
                    kp["title"],
                    json.dumps(kp.get("pages", []), ensure_ascii=False),
                    json.dumps(kp.get("block_ids", []), ensure_ascii=False),
                    kp.get("obsidian_link", ""),
                    1 if kp.get("is_beyond_syllabus") else 0,
                    kp.get("summary_en", ""),
                ),
            )
