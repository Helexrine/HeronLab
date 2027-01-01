"""The tables of the knowledge graph, and how older databases are brought up to date."""
from __future__ import annotations

import sqlite3

from backend.core.db_parts.schema import add_missing_columns
from backend.core.module_registry import ModuleTables

CREATE = """
-- One pass of mapping textbook items onto knowledge cards, with what the user has decided
CREATE TABLE IF NOT EXISTS kg_runs (
    id TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Workspaces of the knowledge graph
CREATE TABLE IF NOT EXISTS kg_workspaces (
    id TEXT PRIMARY KEY,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    folder_id TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kg_workspace_cards (
    card_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_kg_workspace_cards_ws ON kg_workspace_cards(workspace_id);

-- Knowledge graph (ADR-011): standalone cards; a branch is an ordered list of cards
CREATE TABLE IF NOT EXISTS kg_cards (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    body_md TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- Every name a card answers to, its title included, in normalized form
CREATE TABLE IF NOT EXISTS kg_card_names (
    name_norm TEXT PRIMARY KEY,
    card_id TEXT NOT NULL,
    name TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_kcn_card ON kg_card_names(card_id);

CREATE TABLE IF NOT EXISTS kg_branches (
    id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL,
    title TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'child', -- child: cards one level below; related: no level
    UNIQUE(card_id, title)
);

CREATE TABLE IF NOT EXISTS kg_branch_items (
    branch_id TEXT NOT NULL,
    card_id TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (branch_id, card_id)
);

CREATE INDEX IF NOT EXISTS idx_kbi_card ON kg_branch_items(card_id);

-- Nodes the user dragged, on the map of one card; an offset from the node they hang on
CREATE TABLE IF NOT EXISTS kg_positions (
    center_id TEXT NOT NULL,
    node_key TEXT NOT NULL,
    dx REAL NOT NULL,
    dy REAL NOT NULL,
    side TEXT NOT NULL, -- right, left, down or up of that node
    PRIMARY KEY (center_id, node_key)
);

-- Texts a card has had, oldest first by rowid, each with the items it was written from
CREATE TABLE IF NOT EXISTS kg_card_versions (
    id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL,
    body_md TEXT NOT NULL,
    kind TEXT NOT NULL, -- written, edited (kept before a change), restored or merged
    sources_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_kcv_card ON kg_card_versions(card_id);

-- Items the user or the rule found to repeat each other, kept from passes that were forgotten
CREATE TABLE IF NOT EXISTS kg_repeats (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL, -- same or differs
    status TEXT NOT NULL, -- approved or rejected
    items_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""


def upgrade(conn: sqlite3.Connection) -> None:
    if add_missing_columns(conn, "kg_branches", (("kind", "TEXT NOT NULL DEFAULT 'child'"),)):
        # Only the sample data could create branches before this column existed.
        conn.execute("UPDATE kg_branches SET kind = 'related' WHERE title IN ('依赖', '联系', '相关')")


TABLES = ModuleTables(create=CREATE, upgrade=upgrade)
