"""The framework's own tables; each module declares its tables itself (``ModuleTables``)."""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def add_missing_columns(
    conn: sqlite3.Connection, table: str, columns: tuple[tuple[str, str], ...]
) -> list[str]:
    """Add the columns, given as (name, definition), that an older table lacks; returns their names."""

    def present() -> set[str]:
        return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}

    added = []
    before = present()
    for name, definition in columns:
        if name in before:
            continue
        try:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
        except sqlite3.OperationalError:
            # Another process that opened the database at the same time may have added it first.
            if name not in present():
                raise
        else:
            added.append(name)
    return added


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS global_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS llm_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    base_url TEXT NOT NULL,
    api_key TEXT NOT NULL,
    model TEXT NOT NULL,
    max_concurrency INTEGER NOT NULL DEFAULT 4,
    agent_max_steps INTEGER DEFAULT NULL,
    reasoning_effort TEXT NOT NULL DEFAULT '',
    supports_vision INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS ocr_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider_type TEXT NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- What each module last ran with, also while it is not installed (ADR-009)
CREATE TABLE IF NOT EXISTS module_data (
    module_id TEXT PRIMARY KEY,
    data_version INTEGER NOT NULL,
    data_root TEXT NOT NULL -- the stored paths of the module lie below it
);

CREATE TABLE IF NOT EXISTS tool_settings (
    module_id TEXT PRIMARY KEY,
    settings_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS workspaces (
    id TEXT PRIMARY KEY,
    module_type TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    subject TEXT NOT NULL,
    workspace_path TEXT NOT NULL,
    output_path TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'created',
    meta_json TEXT NOT NULL DEFAULT '{}',
    folder_id TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Shared cross-module mapping layer (ADR-007): authoritative source for material -> target mappings
CREATE TABLE IF NOT EXISTS knowledge_mappings (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL,
    source_workspace_id TEXT NOT NULL,
    source_id TEXT NOT NULL,
    source_version TEXT NOT NULL DEFAULT '',
    source_chapter_no TEXT NOT NULL DEFAULT '',
    target_type TEXT NOT NULL,
    target_scope_id TEXT NOT NULL DEFAULT '',
    target_id TEXT NOT NULL,
    match_level TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'primary',
    status TEXT NOT NULL DEFAULT 'suggested',
    evidence_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(source_type, source_id, target_type, target_id)
);

CREATE INDEX IF NOT EXISTS idx_km_target ON knowledge_mappings(target_type, target_scope_id, target_id);
CREATE INDEX IF NOT EXISTS idx_km_source ON knowledge_mappings(source_type, source_workspace_id, source_chapter_no);
CREATE INDEX IF NOT EXISTS idx_km_status ON knowledge_mappings(status);

-- Reserved & active tracking for Obsidian Vault Publisher + Round 2 Knowledge Hub & Inbox
CREATE TABLE IF NOT EXISTS vault_documents (
    doc_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL DEFAULT '',
    module_type TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    vault_rel_path TEXT NOT NULL UNIQUE,
    managed_by_heron INTEGER NOT NULL DEFAULT 1,
    content_hash TEXT NOT NULL DEFAULT '',
    linked_syllabus_ids_json TEXT NOT NULL DEFAULT '[]',
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS folders (
    id TEXT PRIMARY KEY,
    module_type TEXT NOT NULL,
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    collapsed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_sessions (
    id TEXT PRIMARY KEY,
    module_type TEXT NOT NULL,
    workspace_id TEXT NOT NULL,
    title TEXT NOT NULL,
    model_profile_id TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'chat',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    role TEXT NOT NULL,
    content TEXT NOT NULL DEFAULT '',
    reasoning TEXT NOT NULL DEFAULT '',
    tool_calls_json TEXT NOT NULL DEFAULT '[]',
    tool_call_id TEXT NOT NULL DEFAULT '',
    tool_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'done',
    error TEXT NOT NULL DEFAULT '',
    usage_json TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- Spaced repetition shared by modules (ADR-013)
CREATE TABLE IF NOT EXISTS review_schedule (
    module_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'new',
    status TEXT NOT NULL DEFAULT 'active', -- active | paused
    stability REAL NOT NULL DEFAULT 0,
    difficulty REAL NOT NULL DEFAULT 0,
    reps INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    last_review_at TEXT NOT NULL DEFAULT '',
    due_at TEXT NOT NULL DEFAULT '', -- empty until the first rating
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (module_id, item_id)
);

-- One row per rating: today's counts, and undoing the last one
CREATE TABLE IF NOT EXISTS review_log (
    id INTEGER PRIMARY KEY,
    module_id TEXT NOT NULL,
    item_id TEXT NOT NULL,
    rating INTEGER NOT NULL,
    was_new INTEGER NOT NULL DEFAULT 0,
    reviewed_at TEXT NOT NULL,
    previous_json TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_review_log_time ON review_log(reviewed_at);
"""
