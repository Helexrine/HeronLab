# M2：教材模块彻底解耦与 Mapping 入口反转

> **定位**：第二里程碑（依赖 M1 完成模块契约与全局考纲三层模型）。将「Refine 一次、Mapping 多次」与「两套学习系统」落到真实数据层，使 `textbook` 回归纯粹的材料加工模块，并为 M4 知识图谱和 M5 题库铺平共享映射底座。  
> **状态**：规划中（待 M1 完成后开新对话细化并拆 `pending`）。

## 1. 核心目标（Scope）

### A. 全局独立映射关系层（建议沉淀为 `ADR-007`）
- 新建独立表 `knowledge_mappings` 取代工作区私有的 `syllabus_kp_links`：
  - 核心字段：`source_type`（`textbook_toc | textbook_kp | question_part`）、`source_id`、`source_version`、`target_type`（`syllabus_point | kg_entry`）、`target_id`、`match_level`（`coarse | refined | direct`）、`role`（`primary | secondary | example | prerequisite`）、`status`（`suggested | confirmed | stale | rejected`）、`evidence_json`（页码、章节、摘录、来源与时间戳）。
- 提供平滑的幂等迁移脚本：将旧版 `syllabus_kp_links` 与各教材工作区 `parsed/mapping.json` 无损迁入全局映射表。
- **精炼块中性化与版本传播**：
  - 教材按章 Refine 产出的知识点块赋予全局稳定 `source_block_id` 与版本信息；移除静态 `is_beyond_syllabus` 标记（改为由具体目标考纲及路线视图动态推导）；
  - 教材某章重新 Refine 生成新版本时，仅将指向旧版本的映射自动标为 `stale`（待复核）并提供增量重算入口，未变动章节的映射不受影响。

### B. `textbook` 回归纯粹材料加工模块
- 教材创建与精炼流程**解除考纲强绑定**：无考纲的兴趣读物（如描述性无机化学）可直接完成 `导入 → 切章 → 按章 Refine → 版本管理` 全流程。
- **彻底清理旧教材页的 Step A（考纲绑定）与 Step D（映射大纲与重建）**，界面专注材料加工与教材笔记发布（Obsidian 维持现有契约）；仅保留极简的**只读引用摘要条**（展示“当前教材已被哪些考纲/知识图谱引用”并提供快捷跳转）。

### C. 考纲页成为考试导向 Mapping 主场
- 在考纲页直接提供「关联/映射教材」入口：支持多选 1~N 本已切章或已精炼教材，分别发起目录级粗映射或精炼块精准映射，并支持由考纲页触发映射大纲生成/发布。
- 按考点（及所选 Part/路线）展开后，**逐书展示独立证据与待确认/过时（`stale`）映射状态**，不把多本书的覆盖证据混写成单条状态。

## 2. 明确非目标（Out of Scope for M2）

- **不做**知识图谱页面或思维导图渲染（留待 M4，但 `knowledge_mappings` 预留 `target_type = kg_entry`）。
- **不做**题库模块业务代码（留待 M5，但 `knowledge_mappings` 预留 `source_type = question_part`）。
- 不强制改造或扩展 Obsidian 发布逻辑（沿用既有 `ADR-002` 契约）。

## 3. 关键源码锚点

- `backend/core/db.py`（`syllabus_points`、`knowledge_points`、`syllabus_kp_links`）
- `backend/modules/textbook/{router.py,chapter_harness.py,mapper.py,state.py}`
- `frontend/src/modules/textbook/TextbookToolPage.tsx`、`frontend/src/modules/syllabus/SyllabusToolPage.tsx`

## 4. 验收标准（DoD）

- 无考纲兴趣读物可在教材模块完整跑通导入、切章与多版本精炼；
- 旧教材工作区的已有映射经迁移后在考纲页完整保留，无数据丢失；
- 可直接从考纲页选择多本教材发起粗/细映射并逐书查看证据；重新精炼单章时仅受影响映射进入 `stale` 状态；
- 通过全套后端回归测试并完成桌面打包核验。
