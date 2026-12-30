"""SQLite schema DDL and UTC timestamp helper for HeronDB."""
from __future__ import annotations

from datetime import datetime, timezone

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

-- Knowledge graph workspaces (M6 Batch 3)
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
