# ADR-006: 考纲三层数据模型、选修路线与两段式逐 Part 解析

- **Status**: Accepted
- **Date**: 2026-12-19
- **Scope**: `backend/core/db.py`, `backend/modules/syllabus/{router.py,library.py,parser.py,schemas.py}`, `frontend/src/modules/syllabus/`

## 背景（Context）

旧版考纲解析在 `syllabus_parser.py` 中仅提取 PDF 一级书签、截断前 18000 字并按 40000 字硬切块，且使用全局 `seen_codes` 硬去重。实测 Edexcel 9FM0（92 页 OCR）暴露出：① 8 个选修 Paper 的一级 `#` 标题全部丢失；② 印刷页码与 `pdf_page` 存在偏移（+4）；③ Core Pure 被 Paper 1/2 共用，9 个内容 Part 均从 `1.1` 重编导致 68.6% 撞号（96.3% 选修考点被丢弃）；④ 存在 `4X → 3X` 前置依赖、允许超选（>2 门）、D1/D2 附带 Glossary 及 `Appendix 2: Notation` 伪编号表、跨页合并单元格左移与无编号续行等问题。

## 决策（Decision）

1. **三层权威模型 + 选修路线（SQLite + `syllabus.json` v2）**：
   - `syllabi` 扩展考纲元信息列（`exam_board`、`spec_code`、`spec_version`、`route_rules_json`、`schema_version`）。
   - 新增 `syllabus_parts`：支持 `paper_codes_json`（多 Paper 共用 1 Part）、`requirement`（`compulsory | optional | shared_meta`）、`option_group`、`requires_part_ids_json`、`page_ranges_json`（多段不连续 `pdf_page`，每段标 `role: content | glossary | reference`）与独立 `extract_status`。
   - 新增 `syllabus_library_points`：采用全局不可变主键 `point_id`（`spt-xxxxxxxx`），归属 `(syllabus_id, part_id)`，以 `UNIQUE(part_id, code)` 在 Part 内隔离编号命名空间，拆分 `topic_code`/`topic_title`/`code`/`title`/`description`/`guidance`/`pdf_pages_json`。
   - 新增 `syllabus_routes`：保存用户选修 Part 组合与激活态；按 `route_rules_json` 与 `requires_part_ids_json` 提供非阻断式合法性/超选提示，覆盖率按激活路线动态计算。普通无选修考纲退化为 1 个 `compulsory` Part。
2. **两段式逐 Part 解析引擎（唯一锚定 `pdf_page`）**：
   - **Stage 1（Part 识别）**：融合 PDF 多级书签 + 全文页骨架 + 表格 Topic `1`/`1.1` 重置点探测 + 考核概览/AO/Appendix 9 信息，识别 Part 清单、多段 `pdf_page` 角色与选修规则，默认排除行政页与 `Appendix 2` 等伪编号附录，输出可编辑草案表供人工核对（带首页预览）。
   - **Stage 2（逐 Part 提取与清洗）**：仅对 `role="content"` 段执行确定性表格预处理（剥离错位子表头、恢复 `rowspan` 左移 1 列、合并无编号左移 2 列续行）后按 Topic 边界分块并透传 `current_topic` 调用 LLM；`seen_codes` 严格限定在单 `part_id` 内；修复 PUA 乱码与补齐裸 LaTeX `$...$`；`glossary`/`reference` 段清洗后拼入可读 `Syllabus_Points.md` 但不入考点表、不计覆盖率分母。支持全量提取与**单个 Part 局部重跑**。
3. **M1 → M2 兼容桥**：
   - M1 保留既有教材副本表 `syllabus_points` 与 `textbook/mapper.py` 不做重构；物化到 `<ws>/parsed/syllabus.json` 时按当前激活路线输出（单 Part 保持 `code`，多 Part 使用 `<part_code>:<code>`）并透传 `point_id` 供 M2 切换 `knowledge_mappings`。旧测试数据不强制做复杂无损迁移，仅保障 `heron.db` 幂等建表与测试全绿。

## 放弃的备选方案（Rejected Alternatives）

- **仅靠 `#` 标题或前 18000 字切分**：无法应对 9FM0 等真实考纲中 OCR 丢失选修卷标题及长文档跨页不连续结构。
- **在 M1 直接重构 `textbook/mapper.py` 改用 `point_id`**：会侵入 M2 职责边界，拉大单里程碑改动面与回归风险。
- **仅做「提取 / 排除」二元切分并禁止超选**：会丢失 D1/D2 Glossary 等高价值阅读参考，且与 Edexcel 允许报考超 2 门选修的真实规则冲突。

## 后果与约束（Consequences）

- 彻底根治跨 Part 编号撞号与漏点，同时为 M2 独立映射表与 M4 思维导图知识图谱提供稳定的全局不可变 `point_id`。
- **必须遵守**：所有内部页码范围一律以 `<a id="pNNNN"></a>` 对应的 `pdf_page` 为准，绝不混用印刷页码；`syllabus` 后端物理迁出至 `backend/modules/syllabus/` 后须保留 `/api/modules/textbook/syllabi*` 兼容别名直至 M2 清理。
