# Memory Quiz 模块状态（State）

- **一句话现状**：已完成 M3 架构设计、生产/消费解耦方案与 `ADR-008` 定稿，拆解为 `M3-1`~`M3-5` 共 5 条单会话可执行任务，尚未开始业务代码开发。

## 已落地能力清单

（尚未开始代码实现）

## Pending

> **并行编排提示**：严格按 `MAINTENANCE.md` 第 3 节划分 Worker 正交写入范围；`M3-3` 冻结消费端后，**`M3-4` 与 `M3-5` 可跨分支完全并行**，最后统一合并打包。

1. **`M3-1` 框架恢复泛化与 `quiz` 底座契约**
   - 范围：泛化 `backend/routers/module_manager.py` 消除 `textbook`/`syllabus` 硬编码；注册 `quiz` 的 `ModuleManifest` 与前端 `HeronTabModule` 占位页；`db.py` 幂等建 8 张表；`config.py` 初始化 `workspaces/quiz/` 与 `assets/quiz/`；实现 Deck 创建（即时写 `deck.json`）、归档与 4 选 1 恢复。
   - 多 Agent 分工：2 并行 Worker（`backend-core` 负责核心/DB/契约测试；`frontend-shell` 负责注册表/i18n/占位页）→ Coordinator 合并并同步 `DATA_SCHEMA.md`。
   - 验收：`pytest` 全绿且 `test_data_contract_invariants.py` 覆盖 `quiz`；模块管理页可显隐、归档与 4 选 1 恢复测试 Deck。
2. **`M3-2` 统一入库闸门、私有小卡与受控领域 MCP**
   - 范围：实现 `QuizImportPayload` v1、`ingestion.py`（校验/引用完整性/别名消歧/`create_new|new_version|reject` 冲突保护/事务回滚/审计）、通用草案（`quiz_drafts`）API、私有小卡 CRUD 与 JSON/MD 导入导出；实现 3 个白名单 MCP 工具并接入侧边栏 AgentDock、`/api/mcp/quiz` 与 `scripts/heron_quiz_mcp_stdio.py`。
   - 多 Agent 分工：Coordinator 先冻 `schema.py` → 3 并行 Worker（`ingestion-gate` / `private-cards` / `controlled-mcp`）→ Coordinator 串联集成测试。
   - 验收：单测覆盖 3 种冲突策略、回滚、审计与多义消歧；通过 stdio 与 HTTP MCP 成功推送测试 Deck 并验证拒绝覆盖与回滚。
3. **`M3-3` 消费端作答引擎、FSRS-5 与网格入口 UI**
   - 范围：实现 `QuestionTypePlugin` 抽象与 `text_recall` 插件、纯 Python 零依赖 FSRS-5 排程（整套 Quiz/Anki 切换、单题一键入队、可恢复 `retired`）；前端落地统一尺寸网格卡片入口 + 筛选/分组栏、通用「导入与草案校对」弹窗（含标准 JSON 导入）、作答页与防剧透侧边小卡抽屉。
   - 多 Agent 分工：冻结 REST DTO → 3 并行 Worker（`runtime-backend` / `ui-hub-drafts` / `ui-player-card`）→ Coordinator 联调收口。
   - 验收：标准 JSON 导入词卡 Deck 跑通「作答 → 侧边小卡 → 错题一键入 Anki → FSRS-5 评分 → `retired` 与恢复」，前后端构建与测试通过。
4. **`M3-4` `svg_map_click` 插件与 JetPunk 生产适配器**（可与 `M3-5` 并行；启动前由用户提供 1~2 个 JetPunk 地图 URL）
   - 范围：消费端新增 `svg_map_click` 插件（Quiz 自由填名高亮 + 点选定位切换 + Anki 单区高亮回忆 + 本地编辑）；`importers/jetpunk.py` 实现 URL 抓取（遇反爬/人机验证提示并回退本地 HTML 导入）→ 产出 `QuizImportPayload` 进通用草案流；国家小卡渲染。
   - 多 Agent 分工：3 并行 Worker（`map-plugin-be` / `jetpunk-importer` / `map-player-ui`）→ Coordinator 闭环验证。
   - 验收：真实 JetPunk 样例（及本地 HTML 回退）跑通「抓取 → 草案校对 → 入库 → 填名/点选作答 → 国家小卡 → 单项入 Anki → 本地编辑」。
5. **`M3-5` 单词书 OCR 生产适配器与 M3 打包验收**（可与 `M3-4` 并行；启动前由用户提供单词书 PDF 路径）
   - 范围：`importers/wordbook_ocr.py` 实现 PDF → 复用全局 OCR 池 → LLM 结构化抽取 → 产出 `QuizImportPayload` 进通用草案流；前端挂载 Tauri `pick_file` 导入与词条草案校对；验证跨词书同词自动共用 `card_id`、独立 `review_cards` 与 `retired`；全量回归并按 `RELEASE.md` 完成桌面打包。
   - 多 Agent 分工：2 并行 Worker（`wordbook-importer` / `wordbook-ui`）→ Coordinator 合并 `M3-4`/`M3-5`、全量测试与 Tauri 打包收口。
   - 验收：真实单词书 PDF 跑通闭环；全量 `pytest` + `npm run build` + `build_sidecar.py` + `tauri build` 通过并产出安装包。

## 已知坑点与约束（Gotchas）

- 共享素材必须放在 `<HERON_DATA_ROOT>/assets/quiz/` 而非 `workspaces/quiz/` 下，避免破坏 `test_data_contract_invariants.py` 对 `workspaces/quiz/` 子目录的断言。
- 桌面端文件选择（本地 HTML / 单词书 PDF）必须走 Tauri `pick_file` + 后端 `import-local`，禁止仅依赖 WebView2 HTML `<input type=file>`。
- `ADR-007` 已被并行 M2 分支占用，本模块架构决策统一编号为 `ADR-008`。
