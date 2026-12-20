# Syllabus 模块 — 当前状态（State）

- **当前状态（一句话客观描述）**：已完成后端物理独立模块迁出、扁平化 `/api/modules/syllabus` 路由、独立设置 `tool_settings['syllabus']`，以及 M1-4 三层考纲权威模型（`syllabus_parts`、`syllabus_library_points`、`syllabus_routes`）、`syllabus.json` v2 同步、非阻断路线校验、按路线动态覆盖率、M1 兼容物化（透传 `point_id`）与两段式 v2 API 路由（保留旧 shim 与 `/api/modules/textbook/syllabi*` 兼容别名）。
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

## 已知坑点与边界限制（Gotchas）

1. **SnapBoard 面板 ID 稳定**：`step1`、`step2`、`step3`、`results` 已持久化在用户 `localStorage`，不可随意改名。
2. **目录归属以 `syllabus.json` 为准**：考纲目录可因改名而不等于标题或 `syllabus_id`，`syllabus_dir()` 优先按 `syllabus.json` 的 `syllabus_id` 归属解析，不要手工移动目录。
3. **测试 monkeypatch 目标须指向真实模块**：`backend/modules/textbook/syllabus_library.py` 仅作 re-export shim，单测如需 monkeypatch `materialize_to_workspace` / `bind_workspace` 等内部被调用函数，必须 patch `backend.modules.syllabus.library`；v2 解析函数在 `router.py` 中懒加载导入 `backend.modules.syllabus.parser`。

## Pending

- [ ] **M1-5 考纲页「浏览态 / 维护态」重构、路线切换、考点删除迁移与 M1 打包核验**（依据 `ADR-006`、`ui_design.md`，依赖 M1-4）：后端新增 `points/{point_id}/references` 引用查询与删除考点接口（支持「解绑并删除」或「合并迁移到同考纲另一考点并同步改写已绑定教材 `mapping.json` / `syllabus_kp_links`」，含失败回滚单测）；前端重构 `SyllabusToolPage.tsx`，解析完成后默认全宽浏览态（路线选择与非阻断前置/超选校验提示、按 Part 分组覆盖率/阅读器/只读考点清单、顶部仅在任务运行/失败时显示状态条），显式维护态保留原 `SnapBoard` 布局 ID 并升级 `step2`（Stage 1 草案表与首页预览）、`step3`（单 Part 重跑与自检告警）及考点编辑与删除迁移弹窗；顶部降噪为「刷新 + 维护开关 + ⋯更多菜单」；全部验收后按 `RELEASE.md` 完成桌面打包供人工核验。建议编排：原生 `/swarm`（全员 `Gemini Helium (High)`，`workspace: "share"`）——后端 Worker 负责删除迁移 API 与回滚单测，前端 Worker 负责 `SyllabusToolPage` 重构与 UI 规范打磨，Coordinator 合并验收并执行桌面打包。

## 下一步待办（Next Up）

- M1 剩余 1 条 `pending`（M1-5）验收打包清零后，按 `roadmap/README.md` 启动 M2（教材去考纲强绑定与独立 `knowledge_mappings` 表）分析与拆单。
