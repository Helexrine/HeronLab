# 会话管理（`modules/sessions`）

> 集中浏览所有工作区的 AI 会话，继续对话，并编辑工作区与文件夹两级的 `Agents.md`。属于框架页面，没有自己的后端模块。

**现状**：已可用；页面将改为以会话列表为中心，见 Pending。

## 从哪里看代码

| 要改什么 | 从这里开始 |
| --- | --- |
| 页面（左侧会话树 + 右侧详情） | `frontend/src/modules/sessions/SessionManagerPage.tsx` |
| `Agents.md` 编辑器 | `frontend/src/modules/sessions/AgentsMdEditor.tsx` |
| 对话视图与会话卡片条 | `frontend/src/components/framework/HarnessChatView.tsx`、`SessionCardStrip.tsx`（与侧边 `AgentDockPanel` 共用） |
| 接口 | `backend/routers/agent_chat.py`（`/api/agent/*`） |
| 对话执行与 `Agents.md` 注入 | `backend/core/agent_harness.py`、`agent_tools.py`、`agent_run_manager.py` |
| 测试 | `tests/test_agent_sessions.py`、`test_folders_storage_agent.py`、`test_agent_background_runs.py`、`frontend/ui-tests/sessions.test.mjs` |

## 不能违反的边界

1. **不依赖业务模块**：工作区与文件夹只从 `GET /api/agent/tree` 读取。
2. **改共用组件要验两处**：`HarnessChatView`、`SessionCardStrip` 同时用于本页和侧边 `AgentDockPanel`。
3. **`Agents.md` 注入顺序**：基础约束 → 文件夹 → 工作区 → 预设目标，后者可补充或覆盖前者。文件夹级文件在 `folders/<模块>/<文件夹>/Agents.md`；未分组的工作区不注入文件夹级内容。
4. **`Agents.md` 不能被空内容覆盖**：读取失败时不显示编辑器；未保存的修改按目标留在内存中，切换后仍在。
5. **对话引擎首条消息后不可更改**（`ADR-010`）。

## 已知坑点

- 业务流水线每次调用模型都会存一条 `kind = pipeline_trace` 的只读会话。列表默认不显示；新增会话列表时同样要按 `kind` 过滤。
- 本页自己渲染会话树：`App.tsx` 切到本页时会清空 `directoryReg` 与 `activeWorkspace`，不要再调用 `registerDirectory`。
- `selectedTarget` 可能是文件夹，此时没有会话列表和对话，不要假设一定有 `workspace`。
- 全高布局依赖 `App.tsx` 给 `<main>` 加的 `container--sessions`；窄屏（`workspace--narrow`）改为上下排列。改壳层容器或断点时要一起检查本页。
- 文件夹行依赖 `.sessions-tree-folder-row` 与 `.is-selected`，行内展开按钮用 `stopPropagation` 隔离点击。

## Pending

- [ ] 会话管理页改为以会话列表为中心（用户已同意）：左侧单一列表按最近对话排序或按工作区分组，显示工作区、时间、模型；标题搜索、模块/归档/自动处理记录筛选；行内改名、归档、删除与批量处理；去掉右侧卡片条；自动处理记录标明只读；与 `AgentDockPanel` 共用一份会话加载与操作逻辑。
