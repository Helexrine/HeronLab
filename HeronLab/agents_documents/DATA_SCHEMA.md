# HeronLab 数据目录与数据库格式契约（DATA_SCHEMA）

> **性质**：磁盘目录布局、SQLite 表结构与工作区生命周期的唯一权威参考（Single Source of Truth）。凡涉及数据库表、磁盘目录、工作区新建/改名/删除/归档/恢复或新增业务模块的任务，**动手前必读本文件**；改动表结构或目录约定时同步更新。

## 1. 母数据目录布局（`<HERON_DATA_ROOT>`，默认 `heron_data/`）

```text
<HERON_DATA_ROOT>/
├── heron.db                     # SQLite 主库（由 backend/core/db.py 维护）
├── db-backup/                   # 模块升级数据格式前自动备份的 heron.db（ADR-009）
├── workspaces/
│   ├── textbook/
│   │   ├── <slug>/              # 教材工作区（必含 state.json，含 workspace_id 归属）
│   │   └── ARCHIVED/            # 已归档教材：<原目录名>_<YYYYMMDD-HHMMSS>[-n]/
│   │       └── <archive>/
│   │           └── .heron_archive.json
│   ├── syllabus/
│   │   ├── <安全标题>[_<id后6位>]/ # 考纲目录（创建即写 syllabus.json 归属标记）
│   │   └── ARCHIVED/            # 已归档考纲：<原目录名>_<YYYYMMDD-HHMMSS>[-n]/
│   │       └── <archive>/
│   │           └── .heron_archive.json
│   ├── quiz/
│   │   ├── <deck-slug>/         # Memory Quiz 卡组工作区（创建即写 deck.json 归属标记 + assets/）
│   │   └── ARCHIVED/            # 已归档卡组：<原目录名>_<YYYYMMDD-HHMMSS>[-n]/
│   │       └── <archive>/
│   │           ├── .heron_archive.json
│   │           └── .heron_archive_state.json # 题目、作答记录与复习排期的数据库行
│   ├── knowledge/
│   │   ├── <slug>/              # 知识图谱工作区（首次写操作落盘 workspace.json 归属标记）
│   │   └── ARCHIVED/            # 已归档知识图谱：<原目录名>_<YYYYMMDD-HHMMSS>[-n]/
│   │       └── <archive>/
│   │           ├── .heron_archive.json
│   │           └── .heron_archive_state.json # 卡片、分支、版本、归属与复习排期的数据库行
│   ├── past_papers/             # 题库：catalog-<题目集>.json 与 <题目集>/[<YYYY-MM>-]p<卷号>/（PDF、题目图；不归档、不建工作区）；.trash/ 是最近删除，留 30 天
│   ├── video_notes/
│   │   ├── <视频 key>/          # raw/、parsed/transcript.json、output/<模板>/vNNNN.{json,md}
│   │   └── ARCHIVED/
│   └── external/                # 预留（未开发）
├── assets/
│   ├── quiz/                    # Memory Quiz 模块级共享素材（独立于 workspaces/quiz/）
│   └── knowledge/               # 知识图谱短文插图与原书页图高清裁剪（按 <card_id>/ 分目录持久化存储）
├── presets/
│   └── textbook/                # 模块级预设文件
└── folders/
    └── <module_type>/<folder_id>/Agents.md    # 虚拟文件夹级 Agent 提示词
```

> **按需识别的教材**（`state.json` 的 `book.on_demand`）：`parsed/pages.json` 按印刷页码存已识别页的 Markdown，`ocr/parts/` 存每段识别的中间产物，`ocr/contents/` 存读目录页和核对章节首末页时识别的少量页。`parsed/toc.json` 的章节行可带 `pdf_start`/`pdf_end`（已核对或用户指定的 PDF 首末页）；`state.json` 的 `book.unlocated` 记没能按页码对上的章节。

> **教材工作区内的小节数据**：`parsed/items/<小节 key>.json` 存带页码的条目与识别存疑（读写见 `backend/core/material_items.py`；`corrections` 为 `text_check` 格式，没有 `places` 的是旧文件，照旧规则显示，不改写）；`ocr/paddle_layout.json` 是 PaddleOCR 的版面框，只用于在原书页图上高亮。

> **视频笔记版本文件**：`output/<模板>/vNNNN.json` 的 `schema_version` 为 2，段落存原文，存疑在 `doubts`。版本 1 只在内存里转换；用户第一次改动时才写成 2，并把原文件留作 `vNNNN.v1.json`（不是一个版本，改名为 `vNNNN.json` 即可给旧版程序用）。

> **历史迁移兼容**：旧版 `<HERON_DATA_ROOT>/syllabi/` 会在启动（`main.py::create_app`）与存储目录迁移（`storage_migrator.py`）时由考纲模块的 `prepare_data` 调用 `migrate_legacy_syllabi_dir()` 自动幂等迁入 `workspaces/syllabus/`，并同步重写 `syllabi.source_file` 与已绑定教材的 `state.json`。

> **归档侧车文件 `.heron_archive.json` 标准字段**：`module_type`、`original_id`、`title`、`slug`、`subject`、`archived_at`（以及模块附加字段如 `source_file`、`status`、`point_count`）。旧归档无此文件时由 `archive.py::read_archive_metadata` 降级推断。

> **归档数据文件 `.heron_archive_state.json`**：仅由 `ModuleRestoreHandler.persist_state_in_archive=True` 的模块写入（目前为 `quiz` 与 `knowledge`），格式 `{"schema_version": 1, "state": {<表名>: [<行>...]}}`。恢复成功后删除；文件缺失（旧归档）时只恢复工作区/卡组本身，文件损坏时拒绝恢复（422）且不改动归档。

## 2. SQLite 核心表清单（`heron.db`，44 张表）

| 分类 | 表名 | 主键 / 关键关联 | 职责 |
| --- | --- | --- | --- |
| 全局配置 | `global_settings` | `key` | 全局 KV 设置（如 Vault 路径；`speech` 为语音识别设置 JSON，空值表示沿用默认；`import_sources.<模块>` 为停用的导入来源 JSON 列表） |
| 全局配置 | `llm_profiles` / `ocr_profiles` | `id` | LLM 与 OCR 模型池；`llm_profiles.reasoning_effort` 为默认思考强度，空为模型默认 |
| 全局配置 | `tool_settings` | `module_id` | 各模块专属 JSON 配置（`textbook`、`syllabus` 等） |
| 模块 | `module_data` | `module_id` | 各模块数据的版本（`data_version`）与上次所在的数据目录，卸载后保留（`ADR-009`） |
| 教材工作区 | `workspaces` | `id`（`module_type`, `slug`, `workspace_path`, `syllabus_id`） | 业务工作区索引（目前承载 `textbook`） |
| 教材产物 | `syllabus_points` / `knowledge_points` / `syllabus_kp_links` | `workspace_id` | 教材绑定的考纲物化点、知识点与映射关联 |
| 教材产物 | `vault_documents` | `workspace_id` | Obsidian 发布记录 |
| 考纲库 | `syllabi` | `id`（`title`, `subject`, `source_file`, `status`, `point_count`, `exam_board`, `spec_code`, `spec_version`, `route_rules_json`, `schema_version`） | 全局共享考纲库（多本教材可绑定同一考纲） |
| 考纲三层模型 | `syllabus_parts` | `id`（`syllabus_id`, `part_code`, `paper_codes_json`, `requirement`, `option_group`, `requires_part_ids_json`, `page_ranges_json`, `extract_status`） | 考纲单元/试卷/选修组（支持多段不连续 `pdf_page` 与 `content`/`glossary`/`reference` 角色） |
| 考纲三层模型 | `syllabus_library_points` | `point_id`（`syllabus_id`, `part_id`, `UNIQUE(part_id, code)`） | 全局不可变考纲考点权威表（单 Part 内隔离编号命名空间） |
| 考纲三层模型 | `syllabus_routes` | `id`（`syllabus_id`, `name`, `part_ids_json`, `is_active`） | 用户个人选修路线配置与激活态（动态驱动覆盖率与物化） |
| 跨模块映射 | `knowledge_mappings` | `id`（`UNIQUE(source_type, source_id, target_type, target_id)`，索引 `idx_km_target` / `idx_km_source` / `idx_km_status`） | 全局唯一权威映射层（`textbook_toc`/`textbook_kp`/`question_part` 等 → `syllabus_point`/`kg_entry`，也接受已注册模块声明的来源和目标类型）；审核批准的行在 `evidence.run_id` 记下审核编号，多次审核批准同一行时另有 `run_ids`；程序自动确认的有 `evidence.confirmed_by: "auto"`（没有就是用户确认），用户撤回过的有 `no_auto`；知识卡片的行在 `unit` 记下条目所在小节。所有读写收口在 `backend/core/mapping_store.py`（`ADR-007`） |
| 知识图谱 | `kg_workspaces` / `kg_workspace_cards` | `kg_workspaces(id, slug UNIQUE)` / `kg_workspace_cards(card_id PK, workspace_id)` | 知识图谱工作区元数据及卡片归属；老库无损兼容（首次写操作落盘默认工作区与 `workspace.json`），卡片名在 `kg_card_names` 保持全库唯一 |
| 知识图谱 | `kg_cards` / `kg_card_names` | `kg_cards(id)` / `kg_card_names(name_norm, card_id)` | 独立知识卡片及 Markdown 短文；标题与别名归一后全局唯一，用于查重（`ADR-011`，读写收口在 `backend/modules/knowledge/store.py`） |
| 知识图谱 | `kg_branches` / `kg_branch_items` | `kg_branches(card_id, title)` / `kg_branch_items(branch_id, card_id)` | 卡片的分支及其有序卡片清单，同一卡片可被多个分支引用；`kind` 为 `child`（下级卡片）或 `related`（关联，不分上下级） |
| 知识图谱 | `kg_positions` | `(center_id, node_key)` | 以某张卡片为中心的导图里，用户拖动过的格子相对其上一格的偏移与方向 |
| 考纲映射审核 | `syllabus_mapping_runs` | `id` | 每个考纲一条状态 JSON（选过的材料单元、AI 说没有归属的原因、“不收”的条目）；归属本身只在 `knowledge_mappings`。删除考纲时删掉，读写收口在 `backend/modules/syllabus/records.py` |
| 知识图谱 | `kg_runs` | `id` | 一次「从材料映射」的状态 JSON（所选小节及其来源 `module`/`kind`，旧记录没有这两项时视为教材；卡片清单、归属与重复的审核、短文草稿；`others`/`beside` 是卡片上原有的条目，`update_of` 表示只更新一张卡片），读写收口在 `backend/modules/knowledge/runs.py`，共用规则在 `backend/core/mapping_review.py`（`ADR-014`） |
| 知识图谱 | `kg_card_versions` | `id`（索引 `idx_kcv_card`） | 卡片短文的历次文字。`kind` 为 `written`/`edited`/`merged`/`restored`/`split`/`transfer`；`sources_json` 有 `items`（写自哪些条目、当时的文字）、`hand`（用户写或改过的段落）、`marked`（链接补上条目编号的同一篇文字），见 `ADR-016` |
| 知识图谱 | `kg_repeats` | `id` | 已忘掉的映射里审核过的重复条目（条目键为 `<容器>/<条目>`） |
| 通用壳层 | `folders` | `id`（`module_type`, `parent_id`, `sort_order`） | 左侧目录栏虚拟文件夹 |
| Agent 会话 | `chat_sessions` / `chat_messages` | `chat_sessions(module_type, workspace_id)` | 跨工作区会话与消息（含 `usage_json`）；会话的 `engine_id`（默认 `api`）为对话引擎，`engine_session_id` / `engine_model` 为外部引擎的会话 ID 与实际模型；`reasoning_effort` 为本会话的思考强度，空为跟随设置；`updated_at` 只随消息变化，用于排序 |
| Memory Quiz | `quiz_decks` / `quiz_items` | `quiz_decks(slug UNIQUE)` / `quiz_items(deck_id, section_order, item_order)` | 卡组元数据与题目条目（`1 Deck = 1 Workspace`） |
| Memory Quiz | `quiz_cards` / `quiz_card_aliases` | `quiz_cards(id UUID)` / `quiz_card_aliases(alias_norm, card_id)` | 私有知识拓展小卡与别名消歧索引（与 M4 彻底解耦） |
| Memory Quiz | `quiz_attempts` / `review_cards` | `quiz_attempts(deck_id, created_at)` / `review_cards(item_id UNIQUE)` | 普通 Quiz 作答记录；`review_cards` 是旧排程，保留但不再读写（`ADR-013`） |
| Memory Quiz | `quiz_flash_state` | `quiz_flash_state(id = 题目 id, deck_id)` | 抽卡玩法每张卡上次的结果与「有问题」标记；随题目删除撤销、归档、卡组备份一起走 |
| 复习 | `review_schedule` / `review_log` | `review_schedule(module_id, item_id)` / `review_log(id)` | 各模块共用的 FSRS-5 排期与逐次评分记录，读写收口在 `backend/core/review.py`；条目删除、合并时由来源模块调用它一并处理 |
| Memory Quiz | `quiz_drafts` / `quiz_import_audits` | `id` | 通用导入待校对草案与入库/MCP 审计日志 |
| 题库 | `question_collections` / `question_papers` / `question_groups` / `question_parts` / `question_search` | `question_collections(id)` / `question_papers(id, UNIQUE(spec, series, paper_code))` / `question_groups(paper_id, number)` / `question_parts(group_id, ord)` | 题目集（一门课、一本练习册，即侧边栏的一项，`folder_id` / `sort_order` 记所在文件夹与顺序）、一套题、大题、小问与 FTS5 全文索引；`question_papers.spec` 是题目集 ID，没有年份或卷号的用 `title`，`source_type` 记来源；`question_groups.label` 只在印刷题号不是 `number` 时有值；分值 0 表示未知；大题的 `markdown` / `ms_markdown` 是现在显示的文字（可校对、供搜索），`ocr_markdown` / `ocr_ms_markdown` 保留引擎原文；`text_check_json` 按题目、评分标准各存一份 AI 检查结果 `{base, doubts, checked_at, model, discarded}`，`markdown` 由 `base` 加用户决定算出；`question_papers.dir` 存相对母目录的路径，迁移母目录无需改写 |
| 预留 | `question_items` | `id` | 旧的真题占位表，不再使用 |

## 3. 新增或修改数据/模块时的 5 条铁律（防遗忘门禁）

1. **目录归属即时落盘**：凡创建业务工作区/考纲目录（如 `syllabus_dir()`、`workspaces` 创建），**必须立即写入含唯一 ID 的归属文件**（`state.json` / `syllabus.json`），禁止等后续流水线步骤再补写，否则半成品在删除或改名时无法识别归属。
2. **只读接口绝不建目录**：`GET` 查询、树遍历（`agent_chat.py::get_agent_tree`）及 `resolve_workspace_dir(..., create=False)` **严禁**调用会 `makedirs` 的写路径解析器。
3. **删除即归档 + 失败回滚**：活跃工作区/考纲删除必须调用 `archive.py::move_to_archive(..., metadata=...)` 移入 `ARCHIVED/` 并写 `.heron_archive.json`；业务数据只存在于 DB 的模块必须同时写 `.heron_archive_state.json`，保证可完整恢复；目录不存在时仅删 DB 行、不建空归档目录；后续 DB/解绑失败必须完整回滚目录与数据；默认保留 `chat_sessions`。
4. **必须接入模块契约注册表**（步骤见 `NEW_MODULE.md`）：新业务模块只要 `supports_workspaces=True`，必须在自己的 `backend/modules/<id>/manifest.py` 声明 `list_workspaces`、`resolve_workspace_dir`、`get_archive_root`，并加入 `backend/modules/builtin.py`，并确保通过自动化契约测试 `HeronLab/tests/test_data_contract_invariants.py`。
5. **表结构变更必须幂等迁移**：模块的表写在 `backend/modules/<id>/tables.py`，框架的表写在 `backend/core/db_parts/schema.py` 与 `db.py`（`ADR-018`）；建表用 `CREATE TABLE IF NOT EXISTS`，加列用 `add_missing_columns`，都要能重复执行，禁止破坏老库启动。
