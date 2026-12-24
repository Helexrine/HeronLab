-- heron.db as written by commit 2080473, before the knowledge graph became a module:
-- cards, aliases, branches, positions, settings, confirmed mappings, one run with a waiting draft, one just started.
BEGIN TRANSACTION;
CREATE TABLE chat_messages (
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
CREATE TABLE chat_sessions (
    id TEXT PRIMARY KEY,
    module_type TEXT NOT NULL,
    workspace_id TEXT NOT NULL,
    title TEXT NOT NULL,
    model_profile_id TEXT NOT NULL DEFAULT '',
    archived INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'chat',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
, engine_id TEXT NOT NULL DEFAULT 'api', engine_session_id TEXT NOT NULL DEFAULT '', engine_model TEXT NOT NULL DEFAULT '', reasoning_effort TEXT NOT NULL DEFAULT '');
CREATE TABLE folders (
    id TEXT PRIMARY KEY,
    module_type TEXT NOT NULL,
    name TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    collapsed INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE global_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
INSERT INTO "global_settings" VALUES('data_root','/old_data','2026-12-23T19:04:05+00:00');
INSERT INTO "global_settings" VALUES('obsidian_vault_path','','2026-12-23T19:04:05+00:00');
CREATE TABLE kg_branch_items (
    branch_id TEXT NOT NULL,
    card_id TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (branch_id, card_id)
);
INSERT INTO "kg_branch_items" VALUES('kgb-17042e1a14f9','kg-0a538ccb8eab',0);
INSERT INTO "kg_branch_items" VALUES('kgb-d08f86d42bfa','kg-0a538ccb8eab',0);
INSERT INTO "kg_branch_items" VALUES('kgb-f64c62fc5e27','kg-7d62a05b9341',0);
INSERT INTO "kg_branch_items" VALUES('kgb-ff543670e11c','kg-a547792019ad',0);
CREATE TABLE kg_branches (
    id TEXT PRIMARY KEY,
    card_id TEXT NOT NULL,
    title TEXT NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'child', -- child: cards one level below; related: no level
    UNIQUE(card_id, title)
);
INSERT INTO "kg_branches" VALUES('kgb-17042e1a14f9','kg-f36d7c89e2a6','经典化合物',0,'child');
INSERT INTO "kg_branches" VALUES('kgb-d08f86d42bfa','kg-c6adfbb3d0a6','经典化合物',0,'child');
INSERT INTO "kg_branches" VALUES('kgb-f64c62fc5e27','kg-f36d7c89e2a6','适用规律',1,'related');
INSERT INTO "kg_branches" VALUES('kgb-ff543670e11c','kg-3bd9da745341','下级',0,'child');
CREATE TABLE kg_card_names (
    name_norm TEXT PRIMARY KEY,
    card_id TEXT NOT NULL,
    name TEXT NOT NULL
);
INSERT INTO "kg_card_names" VALUES('磷','kg-f36d7c89e2a6','磷');
INSERT INTO "kg_card_names" VALUES('phosphorus','kg-f36d7c89e2a6','Phosphorus');
INSERT INTO "kg_card_names" VALUES('p','kg-f36d7c89e2a6','P');
INSERT INTO "kg_card_names" VALUES('氯','kg-c6adfbb3d0a6','氯');
INSERT INTO "kg_card_names" VALUES('pcl3','kg-0a538ccb8eab','PCl₃');
INSERT INTO "kg_card_names" VALUES('元素周期律','kg-7d62a05b9341','元素周期律');
INSERT INTO "kg_card_names" VALUES('group 15 hydrides','kg-3bd9da745341','Group 15 hydrides');
INSERT INTO "kg_card_names" VALUES('ammonia','kg-a547792019ad','Ammonia');
INSERT INTO "kg_card_names" VALUES('氨','kg-a547792019ad','氨');
INSERT INTO "kg_card_names" VALUES('nh3','kg-a547792019ad','NH3');
CREATE TABLE kg_cards (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    body_md TEXT NOT NULL DEFAULT '',
    origin TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
INSERT INTO "kg_cards" VALUES('kg-a547792019ad','Ammonia','旧短文：$NH_3$ 呈三角锥形。','','2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
INSERT INTO "kg_cards" VALUES('kg-f36d7c89e2a6','磷','','','2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
INSERT INTO "kg_cards" VALUES('kg-c6adfbb3d0a6','氯','','','2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
INSERT INTO "kg_cards" VALUES('kg-0a538ccb8eab','PCl₃','','','2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
INSERT INTO "kg_cards" VALUES('kg-7d62a05b9341','元素周期律','','','2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
INSERT INTO "kg_cards" VALUES('kg-3bd9da745341','Group 15 hydrides','','','2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
CREATE TABLE kg_positions (
    center_id TEXT NOT NULL,
    node_key TEXT NOT NULL,
    dx REAL NOT NULL,
    dy REAL NOT NULL,
    side TEXT NOT NULL, -- right, left, down or up of that node
    PRIMARY KEY (center_id, node_key)
);
INSERT INTO "kg_positions" VALUES('kg-f36d7c89e2a6','card:kg-0a538ccb8eab',120.5,-40.0,'right');
CREATE TABLE kg_runs (
    id TEXT PRIMARY KEY,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
INSERT INTO "kg_runs" VALUES('kgr-02c4807d95db','{"sections": [{"workspace_id": "ws-23b0e7f2", "book": "Greenwood", "key": "cb7b7643b3", "code": "", "title": "Trihydrides, EH3", "page_start": 513, "page_end": 514, "count": 3}, {"workspace_id": "ws-302c4247", "book": "Housecroft", "key": "cb7b7643b3", "code": "", "title": "Trihydrides, EH3", "page_start": 513, "page_end": 514, "count": 3}], "items": [{"n": 1, "workspace_id": "ws-23b0e7f2", "key": "cb7b7643b3", "item_id": "tbitem-ws-23b0e7f2-cb7b7643b3-v1-1"}, {"n": 2, "workspace_id": "ws-23b0e7f2", "key": "cb7b7643b3", "item_id": "tbitem-ws-23b0e7f2-cb7b7643b3-v1-2"}, {"n": 3, "workspace_id": "ws-23b0e7f2", "key": "cb7b7643b3", "item_id": "tbitem-ws-23b0e7f2-cb7b7643b3-v1-3"}, {"n": 4, "workspace_id": "ws-302c4247", "key": "cb7b7643b3", "item_id": "tbitem-ws-302c4247-cb7b7643b3-v1-1"}, {"n": 5, "workspace_id": "ws-302c4247", "key": "cb7b7643b3", "item_id": "tbitem-ws-302c4247-cb7b7643b3-v1-2"}, {"n": 6, "workspace_id": "ws-302c4247", "key": "cb7b7643b3", "item_id": "tbitem-ws-302c4247-cb7b7643b3-v1-3"}], "cards": [{"cid": "k1", "title": "Group 15 hydrides", "aliases": [], "parent": "", "existing_id": "", "existing_title": "", "as_new": false, "covers": "", "ns": [1], "include": true, "card_id": "kg-3bd9da745341"}, {"cid": "k2", "title": "Ammonia", "aliases": ["NH3"], "parent": "k1", "existing_id": "kg-a547792019ad", "existing_title": "氨", "as_new": false, "covers": "", "ns": [2, 3], "include": true, "card_id": "kg-a547792019ad"}], "chat": [{"role": "ai", "text": "单独建卡"}], "confirmed": true, "assignments": {"1": {"cids": ["k1"], "confident": true, "approved": false, "reason": "", "dropped": false}, "2": {"cids": ["k2"], "confident": true, "approved": true, "reason": "", "dropped": false}, "3": {"cids": ["k2"], "confident": false, "approved": true, "reason": "", "dropped": false}, "4": {"cids": [], "confident": false, "approved": false, "reason": "重复", "dropped": false}, "5": {"cids": ["k2", "k1"], "confident": true, "approved": false, "reason": "", "dropped": false}, "6": {"cids": [], "confident": false, "approved": false, "reason": "AI 没有处理", "dropped": false}}, "duplicates": [{"id": "d1", "ns": [2, 5], "type": "same", "confident": true, "note": "", "status": "approved"}], "assigned": true, "drafts": {"k2": {"md": "**Rate.** $NH_3$ inverts at $10^{9}$ s$^{-1}$ [#2,5].", "model": "model", "written": ""}}}','2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
INSERT INTO "kg_runs" VALUES('kgr-3abe5a068626','{"sections": [{"workspace_id": "ws-23b0e7f2", "book": "Greenwood", "key": "cb7b7643b3", "code": "", "title": "Trihydrides, EH3", "page_start": 513, "page_end": 514, "count": 3}], "items": [{"n": 1, "workspace_id": "ws-23b0e7f2", "key": "cb7b7643b3", "item_id": "tbitem-ws-23b0e7f2-cb7b7643b3-v1-1"}, {"n": 2, "workspace_id": "ws-23b0e7f2", "key": "cb7b7643b3", "item_id": "tbitem-ws-23b0e7f2-cb7b7643b3-v1-2"}, {"n": 3, "workspace_id": "ws-23b0e7f2", "key": "cb7b7643b3", "item_id": "tbitem-ws-23b0e7f2-cb7b7643b3-v1-3"}], "cards": [], "chat": [], "confirmed": false, "assignments": {}, "duplicates": [], "assigned": false, "drafts": {}}','2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
CREATE TABLE knowledge_mappings (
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
INSERT INTO "knowledge_mappings" VALUES('km-523ccc96b38a','textbook_kp','ws-23b0e7f2','tbitem-ws-23b0e7f2-cb7b7643b3-v1-2','','','kg_entry','','kg-a547792019ad','direct','primary','confirmed','{"run_id": "kgr-02c4807d95db"}','2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
INSERT INTO "knowledge_mappings" VALUES('km-f35af3f274fa','textbook_kp','ws-23b0e7f2','tbitem-ws-23b0e7f2-cb7b7643b3-v1-3','','','kg_entry','','kg-a547792019ad','direct','primary','confirmed','{"run_id": "kgr-02c4807d95db"}','2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
CREATE TABLE knowledge_points (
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
CREATE TABLE llm_profiles (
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
CREATE TABLE ocr_profiles (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    provider_type TEXT NOT NULL,
    config_json TEXT NOT NULL DEFAULT '{}',
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
INSERT INTO "ocr_profiles" VALUES('ocr-mineru-local','Local MinerU','mineru_local','{"exe": "D:/mineru/venv/Scripts/mineru-kit.exe", "host": "127.0.0.1", "port": 8765, "tier": "standard", "ocr_mode": "auto"}',1,'2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
CREATE TABLE question_items (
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
CREATE TABLE quiz_attempts (
    id TEXT PRIMARY KEY,
    deck_id TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'quiz',
    score REAL NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    duration_sec REAL NOT NULL DEFAULT 0,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE quiz_card_aliases (
    alias_norm TEXT NOT NULL,
    card_id TEXT NOT NULL,
    alias_raw TEXT NOT NULL,
    card_type TEXT NOT NULL DEFAULT 'generic',
    priority INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    PRIMARY KEY (alias_norm, card_id)
);
CREATE TABLE quiz_cards (
    id TEXT PRIMARY KEY,
    card_type TEXT NOT NULL DEFAULT 'generic',
    canonical_name TEXT NOT NULL,
    disambiguation_hint TEXT NOT NULL DEFAULT '',
    structured_json TEXT NOT NULL DEFAULT '{}',
    body_md TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE quiz_decks (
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
CREATE TABLE quiz_drafts (
    id TEXT PRIMARY KEY,
    source_type TEXT NOT NULL,
    title TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    warnings_json TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE quiz_import_audits (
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
CREATE TABLE quiz_items (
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
CREATE TABLE review_cards (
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
CREATE TABLE syllabi (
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
CREATE TABLE syllabus_kp_links (
    id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL,
    syllabus_point_id TEXT NOT NULL,
    kp_id TEXT NOT NULL DEFAULT '',
    chapter_no TEXT NOT NULL DEFAULT '',
    match_level TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT ''
);
CREATE TABLE syllabus_library_points (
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
CREATE TABLE syllabus_parts (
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
CREATE TABLE syllabus_points (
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
CREATE TABLE syllabus_routes (
    id TEXT PRIMARY KEY,
    syllabus_id TEXT NOT NULL,
    name TEXT NOT NULL,
    part_ids_json TEXT NOT NULL DEFAULT '[]',
    is_active INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE tool_settings (
    module_id TEXT PRIMARY KEY,
    settings_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
INSERT INTO "tool_settings" VALUES('knowledge','{"card_profile_id": "llm-old", "card_prompt": "", "assign_profile_id": "", "assign_prompt": "", "draft_profile_id": "", "draft_prompt": "用中文写。"}','2026-12-23T19:04:05+00:00');
CREATE TABLE vault_documents (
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
CREATE TABLE workspaces (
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
INSERT INTO "workspaces" VALUES('ws-23b0e7f2','textbook','greenwood','Greenwood','Chemistry','/old_data/Greenwood','/old_data/Greenwood/output','created','{}','',0,'2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
INSERT INTO "workspaces" VALUES('ws-302c4247','textbook','housecroft','Housecroft','Chemistry','/old_data/Housecroft','/old_data/Housecroft/output','created','{}','',0,'2026-12-23T19:04:05+00:00','2026-12-23T19:04:05+00:00');
CREATE INDEX idx_slp_syllabus_part ON syllabus_library_points(syllabus_id, part_id);
CREATE INDEX idx_km_target ON knowledge_mappings(target_type, target_scope_id, target_id);
CREATE INDEX idx_km_source ON knowledge_mappings(source_type, source_workspace_id, source_chapter_no);
CREATE INDEX idx_km_status ON knowledge_mappings(status);
CREATE INDEX idx_quiz_items_deck_order
    ON quiz_items(deck_id, section_order, item_order);
CREATE INDEX idx_quiz_card_aliases_norm
    ON quiz_card_aliases(alias_norm);
CREATE INDEX idx_quiz_attempts_deck_created
    ON quiz_attempts(deck_id, created_at);
CREATE INDEX idx_review_cards_deck_due
    ON review_cards(deck_id, status, due_at);
CREATE INDEX idx_kcn_card ON kg_card_names(card_id);
CREATE INDEX idx_kbi_card ON kg_branch_items(card_id);
COMMIT;
