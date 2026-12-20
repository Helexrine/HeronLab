# Syllabus 模块 — 当前状态（State）

- **当前状态（一句话客观描述）**：已完成后端物理独立模块迁出、扁平化 `/api/modules/syllabus` 路由、独立设置 `tool_settings['syllabus']`、M1-4 三层考纲权威模型与逐 Part 解析引擎，以及 M1-5 考点引用检查与安全删除/合并迁移 API（含完整回滚）和前端「浏览态 / 维护态」重构（顶部降噪、选修路线切换与非阻断校验、Stage 1 Part 草案与单页预览、单 Part 局部重跑及考点删除迁移弹窗）。
- **最后核对日期**：2026-12-20

## 已落地能力清单

- [x] 物理独立后端模块 `backend/modules/syllabus/{__init__,library,parser,schemas,settings,router}.py` 与 `ModuleManifest` 登记（`api_prefix="/api/modules/syllabus"`）
- [x] 扁平化 API 路由 `/api/modules/syllabus*`（静态路径前置防遮蔽）及向后兼容层（`legacy_router` `/api/modules/textbook/syllabi*` + `backend/modules/textbook/{syllabus_library,syllabus_parser}.py` 薄 re-export shim）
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
- [x] M1-5 考点删除迁移与前端重构：新增 `GET /{id}/points/{point_id}/references` 与 `DELETE /{id}/points/{point_id}`（`unbind` 解绑删除 / `migrate` 合并迁移至同考纲另一考点并同步改写已绑定教材 `mapping.json` / `syllabus_kp_links`，含 DB 与磁盘快照完整回滚及 legacy 兼容路由）；前端 `SyllabusToolPage` 拆分子组件并落地默认全宽浏览态 / 显式维护态分离、顶部降噪、选修路线管理与非阻断校验提示、Stage 1 Part 草案编辑与只读首页预览、单 Part 局部重跑及考点删除迁移弹窗。

## 已知坑点与边界限制（Gotchas）

1. **SnapBoard 面板 ID 稳定**：`step1`、`step2`、`step3`、`results` 已持久化在用户 `localStorage`，不可随意改名。
2. **目录归属以 `syllabus.json` 为准**：考纲目录可因改名而不等于标题或 `syllabus_id`，`syllabus_dir()` 优先按 `syllabus.json` 的 `syllabus_id` 归属解析，不要手工移动目录。
3. **测试 monkeypatch 目标须指向真实模块**：`backend/modules/textbook/syllabus_library.py` 仅作 re-export shim，单测如需 monkeypatch `materialize_to_workspace` / `bind_workspace` 等内部被调用函数，必须 patch `backend.modules.syllabus.library`；v2 解析函数在 `router.py` 中懒加载导入 `backend.modules.syllabus.parser`。

## Pending

- [ ] **M2-3（Wave 2，与 `M2-2` 完全并行）— 考纲后端接管 Mapping 主场、逐书覆盖率与考纲侧 Obsidian 大纲发布**：依赖 `M2-1`。① `settings.py` & `schemas.py` 在 `tool_settings['syllabus']` 新增 `mapping_profile_id`（未填回退 `extract_profile_id`）；② 新建 `backend/modules/syllabus/mapper.py` 承接多选教材粗映射（TOC）、细映射（已精炼章 KPs）及 `stale` 增量重算（经 `mapping_store` 写入），并在考纲目录 `output/` 生成 `heron_managed: true` 映射大纲沿用 `ADR-002` 发布；③ `library.py` 重写 `compute_cross_book_coverage` 与考点删除/迁移改读改写 `knowledge_mappings`（按考点逐书独立返回证据与状态）；④ `router.py` 新增映射发起、增量重算 `stale`、可用教材列表、单条状态更新（`confirmed`/`rejected`）及大纲发布路由。*（分工：`Syllabus Mapper Worker` → `Syllabus Library & Router Worker`；Allowed Write Scope 仅限 `backend/modules/syllabus/*`、`tests/test_syllabus_*` 与 `modules/syllabus/*`；验收：新增 `tests/test_syllabus_mapping_v3.py` 全绿）*
- [ ] **M2-4（Wave 3，依赖 `M2-3` API 冻结）— 考纲页前端 Mapping 主场与独立设置 UI**：① `SyllabusSettingsPanel.tsx` 新增「Mapping 模型（`mapping_profile_id`）」配置项；② `frontend/src/api.ts` 与 `i18n.tsx` 补齐 M2 映射、审核状态、重算 `stale` 与大纲发布接口；③ 新增「关联/映射教材」弹窗（多选 1~N 本教材、勾选粗/细映射与一键重算 `stale`），重构考点展开与覆盖率视图为逐书独立证据与状态徽标（支持单条 `confirm`/`reject`/重算），并新增「生成并发布映射大纲到 Obsidian」与 `stale` 汇总条。*（分工：`API & Settings Worker` → `Mapping UI Worker` 或单前端 Worker；Allowed Write Scope 仅限 `frontend/src/{api.ts,i18n.tsx}`、`frontend/src/modules/syllabus/*` 与 `modules/syllabus/state.md`；验收：`tsc --noEmit` 与 `vite build` 通过且符合 `ui_design.md`）*

## 下一步待办（Next Up）

- 按 `ADR-007` 与 `roadmap/M2-material-decouple-and-mapping.md` 推进 `M2-1`~`M2-5`。
