# HeronLab 项目全局状态（Project State）

> **性质**：实时客观快照（可随时覆写保持精短）。历史变更见 `changelog/CHANGELOG.md`（索引）与 `changelog/releases/`；模块内部细节见各 `modules/<name>/README.md`。

- **当前发布基线**：`v0.8.0-rc2`（同步于 `pyproject.toml`、`backend/main.py`、`frontend/package.json`、`src-tauri/tauri.conf.json`、`src-tauri/Cargo.toml`）
- **最后核对日期**：2026-12-29

## 各模块当前状态

| 模块 | 现状 | 待办 | 等你验收 | 文档 |
| --- | --- | --- | --- | --- |
| 框架（导航、设置、对话、任务、发布） | 可用；模块管理「AI 工具」（含 MCP 过滤与策略覆盖）、结构化审批卡、瞬态 `ui_context`、按模块引擎限制、对话内通用 `undo_actions`、共享渐进式材料检索，以及面向外部引擎的单轮临时回环 HTTP MCP 桥（`/api/agent/mcp`）已完成 | 1 | AI 工具管理、审批卡、Claude Code 联调与打包 | `project_architecture.md` |
| 教材解构 | 可用；可按小节提取条目并核对识别 | 0 | PaddleOCR 与小节提取 | `modules/textbook/README.md` |
| 考纲库 | 可用；教材映射与覆盖率在这里 | 0 | 有把握的映射自动确认 | `modules/syllabus/README.md` |
| 会话管理 | 可用；以会话列表查找、整理和继续会话 | 0 | — | `modules/sessions/README.md` |
| Memory Quiz | 可用 | 0 | — | `modules/quiz/README.md` |
| 复习 | 测验题与知识卡片在一处复习，单张或列表 | 0 | 整个模块 | `modules/review/README.md` |
| 视频笔记 | 转写、整理与核对页面已完成；尚无 Obsidian 发布与 Agent 工具 | 3 | — | `modules/video_notes/README.md` |
| 知识图谱 | 导图、大纲（含短文搜索）、页图侧挂与缩放复原、插图/化学式、短文双模式拆分、工作区化与双模式侧栏，以及右侧栏 AI 对话窗（API 与 Claude Code 引擎，17 工具、原子变更单、4b-2 加固 PR 1/PR 2 无损按块拆分与材料搬运、合并去重与草稿冲突保护）已完成 | 见 M4、M6 | Batch 2–3、Batch 4b-2/4b-3（含加固 PR 1/2 与 Windows 真实 Claude Code 联调） | `modules/knowledge/README.md`、`roadmap/M4-*`、`roadmap/M6-*` |
| 题库（`past_papers`） | 统一导入接口、9MA0 与 OCR 化学 A、物理 A 官网下载与切题、侧边栏、批量下载、MCP 推送、共用导入窗口与来源开关、手动录入、删除与重新切题（可撤销）、搜索与校对已实现，待用户验收 | 2 | 是 | `modules/past_papers/README.md` |

「现状」只写一句话；做过什么见 `changelog/UNRELEASED.md`，还没合并的工作见 GitHub 上打开的 PR。

## Pending（框架与公共 UI）

- 统一的消息提醒位置：把复习到期提醒、以后模型申请权限等提示集中到一处。方案未定，开工前先和用户讨论。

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

- 前后端内置模块契约：`ModuleManifest`、`ReviewSource`、`ReviewFaceProps`、`ModuleAgentCapability`、`ModuleAttention`（`backend/core/module_registry.py`）、`HeronModuleProps` / `HeronTabModule`（`frontend/src/moduleRegistry.ts`）
- 归档附带文件契约：`.heron_archive.json` 与 `.heron_archive_state.json`（格式见 `DATA_SCHEMA.md` 第 1 节）
- 壳层框架类型：`NavigationRegistration`、`DirectorySidebarRegistration`、`ActiveWorkspaceRef`、`SnapBlockDef`、`SnapRow`（`frontend/src/components/framework/types.ts`）
- Obsidian 发布契约：工作区 `output/manifest.json` 结构与 `heron_managed: true` 标记（`backend/core/vault_publisher.py`）
- 全局 API 响应与设置结构：`frontend/src/api.ts`（模块的在 `modules/<id>/api.ts`）与 `frontend/src/settings/appSettings.ts`
- 桌面文件选择契约：Tauri command `pick_file(title, extensions, initial_dir)` 与 `hostBridge.pickFile()`（返回本地路径）
- 材料与映射审核契约：`backend/core/materials.py`、`mapping_review.py`（`ADR-014`）
- 共享映射层契约：`knowledge_mappings` 表与 `backend/core/mapping_store.py`（`ADR-007`）
