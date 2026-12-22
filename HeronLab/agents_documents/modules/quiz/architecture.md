# Memory Quiz 技术架构（Architecture）

> **边界**：本文记录 `modules/quiz` 复用的框架能力及本模块独有的数据模型、入库闸门、题型插件、FSRS-5 排程与受控 MCP 契约。底层取舍见 `decisions/ADR-008`。

## 1. 复用的框架能力

- **模块契约与生命周期**：由 `backend/modules/quiz/manifest.py` 声明（含 Agent 摘要/工具/预设目标与到期复习数 `get_attention`），前端在 `frontend/src/moduleRegistry.ts` 声明 `navigationMode: "grid"`；借助泛化后的 `module_manager.py` 自动获得活跃/归档管理、4 选 1 冲突恢复与关联会话清理。
- **全局底座**：复用 `HeronDB`（SQLite）、`archive.py`（`.heron_archive.json` + `.heron_archive_state.json`，题目 / 作答 / 排程随归档保存与恢复，ID 被占用时重新生成）、`ocr_providers.py`（单词书 PDF OCR）、`llm_client.py`（单词书结构化抽取）、`AgentDockPanel`（侧边栏 Agent 工具注入）与 Tauri `pick_file` + `import-local`。

- **页面外壳**：首页由 `QuizToolPage.tsx` 组装 `PageHeader` + `SnapBoard`，题库用框架 `GridNavigator`，数据在 `useQuizLibrary.ts`；导入/设置弹窗用 `ModalDialog`；作答页用 `PageHeader`（带返回）+ 单一面板。卡组变更统一经 `quizEvents.notifyQuizMutated` 广播。
- **后台任务**：单词书导入是可取消任务（`kind="quiz_wordbook_import"`，`workspace_id="quiz-import"`），完成后 `result.draft_id` 指向待校对草案。

## 2. 目录与混合存储契约（`1 Deck = 1 Workspace`）

- **Deck 工作区**：`<HERON_DATA_ROOT>/workspaces/quiz/<deck-slug>/`，创建即落盘 `deck.json` 归属文件；Deck 专属素材（地图 SVG、词书原件/`raw.md`）放 `assets/`；可选 `Agents.md`。删除移入 `workspaces/quiz/ARCHIVED/<slug>_<YYYYMMDD-HHMMSS>[-n]/`。
- **模块级共享素材**：`<HERON_DATA_ROOT>/assets/quiz/`（存放国旗 SVG/PNG、通用配图等），独立于 `workspaces/quiz/`，确保 `test_data_contract_invariants.py` 的工作区目录纯净性。

## 3. SQLite 8 张幂等表（`heron.db`）

| 表名 | 关键键/索引 | 职责 |
| --- | --- | --- |
| `quiz_decks` | `id`, `UNIQUE(slug)` | Deck 元数据、`question_type`、`source_type`、`source_ref`、`version`、`workspace_path`、`tags_json`、`status` |
| `quiz_items` | `id`, `INDEX(deck_id, section_order, item_order)` | 题目、`prompt`、`answer_canonical`、`aliases_json`、`payload_json`、`asset_ref`、可选 `card_id` |
| `quiz_cards` | `id`（UUID 主键，绝不用名称） | 私有小卡：`card_type`（`word`/`country`/`generic`）、`canonical_name`、`disambiguation_hint`、`structured_json`、`body_md` |
| `quiz_card_aliases` | `(alias_norm, card_id)`, `INDEX(alias_norm)` | 多义词/重名地名消歧索引（`alias_raw`、`alias_norm`、`card_type`、`priority`） |
| `quiz_attempts` | `id`, `INDEX(deck_id, created_at)` | 普通 Quiz 作答历史（`mode`、`score`、`total`、`duration_sec`、`detail_json`） |
| `review_cards` | `id`, `UNIQUE(item_id)` | 按 `item_id` 独立的 FSRS-5 排程：`algorithm`、`state`、`status`（`active`/`retired`）、`stability`、`difficulty`、`reps`、`lapses`、`due_at` |
| `quiz_drafts` | `id` | 通用「待校对草案」暂存：`source_type`、`title`、`payload_json`、`warnings_json`、`status`（`pending`/`committed`/`discarded`） |
| `quiz_import_audits` | `id` | 入库与 MCP 审计日志：`channel`、`tool_name`、`source_ref`、`conflict_policy`、`deck_id`、`result`、`summary_json` |

## 4. 唯一入库闸门与生产/消费解耦

- **标准契约 `QuizImportPayload`（v1）**：包含 `deck` 元数据、`items[]`、`cards[]`（可选）、`assets[]`（相对引用）与 `source_meta`。
- **唯一写入口 `ingestion.py`**：
  1. 校验结构、调用对应 `QuestionTypePlugin.validate_item_payload()`、验证素材与 `card_id` 引用完整性；
  2. `mode="draft"` 写入 `quiz_drafts` 供 UI 抽查编辑；`mode="commit"` 按显式 `conflict_policy`（`create_new | new_version | reject`，禁止静默覆盖）单事务落库并写 `deck.json`，任何失败全量回滚；
  3. 自动按 `quiz_card_aliases` 匹配已有私有小卡（同词自动共用 `card_id`），并记录 `quiz_import_audits`。
- **可插拔生产者（`importers/`）**：实现 `QuizImporterPlugin`，仅产出 `QuizImportPayload`：
  - `json_package.py`（标准 JSON 导入/导出）；
  - `jetpunk.py`（URL 抓取 + 遇反爬/人机验证明确提示回退本地 HTML 导入，绝不写回 JetPunk；图片取不到只告警，不中断导入）；
  - `polite_fetch.py`（JetPunk 唯一联网出口：如实标识、仅限 jetpunk.com、串行限速、遵守 robots.txt / `Retry-After`、内存缓存，被拒绝后进入冷却期）；
  - `wordbook_ocr.py`（PDF → 全局 OCR 池 `raw.md` → LLM 抽取词条草案）。

## 5. `QuestionTypePlugin` 与 FSRS-5 双模式引擎

- **插件接口**：`validate_item_payload`、`normalize_answer`、`check_answer`、`supported_quiz_modes`。
  - `text_recall`：宽容拼写/大小写/别名；Quiz 逐题作答，Anki 闪卡揭示 + 4 档评分。
  - `svg_map_click`：Quiz 默认 `type_to_fill`（JetPunk 自由填名点亮 SVG）+ 可切换 `click_to_locate`（给地名点区域）；Anki 自动切为 `region_recall`（高亮单区回忆地名）。
- **FSRS-5（`scheduler.py`）**：纯 Python 零外部依赖，支持 `Again/Hard/Good/Easy`；整套 Deck 可切换 Quiz/Anki，普通作答中支持单题一键入 Anki 队列；`retired` 状态移出到期队列但保留历史、可随时恢复。
- **防剧透呈现**：侧边小卡默认在单题提交或本轮作答结束后展开。

## 6. 受控领域 MCP 双通道契约

- **外部白名单工具（仅 3 个）**：`quiz_validate_payload`、`quiz_upsert_deck`、`quiz_card_upsert`（直接薄封装 `ingestion.py` 与 `cards.py`，零代码执行与路径穿越），面向 `scripts/heron_quiz_mcp_stdio.py`（JSON-RPC 2.0 stdio）与 `/api/mcp/quiz` HTTP 端点。
- **侧边栏 `AgentDock` 绑定当前 Deck 受控工具（额外 4 个）**：`quiz_get_current_deck`（只读）、`quiz_backup_deck`（在 `<deck>/backups/` 落盘时间戳 JSON 快照）、`quiz_edit_deck` 与 `quiz_restore_backup`（均经 `agent_harness.request_tool_approval` 强制审批，确认后先自动备份留底再单事务应用变更并触发 `workspace_mutated` 前端实时刷新）。
