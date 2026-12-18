# Sessions 模块 — 技术架构（Architecture）

> **去重声明**：不重复框架层与 Harness 引擎细节（见 `project_architecture.md`）。本文仅说明本模块复用的组件、双视图架构及专有交互流程。

## 1. 复用的框架能力（点名）

- **前端壳层与组件**：`HeronModuleProps`、`HarnessChatView`、`SessionCardStrip`、`MarkdownReader`、`ConfirmModal`、`useI18n`。
- **后端核心**：`HeronDB`（`chat_sessions`, `chat_messages`, `folders`, `workspaces`, `syllabi`）、`agent_harness.py`、`agent_tools.py`（`read_agents_md` / `resolve_workspace_root`）。

## 2. 页面双区结构与状态流

1. **左侧三级导航树（Module → Folder → Workspace → Sessions）**：
   - 数据源：`GET /api/agent/tree?include_archived=<bool>`，按 `textbook`、`syllabus` 等模块分组展示文件夹与工作区及其下属会话。
   - 维护本地展开状态（`expandedModules`、`expandedFolders`、`expandedWorkspaces`）与归档筛选开关 `showArchived`。
2. **右侧工作区详情双标签（`detailTab: "chat" | "agentsMd"`）**：
   - **`chat` 标签**：顶部 `SessionCardStrip` 管理当前选中工作区的会话切换/新建/归档/删除，下方直接嵌入 `HarnessChatView` 进行 SSE 流式对话与工具命令审批。
   - **`agentsMd` 标签**：通过 `GET/PUT /api/agent/agents-md` 读取或保存该工作区根目录下的 `Agents.md`；若尚不存在，提供一键套用内置 `AGENTS_MD_TEMPLATE` 创建，并支持编辑/Markdown 预览。该文件会在该工作区所有新对话中自动注入 `agent_harness.build_llm_messages()`。

## 3. 使用的 API 路由（前缀 `/api/agent`）

- 导航树：`GET /tree`
- 会话管理：`GET/POST /sessions`、`PATCH/DELETE /sessions/{session_id}`、`GET /sessions/{session_id}/messages`
- 对话与审批：`POST /sessions/{session_id}/stream`、`POST /sessions/{session_id}/approve-command`、`GET /presets`
- 工作区指令：`GET/PUT /agents-md`
