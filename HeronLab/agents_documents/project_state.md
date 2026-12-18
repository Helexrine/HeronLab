# HeronLab 项目全局状态（Project State）

> **性质**：实时客观快照（可随时覆写保持精短）。历史变更见 `changelog/CHANGELOG.md`（索引）与 `changelog/releases/`；模块内部细节见各 `modules/<name>/state.md`。

- **当前发布基线**：`v0.6.7`（同步于 `pyproject.toml`、`backend/main.py`、`src-tauri/tauri.conf.json`）
- **最后核对日期**：2026-12-18

## 各模块当前状态（客观事实）

| 域 / 模块 | 当前状态（一句话客观描述） | 文档入口 |
| --- | --- | --- |
| `framework`（全局壳层与核心） | Tauri v2 + Sidecar 启动、左/顶导航切换、DirectorySidebar 文件夹拖拽、SnapBoard 分栏、AgentDock 流式 Harness、OCR/LLM 池与存储迁移均已实现并随 v0.6.7 发布；已完成左侧功能栏长按拖拽排序、Markdown 预览工具条重构、LLM 输入区重构及全局 UI 基础控件统一。pending条目：(6) | `project_architecture.md` |
| `textbook`（教材解构） | 已实现工作区创建、考纲绑定、PDF/本地教材导入与 TOC 切分、按章子 Agent 精炼（预设开关生效、公式表格无反引号、旧版本自动归档与多版本弹窗预览）、渐进式考纲映射与 Obsidian `output/` 发布，接入 DirectorySidebar（禁用悬停展开）、SnapBoard 与 AgentDock。pending条目：(0) | `modules/textbook/README.md` |
| `syllabus`（考纲库与解析） | 已实现独立考纲库导入、OCR 数字化、TOC 切分与考点提取、Markdown 预览、手工编辑与跨教材覆盖率查看（默认跨书覆盖页且目录名按考纲名称命名）；后端路由目前仍寄宿于 `backend/modules/textbook/router.py`。pending条目：(1) | `modules/syllabus/README.md` |
| `sessions`（会话管理） | 已实现跨工作区会话树浏览、归档筛选、会话新建/重命名/归档/删除、单行可展开会话卡片条、独立滚动条流式对话与工作区/虚拟文件夹两级 `Agents.md` 在线创建/编辑，切换该页时自动隐藏 DirectorySidebar 与右侧绑定上下文。pending条目：(2) | `modules/sessions/README.md` |
| `past_papers` / `video_notes` / `knowledge_hub` | 仅在 `backend/core/config.py` 与 `db.py` 中预留了工作区目录骨架及 `question_items` / `vault_documents` 表，尚未开始业务代码开发。 | — |

## 当前主线任务（Active Workstreams）

- 建立 `HeronLab/agents_documents/` 分层 Agent 引导库与自维护/Swarm 协作协议（已新增 `ui_design.md` 与 pending 工作流）。
- 规划后续将 `MAINTENANCE.md` 中的「任务收尾（Doc-Sync Closeout）」与「Swarm 派单/收口」抽离为独立可复用 Skill 包。

## Pending（框架与公共 UI）

1. **工作区表单控件与同行按钮对齐**：修复 `form-row-aligned` 在普通、紧凑和换行布局下的垂直对齐，按钮以相邻输入框/下拉框的控件本体（而非字段标签行顶）为基准。覆盖考纲“考点清洗与提取”的模型选择/提取按钮与教材“精炼所选章节”的反馈输入/按钮，并排查同类表单行；修复后把“带标签控件与同行按钮须对齐控件本体、窄屏换行时保持成组”写入 `ui_design.md`。
2. **折叠三角按钮视觉统一**：工作区左栏三角按钮悬停/按下时不再出现方形投影与位移，仅保留填充色变化；顶部标签模式的展开三角改为与左侧功能栏同规格；其右边缘与折叠态工作区左栏右边缘对齐。按 `ui_design.md` 同步检查目录文件夹、层级树、折叠标题等同类三角按钮。
3. **工作区左栏展开/收起动画**：目录侧栏在点击锁定展开/收起与悬停临时展开/移出收起时使用宽度与内容过渡，保持现有交互和宽度记忆；不能瞬切。
4. **顶部标签模式长按拖拽排序**：与左侧功能栏一致，顶部标签支持长按拖拽调整模块顺序；顺序持久化并与左侧模式共用；区分点击、横向滚动和排序手势，避免误触。
5. **大模型对话 Token 用量真实数据**：替换对话栏中的 `--` 占位。后端从模型流式响应采集本轮用量（缓存命中、缓存未命中写入、输出 Token），随助手消息持久化并通过 SSE 提供给前端；前端按一次用户提问的完整助手回合（含工具调用多步模型调用）汇总，显示总量、明细与缓存命中率；无 usage、旧消息或字段缺失显示“—”。
6. **跨书覆盖进度条分级着色**：进度条按已精炼（绿）、目录级覆盖（黄）、未覆盖（底色）分段；用统计文字或图例标明目录级数量，并让考纲模块与教材模块考纲库弹窗两处跨书覆盖视图保持一致。

## 跨模块已知坑点与技术债（Gotchas & Tech Debt）

1. **物理路由耦合**：`syllabus` 模块的 `/api/modules/textbook/syllabi*` 路由目前仍写在 `backend/modules/textbook/router.py` 中；Swarm 并发修改 `textbook` 与 `syllabus` 后端路由时需避免同时编辑该文件。
2. **Sidecar 路径解析**：`backend/core/config.py` 依赖 `sys.frozen` 区分源码运行与 PyInstaller 打包态，修改路径逻辑时务必保证两种模式与 `src-tauri/src/lib.rs` 的 `data_root_pointer.json` 约定一致。
3. **Obsidian 覆盖保护**：`vault_publisher.py` 仅覆盖文件头前 600 字符含 `heron_managed: true` 的目标文件，新模块生成待发布 Markdown 时必须包含该 frontmatter 标记。
4. **版本号与发版同步**：发版按 `RELEASE.md` 执行；同步 `pyproject.toml`、`backend/main.py`、`frontend/package.json`、`src-tauri/tauri.conf.json`、`src-tauri/Cargo.toml`（及锁文件），并运行 `scripts/release_changelog.py <version>` 归档 `changelog/UNRELEASED.md` 到 `changelog/releases/<version>.md`。
5. **工作区响应式边界**：工作区内部断点跟随停靠栏/目录栏挤压后的实际宽度，不跟随视口宽度；改布局时不要在工作区祖先上启用 CSS size containment 或容器查询，否则工作区内 `position: fixed` 弹窗会改以工作区为定位基准。

## 已冻结跨模块契约（修改前需先评估影响面）

- 前端模块 Props：`HeronModuleProps`（`frontend/src/moduleRegistry.ts`）
- 壳层框架类型：`DirectorySidebarRegistration`、`ActiveWorkspaceRef`、`SnapBlockDef`、`SnapRow`（`frontend/src/components/framework/types.ts`）
- Obsidian 发布契约：工作区 `output/manifest.json` 结构与 `heron_managed: true` 标记（`backend/core/vault_publisher.py`）
- 全局 API 响应与设置结构：`frontend/src/api.ts` 与 `frontend/src/settings/appSettings.ts`
