# Sessions 模块 — 当前状态（State）

- **当前状态（一句话客观描述）**：已实现跨模块/文件夹/工作区的三级会话树浏览、归档筛选、会话全生命周期管理、内嵌流式 Harness 对话，以及工作区级与虚拟文件夹级 `Agents.md` 在线创建与编辑；左侧会话树已改为贴边全高、可折叠、可调宽的工作区侧栏（实验性）。
- **最后核对日期**：2026-12-21

## 已落地能力清单

- [x] 三级会话树（Module → Folder → Workspace → Session）加载与折叠展开
- [x] 归档会话显示切换（`showArchived`）
- [x] 工作区内会话新建、重命名、归档与删除确认
- [x] 内嵌 `HarnessChatView` 与 `SessionCardStrip` 复用流式对话与命令审批
- [x] 工作区 `Agents.md` 在线检测、模板初始化、编辑保存与预览
- [x] 文件夹级 `Agents.md`：文件夹行可选中并显示 `has_agents_md` 徽标，右侧复用同一编辑器完成新建/模板/保存/预览，保存后刷新树徽标
- [x] 文件夹级 `Agents.md` 存储（`data_root/folders/<module_type>/<folder_id>/Agents.md`）、`/api/agent/folder-agents-md` 路由与 Harness 注入（工作区 `Agents.md` 优先）
- [x] 会话树左侧栏（实验性）：贴边全高、右侧分隔线、折叠至 48px、拖拽调宽，宽度与折叠状态持久化到 `localStorage` 的 `heron.sessionsSidebar.v1`
- [x] 会话树节点折叠状态持久化：模块/文件夹/工作区三级展开状态持久化到 `localStorage` 的 `heron.sessionsTreeExpanded.v1`，切换标签页返回后保持原状
- [x] 流式对话智能贴底滚动：`HarnessChatView` 监听容器滚动位置，仅在贴底时即时跟随，用户上滚阅读不被强行拉回，并提供轻量「回到底部」按钮
- [x] 后台持续运行与全局通知：`AgentRunManager` 解耦独立后台 `asyncio.Task`，切页/切会话不断流、切回自动续接实时流与审批卡片；会话卡片/树显示运行中与待审批圆点，配合全局 `GlobalNoticeBar` 轻量通知跳转
- [x] 分层 Token 展示与步数配置：每轮回复下方以单行灰字展示本轮 Token，输入框上方展示当前会话总消耗；支持全局设置 `agent_max_steps`（默认 12、0 不限）及触顶一键「继续执行」

## 已知坑点与边界限制（Gotchas）

1. **与 `AgentDockPanel` 共享核心组件**：`HarnessChatView.tsx` 与 `SessionCardStrip.tsx` 同时被右侧 `AgentDockPanel` 和本页使用，修改其 Props 或样式时需同时验证两处入口。
2. **不注册 `DirectorySidebar`**：`App.tsx` 在切换到 `sessions` 标签时会主动清空 `directoryReg` 与 `activeWorkspace`，本页自行渲染左侧会话树；不要在本页再调用 `registerDirectory`。
3. **自动处理记录也是会话**：业务流水线每次调用模型都会存一条 `kind = pipeline_trace` 的只读会话。两处列表默认都不显示，本页可勾选「显示自动处理记录」查看；新增会话列表时同样要按 `kind` 过滤。
4. **内置展开模块白名单**：`SessionManagerPage.tsx` 初始 `expandedModules` 默认展开 `textbook` 与 `syllabus`，未来新增业务模块若需默认展开需同步更新初始对象。
5. **文件夹目标与工作区目标分流**：选中文件夹时不加载会话列表、不渲染 chat，只展示 `Agents.md` 编辑器；`selectedTarget` 是 `workspace | folder` 联合类型，分支判断需同时覆盖两者，不要假设一定存在 `workspace`。
6. **文件夹行样式与事件边界**：行与选中态依赖 `styles.css` 中的 `.sessions-tree-folder-row` / `.sessions-tree-folder-row.is-selected`，caret 是嵌套按钮并用 `stopPropagation` 隔离；重构树行时保留这两个类名与事件边界。
7. **文件夹 `Agents.md` 注入顺序**：文件夹级指令先于工作区级注入，工作区 `Agents.md` 后注入并可补充/覆盖；未分组工作区不注入文件夹级指令。
8. **全高侧栏依赖壳层修饰类与窄宽回退**：`App.tsx` 在 sessions 标签给 `<main>` 附加 `container--sessions`（清空内边距并禁用外层滚动），本页以 `--sessions-sidebar-width` 驱动树栏宽度；`workspace--narrow` 下展开态回退为上下布局（折叠态仍为 48px 贴边轨道）并隐藏调宽手柄。调整壳层容器、工作区断点类或 `App.tsx` 的 sessions 条件时需同步核对本页。

## Pending

- [ ] 会话管理页改为以会话列表为中心（用户已同意，待 PR 13、14、15 合并后开始）：左侧单一列表按最近对话排序或按工作区分组，显示工作区、时间、模型；标题搜索、模块/归档/自动处理记录筛选；行内改名、归档、删除与批量处理；去掉右侧卡片条；自动处理记录标明只读；与 `AgentDockPanel` 共用一份会话加载与操作逻辑。

## 下一步待办（Next Up）

- 随未来新增业务模块（`past_papers` / `video_notes`）自动在会话树中展示，并在需要时补充对应模块的默认展开与预设目标。
