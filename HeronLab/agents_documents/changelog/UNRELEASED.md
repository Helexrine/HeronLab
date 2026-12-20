# Unreleased

## [Unreleased]

### Added
- 2026-12-20: 新增 `ADR-007`（独立共享映射层 `knowledge_mappings`、教材解耦与映射入口反转），并完成 M2 五条分会话/多 Agent 并行 `pending` 条目（`M2-1`~`M2-5`）拆解与路线图同步。
- 2026-12-20: 完成 M2-1 共享映射层底座：在 `backend/core/db.py` 幂等新增 `knowledge_mappings` 表及 3 个索引，新增 `backend/core/mapping_store.py` 统一收口映射 CRUD、`stale` 传播、考点删除/迁移与引用摘要，并补齐 `tests/test_knowledge_mappings_store.py`。
- 2026-12-20: 完成 M2-2（`textbook`）：精炼块中性化并赋予稳定 `source_id`（`tbkp-{ws_id}-{ch_no}-{kp_id}`）与章节版本号 `vN`，新增历史版本激活接口 `POST /workspaces/{id}/chapters/{ch_no}/versions/{version}/activate`、前端版本弹窗激活按钮与 `stale` 提示，以及只读引用摘要接口 `GET /workspaces/{id}/references`。
- 2026-12-20: 完成 M2-3（`syllabus` 后端）：`tool_settings['syllabus']` 新增 `mapping_profile_id`（回退 `extract_profile_id`）；新建 `backend/modules/syllabus/mapper.py` 承接多选教材粗/细映射、`stale` 增量重算与考纲侧 `ADR-002` Obsidian 大纲发布；重写跨书覆盖率、考点删除/迁移与考纲删除全面切换至 `knowledge_mappings`，并新增 6 个 M2 映射路由。
- 2026-12-20: 完成 M2-4（`syllabus` 前端）：`SyllabusSettingsPanel` 新增 `mapping_profile_id` 模型配置；新增「关联/映射教材」多选弹窗（支持粗/细映射与一键重算 `stale`）、考点展开逐书独立证据审核表格（单条 `confirm`/`reject`/`suggested` 与单章重算）、`stale` 汇总条及「发布映射大纲到 Obsidian」入口。

### Changed
- 2026-12-20: 完成 M2-5 教材解耦与旧链路收口：`TextbookToolPage` 移除 `stepA`/`stepD` 并替换为极简只读考纲引用摘要条与快捷跳转；`textbook/mapper.py` 精简为纯教材章节 Obsidian 发布；全量 136 项后端测试与前端构建通过。

### Removed
- 2026-12-20: 彻底移除 `textbook/router.py` 中的 `/workspaces/{id}/syllabus/*` 与 `/mapping/rebuild`、`syllabus/router.py::legacy_router`（`/api/modules/textbook/syllabi*`）、`backend/modules/textbook/{syllabus_library,syllabus_parser}.py` shim 及前端对应废弃 API 方法。
