# HeronLab 项目全局状态（Project State）

> **性质**：实时客观快照（可随时覆写保持精短）。历史变更见 `changelog/CHANGELOG.md`（索引）与 `changelog/releases/`；模块内部细节见各 `modules/<name>/state.md`。

- **当前发布基线**：`v0.6.9`（同步于 `pyproject.toml`、`backend/main.py`、`src-tauri/tauri.conf.json`）
- **最后核对日期**：2026-12-19

## 各模块当前状态（客观事实）

| 域 / 模块 | 当前状态（一句话客观描述） | 文档入口 |
| --- | --- | --- |
| `framework`（全局壳层与核心） | Tauri v2 + Sidecar 启动、左/顶导航切换、DirectorySidebar 文件夹拖拽与展开/收起过渡、顶部标签长按排序、SnapBoard 分栏、AgentDock 流式 Harness（Token 用量真实采集并随消息持久化）、OCR/LLM 池与存储迁移均已实现，基础版本已随 v0.6.7 发布；本轮统一了工作区表单对齐与折叠三角悬停，并新增桌面端原生 `pick_file` 文件选择以绕开管理员模式下 WebView2 HTML 文件框限制。pending条目：(2) | `project_architecture.md` |
| `textbook`（教材解构） | 已实现工作区创建、考纲绑定、PDF/本地教材导入与 TOC 切分、按章子 Agent 精炼（预设开关生效、公式表格无反引号、旧版本自动归档与多版本弹窗预览）、渐进式考纲映射与 Obsidian `output/` 发布，接入 DirectorySidebar（禁用悬停展开）、SnapBoard 与 AgentDock；删除教材改为归档工作区目录（带时间戳）并从列表移除。pending条目：(0) | `modules/textbook/README.md` |
| `syllabus`（考纲库与解析） | 已实现独立考纲库导入、OCR 数字化、TOC 切分与考点提取、Markdown 预览、手工编辑与跨教材覆盖率查看（默认跨书覆盖页且目录名按考纲名称命名，覆盖条按已精炼/目录级着色）；页码表、考点编辑表与跨书覆盖表支持折叠；显式新建接口（`POST /syllabi`）与改名（`PUT /syllabi/{id}`）增加标题唯一性校验，改名同步重命名目录并修复绑定路径，删除改为归档；后端路由目前仍寄宿于 `backend/modules/textbook/router.py`。pending条目：(3) | `modules/syllabus/README.md` |
| `sessions`（会话管理） | 已实现跨工作区会话树浏览、归档筛选、会话新建/重命名/归档/删除、统一尺寸的可展开会话卡片条（新建首格、收起态滚轮横向浏览）、独立滚动条流式对话与工作区/虚拟文件夹两级 `Agents.md` 在线创建/编辑；会话树已改为贴边全高、可折叠（48px）/可调宽的左侧栏（实验性），切换该页时自动隐藏 DirectorySidebar 与右侧绑定上下文。pending条目：(0) | `modules/sessions/README.md` |
| `past_papers` / `video_notes` / `knowledge_hub` | 仅在 `backend/core/config.py` 与 `db.py` 中预留了工作区目录骨架及 `question_items` / `vault_documents` 表，尚未开始业务代码开发。 | — |

## 当前主线任务（Active Workstreams）

- 建立 `HeronLab/agents_documents/` 分层 Agent 引导库与自维护/Swarm 协作协议（已新增 `ui_design.md`、`pending` 工作流与按需 `roadmap/` 目录）。
- 已完成 M1 详细架构设计、落盘 `ADR-005`（内置模块契约与归档生命周期）与 `ADR-006`（考纲三层模型与逐 Part 解析），并将 M1 拆解为 5 条可单会话闭环执行的 `pending`（`M1-1`~`M1-5`，采用 DSH `deepseek-flash`/`high` + GemLatch 网页端 `Helium` 协同编排）。
- 规划后续将 `MAINTENANCE.md` 中的「任务收尾（Doc-Sync Closeout）」与「Swarm 派单/收口」抽离为独立可复用 Skill 包。

## Pending（框架与公共 UI）

- [ ] **M1-1 内置模块契约与归档恢复基础设施**（依据 `ADR-005`）：后端新增 `backend/core/module_registry.py`（`ModuleManifest` 注册表与目录只读/读写解析器）、扩展 `archive.py` 写入 `.heron_archive.json`（兼容旧归档降级推断）、扩展 `db.py` 支持保留原 ID 恢复与按 `(module_type, workspace_id)` 批量删会话、新增 `/api/modules-manager/*` 列表/恢复冲突校验（4 选 1 含安全归档覆盖）/会话预览/级联删除 API 与单测；前端扩展 `moduleRegistry.ts` 与 `appSettings.ts`（`hiddenModules`）、消除 `App.tsx` 4 处 `"sessions"` 硬编码并封装 `api.ts`。建议编排：双 worktree 并行——DSH（`deepseek-flash`/`high`）负责后端与 `pytest`，GemLatch（`-WebModel 'Helium'`）负责前端契约壳层改造。
- [ ] **M1-2 独立「模块管理」页与模块设置内嵌**（依据 `ADR-005`、`ui_design.md`，依赖 M1-1）：新增与 `sessions` 并列的框架页 `modules`（`ModuleManagerPage.tsx`），支持业务模块导航显隐开关、点进模块查看活跃/归档工作区、Windows 风格 4 选 1 恢复冲突弹窗、彻底删除前关联 `chat_sessions` 预览（默认不勾选级联删除）+ 红色二次确认，并支持在详情页内嵌渲染各模块自注册的 `settingsComponent`（抽离 `TextbookSettingsPanel` 并预留 `SyllabusSettingsPanel`）。建议编排：串行接力——GemLatch（`-WebModel 'Helium'`）主攻前端 UI 与双语 i18n，DSH（`deepseek-flash`/`high`）补齐恢复冲突与级联删会话端到端测试。

## 跨模块已知坑点与技术债（Gotchas & Tech Debt）

1. **物理路由耦合**：`syllabus` 模块的 `/api/modules/textbook/syllabi*` 路由目前仍写在 `backend/modules/textbook/router.py` 中；Swarm 并发修改 `textbook` 与 `syllabus` 后端路由时需避免同时编辑该文件。
2. **Sidecar 路径解析**：`backend/core/config.py` 依赖 `sys.frozen` 区分源码运行与 PyInstaller 打包态，修改路径逻辑时务必保证两种模式与 `src-tauri/src/lib.rs` 的 `data_root_pointer.json` 约定一致。
3. **Obsidian 覆盖保护**：`vault_publisher.py` 仅覆盖文件头前 600 字符含 `heron_managed: true` 的目标文件，新模块生成待发布 Markdown 时必须包含该 frontmatter 标记。
4. **版本号与发版同步**：发版按 `RELEASE.md` 执行；同步 `pyproject.toml`、`backend/main.py`、`frontend/package.json`、`src-tauri/tauri.conf.json`、`src-tauri/Cargo.toml`（及锁文件），并运行 `scripts/release_changelog.py <version>` 归档 `changelog/UNRELEASED.md` 到 `changelog/releases/<version>.md`。
5. **工作区响应式边界**：工作区内部断点跟随停靠栏/目录栏挤压后的实际宽度，不跟随视口宽度；改布局时不要在工作区祖先上启用 CSS size containment 或容器查询，否则工作区内 `position: fixed` 弹窗会改以工作区为定位基准。
6. **管理员模式文件选择**：打包版常以管理员权限运行，WebView2 的 HTML `<input type=file>` 无法弹出对话框；桌面端新增文件选择必须走 Tauri `pick_file` 并接后端 `import-local`，`FilePickerInput` 中的 HTML input 仅作浏览器开发回退。
7. **删除即归档**：`DELETE /workspaces/{id}` 与 `/syllabi/{id}` 将目录移入各自 `ARCHIVED`（目录名带 `YYYYMMDD-HHMMSS`，冲突追加 `-2`），不物理删除；聊天会话不删；归档或后续删除失败时回滚目录/DB/绑定工作区状态，目录不存在时仅删 DB 记录（不创建空归档目录）。
8. **考纲目录归属解析不一致**：`backend/core/agent_tools.py::resolve_workspace_root` 与 `backend/routers/agent_chat.py` 的考纲 `has_agents_md` 仍按 `syllabi/<syllabus_id>` 解析，未跟进 `syllabus_dir()` 的按标题/归属解析，后续涉及考纲 Agents.md 时需统一。

## 已冻结跨模块契约（修改前需先评估影响面）

- 前端模块 Props：`HeronModuleProps`（`frontend/src/moduleRegistry.ts`）
- 壳层框架类型：`DirectorySidebarRegistration`、`ActiveWorkspaceRef`、`SnapBlockDef`、`SnapRow`（`frontend/src/components/framework/types.ts`）
- Obsidian 发布契约：工作区 `output/manifest.json` 结构与 `heron_managed: true` 标记（`backend/core/vault_publisher.py`）
- 全局 API 响应与设置结构：`frontend/src/api.ts` 与 `frontend/src/settings/appSettings.ts`
- 桌面文件选择契约：Tauri command `pick_file(title, extensions, initial_dir)` 与 `hostBridge.pickFile()`（返回本地路径）
