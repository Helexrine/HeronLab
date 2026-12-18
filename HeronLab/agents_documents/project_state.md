# HeronLab 项目全局状态（Project State）

> **性质**：实时客观快照（可随时覆写保持精短）。历史变更见 `CHANGELOG.md`；模块内部细节见各 `modules/<name>/state.md`。

- **当前发布基线**：`v0.6.7`（同步于 `pyproject.toml`、`backend/main.py`、`src-tauri/tauri.conf.json`）
- **最后核对日期**：2026-12-18

## 各模块当前状态（客观事实）

| 域 / 模块 | 当前状态（一句话客观描述） | 文档入口 |
| --- | --- | --- |
| `framework`（全局壳层与核心） | Tauri v2 + Sidecar 启动、左/顶导航切换、DirectorySidebar 文件夹拖拽、SnapBoard 分栏、AgentDock 流式 Harness、OCR/LLM 池与存储迁移均已实现并随 v0.6.7 发布；本次新增顶栏全宽对齐、顶部功能条悬停保留当前标签并展开目标、折叠目录栏悬停展开。pending条目：(9) | `project_architecture.md` |
| `textbook`（教材解构） | 已实现工作区创建、考纲绑定、PDF/本地教材导入与 TOC 切分、按章子 Agent 精炼（预设开关生效、公式表格无反引号、旧版本自动归档）、渐进式考纲映射与 Obsidian `output/` 发布，接入 DirectorySidebar、SnapBoard 与 AgentDock。pending条目：(5) | `modules/textbook/README.md` |
| `syllabus`（考纲库与解析） | 已实现独立考纲库导入、OCR 数字化、TOC 切分与考点提取、Markdown 预览、手工编辑与跨教材覆盖率查看；后端路由目前仍寄宿于 `backend/modules/textbook/router.py`。pending条目：(3) | `modules/syllabus/README.md` |
| `sessions`（会话管理） | 已实现跨工作区会话树浏览、归档筛选、会话新建/重命名/归档/删除、流式对话与工作区/虚拟文件夹两级 `Agents.md` 在线创建/编辑（文件夹指令自动注入其内工作区会话并随数据目录迁移），切换该页时自动隐藏 DirectorySidebar 与右侧绑定上下文。pending条目：(2) | `modules/sessions/README.md` |
| `past_papers` / `video_notes` / `knowledge_hub` | 仅在 `backend/core/config.py` 与 `db.py` 中预留了工作区目录骨架及 `question_items` / `vault_documents` 表，尚未开始业务代码开发。 | — |

## 当前主线任务（Active Workstreams）

- 建立 `HeronLab/agents_documents/` 分层 Agent 引导库与自维护/Swarm 协作协议（已新增 `ui_design.md` 与 pending 工作流）。
- 规划后续将 `MAINTENANCE.md` 中的「任务收尾（Doc-Sync Closeout）」与「Swarm 派单/收口」抽离为独立可复用 Skill 包。

## Pending（框架与公共 UI）

- [ ] 左侧栏功能栏和工作区栏的展开三角形放大到与工作区栏正方形图标相称的尺寸
- [ ] 左侧功能栏的功能格子加入拖拽排列功能，展开时长按图标拖拽排列
- [ ] 全局折叠三角（教材工作区、大模型对话框、层级树等）融入容器，不渲染独立按钮框与阴影，悬停仅改三角形填充色
- [ ] 工作区拖拽条改为格子内六个灰色圆点的视觉效果
- [ ] 全局滚动条改为长方形滑块 + 尖锐三角形上下箭头（背景蓝色）；所有勾选框改为直角正方形、内部填充与所在区域背景色一致、描边与全局描边色一致
- [ ] Markdown 预览栏重构：合并阅读/源码与折叠操作避免双层描边；删除复制按钮；阅读/源码左侧整合下三角形下拉菜单（打开方式/文件夹中显示/文件路径等）；展开预览三角移至最左、无边框无阴影悬停变黄（展开朝下、折叠朝左），有标题时标题放三角右侧且比例协调
- [ ] LLM 交互区输入区重构：聊天面板与输入框分界线做成可拖动条调节输入框高度；模型选择与命令权限移至输入框上方（命令权限仅图标+箭头；模型仅名称+箭头，展开显示名称+灰字模型 id）；预留本轮对话 token 用量显示（如 `100K`，点击展开缓存命中/未命中写入/输出 token/缓存命中率）
- [ ] 修复大模型会话右边栏在模型任务结束后仍显示“运行思维链”的 bug
- [ ] 删除右边栏的“生成/精炼...”“检查缺口”快捷按钮

## 跨模块已知坑点与技术债（Gotchas & Tech Debt）

1. **物理路由耦合**：`syllabus` 模块的 `/api/modules/textbook/syllabi*` 路由目前仍写在 `backend/modules/textbook/router.py` 中；Swarm 并发修改 `textbook` 与 `syllabus` 后端路由时需避免同时编辑该文件。
2. **Sidecar 路径解析**：`backend/core/config.py` 依赖 `sys.frozen` 区分源码运行与 PyInstaller 打包态，修改路径逻辑时务必保证两种模式与 `src-tauri/src/lib.rs` 的 `data_root_pointer.json` 约定一致。
3. **Obsidian 覆盖保护**：`vault_publisher.py` 仅覆盖文件头前 600 字符含 `heron_managed: true` 的目标文件，新模块生成待发布 Markdown 时必须包含该 frontmatter 标记。
4. **版本号三处同步**：发版时需同步 `HeronLab/pyproject.toml`、`HeronLab/backend/main.py`、`HeronLab/src-tauri/tauri.conf.json`（及 `Cargo.toml` / `package.json` 若适用）。
5. **工作区响应式边界**：工作区内部断点跟随停靠栏/目录栏挤压后的实际宽度，不跟随视口宽度；改布局时不要在工作区祖先上启用 CSS size containment 或容器查询，否则工作区内 `position: fixed` 弹窗会改以工作区为定位基准。

## 已冻结跨模块契约（修改前需先评估影响面）

- 前端模块 Props：`HeronModuleProps`（`frontend/src/moduleRegistry.ts`）
- 壳层框架类型：`DirectorySidebarRegistration`、`ActiveWorkspaceRef`、`SnapBlockDef`、`SnapRow`（`frontend/src/components/framework/types.ts`）
- Obsidian 发布契约：工作区 `output/manifest.json` 结构与 `heron_managed: true` 标记（`backend/core/vault_publisher.py`）
- 全局 API 响应与设置结构：`frontend/src/api.ts` 与 `frontend/src/settings/appSettings.ts`
