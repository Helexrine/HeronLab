# HeronLab 框架层技术架构（Project Architecture）

> **边界**：本文仅描述 HeronLab **框架本身**与**跨模块共享契约**。具体业务模块内部实现见 `modules/<name>/README.md`。涉及底层权衡原因见 `decisions/README.md`。

## 1. 进程拓扑与技术栈

- **桌面壳（Tauri v2 / Rust）**：`src-tauri/src/lib.rs`、`src-tauri/src/main.rs`、`src-tauri/tauri.conf.json`
  - 启动时绑定随机空闲端口（`find_free_port`），拉起 PyInstaller 打包的 FastAPI 侧车 `heron-backend.exe`（开发态连本地 `127.0.0.1:8787`），通过 Tauri Command `get_backend_url` 暴露给前端。
  - 开屏页：`setup` 不等后端，窗口先隐藏，`index.html` 里的开屏页画好后显示；`frontend/src/splash.ts` 轮询 `backend_status` 走进度条。阶段分界是 `sidecar_entry.py` 打印的 `[HeronLab] stage: data`，各次用时写入指针目录的 `startup.log`。
  - 图标：形状定义在 `scripts/generate_icons.py`，运行后生成 `src-tauri/icons/` 与 `frontend/src/assets/brand/heron-mark.svg`，不要手改产物。`lib.rs` 启动时按屏幕缩放从 `icon.ico` 取标题栏与任务栏图标，因为 Tauri 默认只用最大的一张。
  - 提供 Windows 原生系统能力：`list_system_fonts`、`pick_folder`（PowerShell STA 文件夹选择框）、`pick_file`（PowerShell STA 原生文件选择框；应用常以管理员权限运行，WebView2 的 HTML 文件框不可用，桌面端文件选择统一走 `pick_file` + 后端 `import-local`）、`send_notification`（`tauri-plugin-notification`，Windows 默认播放 `Default` 通知音；浏览器端回退 Web Notification API）。
  - 读取与 `heronlab.exe` 同级的 `data_root_pointer.json` 定位母数据目录（详见 `decisions/ADR-001`）。
- **后端（Python 3.11+ / FastAPI / SQLite）**：入口 `backend/main.py`（`create_app`）、侧车入口 `backend/sidecar_entry.py`。
- **前端（React + TypeScript + Vite）**：入口 `frontend/src/main.tsx` → `frontend/src/App.tsx`，通过 `frontend/src/api/hostBridge.ts` 与 `frontend/src/api.ts`（汇总框架的 `frontend/src/api/*.ts`；各模块的请求在 `modules/<id>/api.ts`，见 `ADR-019`）访问后端；样式采用两层模块化（`main.tsx` 优先加载 `styles.css` 汇总的 `styles/*.css` 全局层，各业务模块样式留在 `modules/<name>/*.css` 并由 `tests/test_css_contract.py` 约束零硬编码颜色与字体）。

## 2. 后端框架层（`backend/core/` + `backend/routers/`）

### 核心基础设施（`backend/core/`）
| 模块 | 职责 |
| --- | --- |
| `config.py` | 解析 `HERON_DATA_ROOT` / `data_root_pointer.json` / 默认 `heron_data`，初始化 `workspaces/{textbook,syllabus,quiz,past_papers,video_notes,external}`、`assets/quiz`、`presets/`、`folders/` 骨架；禁止磁盘根目录。 |
| `db.py` & `db_parts/` | `HeronDB` 线程安全 SQLite 封装（拆分为 `schema` / `settings_profiles` / `workspaces` / `chat`，只含框架自己的表；各模块的表由 manifest 的 `tables` 声明并在打开数据库时建好，见 `ADR-018`，完整清单见 `DATA_SCHEMA.md`），支持幂等列迁移、`rebind_data_root`、保留原 ID 恢复与按 `(module_type, workspace_id)` 批量删会话。 |
| `mapping_store.py` | 跨模块共享映射仓储（`ADR-007`）：统一收口 `knowledge_mappings` 的 `upsert_mappings`、`get_mapping`、`list_by_target`、`list_by_source`、`count_by_targets`、`update_status`、`mark_chapter_mappings_stale`、`delete_by_target`、`delete_by_source`、`migrate_target`、`distribute_mappings_conn` 与 `summarize_source_references`。 |
| `mcp.py` | 让外部 AI 推送数据的 MCP 协议部分（JSON-RPC、HTTP 路由、stdio 循环）；工具由模块提供，测验与题库共用；经 `handle_module_jsonrpc` 与 `http_router(module_id=...)` 实时按 `global_settings.mcp_tools.<module_id>` 过滤 `tools/list`、`GET /tools` 并拦截禁用工具返回 `TOOL_DISABLED`。 |
| `text_check.py` | 文字核对：存疑的统一格式、决定与显示文字、AI 没说的改动；只处理内存数据（`frameworks/text_check.md`）。 |
| `materials.py` & `materials_api.py` | 材料接口：来源模块声明 `MaterialSource`，目标模块声明 `MappingTarget`，统一经 `/api/materials/*` 读取（`frameworks/materials.md`、`ADR-014`）。 |
| `material_agent_tools.py` | 共享 3 步渐进式只读材料检索工具组（`materials_list_sources` / `materials_search_items` / `materials_read_item`），严格经 `materials.py` 读取（零业务模块导入），仅自动装配给声明了 `mapping_target` 的模块，支持同轮 `turn_state` 缓存与指定书目校验。 |
| `mapping_review.py` | 映射审核：审核记录的存取、AI 提议、批准规则与写入映射表（`frameworks/mapping_review.md`）。 |
| `import_sources.py` | 导入来源：模块声明有哪些来源，用户可逐个停用，停用后不再接收新内容（`frameworks/import_sources.md`）。 |
| `material_items.py` | 教材小节、条目与识别存疑的文件读写，由教材模块使用；其它模块经材料接口读取。 |
| `review.py` & `review_fsrs.py` | 各模块共用的间隔复习排期（`ADR-013`，用法见 `frameworks/review.md`）：FSRS-5、每日上限、今天的队列、撤销，以及随条目删除、合并、换编号的处理。 |
| `paddle_service.py` & `paddle_vl_worker.py` | 全应用共用一个常驻的 PaddleOCR 工作进程：模型只加载一次，串行处理，闲置自动结束，取消、出错或退出时一起结束。脚本由用户的 PaddleOCR 环境里的 Python 运行，不导入任何 HeronLab 代码，打包时作为数据文件带上。 |
| `module_registry.py` | 模块契约 `ModuleManifest` 与注册表。各模块在 `backend/modules/<id>/manifest.py` 自我声明（`role`、所用框架 `uses`、`api_prefix`、能力标志、工作区列表、目录解析器、归档/恢复处理器、存储路径改写），内置清单只列在 `backend/modules/builtin.py`；`agent`（`ModuleAgentCapability`：工作区摘要、预设目标、工具定义/规格 `tool_specs`、共享工具默认覆盖 `default_shared_tool_overrides`、允许引擎 `supported_engines` 与 `supports_chat_engine`、干跑预检 `prepare_tool_call`、`format_ui_context` 与执行）和 `get_attention`（`ModuleAttention`：待办数量与是否提醒）同样由模块声明，`to_public_dict()` 暴露 `has_mcp` / `has_ai_tools` / `supported_engines`（详见 `decisions/ADR-005`、`ADR-008`）。 |
| `agent_tool_policy.py` | 统一管理每模块的 4 类工具元数据与策略差量（`global_settings` 键 `agent_tools.<module_id>`、`mcp_tools.<module_id>`）：模块专属工具、共享文件工具、共享材料检索工具（仅 `mapping_target` 模块）与外部 MCP 工具；强制 `min_policy="ask"` 不可降级，`run_command` 按「模块覆盖 → `default_shared_tool_overrides` → 请求 `command_policy`」回退避免升级放宽权限。 |
| `text_models.py` | 用同一个接口向 API 模型或本机 Claude Code 要一段文字或 JSON；Claude Code 不带工具、不保存会话，取消时结束进程。 |
| `speech.py` & `speech_api.py` | 各模块共用的语音识别设置：本机 Whisper（定位运行环境、列出模型、检测显卡），或任何 OpenAI 格式的 `/audio/transcriptions` 接口（模型不返回时间时按约 30 秒切段）；设置存于 `global_settings.speech`，优先于运行环境自带的 `config.json`，且不改写该文件。 |
| `agent_harness.py` & `agent_run_manager.py` & `agent_tools.py` | 工作区级后台多轮流式 SSE Agent（`agent_max_steps` 默认 12 可配置、0 不限）：独立 `asyncio.Task` + 有序事件缓冲支持切页不中断与断线续接、显式 `/cancel`；将工具调用严格沙箱化在单个工作区目录内，按“文件夹 `Agents.md` → 工作区 `Agents.md`”顺序注入并附加所属模块声明的摘要、预设目标与工具，支持瞬态 `ui_context`（仅挂当轮最后一条 `user` 消息，不落库、不动 `system_prompt`；`ui_context` 为空时仍调用 `format_ui_context`）与当前轮工具输出 12000 字符保留（历史轮 `MAX_HISTORY_TOOL_CHARS = 4000` 并附前置截断提示）；空工具列表省略 `tools` 字段防 400；抽取引擎无关 `run_tool_invocation_stream` / `invoke_agent_tool` 串联「策略 → `prepare_tool_call` → 风险审批（含 `ApprovalDecision` 拒因与 `risk_level`/`warnings`/`operations`/`diffs` 持久化回放）→ 批准后策略复核 → 执行」与 `workspace_mutated` 实时刷新透传；出站历史剥离 CoT（DeepSeek 思考模式除外），每步 usage 经 SSE `usage` 事件推送并持久化。 |
| `agent_mcp_bridge.py` | 面向外部对话引擎的单轮临时回环 HTTP MCP 桥（`/api/agent/mcp`）：以一次性 Bearer 令牌绑定 `(session_id, module_type, workspace_id, ws_root)`，仅暴露已启用的非文件 HeronLab 工具（排除 `SHARED_FILE_TOOL_SPECS`），经 `invoke_agent_tool` 复用统一策略、审批、护栏与 `workspace_mutated`；`Accept: text/event-stream` 时推送 `: keepalive` 防长审批超时，结束/取消/异常即刻吊销。 |
| `chat_engines/` | 对话引擎（`ChatEngine`：`probe` / `run_turn`）：`api` 为上述自有执行循环，`claude_code` 以只读文件权限（`--restricted`、`--strict-mcp-config`、`--tools Read,Glob,Grep`、`--permission-mode dontAsk`）运行用户本机的 Claude Code，并在有已启用非文件工具时通过 `agent_mcp_bridge` 按轮挂载 `--mcp-config` 与 `--allowedTools mcp__heron__*`（瞬态 `ui_context` 追加至当轮提示词末尾）。会话的 `engine_id` 决定由谁回复，首条消息后不可更改（`ADR-010`）。 |
| `process_tree.py` | 启动外部程序并能结束整个进程树（取消、应用退出时），Windows 下不弹窗口。 |
| `page_anchors.py` & `workspace_state.py` | 教材与考纲共用：Markdown 页码锚点切分；教材工作区 `state.json` 的原子读写。 |
| `reasoning_effort.py` | API 模型的思考强度：按服务商文档列出各模型支持的档位（未列出的不显示、不发送），会话设置优先于模型配置。新增服务商在此登记；Claude Code 的档位由其引擎声明。 |
| `llm_client.py` | 统一 OpenAI-compatible 异步/同步调用与并发控制。 |
| `ocr_providers.py` & `mineru_manager.py` | 多 OCR 引擎适配（含 MinerU 4.1.7 `middle_json` 解析与本地服务进程生命周期管理，在 `lifespan` 关闭时 `stop_all()`）。 |
| `local_access.py` | 本机访问守卫（纯 ASGI 中间件，不缓冲 SSE）：拒绝非白名单 `Origin` 与非本机 `Host` 的请求；额外主机名经环境变量 `HERON_ALLOWED_HOSTS`（逗号分隔）放行。 |
| `jobs.py` | 内存异步任务队列与实时 Reasoning Trace 缓冲；长耗时步骤用 `job_manager.reporter(job)` 汇报阶段与进度，取消也由它触发。 |
| `archive.py` | 删除工作区/考纲时将目录移入对应 `ARCHIVED` 目录（追加 `YYYYMMDD-HHMMSS` 时间戳及冲突后缀）并写入 `.heron_archive.json` 侧车元数据，按模块声明附带 `.heron_archive_state.json` 数据库行；提供旧归档降级推断与防路径穿越的归档列举/解析。 |
| `workspace_rows.py` | 使用 `workspaces` 表的模块共用：归档并删除行（失败回滚）、恢复原行、迁移母目录时只改写本模块的路径。 |
| `storage_migrator.py` | 母数据目录与 Obsidian Vault 路径迁移（含 `workspaces` / `assets` 等子目录与 DB 内的工作区、卡组路径；原子切换指针并重绑 `HeronDB`）。 |
| `vault_publisher.py` | Mother/Child 发布契约：仅读取工作区 `output/manifest.json`，向 Obsidian Vault 同步文档与图片；覆盖前强制校验目标文件头含 `heron_managed: true`（详见 `decisions/ADR-002`）。 |

### 全局路由（`backend/routers/`）
- `/api/health`（`backend/main.py`）：健康检查与模块列表。
- `/api/installed-modules`（`backend/core/installed_modules.py`）：单独安装的模块及其页面文件（`ADR-009`）。
- `/api/global/*`（`global_settings.py`）：存储路径与迁移、原生选文件夹、LLM Profile CRUD/测试、OCR Profile CRUD/测试与本地服务启停、语音识别设置与检测（`/speech`、`/speech/check`）。
- `/api/jobs/*`（`jobs.py`）：后台任务查询与 Reasoning Trace 列表/清空。
- `/api/folders/*`（`folders.py`）：各模块左侧目录文件夹 CRUD 与拖拽重排（`/reorder`）。
- `/api/agent/*`（`agent_chat.py`、`agent_mcp_bridge.py`）：跨工作区树 `/tree`（经 `module_registry` 只读解析目录与 `has_agents_md`）、会话 CRUD、引擎状态 `/engines`、消息查询、流式 `/sessions/{id}/stream`（支持可选 `ui_context`）、审批 `/approve-command` & `/approve-tool`（支持可选 `reason`）、临时回环 HTTP MCP 桥 `/mcp`（一次性 Bearer 令牌）、预设目标 `/presets`、工作区与文件夹 `Agents.md` 读写（`/agents-md`、`/folder-agents-md`）。
- `/api/modules-manager/*`（`module_manager.py`）：各模块待办汇总 `/attention`、全泛化（零模块 ID 硬编码）的内置模块及活跃/归档工作区列表、通用归档（`DELETE /modules/{id}/items/{item_id}`）、恢复冲突校验（`check-restore`）、4 选 1 归档恢复（含安全先归档再覆盖与失败回滚）、关联 `chat_sessions` 预览与可选级联清理，以及 AI 工具与 MCP 策略管理接口（`GET/PATCH /modules/{id}/ai-tools`、`POST /modules/{id}/ai-tools/reset`）。

## 3. 前端框架壳层（`frontend/src/`）

### 壳层布局与组件（`components/framework/`）
- **主壳层（`App.tsx`）**：管理 `activeTab`、日/夜主题与 4 角色本地字体（`settings/appSettings.ts`，含 `hiddenModules`）、中英双语（`i18n/index.ts` 汇总框架的 `i18n/locales/*.ts`；各模块的 `modules/<id>/locale.ts` 由 `moduleRegistry.ts` 登记）、全局 Reasoning 轮询与 `reloadToken`（存储迁移后刷新）；基于 `moduleRegistry.ts` 的声明式契约（`navigationMode`、`attention`、`usesAgentDock`、`togglable`、`workspaceContainerClass`、`settingsComponent?`）控制模块导航显隐与侧栏/停靠栏挂载，支持 `onNavigateTab(tabId, workspaceId?)` 与 `initialWorkspaceId` 跨页定向跳转（跳转前用 `isTabVisible(tabId)` 判断目标是否打开），无模块 ID 硬编码。
- **模块管理框架页（`modules/module_manager/ModuleManagerPage.tsx`）**：与 `sessions` 并列的框架级页面（`id: "modules"`），提供业务模块导航显隐开关、模块详情内的活跃/归档工作区管理、Windows 风格 4 选 1 恢复冲突弹窗（`RestoreConflictModal.tsx`）、彻底删除前关联会话预览与红色二次确认弹窗（`ArchivePurgeModal.tsx`）、内嵌渲染各模块自注册的 `settingsComponent`，以及「AI 工具」标签页（`ModuleAiToolsTab.tsx`：分模块内置 / 共享框架 / 对外 MCP 三组管理开关与策略、复制客户端配置 JSON 与恢复默认）。
- **双模式导航**：`LeftModuleRail.tsx`（左侧竖栏）与 `TopModuleBar.tsx`（顶部横栏），由 `settings.navLayout` 切换；顶栏 `.topbar-inner` 全宽贴合窗口，顶部功能条悬停非当前标签时同时保留当前标签并展开悬停目标，并支持与左侧功能栏共享顺序持久化的长按拖拽排序。
- **共享目录侧栏（`DirectorySidebar.tsx`）**：各业务页面通过 `registerDirectory(reg)` 向壳层注册当前模块的工作区/条目列表、文件夹分组与指针拖拽排序，无需重复造侧栏；外框（标题栏、折叠、悬停临时展开、点击锁定、拖动调宽）在 `SidebarFrame.tsx`，知识图谱的大纲与会话管理也用它，宽度与折叠状态全局共用。这两处的列表共用 `SidebarGroup.tsx`（分组标题）、`SidebarRow.tsx`（列表行）、`SidebarViewSwitch.tsx`（视图切换）、`useListPrefs.ts`（记住视图与折叠）和 `SidebarList.css`。
- **功能区导航模式**：模块用 `navigationMode` 声明 `directory`（左侧目录栏）、`grid`（页面内网格 `GridNavigator.tsx`）或 `none`；两种视图共用 `NavigationRegistration` 数据与 `useFolderBoard.ts` 的文件夹增删改、排序和拖拽逻辑。
- **统一页面外壳**：`PageHeader.tsx`（返回、标题、重命名、刷新、常用操作、`⋯` 低频菜单、反馈）、`JobBanner.tsx`（任务进度与停止）、`UndoToastHost.tsx`（撤销提示，配 `undo.ts`，在 `App.tsx` 挂载一次）、`ModuleAttention.tsx`（导航角标与「消息」里的待办，数据来自 `/attention`）、`MessageCenter.tsx`（右上角「消息」：权限申请、回复、后台任务、待办；非 `normal` 风险申请隐藏「允许」，仅留「拒绝」与「看详情」）。
- **右侧 LLM 交互坞（`AgentDockPanel.tsx` + `HarnessChatView.tsx` + `SessionCardStrip.tsx`）**：绑定当前 `activeWorkspace`（并支持透传瞬态 `uiContext`），提供多会话卡片条、模型与对话引擎选择（`EngineOptions.tsx`，支持模块 `supportedEngines` 禁用与自动回退）、SSE 流式对话、工具调用与结构化审批卡（`ToolApprovalCard.tsx`：风险横幅、警示、操作清单、可折叠行级 diff、拒绝并附修改意见）；`HarnessChatView.tsx` 与「模块管理 › AI 工具」双向联动当前模块的 `run_command` 策略，职责拆入 `components/framework/chat/`（`chatFormatters.ts`、`useHarnessChatStream.ts`、`ChatMessageList.tsx`（含通用 `POST /api/*` `undo_actions` 按钮条）、`ToolApprovalCard.tsx`、`ChatComposer.tsx`）；对话栏 Token 用量来自后端实时采集与消息持久化。
- **可拖拽重组面板（`SnapBoard.tsx`）**：基于 `full` / `split` 行模型与指针拖拽（左/右/中/上下边吸附）；`split` 的每一列可上下叠放多个面板，列宽与上下高度由 `SnapSplitter.tsx` 分隔条调整，含叠放列的行铺满页面剩余高度、各面板独立滚动；布局计算在 `snapLayout.ts`，结果按 `boardId` 持久化在 `localStorage`（前缀 `heron.snapBoard.v1.`，详见 `decisions/ADR-003`）。
- **壳层宽度预算**：目录栏、工作区、LLM 停靠栏均可在空间不足时收缩，最小宽度分别为 240 / 240 / 260px；工作区按实际内容宽度（ResizeObserver 的 760 / 560 / 360px 断点）而非视口宽度切换分栏、标题和表单布局。工作区不能使用 CSS size containment，因为其中的弹窗依赖相对视口定位。
- **跨模块原页侧挂（`SidecarPageCard.tsx` + `ResizeCorner.tsx` + `ZoomPane.tsx`）**：模块无关的 PDF 原页侧挂卡片（翻页、缩放、固定、拖拽改尺寸、可选裁图与无 PDF 回退），供知识图谱与考纲导图共用。

### 共享通用组件（`frontend/src/components/`）
`SettingsModal.tsx`（通用/主题字体/存储/大模型/OCR/语音识别分页设置；模块可用 `onOpenModelSettings(page)` 直接打开某一页）、`LlmModelsPanel.tsx`（大模型页：API 模型与本机程序；新增本机程序时在其 `ENGINE_PANELS` 登记设置面板）、`LocalEngineList.tsx`、`ClaudeCodePanel.tsx`、`OcrProfilesPanel.tsx`、`SpeechPanel.tsx`、`MarkdownReader.tsx`（桌面端仅在渲染层把 `/api/...` 图片地址解析到后端 URL）、`TaskProgressCenter.tsx`、`ReasoningPanel.tsx`、`FilePickerInput.tsx`（桌面端调用 `pick_file` 并回填本地路径，浏览器开发态回退 HTML 文件框）、`FontPicker.tsx`、`CustomSelect.tsx`、`ModalDialog.tsx`（经 `createPortal(..., document.body)` 挂载防 `transform` 祖先困住定位；`ConfirmModal.tsx` 与 `RenameModal.tsx` 基于它）、`CoverageProgress.tsx`（考纲/教材共享的跨书覆盖分段条，目录级固定为黄色 `#fbbf24`）。

## 4. 可插拔模块注册契约

- 后端在 `backend/modules/<id>/manifest.py` 声明 `ModuleManifest`，前端在 `frontend/src/modules/<id>/module.tsx` 声明 `HeronTabModule`，由 `moduleRegistry.ts` 汇总成 `HERON_TABS`；`main.py` 与 `App.tsx` 只按注册表工作，不写业务模块名。步骤、可用框架和禁止事项见 `NEW_MODULE.md`。
- 单独安装的模块（`.heronmod`）由 `backend/core/installed_modules.py` 与 `frontend/src/installedModules.ts` 在启动时加载；出错的不用，应用照常启动（`ADR-009`）。
- 模块在 `uses` 里写明所用框架，名字取自 `module_registry.py` 的 `FRAMEWORKS`（`ADR-012`）。
- `tests/test_module_contract.py` 守护：模块之间不互相导入、框架不导入模块、`uses` 与代码一致、前后端登记一致、拿掉任一模块仍能启动。

## 5. 开发、测试与构建速查（工作目录：`HeronLab/`）

```powershell
# 后端单元测试
.\.venv\Scripts\python.exe -m pytest -v

# 界面测试（先构建前端；真实后端 + 临时数据，使用本机 Edge/Chrome 无头运行）
cd frontend; npm run build; npm run test:ui; cd ..

# 开发态启动（两终端）
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8787 --reload
.\frontend\node_modules\.bin\tauri.cmd dev

# 完整桌面发布构建（顺序固定）
cd frontend; npm run build; cd ..
.\.venv\Scripts\python.exe .\scripts\build_sidecar.py
.\frontend\node_modules\.bin\tauri.cmd build
```
