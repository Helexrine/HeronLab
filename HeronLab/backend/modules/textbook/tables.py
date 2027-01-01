"""The table of the textbook module."""
from __future__ import annotations

from backend.core.module_registry import ModuleTables

CREATE = """
CREATE TABLE IF NOT EXISTS knowledge_points (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    chapter_no TEXT NOT NULL,
    title TEXT NOT NULL,
    pages_json TEXT NOT NULL DEFAULT '[]',
    block_ids_json TEXT NOT NULL DEFAULT '[]',
    obsidian_link TEXT NOT NULL DEFAULT '',
    is_beyond_syllabus INTEGER NOT NULL DEFAULT 0,
    summary_en TEXT NOT NULL DEFAULT ''
);
"""

TABLES = ModuleTables(create=CREATE, per_workspace=("knowledge_points",))
