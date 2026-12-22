# HeronLab 项目全局状态（Project State）

> **性质**：实时客观快照（可随时覆写保持精短）。历史变更见 `changelog/CHANGELOG.md`（索引）与 `changelog/releases/`；模块内部细节见各 `modules/<name>/state.md`。

- **当前发布基线**：`v0.7.8-rc2`（同步于 `pyproject.toml`、`backend/main.py`、`src-tauri/tauri.conf.json`）
- **最后核对日期**：2026-12-22

## 各模块当前状态（客观事实）

| 域 / 模块 | 当前状态（一句话客观描述） | 文档入口 |
| --- | --- | --- |
| `framework`（全局壳层与核心） | Tauri v2 + Sidecar 启动、左/顶导航切换、DirectorySidebar 文件夹拖拽与展开/收起过渡、顶部标签长按排序、SnapBoard 分栏、AgentDock 后台解耦流式 Harness（`AgentRunManager` 切页不断流与断线续接、全局框架级轻量通知条 `GlobalNoticeBar`、通用工具审批通道、可配置 `agent_max_steps` 与一键继续、可选对话引擎（API / 本机 Claude Code 只读版）、本轮灰字与会话总消耗分层 Token 展示、`workspace_mutated` 实时刷新事件）、OCR/LLM 池、存储迁移与桌面端原生 `pick_file` 均已实现；已完成 M1-1/M1-2 内置模块契约与独立「模块管理」框架页、M2-1 共享映射表 `knowledge_mappings` 与 `backend/core/mapping_store.py` 仓储，以及 M2-5 全量旧路由/shim 清理与回归验证。pending条目：(0) | `project_architecture.md` |
| `textbook`（教材解构） | 已彻底解除考纲强绑定并回归纯粹材料加工模块，并落地「浏览态 / 维护态」分离（有章节/精炼产物时默认全宽直读笔记与版本切换，空工作区自动进维护态 `SnapBoard`）：支持无考纲工作区创建、PDF/本地教材导入与 TOC 切分、按章子 Agent 精炼、多版本自动归档预览与激活回滚、`stale` 传播、顶部极简只读引用摘要条及教材章节 Obsidian 发布。pending条目：(0) | `modules/textbook/README.md` |
| `syllabus`（考纲库与解析） | 已物理独立为 `backend/modules/syllabus/`（扁平化 `/api/modules/syllabus*` 路由，M2-5 已移除旧 `legacy_router`）与独立设置 `tool_settings['syllabus']`（含 `mapping_profile_id`）；已完成 M1-4 三层考纲模型、M1-5 考点删除迁移与前端「浏览态 / 维护态」重构，以及 M2-3/M2-4 考纲前后端 Mapping 主场（多选教材粗/细映射与 `stale` 重算、逐书独立证据审核与考纲侧 Obsidian 大纲发布）。pending条目：(0) | `modules/syllabus/README.md` |
| `sessions`（会话管理） | 已实现跨工作区会话树浏览（折叠状态持久化至 `heron.sessionsTreeExpanded.v1`）、归档筛选、会话新建/重命名/归档/删除、统一尺寸的底部拖拽吸附行数会话卡片条（运行中/待审批圆点指示）、独立滚动条后台续接流式对话（智能贴底、本轮/会话分层 Token 展示、触顶一键继续）与工作区/虚拟文件夹两级 `Agents.md` 在线创建/编辑；会话树已改为贴边全高、可折叠（48px）/可调宽的左侧栏（实验性），切换该页时自动隐藏 DirectorySidebar 与右侧绑定上下文。pending条目：(0) | `modules/sessions/README.md` |
| `quiz`（Memory Quiz） | 已完成 `M3-1`~`M3-5` 全部开发与两轮体验/视觉收口：落地底座契约、统一入库闸门/私有小卡/受控 MCP、AgentDock 审批式局部编辑与快照回滚、纯 Python FSRS-5 引擎、SVG/化学结构式渲染（去除手性 `this enantiomer`）、结构化 `i18n` 多语言适配、点格填名平铺红/绿框结算与小卡解锁修复、逐题可配置重试/揭示答案/回车下一题/近似拼写开关、可自定义快捷键、Anki 维度切换与分维度判题+输入框/有图双栏/列表模式/全量条目列表管理 `AnkiManagerView`+侧栏角标/顶部通知提醒、Quiz 主界面全局风格统一与 `SnapBoard` 悬浮可排布（题库/Pending Anki/Overview）、复用全局 `⚙` 齿轮图标、贴边边框色三角拖拽手柄与 Deck 重名校验，并已换用框架共享的页头、弹窗、网格导航与任务进度。pending条目：(0) | `modules/quiz/README.md` |
| `video_notes`（视频笔记） | 已注册为模块：B 站 / YouTube 链接或本地视频转写，整理成知识笔记或随想稿，页面可核对存疑词并改回 AI 的改字；尚无 Obsidian 发布与专属 Agent 工具，待桌面版验收。pending条目：(0) | `modules/video_notes/README.md` |
| `knowledge`（知识图谱，框架级） | M4 第一步已实现，待验收：独立卡片与分支存储、可缩放导图（就地展开 / 进入 / 返回 / 就地放大）、短文编辑与示例卡片。可在导图与左侧大纲中管理卡片、拖动排布；尚未接入教材整合。pending条目：(0) | `decisions/ADR-011`、`roadmap/M4-*` |
| `past_papers` / `knowledge_hub` | 仅在 `backend/core/config.py` 与 `db.py` 中预留了工作区目录骨架及 `question_items` / `vault_documents` 表，尚未开始业务代码开发。 | — |

## 当前主线任务（Active Workstreams）

- 建立 `HeronLab/agents_documents/` 分层 Agent 引导库与自维护/Swarm 协作协议（已新增 `ui_design.md`、`pending` 工作流与按需 `roadmap/` 目录）。
- M2（教材去考纲强绑定与共享 `knowledge_mappings` 层，`M2-1`~`M2-5`）已全部完成并通过全量回归测试、前端构建与桌面打包。
- 已完成 M3 Memory Quiz 全部 5 条子任务（`M3-1`~`M3-5`）开发、全仓回归测试与合并收口。
- 规划后续将 `MAINTENANCE.md` 中的「任务收尾（Doc-Sync Closeout）」与「Swarm 派单/收口」抽离为独立可复用 Skill 包。

## Pending（框架与公共 UI）

- *暂无待办（M2 全部完成）。*

## 跨模块已知坑点与技术债（Gotchas & Tech Debt）

1. **Sidecar 路径解析**：`backend/core/config.py` 依赖 `sys.frozen` 区分源码运行与 PyInstaller 打包态，修改路径逻辑时务必保证两种模式与 `src-tauri/src/lib.rs` 的 `data_root_pointer.json` 约定一致。
2. **Obsidian 覆盖保护**：`vault_publisher.py` 仅覆盖文件头前 600 字符含 `heron_managed: true` 的目标文件，新模块生成待发布 Markdown 时必须包含该 frontmatter 标记。
3. **版本号与发版同步**：发版按 `RELEASE.md` 执行；同步 `pyproject.toml`、`backend/main.py`、`frontend/package.json`、`src-tauri/tauri.conf.json`、`src-tauri/Cargo.toml`（及锁文件），并运行 `scripts/release_changelog.py <version>` 归档 `changelog/UNRELEASED.md` 到 `changelog/releases/<version>.md`。
4. **工作区响应式边界**：工作区内部断点跟随停靠栏/目录栏挤压后的实际宽度，不跟随视口宽度；改布局时不要在工作区祖先上启用 CSS size containment 或容器查询，否则工作区内 `position: fixed` 弹窗会改以工作区为定位基准。
5. **管理员模式文件选择**：打包版常以管理员权限运行，WebView2 的 HTML `<input type=file>` 无法弹出对话框；桌面端新增文件选择必须走 Tauri `pick_file` 并接后端 `import-local`，`FilePickerInput` 中的 HTML input 仅作浏览器开发回退。
6. **删除即归档**：`DELETE /workspaces/{id}` 与 `DELETE /api/modules/syllabus/{id}` 将目录移入各自 `ARCHIVED`（目录名带 `YYYYMMDD-HHMMSS`，冲突追加 `-2`）并写入 `.heron_archive.json`，不物理删除；聊天会话不删；归档或后续删除失败时回滚目录/DB/绑定工作区状态，目录不存在时仅删 DB 记录（不创建空归档目录）。
7. **本机访问白名单**：前端来源变更（Vite 端口、Tauri `useHttpsScheme` 等）时必须同步 `backend/core/local_access.py` 的 `ALLOWED_ORIGINS`，否则前端所有请求会返回 403；测试用主机名在 `tests/conftest.py` 中放行。

8. **Claude Code 引擎**：配置目录固定为 `~/.claude-heronlab`，与终端里的 `claude` 登录互不影响；界面测试必须伪造 `/engines` 与 `/stream`，不得消耗真实额度。

## 已冻结跨模块契约（修改前需先评估影响面）

- 前后端内置模块契约：`ModuleManifest`、`ModuleAgentCapability`、`ModuleAttention`（`backend/core/module_registry.py`）、`HeronModuleProps` / `HeronTabModule`（`frontend/src/moduleRegistry.ts`）
- 归档附带文件契约：`.heron_archive.json` 与 `.heron_archive_state.json`（格式见 `DATA_SCHEMA.md` 第 1 节）
- 壳层框架类型：`NavigationRegistration`、`DirectorySidebarRegistration`、`ActiveWorkspaceRef`、`SnapBlockDef`、`SnapRow`（`frontend/src/components/framework/types.ts`）
- Obsidian 发布契约：工作区 `output/manifest.json` 结构与 `heron_managed: true` 标记（`backend/core/vault_publisher.py`）
- 全局 API 响应与设置结构：`frontend/src/api.ts` 与 `frontend/src/settings/appSettings.ts`
- 桌面文件选择契约：Tauri command `pick_file(title, extensions, initial_dir)` 与 `hostBridge.pickFile()`（返回本地路径）
- 共享映射层契约：`knowledge_mappings` 表与 `backend/core/mapping_store.py`（`ADR-007`）
