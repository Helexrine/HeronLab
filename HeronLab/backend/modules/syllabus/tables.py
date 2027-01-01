"""The tables of the syllabus module, and how older databases are brought up to date."""
from __future__ import annotations

import sqlite3

from backend.core.db_parts.schema import add_missing_columns
from backend.core.module_registry import ModuleTables

CREATE = """
CREATE TABLE IF NOT EXISTS syllabi (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    subject TEXT NOT NULL,
    source_file TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    point_count INTEGER NOT NULL DEFAULT 0,
    folder_id TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    exam_board TEXT NOT NULL DEFAULT '',
    spec_code TEXT NOT NULL DEFAULT '',
    spec_version TEXT NOT NULL DEFAULT '',
    route_rules_json TEXT NOT NULL DEFAULT '{}',
    schema_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS syllabus_parts (
    id TEXT PRIMARY KEY,
    syllabus_id TEXT NOT NULL,
    part_code TEXT NOT NULL,
    title TEXT NOT NULL,
    paper_codes_json TEXT NOT NULL DEFAULT '[]',
    requirement TEXT NOT NULL DEFAULT 'compulsory',
    option_group TEXT NOT NULL DEFAULT '',
    requires_part_ids_json TEXT NOT NULL DEFAULT '[]',
    page_ranges_json TEXT NOT NULL DEFAULT '[]',
    extract_status TEXT NOT NULL DEFAULT 'pending',
    extract_warnings_json TEXT NOT NULL DEFAULT '[]',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(syllabus_id, part_code)
);

CREATE TABLE IF NOT EXISTS syllabus_library_points (
    point_id TEXT PRIMARY KEY,
    syllabus_id TEXT NOT NULL,
    part_id TEXT NOT NULL,
    topic_code TEXT NOT NULL DEFAULT '',
    topic_title TEXT NOT NULL DEFAULT '',
    code TEXT NOT NULL,
    parent_code TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    guidance TEXT NOT NULL DEFAULT '',
    pdf_pages_json TEXT NOT NULL DEFAULT '[]',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(part_id, code)
);

CREATE INDEX IF NOT EXISTS idx_slp_syllabus_part ON syllabus_library_points(syllabus_id, part_id);

CREATE TABLE IF NOT EXISTS syllabus_routes (
    id TEXT PRIMARY KEY,
    syllabus_id TEXT NOT NULL,
    name TEXT NOT NULL,
    part_ids_json TEXT NOT NULL DEFAULT '[]',
    is_active INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS syllabus_points (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    syllabus_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    code TEXT NOT NULL,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    parent_code TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS syllabus_kp_links (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    syllabus_point_id TEXT NOT NULL,
    kp_id TEXT NOT NULL DEFAULT '',
    chapter_no TEXT NOT NULL DEFAULT '',
    match_level TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);

-- What one syllabus keeps about reviewing its mappings, which are rows of knowledge_mappings
CREATE TABLE IF NOT EXISTS syllabus_mapping_runs (
    id TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""


def upgrade(conn: sqlite3.Connection) -> None:
    add_missing_columns(conn, "syllabi", (
        ("folder_id", "TEXT NOT NULL DEFAULT ''"),
        ("sort_order", "INTEGER NOT NULL DEFAULT 0"),
        ("exam_board", "TEXT NOT NULL DEFAULT ''"),
        ("spec_code", "TEXT NOT NULL DEFAULT ''"),
        ("spec_version", "TEXT NOT NULL DEFAULT ''"),
        ("route_rules_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("schema_version", "INTEGER NOT NULL DEFAULT 1"),
    ))


TABLES = ModuleTables(
    create=CREATE,
    upgrade=upgrade,
    folder_items="syllabi",
    per_workspace=("syllabus_points", "syllabus_kp_links"),
)
