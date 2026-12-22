# Syllabus 模块 — 当前状态（State）

- **当前状态（一句话客观描述）**：已完成后端物理独立模块迁出、扁平化 `/api/modules/syllabus` 路由（已清理旧 `/textbook/syllabi*` 别名与 shim）、独立设置 `tool_settings['syllabus']`（含 `mapping_profile_id`）、M1-4 三层考纲权威模型与逐 Part 解析引擎、M1-5 考点删除迁移与前端「浏览态 / 维护态」重构，以及 M2-3/M2-4 考纲前后端 Mapping 主场（多选教材粗/细映射与 `stale` 重算、逐书独立证据审核与考纲侧 Obsidian 大纲发布）。
- **最后核对日期**：2026-12-20

## 已落地能力清单

- [x] 物理独立后端模块 `backend/modules/syllabus/{__init__,library,parser,schemas,settings,router}.py` 与 `ModuleManifest` 登记（`api_prefix="/api/modules/syllabus"`）
- [x] 扁平化 API 路由 `/api/modules/syllabus*`（静态路径前置防遮蔽；M2-5 已彻底移除旧 `/api/modules/textbook/syllabi*` 兼容别名与 `textbook/{syllabus_library,syllabus_parser}.py` shim）
- [x] 独立模块设置 `tool_settings['syllabus']`（`default_ocr_profile_id`、`extract_profile_id`），未保存时首读平滑回退 `textbook` 默认值，保存后严格独立
- [x] 全局考纲库 CRUD、左侧文件夹分组与指针拖拽排序
- [x] 上传/本地导入 PDF 并通过 OCR Profile 数字化（兼容 MinerU 4.1.7 `middle_json`）
- [x] `raw.md` 缺失或空白时从 `ocr/` 目录自动恢复
- [x] 可编辑 TOC 目录切分与 LLM 考点结构化提取
- [x] Markdown 三视图阅读（`points` / `toc` / `raw`）与考点在线编辑保存
- [x] 跨教材工作区的考纲覆盖率聚合统计（`coverage` 标签）
- [x] 工作区级 AgentDock 预设目标（`syl-summary-md`、`syl-audit-points`）
- [x] 显式 `POST /api/modules/syllabus` 创建与 `PUT /api/modules/syllabus/{id}` 改名校验归一化标题唯一性（`strip().casefold()`，冲突返回 409；仅大小写/空白差异的原地改名不自冲突；upload/import/迁移等内部路径不校验）
- [x] 改名时同步重命名考纲目录并修复 `source_file` 及已绑定教材工作区的 `state.json` / `parsed/syllabus.json`；同步失败时回滚 DB、目录与工作区状态
- [x] 删除考纲改为将目录归档到 `workspaces/syllabus/ARCHIVED/<原目录名>_<时间戳>`，再解绑教材工作区并删除 DB 行，响应含 `archived_to`；目录不存在时不创建归档目录，后续失败时恢复目录并重新绑定工作区；旧版 `syllabi/` 目录会在启动时自动幂等迁入 `workspaces/syllabus/`

- [x] M1-4 三层考纲权威模型与 v2 API：`syllabus_parts`、`syllabus_library_points`（全局不可变 `point_id` + `UNIQUE(part_id, code)`）、`syllabus_routes` 与 `syllabi` 扩展列；`syllabus.json` v2 原子同步读写并平滑兼容旧版 v1；非阻断路线校验（缺少必修、前置依赖、低于 `min_optional`、允许超选提示）；按路线动态覆盖率（`GET /coverage?route_id=`，兼容 `point_id`/`<part_code>:<code>`/单 Part `<code>`）；M1 兼容物化（单 Part 保持 `code`、多 Part 使用 `<part_code>:<code>`、透传 `point_id`）；`analyze-parts`、`GET/PUT /parts`、`parts/{part_id}/extract` 局部重跑、v2 全量 `/extract`、路线 CRUD/激活与只读 `page-preview` 路由。
- [x] M1-5 考点删除迁移与前端重构：新增 `GET /{id}/points/{point_id}/references` 与 `DELETE /{id}/points/{point_id}`（`unbind` 解绑删除 / `migrate` 合并迁移至同考纲另一考点，含 DB 与磁盘快照完整回滚及 legacy 兼容路由）；前端 `SyllabusToolPage` 拆分子组件并落地默认全宽浏览态 / 显式维护态分离、顶部降噪、选修路线管理与非阻断校验提示、Stage 1 Part 草案编辑与只读首页预览、单 Part 局部重跑及考点删除迁移弹窗。
- [x] M2-3 考纲后端接管 Mapping 主场、逐书覆盖率与考纲侧 Obsidian 大纲发布：`settings.py` 新增 `mapping_profile_id` 与 `resolve_mapping_profile_id`（`explicit -> mapping_profile_id -> extract_profile_id`）；`schemas.py` 新增 M2 请求体；新建 `backend/modules/syllabus/mapper.py` 实现可用教材列表、多书粗/细映射（ADR-007 稳定 ID + 富 `evidence`）、`stale` 增量重算（不复活 `rejected`）及考纲侧 `output/Syllabus_Mapping_Outline.md` + `manifest.json`（`ADR-002`）发布；`library.py` 重写 `compute_cross_book_coverage`、`get_syllabus_point_references`、`delete_or_migrate_syllabus_point` 与 `delete_library_syllabus` 统一读写 `knowledge_mappings`（逐书独立 `books_evidence` / `covered_by`，排除 `rejected` 计入覆盖数，含完整回滚）；`router.py` 新增 6 条 M2 路由；新增 `tests/test_syllabus_mapping_v3.py`。
- [x] M2-4 考纲页前端 Mapping 主场与独立设置 UI：`SyllabusSettingsPanel.tsx` 新增 `mapping_profile_id` 配置；新增 `SyllabusMappingModal.tsx`（多选教材、粗/细映射与 `stale` 重算）与 `SyllabusCoverageEvidenceTable.tsx`（考点展开逐书独立证据卡片、单条 `confirm`/`reject`/`suggested` 审核与单章重算）；浏览态与维护态覆盖率页集成 `stale` 汇总条与「发布映射大纲到 Obsidian」入口。

## 已知坑点与边界限制（Gotchas）

1. **SnapBoard 面板 ID 稳定**：`step1`、`step2`、`step3`、`results` 已持久化在用户 `localStorage`，不可随意改名。
2. **目录归属以 `syllabus.json` 为准**：考纲目录可因改名而不等于标题或 `syllabus_id`，`syllabus_dir()` 优先按 `syllabus.json` 的 `syllabus_id` 归属解析，不要手工移动目录。
3. **测试 monkeypatch 目标**：单测如需 monkeypatch `materialize_to_workspace` / `bind_workspace` 等函数，patch `backend.modules.syllabus.library`；v2 解析函数在 `router.py` 中懒加载导入 `backend.modules.syllabus.parser`。
4. **`U+F0D8` 有歧义**：Wingdings 中是箭头项目符号，Symbol 字体中是 `¬`；`preprocessor.py` 按位置与后文判断，勿直接改 `_PUA_MAP`。

## Pending

- *暂无待办（M2 全部完成）。*

## 下一步待办（Next Up）

- 视路线图进入 M3（Memory Quiz）或 M4（思维导图 HTML 与知识图谱）。
