# HeronLab 项目全局状态（Project State）

> **性质**：实时客观快照（可随时覆写保持精短）。历史变更见 `changelog/CHANGELOG.md`（索引）与 `changelog/releases/`；模块内部细节见各 `modules/<name>/state.md`。

- **当前发布基线**：`v0.7.0`（同步于 `pyproject.toml`、`backend/main.py`、`src-tauri/tauri.conf.json`）
- **最后核对日期**：2026-12-20

## 各模块当前状态（客观事实）

| 域 / 模块 | 当前状态（一句话客观描述） | 文档入口 |
| --- | --- | --- |
| `framework`（全局壳层与核心） | Tauri v2 + Sidecar 启动、左/顶导航切换、DirectorySidebar 文件夹拖拽与展开/收起过渡、顶部标签长按排序、SnapBoard 分栏、AgentDock 流式 Harness（Token 用量真实采集并随消息持久化）、OCR/LLM 池、存储迁移与桌面端原生 `pick_file` 均已实现；已完成 M1-1 内置模块契约（`module_registry.py` / `moduleRegistry.ts` / `hiddenModules`、消除 `App.tsx` 硬编码）及归档元数据、恢复冲突校验/4 选 1 恢复与会话级联清理 API；已完成 M1-2 独立「模块管理」框架页（`modules` / `ModuleManagerPage.tsx`），支持导航显隐开关、活跃工作区跳转与归档、4 选 1 冲突恢复弹窗、删归档关联会话预览与红色二次确认及模块设置内嵌渲染（`TextbookSettingsPanel` / `SyllabusSettingsPanel`）。pending条目：(2) | `project_architecture.md` |
| `textbook`（教材解构） | 已实现工作区创建、考纲绑定、PDF/本地教材导入与 TOC 切分、按章子 Agent 精炼（预设开关生效、公式表格无反引号、旧版本自动归档与多版本弹窗预览）、渐进式考纲映射与 Obsidian `output/` 发布，接入 DirectorySidebar（禁用悬停展开）、SnapBoard 与 AgentDock；删除教材改为归档工作区目录（带时间戳）并从列表移除。pending条目：(1) | `modules/textbook/README.md` |
| `syllabus`（考纲库与解析） | 已物理独立为 `backend/modules/syllabus/`（扁平化 `/api/modules/syllabus*` 路由 + `/api/modules/textbook/syllabi*` 兼容别名）与独立设置 `tool_settings['syllabus']`；已完成 M1-4 三层权威模型（`syllabus_parts`、`syllabus_library_points`、`syllabus_routes`、`syllabus.json` v2）、两段式逐 Part 解析引擎、非阻断路线校验与按路线动态覆盖率，以及 M1-5 考点引用查询与删除/合并迁移 API（含完整回滚）和前端「浏览态 / 维护态」重构（顶部降噪、路线管理、Stage 1 Part 草案与单页预览、单 Part 局部重跑、考点删除迁移弹窗）。pending条目：(2) | `modules/syllabus/README.md` |
| `sessions`（会话管理） | 已实现跨工作区会话树浏览、归档筛选、会话新建/重命名/归档/删除、统一尺寸的可展开会话卡片条（新建首格、收起态滚轮横向浏览）、独立滚动条流式对话与工作区/虚拟文件夹两级 `Agents.md` 在线创建/编辑；会话树已改为贴边全高、可折叠（48px）/可调宽的左侧栏（实验性），切换该页时自动隐藏 DirectorySidebar 与右侧绑定上下文。pending条目：(0) | `modules/sessions/README.md` |
| `past_papers` / `video_notes` / `knowledge_hub` | 仅在 `backend/core/config.py` 与 `db.py` 中预留了工作区目录骨架及 `question_items` / `vault_documents` 表，尚未开始业务代码开发。 | — |

## 当前主线任务（Active Workstreams）

- 建立 `HeronLab/agents_documents/` 分层 Agent 引导库与自维护/Swarm 协作协议（已新增 `ui_design.md`、`pending` 工作流与按需 `roadmap/` 目录）。
- M2（教材去考纲强绑定与共享 `knowledge_mappings` 层）规划与 `ADR-007` 已落盘，已拆解 `M2-1`~`M2-5` 五条可分会话/多 Agent 并行执行的 `pending` 条目（编排见 `roadmap/M2-material-decouple-and-mapping.md` 第 5 节）。
- 规划后续将 `MAINTENANCE.md` 中的「任务收尾（Doc-Sync Closeout）」与「Swarm 派单/收口」抽离为独立可复用 Skill 包。

## Pending（框架与公共 UI）

- [ ] **M2-1（Wave 1 串行强前置）— 建立共享映射表 `knowledge_mappings` 与 `backend/core/mapping_store.py`**：按 `ADR-007` 在 `backend/core/db.py` 幂等建表及 3 个索引（不迁旧 `syllabus_kp_links` / `mapping.json`）；新建 `backend/core/mapping_store.py` 收口 `upsert_mappings`、`list_by_target`、`list_by_source`、`update_status`、`mark_chapter_mappings_stale`、`delete_by_target`/`migrate_target`、`summarize_source_references`；补充 `tests/test_knowledge_mappings_store.py`，更新 `DATA_SCHEMA.md` 并通过 `test_data_contract_invariants.py`。*（分工：Coordinator/Core Worker → Contract Test Worker，独占 `backend/core/{db,mapping_store}.py` 与契约测试；完成后解锁 `M2-2` ∥ `M2-3` 并行）*
- [ ] **M2-5（Wave 4 双路并行清理 + Coordinator 收口打包）— 彻底清理旧绑定/旧映射链路与全量打包验收**：依赖 `M2-2`、`M2-3`、`M2-4` 全部完成。① `Textbook Cleanup Worker`：删除 `textbook/router.py` 中的 `/workspaces/{id}/syllabus/*` 与 `/mapping/rebuild`、`textbook/{syllabus_library,syllabus_parser}.py` shim，精简 `textbook/mapper.py` 仅留章节发布，移除 `TextbookToolPage.tsx` 的 `stepA`/`stepD`（兼容旧 `localStorage`）并换为极简只读引用摘要条与发布按钮；② `Syllabus & Tests Cleanup Worker`（并行）：移除 `syllabus/router.py::legacy_router` 及挂载，刷新全量后端测试；③ Coordinator 合并验证全量 `pytest` + `tsc`/`vite build`，同步顶层文档并按 `RELEASE.md` 第 4 节完成桌面打包。

## 跨模块已知坑点与技术债（Gotchas & Tech Debt）

1. **Sidecar 路径解析**：`backend/core/config.py` 依赖 `sys.frozen` 区分源码运行与 PyInstaller 打包态，修改路径逻辑时务必保证两种模式与 `src-tauri/src/lib.rs` 的 `data_root_pointer.json` 约定一致。
2. **Obsidian 覆盖保护**：`vault_publisher.py` 仅覆盖文件头前 600 字符含 `heron_managed: true` 的目标文件，新模块生成待发布 Markdown 时必须包含该 frontmatter 标记。
3. **版本号与发版同步**：发版按 `RELEASE.md` 执行；同步 `pyproject.toml`、`backend/main.py`、`frontend/package.json`、`src-tauri/tauri.conf.json`、`src-tauri/Cargo.toml`（及锁文件），并运行 `scripts/release_changelog.py <version>` 归档 `changelog/UNRELEASED.md` 到 `changelog/releases/<version>.md`。
4. **工作区响应式边界**：工作区内部断点跟随停靠栏/目录栏挤压后的实际宽度，不跟随视口宽度；改布局时不要在工作区祖先上启用 CSS size containment 或容器查询，否则工作区内 `position: fixed` 弹窗会改以工作区为定位基准。
5. **管理员模式文件选择**：打包版常以管理员权限运行，WebView2 的 HTML `<input type=file>` 无法弹出对话框；桌面端新增文件选择必须走 Tauri `pick_file` 并接后端 `import-local`，`FilePickerInput` 中的 HTML input 仅作浏览器开发回退。
6. **删除即归档**：`DELETE /workspaces/{id}` 与 `DELETE /api/modules/syllabus/{id}` 将目录移入各自 `ARCHIVED`（目录名带 `YYYYMMDD-HHMMSS`，冲突追加 `-2`）并写入 `.heron_archive.json`，不物理删除；聊天会话不删；归档或后续删除失败时回滚目录/DB/绑定工作区状态，目录不存在时仅删 DB 记录（不创建空归档目录）。

## 已冻结跨模块契约（修改前需先评估影响面）

- 前后端内置模块契约：`ModuleManifest`（`backend/core/module_registry.py`）、`HeronModuleProps` / `HeronTabModule`（`frontend/src/moduleRegistry.ts`）
- 壳层框架类型：`DirectorySidebarRegistration`、`ActiveWorkspaceRef`、`SnapBlockDef`、`SnapRow`（`frontend/src/components/framework/types.ts`）
- Obsidian 发布契约：工作区 `output/manifest.json` 结构与 `heron_managed: true` 标记（`backend/core/vault_publisher.py`）
- 全局 API 响应与设置结构：`frontend/src/api.ts` 与 `frontend/src/settings/appSettings.ts`
- 桌面文件选择契约：Tauri command `pick_file(title, extensions, initial_dir)` 与 `hostBridge.pickFile()`（返回本地路径）
