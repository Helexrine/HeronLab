# Sessions 模块 — 技术架构（Architecture）

> **去重声明**：不重复框架层与 Harness 引擎细节（见 `project_architecture.md`）。本文仅说明本模块复用的组件、双视图架构及专有交互流程。

## 1. 复用的框架能力（点名）

- **前端壳层与组件**：`HeronModuleProps`、`HarnessChatView`、`CustomSelect`、`MarkdownReader`、`ConfirmModal`、`useI18n`。
- **后端核心**：`HeronDB`（`chat_sessions`, `chat_messages`, `folders`, `workspaces`, `syllabi`）、`agent_harness.py`、`agent_tools.py`（工作区/文件夹 `Agents.md` 路径解析与读写、`resolve_workspace_root`）。

## 2. 页面双栏结构与状态流

1. **全高双栏骨架（左侧列表栏 + 右侧详情）**：
   - 壳层在 sessions 标签为 `<main>` 附加 `container--sessions`（清空内边距并禁用外层滚动）；`.sessions-page-split` 以 flex 填满工作区高度。本页自行渲染左栏，不注册全局 `DirectorySidebar`。
   - 左栏可折叠至 48px、可拖动调宽（`useSidebarWidth.ts`，存于 `localStorage` 的 `heron.sessionsSidebar.v1`）；`workspace--narrow` 下展开态改为上下布局。
2. **会话列表**：
   - 唯一数据源是 `GET /api/agent/tree`，前端摊平后排序和筛选；只有查看已归档或自动处理记录时才带 `include_archived=true`。较早发出的请求晚到时会被丢弃。
   - 「最近」按 `updated_at` 倒序；「按工作区」按模块 → 文件夹 → 工作区分组，分组标题可折叠、打开 `Agents.md`、新建会话。排列方式与折叠状态存于 `heron.sessionList.v1`。
   - 会话类型三选一：对话、已归档、自动处理记录（`kind = pipeline_trace`，只读）。搜索匹配标题与工作区名。更改筛选会清空批量勾选，避免处理到看不见的会话。
   - 归档、取消归档和删除（单条与批量）都走 `POST /sessions/batch`；删除前先停止运行。
3. **右侧详情**：
   - 工作区有「会话」「Agents.md」两个标签，文件夹只有 `Agents.md`。新建会话只打开空白对话，发出第一条消息时才写入数据库。
   - 运行状态、通知跳转（`activeRuns`、`initialSessionId`）由 `App.tsx` 传入，本页不另行轮询；当前查看的会话经 `onActiveSessionChange` 上报，不再弹通知。
4. **`Agents.md` 编辑器（工作区/文件夹共用）**：
   - 组件为 `AgentsMdEditor.tsx`，每个目标一个实例（以目标为 `key`）。未保存的修改按目标留在内存中，切换目标或标签后仍在，直到保存、放弃或退出应用；读取失败时不显示编辑器，避免空内容覆盖原文件。
   - 读取对应目标的 `Agents.md`；若尚不存在，提供一键套用内置 `AGENTS_MD_TEMPLATE` 创建，并支持编辑/Markdown 预览；空态文案按工作区/文件夹区分。
   - 保存后刷新列表，以更新 `has_agents_md` 徽标。
   - 文件夹级 `Agents.md` 存放于 `data_root/folders/<module_type>/<folder_id>/Agents.md`，注入顺序为基础约束 → 文件夹 `Agents.md` → 工作区 `Agents.md` → preset（工作区优先）。

## 3. 使用的 API 路由（前缀 `/api/agent`）

- 导航树：`GET /tree`
- 会话管理：`GET/POST /sessions`、`PATCH/DELETE /sessions/{session_id}`、`POST /sessions/batch`（`session_ids` + `archive | unarchive | delete`）、`GET /sessions/{session_id}/messages`
- 对话引擎：`GET /engines`（状态与设置）、`PUT /engines/{engine_id}/settings`；`POST /sessions` 可带 `engine_id`，`PATCH` 仅在会话没有消息时可改
- 对话与审批：`POST /sessions/{session_id}/stream`、`POST /sessions/{session_id}/approve-command`、`GET /presets`
- 工作区指令：`GET/PUT /agents-md`
- 文件夹指令：`GET/PUT /folder-agents-md`（GET query `module_type` + `folder_id`；PUT body `module_type` + `folder_id` + `content`；响应含 `module_type`、`folder_id`、`exists`、`path`、`content`）
