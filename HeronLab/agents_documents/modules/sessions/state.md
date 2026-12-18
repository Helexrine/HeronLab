# Sessions 模块 — 当前状态（State）

- **当前状态（一句话客观描述）**：已实现跨模块/文件夹/工作区的三级会话树浏览、归档筛选、会话全生命周期管理、内嵌流式 Harness 对话，以及工作区级与虚拟文件夹级 `Agents.md` 在线创建与编辑。
- **最后核对日期**：2026-12-18

## 已落地能力清单

- [x] 三级会话树（Module → Folder → Workspace → Session）加载与折叠展开
- [x] 归档会话显示切换（`showArchived`）
- [x] 工作区内会话新建、重命名、归档与删除确认
- [x] 内嵌 `HarnessChatView` 与 `SessionCardStrip` 复用流式对话与命令审批
- [x] 工作区 `Agents.md` 在线检测、模板初始化、编辑保存与预览
- [x] 文件夹级 `Agents.md`：文件夹行可选中并显示 `has_agents_md` 徽标，右侧复用同一编辑器完成新建/模板/保存/预览，保存后刷新树徽标
- [x] 文件夹级 `Agents.md` 存储（`data_root/folders/<module_type>/<folder_id>/Agents.md`）、`/api/agent/folder-agents-md` 路由与 Harness 注入（工作区 `Agents.md` 优先）

## 已知坑点与边界限制（Gotchas）

1. **与 `AgentDockPanel` 共享核心组件**：`HarnessChatView.tsx` 与 `SessionCardStrip.tsx` 同时被右侧 `AgentDockPanel` 和本页使用，修改其 Props 或样式时需同时验证两处入口。
2. **不注册 `DirectorySidebar`**：`App.tsx` 在切换到 `sessions` 标签时会主动清空 `directoryReg` 与 `activeWorkspace`，本页自行渲染左侧会话树；不要在本页再调用 `registerDirectory`。
3. **内置展开模块白名单**：`SessionManagerPage.tsx` 初始 `expandedModules` 默认展开 `textbook` 与 `syllabus`，未来新增业务模块若需默认展开需同步更新初始对象。
4. **文件夹目标与工作区目标分流**：选中文件夹时不加载会话列表、不渲染 chat，只展示 `Agents.md` 编辑器；`selectedTarget` 是 `workspace | folder` 联合类型，分支判断需同时覆盖两者，不要假设一定存在 `workspace`。
5. **文件夹行样式与事件边界**：行与选中态依赖 `styles.css` 中的 `.sessions-tree-folder-row` / `.sessions-tree-folder-row.is-selected`，caret 是嵌套按钮并用 `stopPropagation` 隔离；重构树行时保留这两个类名与事件边界。
6. **文件夹 `Agents.md` 注入顺序**：文件夹级指令先于工作区级注入，工作区 `Agents.md` 后注入并可补充/覆盖；未分组工作区不注入文件夹级指令。

## Pending

1. **会话卡片条布局与滚轮**：所有会话格子统一采用当前展开态尺寸（约 118px、4:3），收起态不再放大；收起时显示一排可横向滚动的最近会话，新建对话作为最左首格且与其它格子同尺寸，不再固定在条外；恢复鼠标滚轮横向查看；展开时网格直接平铺。修改时须同时验证 `SessionCardStrip` 在 AgentDock 中的复用。
2. **会话文件树改为工作区左栏形态（实验性）**：按教材解构工作区左栏的形态与交互改造会话管理文件树（贴边、可折叠、可调宽、表头与滚动行为一致），保留模块→文件夹→工作区→会话层级、归档筛选与 `Agents.md` 入口。**实施前置：先提交当前工作树（排除无关改动）作为回滚点**；完成后按效果保留或整项回退，不强制复用 `DirectorySidebar`。

## 下一步待办（Next Up）

- 随未来新增业务模块（`past_papers` / `video_notes`）自动在会话树中展示，并在需要时补充对应模块的默认展开与预设目标。
