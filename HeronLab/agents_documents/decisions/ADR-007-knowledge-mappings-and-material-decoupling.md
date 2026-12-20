# ADR-007: 独立共享映射层（knowledge_mappings）、教材解耦与映射入口反转

- **Status**: Accepted
- **Date**: 2026-12-20
- **Scope**: `backend/core/{db,mapping_store}.py`, `backend/modules/textbook/*`, `backend/modules/syllabus/*`, `frontend/src/modules/{textbook,syllabus}/*`

## 背景（Context）

M1 已落地全局考纲三层权威模型（`syllabus_parts` / `syllabus_library_points` / `syllabus_routes`）与不可变 `point_id`，但映射数据仍寄宿在教材工作区私有的 `parsed/mapping.json`、`syllabus_kp_links` 及 `workspaces.meta_json.syllabus_id` 中。该耦合导致：① 无考纲兴趣读物无法顺畅使用教材精炼；② 精炼块缺少全局稳定标识与版本失效传播，且带静态 `is_beyond_syllabus` 标记，无法支撑「Refine 一次、Mapping 多次」；③ 多书覆盖率与未来知识图谱（M4）/ 题库（M5）缺少共享映射底座。

## 决策（Decision）

1. **全局唯一共享映射表 `knowledge_mappings` + 核心仓储收口**：
   - 在 `heron.db` 新增 `knowledge_mappings` 表作为唯一权威映射源，字段涵盖：`id`、`source_type`（`textbook_toc | textbook_kp | question_part`）、`source_workspace_id`、`source_id`、`source_version`、`source_chapter_no`、`target_type`（`syllabus_point | kg_entry`）、`target_scope_id`、`target_id`（`syllabus_library_points.point_id` 或 `kg_entry_id`）、`match_level`（`coarse | refined | direct`）、`role`（`primary | secondary | example | prerequisite`）、`status`（`suggested | confirmed | stale | rejected`）、`evidence_json`、`created_at`、`updated_at`，并建立 `(target_type, target_scope_id, target_id)`、`(source_type, source_workspace_id, source_chapter_no)` 与 `(status)` 索引。
   - 新增 `backend/core/mapping_store.py` 统一收口 CRUD、引用摘要、`stale` 传播、考点删除/迁移联动，避免业务模块直接拼装 SQL。
2. **不迁旧映射，彻底清理旧链路**：
   - **不提供**旧版 `syllabus_kp_links` / `parsed/mapping.json` 的数据迁移脚本，也不做双写，由用户在考纲页按需重新发起映射；保留老库建表兼容性但不再生写入旧表。
   - M2 收口期彻底删除 `textbook/router.py` 中的 `/workspaces/{id}/syllabus/*` 与 `/mapping/rebuild`、`syllabus/router.py::legacy_router`（`/api/modules/textbook/syllabi*`）、`textbook/{syllabus_library,syllabus_parser}.py` shim，以及 `TextbookToolPage.tsx` 中的 `stepA` / `stepD` 面板。
3. **精炼块中性化、稳定 `source_id` 与版本 `stale` 传播**：
   - 教材精炼块采用全局稳定 `source_id = tbkp-{workspace_id}-{ch_no}-{kp_code}`（TOC 章节为 `tbtoc-{workspace_id}-{ch_no}`），`source_version = v{version}`；移除静态 `is_beyond_syllabus` 标记（改为按具体考纲与激活路线动态推导）。
   - 某章重新 Refine 生成新版本或通过版本弹窗「设为当前版本（激活）」切换版本时，仅将该章指向非当前版本的映射自动标为 `stale`（`rejected` 不复活），其他章不受影响。
4. **模块职责反转与 Obsidian 发布归属**：
   - `textbook` 回归纯粹材料加工模块（导入、切章、多版本 Refine/激活、发布教材章节笔记），仅在顶部展示极简只读引用摘要条及快捷跳转。
   - `syllabus` 成为考试导向 Mapping 主场：`tool_settings['syllabus']` 新增 `mapping_profile_id`（未填回退 `extract_profile_id`）；LLM 对齐引擎迁至 `backend/modules/syllabus/mapper.py`；支持多选 1~N 本教材发起粗/细映射与一键重算 `stale`、按考点逐书展示独立证据与单条 `confirm`/`reject`；映射大纲由考纲页生成至考纲目录 `output/` 并沿用 `ADR-002`（`heron_managed: true`）发布至 Obsidian。

## 放弃的备选方案（Rejected Alternatives）

- **双写或编写旧 `syllabus_kp_links` / `mapping.json` 迁移脚本**：会引入大量兼容分支、代码撞号映射清洗与长期维护包袱，违背保持架构简洁的目标。
- **每次 Refine 生成随机 UUID 或纯内容哈希驱动**：随机 UUID 会割裂跨版本追溯；内容哈希实现复杂度偏高，采用稳定 `source_id` + 章节版本号已足以精准圈定单章 `stale` 范围。
- **新建独立 `backend/modules/mapping/` 业务模块**：映射是跨模块的底层关系服务而非独立用户工作区，核心存储收口在 `backend/core/mapping_store.py`、考试对齐入口归属 `syllabus` 职责更清晰。

## 后果与约束（Consequences）

- 为 `textbook` 彻底松绑，同时直接为 M4（`target_type = kg_entry`）与 M5（`source_type = question_part`）准备好统一映射底座。
- **必须遵守**：所有跨模块映射读写一律经由 `backend/core/mapping_store.py`；教材单章重精炼或历史版本激活后必须触发 `mark_chapter_mappings_stale`；多书覆盖率与考点展开必须按书独立呈现证据与状态，不得混写。
