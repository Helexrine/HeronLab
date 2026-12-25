"""SQLite registry for Heron global settings, LLM profiles, workspaces, and cross-module knowledge entities."""
from __future__ import annotations

import json
import os
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import ensure_data_root_layout, get_bootstrap_data_root


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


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

CREATE TABLE IF NOT EXISTS syllabus_kp_links (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    syllabus_point_id TEXT NOT NULL,
    kp_id TEXT NOT NULL DEFAULT '',
    chapter_no TEXT NOT NULL DEFAULT '',
    match_level TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT ''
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

-- Reserved for Round 2: Past Paper Question Bank module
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

-- Past paper question bank (past_papers module)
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

-- Memory Quiz (M3 / ADR-008): 8 independent tables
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

-- Spaced repetition shared by modules (ADR-013); ``review_cards`` above is no longer used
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

-- One pass of mapping textbook items onto knowledge cards, with what the user has decided
CREATE TABLE IF NOT EXISTS kg_runs (
    id TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

-- What one syllabus keeps about reviewing its mappings, which are rows of knowledge_mappings
CREATE TABLE IF NOT EXISTS syllabus_mapping_runs (
    id TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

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


class HeronDB:
    """Thread-safe SQLite wrapper using short-lived connections."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._data_root = get_bootstrap_data_root()
        self.db_path = db_path or (self._data_root / "heron.db")
        os.makedirs(self.db_path.parent, exist_ok=True)
        self._init_schema()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            # Idempotent column migrations for existing databases
            for tbl in ("workspaces", "syllabi"):
                cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                if "folder_id" not in cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN folder_id TEXT NOT NULL DEFAULT ''")
                if "sort_order" not in cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0")
            syl_cols = {r["name"] for r in conn.execute("PRAGMA table_info(syllabi)").fetchall()}
            syl_migrations = (
                ("exam_board", "TEXT NOT NULL DEFAULT ''"),
                ("spec_code", "TEXT NOT NULL DEFAULT ''"),
                ("spec_version", "TEXT NOT NULL DEFAULT ''"),
                ("route_rules_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("schema_version", "INTEGER NOT NULL DEFAULT 1"),
            )
            for col_name, col_def in syl_migrations:
                if col_name not in syl_cols:
                    conn.execute(f"ALTER TABLE syllabi ADD COLUMN {col_name} {col_def}")
            msg_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(chat_messages)").fetchall()
            }
            if "usage_json" not in msg_cols:
                conn.execute(
                    "ALTER TABLE chat_messages ADD COLUMN usage_json TEXT NOT NULL DEFAULT ''"
                )
            ses_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(chat_sessions)").fetchall()
            }
            for col_name, default in (
                ("engine_id", "api"),
                ("engine_session_id", ""),
                ("engine_model", ""),
                ("reasoning_effort", ""),
            ):
                if col_name not in ses_cols:
                    conn.execute(
                        f"ALTER TABLE chat_sessions ADD COLUMN {col_name} TEXT NOT NULL DEFAULT '{default}'"
                    )
            llm_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(llm_profiles)").fetchall()
            }
            if "agent_max_steps" not in llm_cols:
                conn.execute(
                    "ALTER TABLE llm_profiles ADD COLUMN agent_max_steps INTEGER DEFAULT NULL"
                )
            if "reasoning_effort" not in llm_cols:
                conn.execute(
                    "ALTER TABLE llm_profiles ADD COLUMN reasoning_effort TEXT NOT NULL DEFAULT ''"
                )
            for table, name, definition in (
                ("question_groups", "text_check_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("question_groups", "label", "TEXT NOT NULL DEFAULT ''"),
                ("question_papers", "title", "TEXT NOT NULL DEFAULT ''"),
                ("question_papers", "source_type", "TEXT NOT NULL DEFAULT ''"),
                ("question_collections", "folder_id", "TEXT NOT NULL DEFAULT ''"),
                ("question_collections", "sort_order", "INTEGER NOT NULL DEFAULT 0"),
                ("question_collections", "updated_at", "TEXT NOT NULL DEFAULT ''"),
            ):
                cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
                if name not in cols:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
            branch_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(kg_branches)").fetchall()
            }
            if "kind" not in branch_cols:
                conn.execute(
                    "ALTER TABLE kg_branches ADD COLUMN kind TEXT NOT NULL DEFAULT 'child'"
                )
                # Only the sample data could create branches before this column existed.
                conn.execute(
                    "UPDATE kg_branches SET kind = 'related' WHERE title IN ('依赖', '联系', '相关')"
                )
            now = utc_now()
            defaults = {
                "data_root": str(self._data_root),
                "obsidian_vault_path": "",
            }
            for k, v in defaults.items():
                conn.execute(
                    "INSERT OR IGNORE INTO global_settings (key, value, updated_at) VALUES (?, ?, ?)",
                    (k, v, now),
                )
        self.ensure_default_ocr_profile()

    def rebind_data_root(self, new_root: Path) -> None:
        """Switch active data_root and db_path after storage migration."""
        self._data_root = new_root
        self.db_path = new_root / "heron.db"
        ensure_data_root_layout(new_root)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # ---- Global Settings ----
    def get_global_settings(self) -> dict[str, str]:
        with self.connect() as conn:
            rows = conn.execute("SELECT key, value FROM global_settings").fetchall()
            return {r["key"]: r["value"] for r in rows}

    def set_global_setting(self, key: str, value: str) -> None:
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO global_settings (key, value, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at
                """,
                (key, value, now),
            )
        if key == "data_root" and value.strip():
            ensure_data_root_layout(Path(value.strip()))

    def get_data_root(self) -> Path:
        raw = self.get_global_settings().get("data_root", "").strip()
        root = Path(raw) if raw else self._data_root
        ensure_data_root_layout(root)
        return root

    # ---- Tool Settings ----
    def get_tool_settings(self, module_id: str, defaults: dict[str, Any]) -> dict[str, Any]:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT settings_json FROM tool_settings WHERE module_id = ?", (module_id,)
            ).fetchone()
        merged = dict(defaults)
        if row:
            try:
                saved = json.loads(row["settings_json"])
                if isinstance(saved, dict):
                    merged.update(saved)
            except json.JSONDecodeError:
                pass
        return merged

    def save_tool_settings(self, module_id: str, settings: dict[str, Any]) -> dict[str, Any]:
        now = utc_now()
        payload = json.dumps(settings, ensure_ascii=False)
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO tool_settings (module_id, settings_json, updated_at) VALUES (?, ?, ?)
                ON CONFLICT(module_id) DO UPDATE SET settings_json=excluded.settings_json, updated_at=excluded.updated_at
                """,
                (module_id, payload, now),
            )
        return settings

    # ---- LLM Profiles ----
    def list_llm_profiles(self, mask_keys: bool = False) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM llm_profiles ORDER BY created_at ASC").fetchall()
        result: list[dict[str, Any]] = []
        for r in rows:
            item = dict(r)
            item["supports_vision"] = bool(item["supports_vision"])
            if mask_keys and item["api_key"]:
                key = item["api_key"]
                item["api_key_masked"] = (
                    key[:4] + "…" + key[-4:] if len(key) > 10 else "****"
                )
            result.append(item)
        return result

    def get_llm_profile(self, profile_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM llm_profiles WHERE id = ?", (profile_id,)
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["supports_vision"] = bool(item["supports_vision"])
        return item

    def create_llm_profile(self, data: dict[str, Any]) -> dict[str, Any]:
        pid = data.get("id") or f"llm-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        raw_steps = data.get("agent_max_steps")
        agent_max_steps = (
            max(0, min(1000, int(raw_steps)))
            if raw_steps is not None and raw_steps != ""
            else None
        )
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO llm_profiles (id, name, base_url, api_key, model, max_concurrency, agent_max_steps, reasoning_effort, supports_vision, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    data["name"].strip(),
                    data["base_url"].strip().rstrip("/"),
                    data["api_key"].strip(),
                    data["model"].strip(),
                    int(data.get("max_concurrency", 4)),
                    agent_max_steps,
                    data.get("reasoning_effort") or "",
                    1 if data.get("supports_vision") else 0,
                    now,
                    now,
                ),
            )
        return self.get_llm_profile(pid) or {}

    def update_llm_profile(self, profile_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_llm_profile(profile_id)
        if not existing:
            return None
        now = utc_now()
        api_key = data.get("api_key")
        if api_key is None or api_key == "":
            api_key = existing["api_key"]
        if "agent_max_steps" in data:
            raw_steps = data["agent_max_steps"]
            agent_max_steps = (
                max(0, min(1000, int(raw_steps)))
                if raw_steps is not None and raw_steps != ""
                else None
            )
        else:
            agent_max_steps = existing.get("agent_max_steps")
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE llm_profiles
                SET name=?, base_url=?, api_key=?, model=?, max_concurrency=?, agent_max_steps=?, reasoning_effort=?, supports_vision=?, updated_at=?
                WHERE id=?
                """,
                (
                    (data.get("name") or existing["name"]).strip(),
                    (data.get("base_url") or existing["base_url"]).strip().rstrip("/"),
                    api_key.strip(),
                    (data.get("model") or existing["model"]).strip(),
                    int(
                        data["max_concurrency"]
                        if data.get("max_concurrency") is not None
                        else existing["max_concurrency"]
                    ),
                    agent_max_steps,
                    data["reasoning_effort"]
                    if data.get("reasoning_effort") is not None
                    else existing["reasoning_effort"],
                    1
                    if (
                        data["supports_vision"]
                        if data.get("supports_vision") is not None
                        else existing["supports_vision"]
                    )
                    else 0,
                    now,
                    profile_id,
                ),
            )
        return self.get_llm_profile(profile_id)

    def delete_llm_profile(self, profile_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM llm_profiles WHERE id = ?", (profile_id,))
            return cur.rowcount > 0

    # ---- OCR Profiles ----
    @staticmethod
    def _ocr_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        try:
            item["config"] = json.loads(item.pop("config_json") or "{}")
        except json.JSONDecodeError:
            item["config"] = {}
        item["is_default"] = bool(item["is_default"])
        return item

    def ensure_default_ocr_profile(self) -> None:
        """Seed a default Local MinerU profile (migrating legacy textbook tool settings) when the pool is empty."""
        with self.connect() as conn:
            count = conn.execute("SELECT COUNT(*) FROM ocr_profiles").fetchone()[0]
            if count:
                return
            legacy: dict[str, Any] = {}
            row = conn.execute(
                "SELECT settings_json FROM tool_settings WHERE module_id = 'textbook'"
            ).fetchone()
            if row:
                try:
                    legacy = json.loads(row["settings_json"]) or {}
                except json.JSONDecodeError:
                    legacy = {}
            cfg = {
                "exe": legacy.get("mineru_exe") or "D:/mineru/venv/Scripts/mineru-kit.exe",
                "host": legacy.get("mineru_host") or "127.0.0.1",
                "port": int(legacy.get("mineru_port") or 8765),
                "tier": legacy.get("mineru_tier") or "standard",
                "ocr_mode": legacy.get("mineru_ocr_mode") or "auto",
            }
            now = utc_now()
            conn.execute(
                "INSERT INTO ocr_profiles (id, name, provider_type, config_json, is_default, created_at, updated_at) "
                "VALUES (?, ?, 'mineru_local', ?, 1, ?, ?)",
                ("ocr-mineru-local", "Local MinerU", json.dumps(cfg, ensure_ascii=False), now, now),
            )

    def list_ocr_profiles(self, mask_keys: bool = False) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute("SELECT * FROM ocr_profiles ORDER BY created_at ASC").fetchall()
        items = [self._ocr_row(r) for r in rows]
        if mask_keys:
            for it in items:
                key = str(it["config"].get("api_key") or "")
                if key:
                    it["config"] = {**it["config"], "api_key": ""}
                    it["api_key_masked"] = key[:4] + "…" + key[-4:] if len(key) > 10 else "****"
        return items

    def get_ocr_profile(self, profile_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM ocr_profiles WHERE id = ?", (profile_id,)).fetchone()
        return self._ocr_row(row) if row else None

    def get_default_ocr_profile(self) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM ocr_profiles ORDER BY is_default DESC, created_at ASC LIMIT 1"
            ).fetchone()
        return self._ocr_row(row) if row else None

    def create_ocr_profile(self, data: dict[str, Any]) -> dict[str, Any]:
        pid = data.get("id") or f"ocr-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        with self.connect() as conn:
            if data.get("is_default"):
                conn.execute("UPDATE ocr_profiles SET is_default = 0")
            conn.execute(
                "INSERT INTO ocr_profiles (id, name, provider_type, config_json, is_default, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    pid,
                    str(data["name"]).strip(),
                    str(data["provider_type"]).strip(),
                    json.dumps(data.get("config") or {}, ensure_ascii=False),
                    1 if data.get("is_default") else 0,
                    now,
                    now,
                ),
            )
        return self.get_ocr_profile(pid) or {}

    def update_ocr_profile(self, profile_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        existing = self.get_ocr_profile(profile_id)
        if not existing:
            return None
        config = dict(existing["config"])
        incoming = dict(data.get("config") or {})
        if not incoming.get("api_key"):
            incoming.pop("api_key", None)  # keep stored secret when left blank
        config.update(incoming)
        with self.connect() as conn:
            if data.get("is_default"):
                conn.execute("UPDATE ocr_profiles SET is_default = 0")
            conn.execute(
                "UPDATE ocr_profiles SET name=?, provider_type=?, config_json=?, is_default=?, updated_at=? WHERE id=?",
                (
                    str(data.get("name") or existing["name"]).strip(),
                    str(data.get("provider_type") or existing["provider_type"]).strip(),
                    json.dumps(config, ensure_ascii=False),
                    1 if data.get("is_default", existing["is_default"]) else 0,
                    utc_now(),
                    profile_id,
                ),
            )
        return self.get_ocr_profile(profile_id)

    def delete_ocr_profile(self, profile_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM ocr_profiles WHERE id = ?", (profile_id,))
            deleted = cur.rowcount > 0
            has_default = conn.execute("SELECT COUNT(*) FROM ocr_profiles WHERE is_default = 1").fetchone()[0]
            if deleted and not has_default:
                conn.execute(
                    "UPDATE ocr_profiles SET is_default = 1 WHERE id = (SELECT id FROM ocr_profiles ORDER BY created_at ASC LIMIT 1)"
                )
            return deleted

    # ---- Syllabus Library ----
    @staticmethod
    def _parse_json(raw: Any, default_type: type) -> Any:
        if raw is None or raw == "":
            return default_type()
        if not isinstance(raw, str):
            return raw if isinstance(raw, default_type) else default_type()
        try:
            parsed = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return default_type()
        return parsed if isinstance(parsed, default_type) else default_type()

    @classmethod
    def _syllabus_row(cls, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["route_rules"] = cls._parse_json(item.get("route_rules_json"), dict)
        return item

    @classmethod
    def _syllabus_part_row(cls, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["paper_codes"] = cls._parse_json(item.pop("paper_codes_json", "[]"), list)
        item["requires_part_ids"] = cls._parse_json(item.pop("requires_part_ids_json", "[]"), list)
        item["page_ranges"] = cls._parse_json(item.pop("page_ranges_json", "[]"), list)
        item["extract_warnings"] = cls._parse_json(item.pop("extract_warnings_json", "[]"), list)
        return item

    @classmethod
    def _syllabus_library_point_row(cls, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["pdf_pages"] = cls._parse_json(item.pop("pdf_pages_json", "[]"), list)
        return item

    @classmethod
    def _syllabus_route_row(cls, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["part_ids"] = cls._parse_json(item.pop("part_ids_json", "[]"), list)
        item["is_active"] = bool(item.get("is_active", 0))
        return item

    def create_syllabus(
        self,
        title: str,
        subject: str,
        source_file: str = "",
        status: str = "pending",
        syllabus_id: str | None = None,
        point_count: int = 0,
    ) -> dict[str, Any]:
        sid = (syllabus_id or "").strip() or f"syl-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO syllabi (id, title, subject, source_file, status, point_count, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (sid, title.strip(), subject.strip(), source_file, status, int(point_count), now, now),
            )
        return self.get_syllabus(sid) or {}

    def get_syllabus(self, syllabus_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM syllabi WHERE id = ?", (syllabus_id,)).fetchone()
        return self._syllabus_row(row) if row else None

    def list_syllabi(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM syllabi ORDER BY sort_order ASC, updated_at DESC"
            ).fetchall()
        return [self._syllabus_row(r) for r in rows]

    def update_syllabus(self, syllabus_id: str, **fields: Any) -> dict[str, Any] | None:
        allowed = {"title", "subject", "source_file", "status", "point_count"}
        sets = {k: v for k, v in fields.items() if k in allowed and v is not None}
        if not sets:
            return self.get_syllabus(syllabus_id)
        cols = ", ".join(f"{k}=?" for k in sets)
        with self.connect() as conn:
            conn.execute(
                f"UPDATE syllabi SET {cols}, updated_at=? WHERE id=?",
                (*sets.values(), utc_now(), syllabus_id),
            )
        return self.get_syllabus(syllabus_id)

    def update_syllabus_meta(
        self,
        syllabus_id: str,
        *,
        exam_board: str | None = None,
        spec_code: str | None = None,
        spec_version: str | None = None,
        route_rules: dict[str, Any] | None = None,
        schema_version: int | None = None,
    ) -> dict[str, Any] | None:
        sets: dict[str, Any] = {}
        if exam_board is not None:
            sets["exam_board"] = str(exam_board)
        if spec_code is not None:
            sets["spec_code"] = str(spec_code)
        if spec_version is not None:
            sets["spec_version"] = str(spec_version)
        if route_rules is not None:
            sets["route_rules_json"] = json.dumps(route_rules, ensure_ascii=False)
        if schema_version is not None:
            sets["schema_version"] = int(schema_version)
        if not sets:
            return self.get_syllabus(syllabus_id)
        cols = ", ".join(f"{k}=?" for k in sets)
        with self.connect() as conn:
            conn.execute(
                f"UPDATE syllabi SET {cols}, updated_at=? WHERE id=?",
                (*sets.values(), utc_now(), syllabus_id),
            )
        return self.get_syllabus(syllabus_id)

    def delete_syllabus(self, syllabus_id: str) -> bool:
        with self.connect() as conn:
            conn.execute("DELETE FROM syllabus_library_points WHERE syllabus_id = ?", (syllabus_id,))
            conn.execute("DELETE FROM syllabus_parts WHERE syllabus_id = ?", (syllabus_id,))
            conn.execute("DELETE FROM syllabus_routes WHERE syllabus_id = ?", (syllabus_id,))
            cur = conn.execute("DELETE FROM syllabi WHERE id = ?", (syllabus_id,))
            return cur.rowcount > 0

    # ---- Syllabus Parts (v2) ----
    def list_syllabus_parts(self, syllabus_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM syllabus_parts WHERE syllabus_id = ? ORDER BY sort_order ASC, part_code ASC",
                (syllabus_id,),
            ).fetchall()
        return [self._syllabus_part_row(r) for r in rows]

    def get_syllabus_part(self, part_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM syllabus_parts WHERE id = ?", (part_id,)
            ).fetchone()
        return self._syllabus_part_row(row) if row else None

    def replace_syllabus_parts(
        self, syllabus_id: str, parts: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        now = utc_now()
        with self.connect() as conn:
            existing_rows = conn.execute(
                "SELECT * FROM syllabus_parts WHERE syllabus_id = ?", (syllabus_id,)
            ).fetchall()
            existing_by_id = {str(r["id"]): dict(r) for r in existing_rows}

            other_ids = {
                str(r["id"])
                for r in conn.execute(
                    "SELECT id FROM syllabus_parts WHERE syllabus_id != ?", (syllabus_id,)
                ).fetchall()
            }

            resolved: list[tuple[Any, ...]] = []
            keep_ids: list[str] = []
            used_ids: set[str] = set()
            for idx, part in enumerate(parts):
                incoming_id = str(part.get("id") or "").strip()
                existing = existing_by_id.get(incoming_id) if incoming_id else None
                if existing is not None and incoming_id not in used_ids:
                    pid = incoming_id
                elif incoming_id and incoming_id not in other_ids and incoming_id not in used_ids:
                    pid = incoming_id
                else:
                    pid = f"sp-{uuid.uuid4().hex[:8]}"
                    while pid in other_ids or pid in used_ids:
                        pid = f"sp-{uuid.uuid4().hex[:8]}"
                used_ids.add(pid)
                keep_ids.append(pid)

                created_at = existing["created_at"] if existing else now
                if "extract_status" in part and part["extract_status"] is not None:
                    extract_status = str(part["extract_status"])
                elif existing is not None:
                    extract_status = str(existing["extract_status"])
                else:
                    extract_status = "pending"

                if "extract_warnings" in part and part["extract_warnings"] is not None:
                    warnings_json = json.dumps(list(part["extract_warnings"]), ensure_ascii=False)
                elif existing is not None:
                    warnings_json = str(existing["extract_warnings_json"] or "[]")
                else:
                    warnings_json = "[]"

                sort_val = part.get("sort_order")
                sort_order = int(sort_val) if sort_val is not None else idx

                resolved.append(
                    (
                        pid,
                        syllabus_id,
                        str(part.get("part_code") or "").strip(),
                        str(part.get("title") or "").strip(),
                        json.dumps(list(part.get("paper_codes") or []), ensure_ascii=False),
                        str(part.get("requirement") or "compulsory"),
                        str(part.get("option_group") or ""),
                        json.dumps(list(part.get("requires_part_ids") or []), ensure_ascii=False),
                        json.dumps(list(part.get("page_ranges") or []), ensure_ascii=False),
                        extract_status,
                        warnings_json,
                        sort_order,
                        created_at,
                        now,
                    )
                )

            conn.execute("DELETE FROM syllabus_parts WHERE syllabus_id = ?", (syllabus_id,))
            if keep_ids:
                placeholders = ", ".join("?" for _ in keep_ids)
                del_pts = conn.execute(
                    f"DELETE FROM syllabus_library_points WHERE syllabus_id = ? AND part_id NOT IN ({placeholders})",
                    (syllabus_id, *keep_ids),
                )
            else:
                del_pts = conn.execute(
                    "DELETE FROM syllabus_library_points WHERE syllabus_id = ?",
                    (syllabus_id,),
                )
            if resolved:
                conn.executemany(
                    """
                    INSERT INTO syllabus_parts (
                        id, syllabus_id, part_code, title, paper_codes_json, requirement,
                        option_group, requires_part_ids_json, page_ranges_json,
                        extract_status, extract_warnings_json, sort_order, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    resolved,
                )
            if del_pts.rowcount > 0:
                cnt = conn.execute(
                    "SELECT COUNT(*) FROM syllabus_library_points WHERE syllabus_id = ?",
                    (syllabus_id,),
                ).fetchone()[0]
                conn.execute(
                    "UPDATE syllabi SET point_count = ?, updated_at = ? WHERE id = ?",
                    (int(cnt), now, syllabus_id),
                )
            # Prune removed part_ids from existing syllabus routes to avoid stale unknown_part warnings.
            keep_set = set(keep_ids)
            route_rows = conn.execute(
                "SELECT id, part_ids_json FROM syllabus_routes WHERE syllabus_id = ?",
                (syllabus_id,),
            ).fetchall()
            for rrow in route_rows:
                try:
                    raw_parsed = json.loads(rrow["part_ids_json"] or "[]")
                    raw_ids = raw_parsed if isinstance(raw_parsed, list) else []
                except Exception:
                    raw_ids = []
                cleaned_ids = [
                    str(pid)
                    for pid in raw_ids
                    if str(pid or "").strip() and str(pid) in keep_set
                ]
                if cleaned_ids != [str(pid) for pid in raw_ids]:
                    conn.execute(
                        "UPDATE syllabus_routes SET part_ids_json = ?, updated_at = ? WHERE id = ?",
                        (json.dumps(cleaned_ids, ensure_ascii=False), now, str(rrow["id"])),
                    )
        return self.list_syllabus_parts(syllabus_id)

    def update_syllabus_part_status(
        self,
        part_id: str,
        extract_status: str,
        extract_warnings: list[str] | None = None,
    ) -> dict[str, Any] | None:
        existing = self.get_syllabus_part(part_id)
        if not existing:
            return None
        warnings = (
            list(extract_warnings)
            if extract_warnings is not None
            else list(existing.get("extract_warnings") or [])
        )
        with self.connect() as conn:
            conn.execute(
                "UPDATE syllabus_parts SET extract_status=?, extract_warnings_json=?, updated_at=? WHERE id=?",
                (
                    str(extract_status),
                    json.dumps(warnings, ensure_ascii=False),
                    utc_now(),
                    part_id,
                ),
            )
        return self.get_syllabus_part(part_id)

    # ---- Syllabus Library Points (v2) ----
    def list_syllabus_library_points(
        self,
        syllabus_id: str,
        part_id: str | None = None,
        part_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        if part_id is None and part_ids is not None and len(part_ids) == 0:
            return []
        clauses = ["p.syllabus_id = ?"]
        params: list[Any] = [syllabus_id]
        if part_id is not None:
            clauses.append("p.part_id = ?")
            params.append(part_id)
        elif part_ids is not None:
            placeholders = ", ".join("?" for _ in part_ids)
            clauses.append(f"p.part_id IN ({placeholders})")
            params.extend(part_ids)
        where = " AND ".join(clauses)
        with self.connect() as conn:
            rows = conn.execute(
                f"""
                SELECT p.*
                FROM syllabus_library_points p
                LEFT JOIN syllabus_parts sp ON sp.id = p.part_id
                WHERE {where}
                ORDER BY COALESCE(sp.sort_order, 999999) ASC, p.part_id ASC, p.sort_order ASC, p.code ASC
                """,
                tuple(params),
            ).fetchall()
        return [self._syllabus_library_point_row(r) for r in rows]

    def replace_part_library_points(
        self, syllabus_id: str, part_id: str, points: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        now = utc_now()
        with self.connect() as conn:
            existing_rows = conn.execute(
                "SELECT point_id, code, created_at FROM syllabus_library_points WHERE syllabus_id = ? AND part_id = ?",
                (syllabus_id, part_id),
            ).fetchall()
            existing_by_code = {str(r["code"]): (str(r["point_id"]), str(r["created_at"])) for r in existing_rows}
            existing_by_id = {str(r["point_id"]): str(r["created_at"]) for r in existing_rows}
            other_ids = {
                str(r["point_id"])
                for r in conn.execute(
                    "SELECT point_id FROM syllabus_library_points WHERE NOT (syllabus_id = ? AND part_id = ?)",
                    (syllabus_id, part_id),
                ).fetchall()
            }

            used_ids: set[str] = set()
            resolved: list[tuple[Any, ...]] = []
            for idx, pt in enumerate(points):
                code = str(pt.get("code") or "").strip()
                incoming_pid = str(pt.get("point_id") or "").strip()
                if code in existing_by_code and existing_by_code[code][0] not in used_ids:
                    pid, created_at = existing_by_code[code]
                elif incoming_pid in existing_by_id and incoming_pid not in used_ids:
                    pid, created_at = incoming_pid, existing_by_id[incoming_pid]
                else:
                    pid = f"spt-{uuid.uuid4().hex[:8]}"
                    while pid in other_ids or pid in used_ids:
                        pid = f"spt-{uuid.uuid4().hex[:8]}"
                    created_at = now
                used_ids.add(pid)

                sort_val = pt.get("sort_order")
                sort_order = int(sort_val) if sort_val is not None else idx
                resolved.append(
                    (
                        pid,
                        syllabus_id,
                        part_id,
                        str(pt.get("topic_code") or ""),
                        str(pt.get("topic_title") or ""),
                        code,
                        str(pt.get("parent_code") or ""),
                        str(pt.get("title") or ""),
                        str(pt.get("description") or ""),
                        str(pt.get("guidance") or ""),
                        json.dumps(list(pt.get("pdf_pages") or []), ensure_ascii=False),
                        sort_order,
                        created_at,
                        now,
                    )
                )

            conn.execute(
                "DELETE FROM syllabus_library_points WHERE syllabus_id = ? AND part_id = ?",
                (syllabus_id, part_id),
            )
            if resolved:
                conn.executemany(
                    """
                    INSERT INTO syllabus_library_points (
                        point_id, syllabus_id, part_id, topic_code, topic_title, code,
                        parent_code, title, description, guidance, pdf_pages_json,
                        sort_order, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    resolved,
                )
            cnt = conn.execute(
                "SELECT COUNT(*) FROM syllabus_library_points WHERE syllabus_id = ?",
                (syllabus_id,),
            ).fetchone()[0]
            conn.execute(
                "UPDATE syllabi SET point_count = ?, updated_at = ? WHERE id = ?",
                (int(cnt), now, syllabus_id),
            )
        return self.list_syllabus_library_points(syllabus_id, part_id=part_id)

    def replace_syllabus_library_points(
        self, syllabus_id: str, points: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        now = utc_now()
        with self.connect() as conn:
            existing_rows = conn.execute(
                "SELECT point_id, part_id, code, created_at FROM syllabus_library_points WHERE syllabus_id = ?",
                (syllabus_id,),
            ).fetchall()
            existing_by_key = {
                (str(r["part_id"]), str(r["code"])): (str(r["point_id"]), str(r["created_at"]))
                for r in existing_rows
            }
            existing_by_id = {str(r["point_id"]): str(r["created_at"]) for r in existing_rows}
            other_ids = {
                str(r["point_id"])
                for r in conn.execute(
                    "SELECT point_id FROM syllabus_library_points WHERE syllabus_id != ?",
                    (syllabus_id,),
                ).fetchall()
            }

            used_ids: set[str] = set()
            resolved: list[tuple[Any, ...]] = []
            for idx, pt in enumerate(points):
                part_id = str(pt.get("part_id") or "").strip()
                code = str(pt.get("code") or "").strip()
                incoming_pid = str(pt.get("point_id") or "").strip()
                key = (part_id, code)
                if key in existing_by_key and existing_by_key[key][0] not in used_ids:
                    pid, created_at = existing_by_key[key]
                elif incoming_pid in existing_by_id and incoming_pid not in used_ids:
                    pid, created_at = incoming_pid, existing_by_id[incoming_pid]
                else:
                    pid = f"spt-{uuid.uuid4().hex[:8]}"
                    while pid in other_ids or pid in used_ids:
                        pid = f"spt-{uuid.uuid4().hex[:8]}"
                    created_at = now
                used_ids.add(pid)

                sort_val = pt.get("sort_order")
                sort_order = int(sort_val) if sort_val is not None else idx
                resolved.append(
                    (
                        pid,
                        syllabus_id,
                        part_id,
                        str(pt.get("topic_code") or ""),
                        str(pt.get("topic_title") or ""),
                        code,
                        str(pt.get("parent_code") or ""),
                        str(pt.get("title") or ""),
                        str(pt.get("description") or ""),
                        str(pt.get("guidance") or ""),
                        json.dumps(list(pt.get("pdf_pages") or []), ensure_ascii=False),
                        sort_order,
                        created_at,
                        now,
                    )
                )

            conn.execute(
                "DELETE FROM syllabus_library_points WHERE syllabus_id = ?", (syllabus_id,)
            )
            if resolved:
                conn.executemany(
                    """
                    INSERT INTO syllabus_library_points (
                        point_id, syllabus_id, part_id, topic_code, topic_title, code,
                        parent_code, title, description, guidance, pdf_pages_json,
                        sort_order, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    resolved,
                )
            conn.execute(
                "UPDATE syllabi SET point_count = ?, updated_at = ? WHERE id = ?",
                (len(resolved), now, syllabus_id),
            )
        return self.list_syllabus_library_points(syllabus_id)

    # ---- Syllabus Routes (v2) ----
    def list_syllabus_routes(self, syllabus_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM syllabus_routes WHERE syllabus_id = ? ORDER BY is_active DESC, created_at ASC, id ASC",
                (syllabus_id,),
            ).fetchall()
        return [self._syllabus_route_row(r) for r in rows]

    def get_syllabus_route(self, route_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM syllabus_routes WHERE id = ?", (route_id,)
            ).fetchone()
        return self._syllabus_route_row(row) if row else None

    def get_active_syllabus_route(self, syllabus_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM syllabus_routes WHERE syllabus_id = ? AND is_active = 1 ORDER BY updated_at DESC, id ASC LIMIT 1",
                (syllabus_id,),
            ).fetchone()
        return self._syllabus_route_row(row) if row else None

    def upsert_syllabus_route(
        self,
        syllabus_id: str,
        *,
        name: str,
        part_ids: list[str],
        route_id: str | None = None,
        is_active: bool = False,
    ) -> dict[str, Any]:
        now = utc_now()
        rid = (route_id or "").strip()
        active_int = 1 if is_active else 0
        part_ids_json = json.dumps(list(part_ids or []), ensure_ascii=False)
        with self.connect() as conn:
            if is_active:
                conn.execute(
                    "UPDATE syllabus_routes SET is_active = 0 WHERE syllabus_id = ?",
                    (syllabus_id,),
                )
            existing = (
                conn.execute(
                    "SELECT id, syllabus_id FROM syllabus_routes WHERE id = ?", (rid,)
                ).fetchone()
                if rid
                else None
            )
            if existing and str(existing["syllabus_id"]) == syllabus_id:
                conn.execute(
                    """
                    UPDATE syllabus_routes
                    SET name=?, part_ids_json=?, is_active=?, updated_at=?
                    WHERE id=? AND syllabus_id=?
                    """,
                    (str(name).strip(), part_ids_json, active_int, now, rid, syllabus_id),
                )
            else:
                if not rid or (existing and str(existing["syllabus_id"]) != syllabus_id):
                    rid = f"srt-{uuid.uuid4().hex[:8]}"
                conn.execute(
                    """
                    INSERT INTO syllabus_routes (id, syllabus_id, name, part_ids_json, is_active, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (rid, syllabus_id, str(name).strip(), part_ids_json, active_int, now, now),
                )
        return self.get_syllabus_route(rid) or {}

    def set_active_syllabus_route(
        self, syllabus_id: str, route_id: str
    ) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT id FROM syllabus_routes WHERE id = ? AND syllabus_id = ?",
                (route_id, syllabus_id),
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE syllabus_routes SET is_active = 0 WHERE syllabus_id = ?",
                (syllabus_id,),
            )
            conn.execute(
                "UPDATE syllabus_routes SET is_active = 1, updated_at = ? WHERE id = ? AND syllabus_id = ?",
                (utc_now(), route_id, syllabus_id),
            )
        return self.get_syllabus_route(route_id)

    def delete_syllabus_route(self, syllabus_id: str, route_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "DELETE FROM syllabus_routes WHERE id = ? AND syllabus_id = ?",
                (route_id, syllabus_id),
            )
            return cur.rowcount > 0

    def list_workspaces_by_syllabus(self, syllabus_id: str) -> list[dict[str, Any]]:
        return [
            w
            for w in self.list_workspaces(module_type="textbook")
            if (w.get("meta") or {}).get("syllabus_id") == syllabus_id
        ]

    # ---- Workspaces ----
    def create_workspace(
        self,
        module_type: str,
        slug: str,
        title: str,
        subject: str,
        workspace_path: Path,
        output_path: Path,
        meta: dict[str, Any] | None = None,
        workspace_id: str | None = None,
        status: str = "created",
    ) -> dict[str, Any]:
        wid = (workspace_id or "").strip() or f"ws-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO workspaces (id, module_type, slug, title, subject, workspace_path, output_path, status, meta_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    wid,
                    module_type,
                    slug,
                    title,
                    subject,
                    str(workspace_path),
                    str(output_path),
                    (status or "created").strip() or "created",
                    json.dumps(meta or {}, ensure_ascii=False),
                    now,
                    now,
                ),
            )
        return self.get_workspace(wid) or {}

    def list_workspaces(self, module_type: str | None = None) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if module_type:
                rows = conn.execute(
                    "SELECT * FROM workspaces WHERE module_type = ? ORDER BY sort_order ASC, updated_at DESC",
                    (module_type,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM workspaces ORDER BY sort_order ASC, updated_at DESC"
                ).fetchall()
        out = []
        for r in rows:
            item = dict(r)
            item["meta"] = json.loads(item.pop("meta_json") or "{}")
            out.append(item)
        return out

    def get_workspace(self, workspace_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM workspaces WHERE id = ? OR slug = ?",
                (workspace_id, workspace_id),
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["meta"] = json.loads(item.pop("meta_json") or "{}")
        return item

    def update_workspace_status(
        self, workspace_id: str, status: str, meta_patch: dict[str, Any] | None = None
    ) -> None:
        existing = self.get_workspace(workspace_id)
        if not existing:
            return
        meta = dict(existing.get("meta") or {})
        if meta_patch:
            meta.update(meta_patch)
        with self.connect() as conn:
            conn.execute(
                "UPDATE workspaces SET status=?, meta_json=?, updated_at=? WHERE id=?",
                (status, json.dumps(meta, ensure_ascii=False), utc_now(), existing["id"]),
            )

    def rename_workspace(
        self,
        workspace_id: str,
        *,
        title: str,
        slug: str,
        subject: str,
        workspace_path: Path | str,
        output_path: Path | str,
    ) -> dict[str, Any] | None:
        existing = self.get_workspace(workspace_id)
        if not existing:
            return None
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE workspaces
                SET title = ?, slug = ?, subject = ?, workspace_path = ?, output_path = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    title,
                    slug,
                    subject,
                    str(workspace_path),
                    str(output_path),
                    utc_now(),
                    existing["id"],
                ),
            )
        return self.get_workspace(existing["id"])

    def delete_workspace(self, workspace_id: str) -> bool:
        with self.connect() as conn:
            conn.execute("DELETE FROM syllabus_points WHERE workspace_id = ?", (workspace_id,))
            conn.execute("DELETE FROM knowledge_points WHERE workspace_id = ?", (workspace_id,))
            conn.execute("DELETE FROM syllabus_kp_links WHERE workspace_id = ?", (workspace_id,))
            conn.execute("DELETE FROM vault_documents WHERE workspace_id = ?", (workspace_id,))
            cur = conn.execute("DELETE FROM workspaces WHERE id = ?", (workspace_id,))
            return cur.rowcount > 0

    # ---- Cross-module Knowledge Registry ----
    def replace_syllabus_points(
        self, workspace_id: str, syllabus_id: str, subject: str, points: list[dict[str, Any]]
    ) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM syllabus_points WHERE workspace_id = ?", (workspace_id,))
            for idx, pt in enumerate(points):
                pid = pt.get("id") or f"sp-{workspace_id}-{pt['code']}"
                conn.execute(
                    """
                    INSERT INTO syllabus_points (id, workspace_id, syllabus_id, subject, code, title, description, parent_code, sort_order)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        pid,
                        workspace_id,
                        syllabus_id,
                        subject,
                        str(pt["code"]),
                        str(pt["title"]),
                        str(pt.get("description", "")),
                        str(pt.get("parent_code", "")),
                        idx,
                    ),
                )

    def replace_chapter_kps(
        self, workspace_id: str, chapter_no: str, kps: list[dict[str, Any]]
    ) -> None:
        with self.connect() as conn:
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

    def replace_syllabus_links(self, workspace_id: str, links: list[dict[str, Any]]) -> None:
        with self.connect() as conn:
            conn.execute("DELETE FROM syllabus_kp_links WHERE workspace_id = ?", (workspace_id,))
            for lk in links:
                conn.execute(
                    """
                    INSERT INTO syllabus_kp_links (id, workspace_id, syllabus_point_id, kp_id, chapter_no, match_level, note)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"lnk-{uuid.uuid4().hex[:10]}",
                        workspace_id,
                        lk["syllabus_point_id"],
                        lk.get("kp_id", ""),
                        str(lk.get("chapter_no", "")),
                        lk["match_level"],
                        lk.get("note", ""),
                    ),
                )

    def upsert_vault_document(
        self,
        doc_id: str,
        workspace_id: str,
        module_type: str,
        subject: str,
        vault_rel_path: str,
        content_hash: str,
        linked_syllabus_ids: list[str] | None = None,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO vault_documents (doc_id, workspace_id, module_type, subject, vault_rel_path, managed_by_heron, content_hash, linked_syllabus_ids_json, updated_at)
                VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
                ON CONFLICT(doc_id) DO UPDATE SET
                    vault_rel_path=excluded.vault_rel_path,
                    content_hash=excluded.content_hash,
                    linked_syllabus_ids_json=excluded.linked_syllabus_ids_json,
                    updated_at=excluded.updated_at
                """,
                (
                    doc_id,
                    workspace_id,
                    module_type,
                    subject,
                    vault_rel_path,
                    content_hash,
                    json.dumps(linked_syllabus_ids or [], ensure_ascii=False),
                    utc_now(),
                ),
            )

    # ---- Virtual Folders ----
    @staticmethod
    def _folder_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["collapsed"] = bool(item.get("collapsed", 0))
        return item

    def list_folders(self, module_type: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM folders WHERE module_type = ? ORDER BY sort_order ASC, created_at ASC",
                (module_type,),
            ).fetchall()
        return [self._folder_row(r) for r in rows]

    def get_folder(self, folder_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM folders WHERE id = ?", (folder_id,)).fetchone()
        return self._folder_row(row) if row else None

    def create_folder(self, module_type: str, name: str) -> dict[str, Any]:
        fid = f"fld-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COALESCE(MAX(sort_order), -1) AS max_ord FROM folders WHERE module_type = ?",
                (module_type,),
            ).fetchone()
            next_ord = int(row["max_ord"]) + 1 if row else 0
            conn.execute(
                """
                INSERT INTO folders (id, module_type, name, sort_order, collapsed, created_at, updated_at)
                VALUES (?, ?, ?, ?, 0, ?, ?)
                """,
                (fid, module_type, name.strip(), next_ord, now, now),
            )
        return self.get_folder(fid) or {}

    def update_folder(
        self, folder_id: str, name: str | None = None, collapsed: bool | None = None
    ) -> dict[str, Any] | None:
        existing = self.get_folder(folder_id)
        if not existing:
            return None
        new_name = name.strip() if name is not None else existing["name"]
        new_collapsed = (
            (1 if collapsed else 0)
            if collapsed is not None
            else (1 if existing["collapsed"] else 0)
        )
        with self.connect() as conn:
            conn.execute(
                "UPDATE folders SET name=?, collapsed=?, updated_at=? WHERE id=?",
                (new_name, new_collapsed, utc_now(), folder_id),
            )
        return self.get_folder(folder_id)

    def delete_folder(self, folder_id: str) -> bool:
        with self.connect() as conn:
            conn.execute("UPDATE workspaces SET folder_id = '' WHERE folder_id = ?", (folder_id,))
            conn.execute("UPDATE syllabi SET folder_id = '' WHERE folder_id = ?", (folder_id,))
            conn.execute("UPDATE quiz_decks SET folder_id = '' WHERE folder_id = ?", (folder_id,))
            conn.execute("UPDATE question_collections SET folder_id = '' WHERE folder_id = ?", (folder_id,))
            cur = conn.execute("DELETE FROM folders WHERE id = ?", (folder_id,))
            return cur.rowcount > 0

    def reorder_folders_and_items(
        self,
        module_type: str,
        folder_orders: list[dict[str, Any]],
        item_orders: list[dict[str, Any]],
    ) -> None:
        now = utc_now()
        with self.connect() as conn:
            for fo in folder_orders:
                conn.execute(
                    "UPDATE folders SET sort_order=?, updated_at=? WHERE id=? AND module_type=?",
                    (int(fo.get("sort_order", 0)), now, str(fo["id"]), module_type),
                )
            if module_type == "syllabus":
                table = "syllabi"
            elif module_type == "quiz":
                table = "quiz_decks"
            elif module_type == "past_papers":
                table = "question_collections"
            else:
                table = "workspaces"
            for io in item_orders:
                conn.execute(
                    f"UPDATE {table} SET folder_id=?, sort_order=?, updated_at=? WHERE id=?",
                    (
                        str(io.get("folder_id", "") or ""),
                        int(io.get("sort_order", 0)),
                        now,
                        str(io["id"]),
                    ),
                )

    # ---- Chat Sessions & Messages ----
    @staticmethod
    def _session_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["archived"] = bool(item.get("archived", 0))
        return item

    @staticmethod
    def _message_row(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        raw_tc = item.pop("tool_calls_json", "[]")
        try:
            item["tool_calls"] = json.loads(raw_tc or "[]")
        except json.JSONDecodeError:
            item["tool_calls"] = []
        raw_usage = item.pop("usage_json", "")
        usage: Any = None
        if raw_usage:
            try:
                parsed_usage = json.loads(raw_usage)
            except (json.JSONDecodeError, TypeError):
                parsed_usage = None
            if isinstance(parsed_usage, dict) and parsed_usage:
                usage = parsed_usage
        item["usage"] = usage
        return item

    def list_chat_sessions(
        self, module_type: str, workspace_id: str, include_archived: bool = False
    ) -> list[dict[str, Any]]:
        with self.connect() as conn:
            if include_archived:
                rows = conn.execute(
                    "SELECT * FROM chat_sessions WHERE module_type = ? AND workspace_id = ? ORDER BY updated_at DESC",
                    (module_type, workspace_id),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM chat_sessions WHERE module_type = ? AND workspace_id = ? AND archived = 0 ORDER BY updated_at DESC",
                    (module_type, workspace_id),
                ).fetchall()
        return [self._session_row(r) for r in rows]

    def list_all_chat_sessions(
        self, module_type: str | None = None, include_archived: bool = False
    ) -> list[dict[str, Any]]:
        with self.connect() as conn:
            clauses: list[str] = []
            params: list[Any] = []
            if module_type:
                clauses.append("module_type = ?")
                params.append(module_type)
            if not include_archived:
                clauses.append("archived = 0")
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"SELECT * FROM chat_sessions {where} ORDER BY updated_at DESC",
                tuple(params),
            ).fetchall()
        return [self._session_row(r) for r in rows]

    def list_chat_sessions_with_counts(
        self, module_type: str, workspace_id: str, include_archived: bool = True
    ) -> list[dict[str, Any]]:
        """List sessions for a workspace with each session's message count."""
        with self.connect() as conn:
            archived_clause = "" if include_archived else " AND s.archived = 0"
            rows = conn.execute(
                f"""
                SELECT s.*,
                       (SELECT COUNT(*) FROM chat_messages m WHERE m.session_id = s.id) AS message_count
                FROM chat_sessions s
                WHERE s.module_type = ? AND s.workspace_id = ?{archived_clause}
                ORDER BY s.updated_at DESC
                """,
                (module_type, workspace_id),
            ).fetchall()
        items = [self._session_row(r) for r in rows]
        for item in items:
            item["message_count"] = int(item.get("message_count") or 0)
        return items

    def count_chat_sessions_for_workspace(self, module_type: str, workspace_id: str) -> int:
        """Count all sessions (including archived) attached to a module workspace."""
        with self.connect() as conn:
            row = conn.execute(
                "SELECT COUNT(*) FROM chat_sessions WHERE module_type = ? AND workspace_id = ?",
                (module_type, workspace_id),
            ).fetchone()
        return int(row[0]) if row else 0

    def delete_chat_sessions_by_workspace(self, module_type: str, workspace_id: str) -> int:
        """Delete all sessions and messages for a module workspace in one transaction."""
        with self.connect() as conn:
            conn.execute(
                """
                DELETE FROM chat_messages
                WHERE session_id IN (
                    SELECT id FROM chat_sessions WHERE module_type = ? AND workspace_id = ?
                )
                """,
                (module_type, workspace_id),
            )
            cur = conn.execute(
                "DELETE FROM chat_sessions WHERE module_type = ? AND workspace_id = ?",
                (module_type, workspace_id),
            )
            return int(cur.rowcount or 0)

    def get_chat_session(self, session_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM chat_sessions WHERE id = ?", (session_id,)
            ).fetchone()
        return self._session_row(row) if row else None

    def create_chat_session(
        self,
        module_type: str,
        workspace_id: str,
        title: str = "New Chat",
        model_profile_id: str = "",
        kind: str = "chat",
        engine_id: str = "api",
        reasoning_effort: str = "",
    ) -> dict[str, Any]:
        sid = f"ses-{uuid.uuid4().hex[:8]}"
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO chat_sessions (id, module_type, workspace_id, title, model_profile_id, archived, kind, engine_id, reasoning_effort, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    module_type,
                    workspace_id,
                    (title or "New Chat").strip(),
                    model_profile_id or "",
                    kind or "chat",
                    engine_id or "api",
                    reasoning_effort or "",
                    now,
                    now,
                ),
            )
        return self.get_chat_session(sid) or {}

    def update_chat_session(
        self,
        session_id: str,
        title: str | None = None,
        archived: bool | None = None,
        model_profile_id: str | None = None,
        engine_id: str | None = None,
        engine_session_id: str | None = None,
        engine_model: str | None = None,
        reasoning_effort: str | None = None,
    ) -> dict[str, Any] | None:
        """Change a session's properties. Only messages move `updated_at`, which orders the lists."""
        existing = self.get_chat_session(session_id)
        if not existing:
            return None
        new_title = title.strip() if title is not None else existing["title"]
        new_archived = (
            (1 if archived else 0)
            if archived is not None
            else (1 if existing["archived"] else 0)
        )
        new_profile = (
            model_profile_id if model_profile_id is not None else existing["model_profile_id"]
        )
        engine = {
            "engine_id": engine_id,
            "engine_session_id": engine_session_id,
            "engine_model": engine_model,
            "reasoning_effort": reasoning_effort,
        }
        new_engine = [existing[k] if v is None else v for k, v in engine.items()]
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE chat_sessions
                SET title=?, archived=?, model_profile_id=?,
                    engine_id=?, engine_session_id=?, engine_model=?, reasoning_effort=?, updated_at=?
                WHERE id=?
                """,
                (new_title, new_archived, new_profile, *new_engine, existing["updated_at"], session_id),
            )
        return self.get_chat_session(session_id)

    def delete_chat_session(self, session_id: str) -> bool:
        with self.connect() as conn:
            conn.execute("DELETE FROM chat_messages WHERE session_id = ?", (session_id,))
            cur = conn.execute("DELETE FROM chat_sessions WHERE id = ?", (session_id,))
            return cur.rowcount > 0

    def list_chat_messages(self, session_id: str) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                "SELECT * FROM chat_messages WHERE session_id = ? ORDER BY created_at ASC, rowid ASC",
                (session_id,),
            ).fetchall()
        return [self._message_row(r) for r in rows]

    def get_chat_message(self, message_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT * FROM chat_messages WHERE id = ?", (message_id,)
            ).fetchone()
        return self._message_row(row) if row else None

    def add_chat_message(
        self,
        session_id: str,
        role: str,
        content: str = "",
        reasoning: str = "",
        tool_calls: list[dict[str, Any]] | None = None,
        tool_call_id: str = "",
        tool_name: str = "",
        status: str = "done",
        error: str = "",
        usage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        mid = f"msg-{uuid.uuid4().hex[:10]}"
        now = utc_now()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO chat_messages (id, session_id, role, content, reasoning, tool_calls_json, tool_call_id, tool_name, status, error, usage_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mid,
                    session_id,
                    role,
                    content,
                    reasoning,
                    json.dumps(tool_calls or [], ensure_ascii=False),
                    tool_call_id,
                    tool_name,
                    status,
                    error,
                    json.dumps(usage, ensure_ascii=False) if usage else "",
                    now,
                ),
            )
            conn.execute(
                "UPDATE chat_sessions SET updated_at = ? WHERE id = ?",
                (now, session_id),
            )
        return self.get_chat_message(mid) or {}

    def update_chat_message(
        self,
        message_id: str,
        content: str | None = None,
        reasoning: str | None = None,
        tool_calls: list[dict[str, Any]] | None = None,
        status: str | None = None,
        error: str | None = None,
        usage: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        existing = self.get_chat_message(message_id)
        if not existing:
            return None
        new_content = content if content is not None else existing["content"]
        new_reasoning = reasoning if reasoning is not None else existing["reasoning"]
        new_tc = tool_calls if tool_calls is not None else existing["tool_calls"]
        new_status = status if status is not None else existing["status"]
        new_error = error if error is not None else existing["error"]
        new_usage = usage if usage is not None else existing.get("usage")
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE chat_messages
                SET content=?, reasoning=?, tool_calls_json=?, status=?, error=?, usage_json=?
                WHERE id=?
                """,
                (
                    new_content,
                    new_reasoning,
                    json.dumps(new_tc, ensure_ascii=False),
                    new_status,
                    new_error,
                    json.dumps(new_usage, ensure_ascii=False) if new_usage else "",
                    message_id,
                ),
            )
            conn.execute(
                "UPDATE chat_sessions SET updated_at = ? WHERE id = ?",
                (utc_now(), existing["session_id"]),
            )
        return self.get_chat_message(message_id)


_db_singleton: HeronDB | None = None


def get_db() -> HeronDB:
    global _db_singleton
    if _db_singleton is None:
        _db_singleton = HeronDB()
    return _db_singleton


def reset_db_singleton(db: HeronDB | None = None) -> None:
    """Test helper to swap or clear singleton."""
    global _db_singleton
    _db_singleton = db
