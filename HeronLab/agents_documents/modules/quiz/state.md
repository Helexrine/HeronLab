# Memory Quiz 模块状态（State）

- **一句话现状**：已完成 `M3-1`（框架恢复泛化与底座契约）、`M3-2`（统一入库闸门、私有知识拓展小卡与受控领域 MCP 双通道）与 `M3-3`（消费端作答引擎、纯 Python FSRS-5 排程与网格入口/导入草案/双模式作答与防剧透侧边小卡 UI），全量单测、集成测试与前端构建通过，待并行推进 `M3-4` 与 `M3-5`。

## 已落地能力清单

- **M3-1 框架恢复泛化与 `quiz` 底座契约**：
  - `backend/core/module_registry.py` 引入 `ModuleRestoreHandler` 抽象并泛化 `backend/routers/module_manager.py`（彻底消除 `textbook`/`syllabus` 硬编码，新增通用 `DELETE /api/modules-manager/modules/{id}/items/{item_id}`）。
  - `backend/core/config.py` 初始化 `workspaces/quiz/` 与 `assets/quiz/`；`backend/core/db.py` 幂等建 8 张表（`quiz_decks`、`quiz_items`、`quiz_cards`、`quiz_card_aliases`、`quiz_attempts`、`review_cards`、`quiz_drafts`、`quiz_import_audits`）。
  - `backend/modules/quiz/{storage,repository,router}.py` 落地 Deck 创建（即时写 `deck.json` + `assets/`）、只读查询、归档（`.heron_archive.json` + 失败回滚）与 4 选 1 冲突恢复；前端注册 `quiz` 标签页、`QuizToolPage.tsx` 占位页与 i18n，同步泛化 `ModuleManagerPage.tsx` 与 `RestoreConflictModal.tsx`。
  - 扩展 `tests/test_data_contract_invariants.py` 与新增 `tests/test_quiz_foundation.py` 全绿通过。
- **M3-2 统一入库闸门、私有小卡与受控领域 MCP**：
  - 冻结 `backend/modules/quiz/schema.py`（`QuizImportPayload` v1、`normalize_alias`、防路径穿越 `validate_relative_asset_ref` 与题型校验接缝）。
  - 落地 `backend/modules/quiz/cards.py`（UUID 主键私有小卡 CRUD/upsert、多义词/重名地名 `quiz_card_aliases` 消歧、`word`/`country` 结构化校验、JSON/Markdown 导入导出与 `/api/modules/quiz/cards/*`）。
  - 落地 `backend/modules/quiz/{ingestion,drafts}.py`（唯一入库闸门、`create_new|new_version|reject` 冲突保护禁止静默覆盖、SQLite+磁盘双回滚、跨 Deck 同词自动共用 `card_id`、`quiz_drafts` 草案 API 与 `quiz_import_audits` 审计）。
  - 落地 `backend/modules/quiz/{mcp_service,mcp_router}.py` 与 `scripts/heron_quiz_mcp_stdio.py`（严格 3 工具白名单，接入 `AgentDock`、`POST /api/mcp/quiz` 与直连 SQLite WAL 的 stdio JSON-RPC 2.0 服务），新增单测与无 mock 端到端集成测试全绿通过。
- **M3-3 消费端作答引擎、FSRS-5 排程与网格入口 UI**：
  - 落地 `backend/modules/quiz/plugins/{base,text_recall}.py`（`QuestionTypePlugin` 抽象注册表与 `text_recall` 插件：大小写/重音/标点宽容、别名与编辑距离拼写容错，自动挂接 `schema.py` 校验钩子）与纯 Python 零依赖 FSRS-5 排程 `backend/modules/quiz/scheduler.py`（19 参数、`Again/Hard/Good/Easy` 预测与状态流转）。
  - 落地 `backend/modules/quiz/runtime.py` 与 `importers/{base,json_package}.py`（作答判定、历史记录、单题一键入队/整套入队、`review_cards` 队列查询、FSRS-5 评分、可恢复 `retired` 移出/恢复、Deck 统计聚合与标准 JSON 导出，严守消费核心不依赖 `importers/` 的单向边界）。
  - 前端落地统一尺寸网格卡片入口与筛选/分组栏（`QuizToolPage.tsx`）、通用「导入与草案校对」弹窗（`QuizImportModal.tsx`，支持标准 JSON 校验/存草案/直接入库与待校对草案表格编辑）、双模式作答主视图（`QuizPlayerView.tsx` + `plugins/TextRecallPlayer.tsx`，Quiz ↔ Anki 切换、键盘快捷键、错题一键入 Anki 与 `retired` 恢复）及防剧透侧边小卡抽屉（`SideCardDrawer.tsx`）；新增 `tests/test_quiz_runtime_fsrs.py` 与前端构建全绿通过。

## Pending

> **并行编排提示**：严格按 `MAINTENANCE.md` 第 3 节划分 Worker 正交写入范围；`M3-3` 已冻结消费端，**`M3-4` 与 `M3-5` 可跨分支完全并行**，最后统一合并打包。

1. **`M3-4` `svg_map_click` 插件与 JetPunk 生产适配器**（可与 `M3-5` 并行；启动前由用户提供 1~2 个 JetPunk 地图 URL）
   - 范围：消费端新增 `svg_map_click` 插件（Quiz 自由填名高亮 + 点选定位切换 + Anki 单区高亮回忆 + 本地编辑）；`importers/jetpunk.py` 实现 URL 抓取（遇反爬/人机验证提示并回退本地 HTML 导入）→ 产出 `QuizImportPayload` 进通用草案流；国家小卡渲染。
   - 多 Agent 分工：3 并行 Worker（`map-plugin-be` / `jetpunk-importer` / `map-player-ui`）→ Coordinator 闭环验证。
   - 验收：真实 JetPunk 样例（及本地 HTML 回退）跑通「抓取 → 草案校对 → 入库 → 填名/点选作答 → 国家小卡 → 单项入 Anki → 本地编辑」。
2. **`M3-5` 单词书 OCR 生产适配器与 M3 打包验收**（可与 `M3-4` 并行；启动前由用户提供单词书 PDF 路径）
   - 范围：`importers/wordbook_ocr.py` 实现 PDF → 复用全局 OCR 池 → LLM 结构化抽取 → 产出 `QuizImportPayload` 进通用草案流；前端挂载 Tauri `pick_file` 导入与词条草案校对；验证跨词书同词自动共用 `card_id`、独立 `review_cards` 与 `retired`；全量回归并按 `RELEASE.md` 完成桌面打包。
   - 多 Agent 分工：2 并行 Worker（`wordbook-importer` / `wordbook-ui`）→ Coordinator 合并 `M3-4`/`M3-5`、全量测试与 Tauri 打包收口。
   - 验收：真实单词书 PDF 跑通闭环；全量 `pytest` + `npm run build` + `build_sidecar.py` + `tauri build` 通过并产出安装包。

## 已知坑点与约束（Gotchas）

- 共享素材必须放在 `<HERON_DATA_ROOT>/assets/quiz/` 而非 `workspaces/quiz/` 下，避免破坏 `test_data_contract_invariants.py` 对 `workspaces/quiz/` 子目录的断言。
- 桌面端文件选择（本地 HTML / 单词书 PDF）必须走 Tauri `pick_file` + 后端 `import-local`，禁止仅依赖 WebView2 HTML `<input type=file>`。
- `ADR-007` 已被并行 M2 分支占用，本模块架构决策统一编号为 `ADR-008`。
