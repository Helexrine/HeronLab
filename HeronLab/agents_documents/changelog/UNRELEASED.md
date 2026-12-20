# Unreleased

## [Unreleased] - 2026-12-20

### Added
- 落地 Memory Quiz 单词书 OCR 生产适配器与 M3 全量打包验收（M3-5）：新增 `backend/modules/quiz/importers/wordbook_ocr.py`（PDF 复用全局 `ocr_providers.py` + `llm_client.py` 分块抽取词条与离线确定性 Markdown 回退解析，产出 `QuizImportPayload` 与 `assets/raw.md` 进通用草案流）及 `POST /api/modules/quiz/importers/wordbook/import-local`；前端落地 `importers/WordbookImportPanel.tsx`（通过 Tauri `pick_file` 选择 `.pdf`/`.md`/`.txt` 并支持 OCR/LLM Profile 与页数上限配置），新增 `tests/test_quiz_wordbook_importer.py` 验证跨词书同词共用 `card_id`、独立 FSRS-5 排程与可恢复 `retired`。
- 落地 Memory Quiz `svg_map_click` 题型插件、本地编辑与 JetPunk 生产适配器（M3-4）：新增 `backend/modules/quiz/plugins/svg_map_click.py`（`type_to_fill` / `click_to_locate` / `region_recall`）、`deck_editor.py`（本地增删改题目、自由填名匹配与防路径穿越只读 Deck/共享素材服务）及 `importers/jetpunk.py`（仅 GET 抓取、遇反爬/人机验证返回 `ANTIBOT_BLOCKED` 引导本地 HTML 导入、SVG XSS 净化与多格式地图解析进通用草案流）；前端落地 `plugins/SvgMapPlayer.tsx`（缩放/平移、双子模式作答、Anki 单区高亮与内联条目编辑）、`importers/JetPunkImportPanel.tsx`（含本地 HTML 选择）并完善 `SideCardDrawer.tsx` 国家小卡渲染（ISO 徽章、国旗素材、带时间戳事实），新增 `tests/test_quiz_svg_map_plugin.py` 与 `tests/test_quiz_jetpunk_importer.py`。
- 落地 Memory Quiz 消费端作答引擎、纯 Python FSRS-5 排程与网格入口/作答/侧边小卡 UI（M3-3）：实现 `backend/modules/quiz/plugins/{base,text_recall}.py`（`QuestionTypePlugin` 抽象注册表与宽容拼写/别名匹配）、`scheduler.py`（纯 Python 零依赖 19 参数 FSRS-5 排程与 4 档间隔预测）、`runtime.py`（作答判定、历史记录、单题/整套入队、到期队列、评分与可恢复 `retired`）及 `importers/{base,json_package}.py`（标准 JSON 导入导出）；前端实现统一尺寸网格卡片入口与筛选/分组栏（`QuizToolPage.tsx`）、通用导入与草案校对弹窗（`QuizImportModal.tsx`）、Quiz/Anki 双模式作答页（`QuizPlayerView.tsx` + `TextRecallPlayer.tsx`）与防剧透侧边小卡抽屉（`SideCardDrawer.tsx`），新增 `tests/test_quiz_runtime_fsrs.py` 并通过全量测试与前端构建。
- 落地 Memory Quiz 统一入库闸门、私有小卡与受控领域 MCP（M3-2）：冻结 `backend/modules/quiz/schema.py`（`QuizImportPayload` v1 与防路径穿越校验），实现 `cards.py`（UUID 主键、多义消歧、结构化字段与 JSON/Markdown 导入导出）、`ingestion.py` 与 `drafts.py`（`create_new|new_version|reject` 冲突保护禁止静默覆盖、SQLite+磁盘双回滚、跨 Deck 同词自动共用 `card_id`、草案 CRUD 与 `quiz_import_audits` 审计），以及 `mcp_service.py` / `mcp_router.py`（`/api/mcp/quiz`）与 `scripts/heron_quiz_mcp_stdio.py`（直连 SQLite WAL 的零依赖 JSON-RPC 2.0 stdio 服务）。
- 落地 Memory Quiz 底座契约（M3-1）：`db.py` 幂等新增 8 张表（`quiz_decks`/`quiz_items`/`quiz_cards`/`quiz_card_aliases`/`quiz_attempts`/`review_cards`/`quiz_drafts`/`quiz_import_audits`），`config.py` 初始化 `workspaces/quiz/` 与 `assets/quiz/`，实现 `backend/modules/quiz/{storage,repository,router}.py`（Deck 创建即写 `deck.json`、只读探测、归档回滚与 4 选 1 恢复）、前端 `quiz` 模块注册与 `QuizToolPage.tsx` 占位页，并扩展 `test_data_contract_invariants.py` 与新增 `test_quiz_foundation.py`。
- 新增教材工作区安全改名接口 `PUT /api/modules/textbook/workspaces/{workspace_id}`（归一化标题唯一性校验 409、同步重命名目录与 `state.json`，异常完整回滚）及前端通用 `RenameModal`（考纲与教材顶部主标题旁统一重命名入口），并在考纲顶部「⋯ 更多」菜单新增「查看解析日志」集中弹窗。
- 落地考纲考点引用查询与安全删除/合并迁移 API（M1-5）：新增 `GET /api/modules/syllabus/{id}/points/{point_id}/references`（纯只读不建目录）与 `DELETE /api/modules/syllabus/{id}/points/{point_id}`（支持 `unbind` 解绑删除与 `migrate` 跨已绑定教材去重合并迁移，同步刷新 `mapping.json`、`syllabus_kp_links`、`parsed/syllabus.json`、`syllabus.json` v2 与 `Syllabus_Points.md`，中途异常完整回滚，保留 legacy 兼容路由）。
- 落地考纲三层数据模型与两段式逐 Part 解析引擎（M1-4）：SQLite 幂等新增 `syllabus_parts`、`syllabus_library_points`（全局不可变 `point_id` + `UNIQUE(part_id, code)`）、`syllabus_routes` 及 `syllabi` 扩展列并同步 `syllabus.json` v2；实现锚定 `pdf_page` 的 Stage 1 混合 Part 识别、Stage 2 确定性表格纠错预处理器（去错位子表头 / 恢复 `rowspan` 左移 / 合并无编号续行）、Topic 边界分块、单 Part 内去重、PUA/裸 LaTeX 修复、单 Part 局部重跑、非阻断式选修路线校验、按激活路线覆盖率与 M1 兼容物化（多 Part `<part_code>:<code>` + 透传 `point_id`），通过 Edexcel 9FM0 离线回归测试。
- 物理独立考纲后端模块 `backend/modules/syllabus/{library,parser,schemas,settings,router}.py`，暴露扁平化 `/api/modules/syllabus*` 路由与独立设置存储 `tool_settings['syllabus']`（首读为空平滑回退 `textbook` 默认值），并在前端实装可编辑 `SyllabusSettingsPanel` 与 `SyllabusToolPage` 默认配置读取（M1-3）。
- 新增数据目录与数据库格式单源契约文档 `agents_documents/DATA_SCHEMA.md`（挂载至 `AGENTS.md` / `README.md` / `MAINTENANCE.md`）与跨模块自动化巡检测试 `tests/test_data_contract_invariants.py`，防回归校验只读接口不建目录、半成品工作区/考纲删除必归档及可恢复性。
- 新增框架级「模块管理」页（`modules` / `ModuleManagerPage.tsx`），支持业务模块导航显隐开关、活跃工作区跳转与归档、归档 4 选 1 恢复冲突弹窗、彻底删除前关联 `chat_sessions` 预览（默认不勾选级联删除）与红色二次确认，以及详情页内嵌渲染模块自注册设置面板（抽离共享 `TextbookSettingsPanel` 并预留 `SyllabusSettingsPanel`）（M1-2）。
- 新增内置模块契约注册表 `backend/core/module_registry.py`（`ModuleManifest` 与只读/读写目录解析器）、归档侧车元数据 `.heron_archive.json`（兼容旧归档降级推断）以及 `/api/modules-manager/*` 归档列表、恢复冲突校验、4 选 1 安全恢复（含先归档覆盖与失败回滚）、关联会话预览与可选级联清理 API 及前端 `api.ts` 封装（M1-1）。
- 新增 Tauri 原生 `pick_file` 文件选择命令与 `hostBridge.pickFile()` / `isDesktop()`；桌面端的考纲与教材“选择文件”改走原生对话框并回填本地路径，浏览器开发模式保留 HTML 文件框回退。
- 教材页顶部新增红色“删除”按钮与二次确认，删除即将工作区目录归档到 `workspaces/textbook/ARCHIVED/<名称>_<时间戳>` 并从列表移除（保留绑定考纲与 Agent 会话）。

### Changed
- 扩展 `backend/core/agent_tools.py` 与 `backend/core/agent_harness.py`（M3-2）：支持按 `module_type == "quiz"` 向侧边栏 AgentDock 注入 3 个白名单 Memory Quiz 工具并补齐 `get_workspace_summary` 的 Deck 元数据读取。
- 泛化模块管理与恢复引擎（M3-1）：在 `backend/core/module_registry.py` 引入 `ModuleRestoreHandler` 抽象并彻底消除 `backend/routers/module_manager.py` 的 `textbook`/`syllabus` 硬编码，新增通用归档端点 `DELETE /api/modules-manager/modules/{module_id}/items/{item_id}`，同步泛化前端 `ModuleManagerPage.tsx` 与 `RestoreConflictModal.tsx`。
- 重构考纲前端 `SyllabusToolPage` 并拆分子组件（M1-5）：解析就绪后默认全宽浏览态（隐藏 Step 1~3，顶部仅在任务运行/失败时显示紧凑状态条），顶部降噪为「刷新 + 维护开关 + ⋯更多菜单」；新增选修路线切换/管理弹窗与非阻断校验提示条、按 Part 分组跨书覆盖率；维护态保留原 `SnapBoard` 布局 ID 并升级 `step2`（Stage 1 Part 草案编辑表与锚定 `pdf_page` 只读单页预览弹窗）、`step3`（单 Part 局部重跑与 `extract_warnings` 告警）及考点编辑表删除迁移弹窗。
- 前端 `api.ts` 考纲库接口统一切换至扁平化 `/api/modules/syllabus*` 前缀，后端保留 `/api/modules/textbook/syllabi*` 兼容路由与 `backend/modules/textbook/{syllabus_library,syllabus_parser}.py` 薄 re-export shim，同步清理废弃组件 `SyllabusLibraryModal.tsx`（M1-3）。
- 统一考纲库磁盘目录至 `workspaces/syllabus/`（归档于 `workspaces/syllabus/ARCHIVED/`），并在应用启动与数据目录迁移时自动幂等迁移历史 `syllabi/` 目录（含 `ARCHIVED/` 合并与 `source_file` / 绑定教材 `state.json` 路径重写）。
- 扩展前端 `moduleRegistry.ts`（`role`、`usesDirectorySidebar`、`usesAgentDock`、`togglable`、`workspaceContainerClass`、`settingsComponent?`）与 `appSettings.ts`（`hiddenModules`），消除 `App.tsx` 中全部 4 处 `"sessions"` 硬编码，改为由模块契约声明驱动壳层布局与显隐。
- 考纲删除改为归档到 `syllabi/ARCHIVED/<名称>_<时间戳>`（不再物理删除），随后解绑已绑定教材并删除 DB 记录；确认框同步说明归档语义。
- 考纲显式新建接口（`POST /syllabi`）与改名（`PUT /syllabi/{id}`）增加标题唯一性校验（trim + case-insensitive，冲突返回 409）；改名时同步重命名考纲目录、更新 `source_file`，并自动刷新绑定教材的 `state.json` / `parsed/syllabus.json` 中的路径与标题。

### Fixed
- 修复 M1 人工核验交互细节并沉淀至 `ui_design.md`：统一 `.form-row-aligned` 下拉框与旁侧按钮等高去阴影底边齐平；全局去除表格内按钮与紧凑小按钮的阴影与位移；`replace_syllabus_parts` 自动清理选修路线中已删除的失效 `part_id` 并将路线校验条全部中文化；精简步骤 2 Part 草案表（移除「分组」「Paper 编号」列、加宽 Part 编号框、全新考纲不再展示旧版 TOC 入口）；移除步骤 3 逐行「n 条告警」按钮改为顶部集中查看；考纲与教材顶部反馈条按当前工作区隔离并在成功时自动淡出。
- 修复考纲页删除未完成 Step 3 提取（新建/OCR/切分态）考纲时不归档、遗留孤儿目录的问题：`syllabus_dir()` 建目录即写初始 `syllabus.json` 归属标记、`find_syllabus_dir()` 对历史无 `syllabus.json` 目录增加无主同名回退、只读加载改为 `find_syllabus_dir()` 不再凭空建目录，并为 `SyllabusToolPage.tsx` 删除补齐 `try/catch` 状态与错误提示。
- 修复覆盖式归档恢复中途失败回滚时遗漏被置换教材子表行（`syllabus_points`、`knowledge_points`、`syllabus_kp_links`、`vault_documents`）的问题，并在 `safe_resolve_archive_dir` 中拒绝 Windows 含冒号归档名（M1-2）。
- 统一 `agent_tools.py::resolve_workspace_root` 与 `agent_chat.py::get_agent_tree` 走 `module_registry` 目录解析器，修复考纲 `Agents.md` 按旧 `syllabi/<id>` 解析不一致的问题，并确保只读树遍历不会创建空目录。
- 修复浅色模式考纲/教材覆盖条“目录级”段与图例显示为暗红/棕色的问题，固定为黄色 `#fbbf24`（深色模式保持不变）。
- 修复教材删除/考纲删除或改名在同步或后续步骤失败时可能留下半完成状态的问题：失败时回滚目录、DB 行与绑定工作区状态；删除不存在的考纲目录不再创建并归档空目录。
