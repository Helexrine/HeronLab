# M2：教材模块彻底解耦与 Mapping 入口反转

> **定位**：第二里程碑（依赖 M1 完成模块契约与全局考纲三层模型）。将「Refine 一次、Mapping 多次」与「两套学习系统」落到真实数据层，使 `textbook` 回归纯粹的材料加工模块，并为 M4 知识图谱和 M5 题库铺平共享映射底座。  
> **状态**：规划与契约已定稿（已落盘 [ADR-007](../decisions/ADR-007-knowledge-mappings-and-material-decoupling.md) 并拆解 `M2-1`~`M2-5` `pending` 条目，按 4 波次多 Agent 并行编排推进）。

## 1. 核心目标（Scope）

### A. 全局独立映射关系层（建议沉淀为 `ADR-007`）
- 新建独立表 `knowledge_mappings` 取代工作区私有的 `syllabus_kp_links`：
  - 核心字段：`source_type`（`textbook_toc | textbook_kp | question_part`）、`source_id`、`source_version`、`target_type`（`syllabus_point | kg_entry`）、`target_id`、`match_level`（`coarse | refined | direct`）、`role`（`primary | secondary | example | prerequisite`）、`status`（`suggested | confirmed | stale | rejected`）、`evidence_json`（页码、章节、摘录、来源与时间戳）。
- **不迁旧映射（斩草除根）**：以 `knowledge_mappings` 为唯一权威表，不写旧版 `syllabus_kp_links` / `parsed/mapping.json` 的迁移脚本与双写逻辑；核心 CRUD 与 `stale` 传播统一收口在 `backend/core/mapping_store.py`。
- **精炼块中性化、稳定标识与版本闭环**：
  - 教材按章 Refine 产出的知识点块赋予全局稳定 `source_id`（`tbkp-{workspace_id}-{ch_no}-{kp_code}`，TOC 为 `tbtoc-{workspace_id}-{ch_no}`）与章节版本号（`v1`/`v2`...）；移除静态 `is_beyond_syllabus` 标记（改为由目标考纲及路线视图动态推导）；
  - 教材页版本预览弹窗补齐「设为当前版本（激活）」按钮；单章重新 Refine 或切换激活版本时，仅将指向非当前版本的该章映射自动标为 `stale`（`rejected` 不复活），其他章不受影响。

### B. `textbook` 回归纯粹材料加工模块
- 教材创建与精炼流程**解除考纲强绑定**：无考纲的兴趣读物（如描述性无机化学）可直接完成 `导入 → 切章 → 按章 Refine → 版本管理` 全流程。
- **彻底清理旧链路**：删除 `textbook/router.py` 中的 `/workspaces/{id}/syllabus/*` 与 `/mapping/rebuild`、清理 M1 遗留的 `/api/modules/textbook/syllabi*` 兼容别名与 `textbook/{syllabus_library,syllabus_parser}.py` shim，并移除教材页 `Step A`（考纲绑定）与 `Step D`（映射大纲与重建）；界面专注材料加工与教材笔记发布（Obsidian 维持 `ADR-002`），仅保留极简**只读引用摘要条**（展示引用本教材的考纲及快捷跳转）。

### C. 考纲页成为考试导向 Mapping 主场
- 在 `tool_settings['syllabus']` 与 `SyllabusSettingsPanel` 新增 `mapping_profile_id`（未填回退 `extract_profile_id`）；LLM 对齐引擎迁至 `backend/modules/syllabus/mapper.py`。
- 在考纲页直接提供「关联/映射教材」弹窗：支持多选 1~N 本已切章或已精炼教材，分别勾选粗映射（TOC）、细映射（已精炼章）或「一键重算 `stale` 映射」，并支持由考纲页生成映射大纲至考纲目录 `output/` 并沿用 `ADR-002` 发布至 Obsidian。
- 按考点（及所选 Part/路线）展开后，**逐书展示独立证据与审核状态**（`suggested | confirmed | stale | rejected`），支持单条确认/驳回/重算，不把多本书的覆盖证据混写成单条状态。

## 2. 明确非目标（Out of Scope for M2）

- **不做**知识图谱页面或思维导图渲染（留待 M4，但 `knowledge_mappings` 预留 `target_type = kg_entry`）。
- **不做**题库模块业务代码（留待 M5，但 `knowledge_mappings` 预留 `source_type = question_part`）。
- 不强制改造或扩展 Obsidian 发布逻辑（沿用既有 `ADR-002` 契约）。

## 3. 关键源码锚点

- `backend/core/db.py`（`syllabus_points`、`knowledge_points`、`syllabus_kp_links`）
- `backend/modules/textbook/{router.py,chapter_harness.py,mapper.py,state.py}`
- `frontend/src/modules/textbook/TextbookToolPage.tsx`、`frontend/src/modules/syllabus/SyllabusToolPage.tsx`

## 4. 验收标准（DoD）

- 无考纲兴趣读物可在教材模块完整跑通导入、切章、多版本精炼、版本激活与教材笔记发布；
- 考纲页可直接选择多本教材发起粗/细映射、逐书查看证据与执行 `confirm`/`reject` 并生成发布映射大纲；单章重精炼或版本激活时仅受影响映射进入 `stale` 状态并支持一键重算；
- 旧教材绑定/映射重建路由、M1 兼容别名与 shim、`stepA`/`stepD` 已彻底清理；
- 通过全套后端回归测试、前端构建并完成桌面打包核验。

## 5. 分会话拆解与多 Agent 并行编排（`M2-1`~`M2-5`）

- **Wave 1（串行强前置）**：`M2-1`（`framework`，`project_state.md`）— `knowledge_mappings` 表 + `backend/core/mapping_store.py` + 契约单测，冻结共享接口签名。
- **Wave 2（跨模块真并行，零文件重叠）**：`M2-2`（`textbook`，`modules/textbook/state.md`）∥ `M2-3`（`syllabus` 后端，`modules/syllabus/state.md`），合并并冻结 M2 API Schema。
- **Wave 3（考纲前端）**：`M2-4`（`syllabus` 前端，`modules/syllabus/state.md`）— 映射设置、多选教材弹窗、逐书证据/状态审核与考纲侧大纲发布入口。
- **Wave 4（双路并行清理 + Coordinator 收口打包）**：`M2-5`（`project_state.md`）— `Textbook Cleanup Worker` ∥ `Syllabus & Tests Cleanup Worker`，最后由 Coordinator 统一更新顶层文档、全量测试与桌面打包。
