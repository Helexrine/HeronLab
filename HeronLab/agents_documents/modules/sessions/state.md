# Sessions 模块 — 当前状态（State）

- **当前状态（一句话客观描述）**：以一个会话列表浏览全部工作区的会话（按最近或按工作区排列，可搜索、筛选、批量归档与删除），内嵌流式对话，并可在线编辑工作区与文件夹两级 `Agents.md`；自动处理记录单独查看且只读。
- **最后核对日期**：2026-12-22

## 已落地能力清单

- [x] 会话列表：按最近或按工作区排列，标题/工作区搜索，模块与会话类型筛选，行内改名、归档、删除，批量归档与删除
- [x] 左栏可折叠、可调宽，宽度、折叠与排列方式持久化
- [x] 内嵌 `HarnessChatView` 复用流式对话与命令审批
- [x] 工作区 `Agents.md` 在线检测、模板初始化、编辑保存与预览
- [x] 文件夹级 `Agents.md`：从文件夹标题打开，右侧复用同一编辑器完成新建/模板/保存/预览，保存后刷新树徽标
- [x] 文件夹级 `Agents.md` 存储（`data_root/folders/<module_type>/<folder_id>/Agents.md`）、`/api/agent/folder-agents-md` 路由与 Harness 注入（工作区 `Agents.md` 优先）
- [x] 流式对话智能贴底滚动：`HarnessChatView` 监听容器滚动位置，仅在贴底时即时跟随，用户上滚阅读不被强行拉回，并提供轻量「回到底部」按钮
- [x] 后台持续运行与全局通知：`AgentRunManager` 解耦独立后台 `asyncio.Task`，切页/切会话不断流、切回自动续接实时流与审批卡片；会话卡片/树显示运行中与待审批圆点，配合全局 `GlobalNoticeBar` 轻量通知跳转
- [x] 分层 Token 展示与步数配置：每轮回复下方以单行灰字展示本轮 Token，输入框上方展示当前会话总消耗；支持全局设置 `agent_max_steps`（默认 12、0 不限）及触顶一键「继续执行」

## 已知坑点与边界限制（Gotchas）

1. **与 `AgentDockPanel` 共享 `HarnessChatView.tsx`**：修改其 Props 或样式时需同时验证两处入口。`SessionCardStrip.tsx` 只用于侧边对话。
2. **不注册 `DirectorySidebar`**：`App.tsx` 在切换到 `sessions` 标签时会主动清空 `directoryReg` 与 `activeWorkspace`，本页自行渲染左栏；不要在本页再调用 `registerDirectory`。
3. **自动处理记录也是会话**：业务流水线每次调用模型都会存一条 `kind = pipeline_trace` 的只读会话，侧边对话不显示。新增会话列表时同样要按 `kind` 过滤。
4. **`updated_at` 只随消息变化**：列表顺序依赖它，改名、归档等操作不要更新这个字段。
5. **文件夹 `Agents.md` 注入顺序**：文件夹级指令先于工作区级注入，工作区 `Agents.md` 后注入并可补充/覆盖；未分组工作区不注入文件夹级指令。
6. **全高左栏依赖壳层修饰类**：`App.tsx` 在 sessions 标签给 `<main>` 附加 `container--sessions`，窄宽布局依赖 `workspace--narrow`；调整壳层容器或断点时需同步核对本页。
7. **列表一次最多渲染 200 条**：其余点「再显示一些」；批量「全选」作用于全部符合筛选条件的会话，包括未渲染的。

## Pending

（当前无待办）

## 下一步待办（Next Up）

- 按需补充：搜索消息正文、导出 Markdown、会话标签或置顶（会改数据库结构，用户尚未要求）。
