# Sessions 模块 — 技术架构（Architecture）

> **去重声明**：不重复框架层与 Harness 引擎细节（见 `project_architecture.md`）。本文仅说明本模块复用的组件、双视图架构及专有交互流程。

## 1. 复用的框架能力（点名）

- **前端壳层与组件**：`HeronModuleProps`、`HarnessChatView`、`SessionCardStrip`、`MarkdownReader`、`ConfirmModal`、`useI18n`。
- **后端核心**：`HeronDB`（`chat_sessions`, `chat_messages`, `folders`, `workspaces`, `syllabi`）、`agent_harness.py`、`agent_tools.py`（工作区/文件夹 `Agents.md` 路径解析与读写、`resolve_workspace_root`）。

## 2. 页面双区结构与状态流

1. **左侧三级导航树（Module → Folder → Workspace → Sessions）**：
   - 数据源：`GET /api/agent/tree?include_archived=<bool>`，按 `textbook`、`syllabus` 等模块分组展示文件夹与工作区及其下属会话；`folder.has_agents_md` 为 `true` 时在文件夹行显示 `Agents.md` 徽标。
   - 维护本地展开状态（`expandedModules`、`expandedFolders`、`expandedWorkspaces`）与归档筛选开关 `showArchived`。
   - 点击文件夹行选中该文件夹目标，独立 caret 按钮仅切换展开/折叠；点击工作区行或会话项则选中工作区目标。
2. **右侧详情按选中目标分派（`workspace` / `folder`）**：
   - **选中文件夹**：不加载会话列表、不渲染 chat；头部显示文件夹名、模块徽标与文件夹徽标，主体直接复用 `Agents.md` 编辑器。
   - **选中工作区**：双标签（`detailTab: "chat" | "agentsMd"`）。`chat` 标签由 `SessionCardStrip` 管理当前工作区会话，下方嵌入 `HarnessChatView` 进行 SSE 流式对话与工具命令审批；`agentsMd` 标签通过 `GET/PUT /api/agent/agents-md` 读写工作区根目录 `Agents.md`。
3. **`Agents.md` 编辑器（工作区/文件夹共用）**：
   - 读取对应目标的 `Agents.md`；若尚不存在，提供一键套用内置 `AGENTS_MD_TEMPLATE` 创建，并支持编辑/Markdown 预览；空态文案按工作区/文件夹区分。
   - 保存后刷新会话树，以更新 `has_agents_md` 徽标。
   - 文件夹级 `Agents.md` 存放于 `data_root/folders/<module_type>/<folder_id>/Agents.md`，注入顺序为基础约束 → 文件夹 `Agents.md` → 工作区 `Agents.md` → preset（工作区优先）。

## 3. 使用的 API 路由（前缀 `/api/agent`）

- 导航树：`GET /tree`
- 会话管理：`GET/POST /sessions`、`PATCH/DELETE /sessions/{session_id}`、`GET /sessions/{session_id}/messages`
- 对话与审批：`POST /sessions/{session_id}/stream`、`POST /sessions/{session_id}/approve-command`、`GET /presets`
- 工作区指令：`GET/PUT /agents-md`
- 文件夹指令：`GET/PUT /folder-agents-md`（GET query `module_type` + `folder_id`；PUT body `module_type` + `folder_id` + `content`；响应含 `module_type`、`folder_id`、`exists`、`path`、`content`）
