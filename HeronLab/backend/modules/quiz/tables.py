"""The tables of the quiz module."""
from __future__ import annotations

from backend.core.module_registry import ModuleTables

CREATE = """
CREATE TABLE IF NOT EXISTS quiz_decks (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    question_type TEXT NOT NULL DEFAULT 'text_recall',
    source_type TEXT NOT NULL DEFAULT 'manual',
    source_ref TEXT NOT NULL DEFAULT '',
    version INTEGER NOT NULL DEFAULT 1,
    workspace_path TEXT NOT NULL,
    tags_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'active',
    meta_json TEXT NOT NULL DEFAULT '{}',
    folder_id TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quiz_items (
    id TEXT PRIMARY KEY,
    deck_id TEXT NOT NULL,
    section_title TEXT NOT NULL DEFAULT '',
    section_order INTEGER NOT NULL DEFAULT 0,
    item_order INTEGER NOT NULL DEFAULT 0,
    prompt TEXT NOT NULL,
    answer_canonical TEXT NOT NULL,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    payload_json TEXT NOT NULL DEFAULT '{}',
    asset_ref TEXT NOT NULL DEFAULT '',
    card_id TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_quiz_items_deck_order
    ON quiz_items(deck_id, section_order, item_order);

CREATE TABLE IF NOT EXISTS quiz_cards (
    id TEXT PRIMARY KEY,
    card_type TEXT NOT NULL DEFAULT 'generic',
    canonical_name TEXT NOT NULL,
    disambiguation_hint TEXT NOT NULL DEFAULT '',
    structured_json TEXT NOT NULL DEFAULT '{}',
    body_md TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quiz_card_aliases (
    alias_norm TEXT NOT NULL,
    card_id TEXT NOT NULL,
    alias_raw TEXT NOT NULL,
    card_type TEXT NOT NULL DEFAULT 'generic',
    priority INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    PRIMARY KEY (alias_norm, card_id)
);

CREATE INDEX IF NOT EXISTS idx_quiz_card_aliases_norm
    ON quiz_card_aliases(alias_norm);

CREATE TABLE IF NOT EXISTS quiz_attempts (
    id TEXT PRIMARY KEY,
    deck_id TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'quiz',
    score REAL NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    duration_sec REAL NOT NULL DEFAULT 0,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_quiz_attempts_deck_created
    ON quiz_attempts(deck_id, created_at);

CREATE TABLE IF NOT EXISTS quiz_flash_state (
    id TEXT PRIMARY KEY,
    deck_id TEXT NOT NULL,
    last_result TEXT NOT NULL DEFAULT '',
    seen_count INTEGER NOT NULL DEFAULT 0,
    last_reviewed_at TEXT NOT NULL DEFAULT '',
    flagged INTEGER NOT NULL DEFAULT 0,
    flag_reasons_json TEXT NOT NULL DEFAULT '[]',
    flag_note TEXT NOT NULL DEFAULT '',
    flagged_at TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_quiz_flash_state_deck
    ON quiz_flash_state(deck_id);

-- No longer used since ADR-013; kept because older databases have it
CREATE TABLE IF NOT EXISTS review_cards (
    id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL UNIQUE,
    deck_id TEXT NOT NULL,
    algorithm TEXT NOT NULL DEFAULT 'fsrs5',
    state TEXT NOT NULL DEFAULT 'new',
    status TEXT NOT NULL DEFAULT 'active',
    stability REAL NOT NULL DEFAULT 0,
    difficulty REAL NOT NULL DEFAULT 0,
    reps INTEGER NOT NULL DEFAULT 0,
    lapses INTEGER NOT NULL DEFAULT 0,
    last_review_at TEXT NOT NULL DEFAULT '',
    due_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_review_cards_deck_due
    ON review_cards(deck_id, status, due_at);

CREATE TABLE IF NOT EXISTS quiz_drafts (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL,
    title TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS quiz_import_audits (
    id TEXT PRIMARY KEY,
    channel TEXT NOT NULL,
    tool_name TEXT NOT NULL DEFAULT '',
    source_ref TEXT NOT NULL DEFAULT '',
    conflict_policy TEXT NOT NULL DEFAULT '',
    deck_id TEXT NOT NULL DEFAULT '',
    result TEXT NOT NULL,
    summary_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
"""

TABLES = ModuleTables(create=CREATE, folder_items="quiz_decks")
