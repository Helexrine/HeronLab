"""The tables of the question bank, and how older databases are brought up to date."""
from __future__ import annotations

import sqlite3

from backend.core.db_parts.schema import add_missing_columns
from backend.core.module_registry import ModuleTables

CREATE = """
-- No longer used; kept because older databases have it
CREATE TABLE IF NOT EXISTS question_items (
    id TEXT PRIMARY KEY,
    subject TEXT NOT NULL,
    source_paper TEXT NOT NULL,
    year TEXT NOT NULL DEFAULT '',
    md_path TEXT NOT NULL,
    mark_scheme_md TEXT NOT NULL DEFAULT '',
    syllabus_point_ids_json TEXT NOT NULL DEFAULT '[]',
    kp_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

-- What question sets belong to: one subject of an exam board, a workbook, a topic.
CREATE TABLE IF NOT EXISTS question_collections (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    board TEXT NOT NULL DEFAULT '',
    kind TEXT NOT NULL DEFAULT 'other',
    folder_id TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT ''
);

-- One paper or chapter. spec is the id of its collection; series is empty for anything but exam papers.
-- title is empty when series and paper_code name the paper; source_type is empty in rows older than it.
CREATE TABLE IF NOT EXISTS question_papers (
    id TEXT PRIMARY KEY,
    spec TEXT NOT NULL,
    series TEXT NOT NULL,
    paper_code TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    source_type TEXT NOT NULL DEFAULT '',
    dir TEXT NOT NULL,
    qp_url TEXT NOT NULL DEFAULT '',
    ms_url TEXT NOT NULL DEFAULT '',
    total_marks INTEGER NOT NULL DEFAULT 0,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(spec, series, paper_code)
);

-- text_check_json: doubts found by checking a text, and the user's decisions, per side of the question.
-- Keep comments off the line before a table's last column: some SQLite versions cannot drop it then.
-- number orders the questions; label is the printed number where that is something else, such as 12.3.
-- marks is 0 where the source gives none, also in question_parts.
CREATE TABLE IF NOT EXISTS question_groups (
    id TEXT PRIMARY KEY,
    paper_id TEXT NOT NULL,
    number INTEGER NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    marks INTEGER NOT NULL,
    stem TEXT NOT NULL DEFAULT '',
    markdown TEXT NOT NULL DEFAULT '',
    ms_text TEXT NOT NULL DEFAULT '',
    ms_markdown TEXT NOT NULL DEFAULT '',
    -- What the OCR engine returned; proofreading changes only markdown / ms_markdown.
    ocr_markdown TEXT NOT NULL DEFAULT '',
    ocr_ms_markdown TEXT NOT NULL DEFAULT '',
    image TEXT NOT NULL DEFAULT '',
    ms_images_json TEXT NOT NULL DEFAULT '[]',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    reviewed INTEGER NOT NULL DEFAULT 0,
    text_check_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_question_groups_paper ON question_groups(paper_id, number);

CREATE TABLE IF NOT EXISTS question_parts (
    id TEXT PRIMARY KEY,
    group_id TEXT NOT NULL,
    ord INTEGER NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL DEFAULT '',
    marks INTEGER NOT NULL DEFAULT 0,
    top REAL NOT NULL DEFAULT 0,
    bottom REAL NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_question_parts_group ON question_parts(group_id, ord);

CREATE VIRTUAL TABLE IF NOT EXISTS question_search USING fts5(part_id UNINDEXED, group_id UNINDEXED, content);
"""


def upgrade(conn: sqlite3.Connection) -> None:
    add_missing_columns(conn, "question_groups", (
        ("text_check_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("label", "TEXT NOT NULL DEFAULT ''"),
    ))
    add_missing_columns(conn, "question_papers", (
        ("title", "TEXT NOT NULL DEFAULT ''"),
        ("source_type", "TEXT NOT NULL DEFAULT ''"),
    ))
    add_missing_columns(conn, "question_collections", (
        ("folder_id", "TEXT NOT NULL DEFAULT ''"),
        ("sort_order", "INTEGER NOT NULL DEFAULT 0"),
        ("updated_at", "TEXT NOT NULL DEFAULT ''"),
    ))


TABLES = ModuleTables(create=CREATE, upgrade=upgrade, folder_items="question_collections")
