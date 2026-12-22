# Sessions 模块 — 小地图（README）

> **一句话定位**：跨工作区 Agent 会话管理中心——用一个会话列表查找、整理和继续各模块工作区下的所有 LLM 会话，并在线创建/编辑工作区与虚拟文件夹两级的 `Agents.md` 指令文件。

## 核心入口文件

| 层级 | 路径 | 职责 |
| --- | --- | --- |
| 前端页面 | `frontend/src/modules/sessions/SessionManagerPage.tsx` | 会话管理主页面（注册为 `HERON_TABS` 的 `sessions`） |
| 会话列表 | `frontend/src/modules/sessions/SessionList.tsx`, `SessionRow.tsx`, `sessionListData.ts` | 排列、搜索、筛选、批量处理；纯数据逻辑在 `sessionListData.ts` |
| `Agents.md` 编辑器 | `frontend/src/modules/sessions/AgentsMdEditor.tsx` | 工作区/文件夹共用，负责读取、未保存修改与保存 |
| 复用的对话组件 | `frontend/src/components/framework/HarnessChatView.tsx` | 流式对话视图（与 `AgentDockPanel` 共享） |
| 后端路由 | `backend/routers/agent_chat.py` | `/api/agent/*` 会话树、会话 CRUD、流式对话与工作区/文件夹 `Agents.md` 读写路由 |
| 后端引擎 | `backend/core/agent_harness.py`, `backend/core/agent_tools.py` | 工作区沙箱多轮 SSE 执行、命令审批与工作区/文件夹 `Agents.md` 注入 |
| 自动化测试 | `tests/test_folders_storage_agent.py` | 文件夹、会话树、Agent Harness 与工作区/文件夹 `Agents.md` 接口测试 |
| 界面测试 | `frontend/ui-tests/sessions.test.mjs` | 会话管理页面 |

## 跨模块交互边界

- **与壳层联动**：在 `App.tsx` 中，当 `activeTab === "sessions"` 时会自动清空 `directoryReg` 与 `activeWorkspace`（隐藏公共 `DirectorySidebar` 并解绑右侧 `AgentDockPanel`，改由本页自带的会话列表 + 内嵌 `HarnessChatView` 承接）。
- **与业务模块解耦**：仅通过 `/api/agent/tree` 读取各模块工作区与文件夹元数据（含 `has_agents_md`），**不直接依赖** `textbook` 或 `syllabus` 的前端组件与业务流水线。

## Swarm 隔离提示

修改本模块 UI 或会话管理逻辑时，只需读本目录 `architecture.md` + `state.md`；**无需读取** `modules/textbook/*` 或 `modules/syllabus/*`。若改动共享组件 `HarnessChatView.tsx` 或 `/api/agent/*`，需在汇报中标注对 `AgentDockPanel` 的影响。
