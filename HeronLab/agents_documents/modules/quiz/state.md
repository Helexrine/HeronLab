# Memory Quiz 模块状态（State）

- **一句话现状**：`M3-1`~`M3-5` 全部完成，并已换用框架共享外壳：首页为网格导航 + `SnapBoard`，导入、设置、作答与 Anki 复习均与其它模块同一套页头、弹窗、按钮和任务进度。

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
- **M3-4 `svg_map_click` 插件、本地编辑与 JetPunk 生产适配器**：
  - 落地 `backend/modules/quiz/plugins/svg_map_click.py`（支持 `type_to_fill` / `click_to_locate` 与 Anki `region_recall`）与 `deck_editor.py`（本地增删改题目、`match-input` 自由填名匹配与防路径穿越的只读 Deck/共享素材服务）。
  - 落地 `backend/modules/quiz/importers/jetpunk.py`（仅 GET 抓取、反爬/人机验证立即返回 `ANTIBOT_BLOCKED` 引导本地 HTML 导入、SVG XSS 净化与多格式地图解析进通用草案流）。
  - 前端落地 `plugins/SvgMapPlayer.tsx`（缩放/平移、双子模式作答、Anki 单区高亮、内联条目编辑）、`importers/JetPunkImportPanel.tsx`（含 `FilePickerInput` 本地 HTML 导入）及 `SideCardDrawer.tsx` 国家小卡（ISO 徽章、国旗素材、带时间戳事实）；新增 `tests/test_quiz_svg_map_plugin.py` 与 `tests/test_quiz_jetpunk_importer.py` 全绿通过。
- **M3-5 单词书 OCR 生产适配器与 M3 全量验收**：
  - 落地 `backend/modules/quiz/importers/wordbook_ocr.py`（PDF 复用全局 `ocr_providers.py` + `llm_client.py` 分块抽取词条与离线确定性 Markdown 回退解析，产出 `QuizImportPayload` 与 `assets/raw.md` 进通用草案流）。
  - 前端落地 `importers/WordbookImportPanel.tsx`（走 Tauri `pick_file` 选择 `.pdf`/`.md`/`.txt`，可选 OCR/LLM Profile 与页数上限并自动跳转草案校对）；新增 `tests/test_quiz_wordbook_importer.py` 验证跨词书同词共用 `card_id`、独立 FSRS-5 排程与可恢复 `retired`。
- **挂图推送、JetPunk 多题型与 UI 全面打磨（2026-12-21）**：
  - `mcp_service.py` 完善 `quiz_validate_payload` / `quiz_upsert_deck` 完整 JSON Schema，并在 `agent_dock` 通道新增受控 `assets[].workspace_source_path`（严格防穿越、扩展名白名单、5 MiB 上限、仅限工作区绑定通道），避免大图内联触顶截断。
  - 前端新增 `components/quizAssetUtils.ts` 与 `components/QuizAssetViewer.tsx`，在 `TextRecallPlayer` 与 Anki 模式卡片正面安全渲染 `item.asset_ref`（SVG DOM 清洗 + 深色模式浅底托盘、位图降级提示）。
  - `importers/jetpunk.py` 升级为「公共提取 + 题型探测 + 策略分流」，统一支持 Map（`svg_map_click`）、Text 表格打字题（`text_recall`）与 Picture 看图打字题（`text_recall` + 本地化 `assets[]`），暂不支持题型返回明确 `UNSUPPORTED_JETPUNK_QUIZ_TYPE`，并输出 `detected_quiz_kind`。
  - 全面修复 Quiz UI：修正错误 CSS 变量与暗色适配、统一按钮/筛选栏高度与 `CustomSelect`、修复草案别名输入吞逗号、JSON 文件选择迁移至 `FilePickerInput`、补齐窄屏/容器查询堆叠与 `SvgMapPlayer` 非 passive 滚轮防穿透、全量收口 `JetPunkImportPanel` i18n。
- **与其它模块统一（2026-12-22）**：
  - 首页重写为 `QuizToolPage.tsx` + `useQuizLibrary.ts` + `QuizHomePanels.tsx` + `QuizCreateForm.tsx`，文件夹、拖拽、重命名改用框架 `GridNavigator`；角标、提醒与 Agent 工具改由 `manifest.py` 声明。
  - 单词书导入改为后台任务，显示进度、可停止；界面文字全部进入 i18n，统一称「卡组」「移出」。
  - 界面测试在 `frontend/ui-tests/quiz-*.test.mjs`（`npm run test:ui`）。

- 首页默认布局为左侧「待复习」「概览」上下叠放、右侧题库；`BOARD_ID` 由 `quiz-hub` 改为 `quiz-home`，使旧的本地布局不再覆盖新默认值。

## Pending

（暂无待办）

## 已知坑点与约束（Gotchas）

- 新增按 `deck_id` 关联的表时，必须加入 `repository.py` 的 `_QUIZ_DECK_CHILD_TABLES` 与 `restore_deck_children` 的 `id_prefixes`，否则归档恢复会丢失该表数据。
- 共享素材必须放在 `<HERON_DATA_ROOT>/assets/quiz/` 而非 `workspaces/quiz/` 下，避免破坏 `test_data_contract_invariants.py` 对 `workspaces/quiz/` 子目录的断言。
- 桌面端文件选择（本地 HTML / 单词书 PDF）必须走 Tauri `pick_file` + 后端 `import-local`，禁止仅依赖 WebView2 HTML `<input type=file>`。
- `ADR-007` 已被并行 M2 分支占用，本模块架构决策统一编号为 `ADR-008`。
- JetPunk 由 Cloudflare 保护：2026-12-22 在用户电脑上实测，如实标识的请求连 `robots.txt` 都带有 `cf-mitigated: challenge`，因此 URL 导入不保证可用，本地「网页，全部」HTML 导入才是可靠路径。禁止改用浏览器 UA、Cookie 或重试来绕过；导入器联网一律走 `polite_fetch.shared_fetcher`，测试必须模拟请求。
