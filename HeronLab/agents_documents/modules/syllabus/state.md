# Syllabus 模块 — 当前状态（State）

- **当前状态（一句话客观描述）**：已完整实现独立考纲库的创建、OCR 数字化与 `raw.md` 自动恢复、目录切分、LLM 考点提取、三视图预览/手工编辑与跨教材覆盖率查看，并接入 DirectorySidebar、SnapBoard 与 AgentDock。
- **最后核对日期**：2026-12-19

## 已落地能力清单

- [x] 全局考纲库 CRUD、左侧文件夹分组与指针拖拽排序
- [x] 上传/本地导入 PDF 并通过 OCR Profile 数字化（兼容 MinerU 4.1.7 `middle_json`）
- [x] `raw.md` 缺失或空白时从 `ocr/` 目录自动恢复
- [x] 可编辑 TOC 目录切分与 LLM 考点结构化提取
- [x] Markdown 三视图阅读（`points` / `toc` / `raw`）与考点在线编辑保存
- [x] 跨教材工作区的考纲覆盖率聚合统计（`coverage` 标签）
- [x] 工作区级 AgentDock 预设目标（`syl-summary-md`、`syl-audit-points`）
- [x] 显式 `POST /syllabi` 创建与 `PUT /syllabi/{id}` 改名校验归一化标题唯一性（`strip().casefold()`，冲突返回 409；仅大小写/空白差异的原地改名不自冲突；upload/import/迁移等内部路径不校验）
- [x] 改名时同步重命名考纲目录并修复 `source_file` 及已绑定教材工作区的 `state.json` / `parsed/syllabus.json`；同步失败时回滚 DB、目录与工作区状态
- [x] 删除考纲改为将目录归档到 `workspaces/syllabus/ARCHIVED/<原目录名>_<时间戳>`，再解绑教材工作区并删除 DB 行，响应含 `archived_to`；目录不存在时不创建归档目录，后续失败时恢复目录并重新绑定工作区；旧版 `syllabi/` 目录会在启动时自动幂等迁入 `workspaces/syllabus/`

## 已知坑点与边界限制（Gotchas）

1. **后端路由暂未物理独立**：所有 `/syllabi*` 路由目前仍在 `backend/modules/textbook/router.py` 且 API 前缀为 `/api/modules/textbook/syllabi*`；改动路由前缀会破坏 `frontend/src/api.ts` 与现有测试，需按跨模块契约变更处理。
2. **SnapBoard 面板 ID 稳定**：`step1`、`step2`、`step3`、`results` 已持久化在用户 `localStorage`，不可随意改名。
3. **目录归属以 `syllabus.json` 为准**：考纲目录可因改名而不等于标题或 `syllabus_id`，`syllabus_dir()` 优先按 `syllabus.json` 的 `syllabus_id` 归属解析，不要手工移动目录。

## Pending

- [ ] **M1-3 扶正 `syllabus` 物理独立模块与修复坑点 #8**（依据 `ADR-005`、依赖 M1-1）：将 `syllabus_library.py`、`syllabus_parser.py` 及 `/syllabi*` 路由物理迁出至 `backend/modules/syllabus/{router,library,parser,schemas}.py`，登记进 `ModuleManifest` 并挂载 `/api/modules/syllabus`（保留 `/api/modules/textbook/syllabi*` 兼容路由别名与薄导出 shim）；独立出 `tool_settings['syllabus']`（首读空时回退 `textbook` 默认值）并接入模块管理内嵌设置；修复 `agent_tools.py::resolve_workspace_root` 与 `agent_chat.py::get_agent_tree`（只读 `find_syllabus_dir`）的考纲目录解析不一致；清理废弃组件 `SyllabusLibraryModal.tsx` 并更新 `api.ts` 前缀。建议编排：原生 `/swarm`（全员 `Gemini Helium (High)`）——后端 Worker（`workspace: "share"`）负责迁出 `backend/modules/syllabus/*`、兼容路由与全套回归测试，前端 Worker（`workspace: "share"`）清理死代码并切换 `api.ts` 前缀，审查 Worker（`workspace: "inherit"`）执行跨模块 Diff 交叉审查。
- [ ] **M1-4 考纲三层模型与两段式逐 Part 解析引擎**（依据 `ADR-006`、依赖 M1-3）：在 `db.py` 幂等落地 `syllabus_parts`、`syllabus_library_points`（全局不可变 `point_id` + `UNIQUE(part_id, code)`）、`syllabus_routes` 三张权威表及 `syllabi` 扩展列并同步 `syllabus.json` v2；实现锚定 `pdf_page` 的 Stage 1 混合识别（多级 PDF 书签 + 全文骨架 + 表格 Topic `1`/`1.1` 重置点探测 + 考核概览/Appendix 9，默认排除 `Appendix 2` 等伪编号附录，区分 `content | glossary | reference`）；实现 Stage 2 逐 Part 表格纠错预处理器（去错位子表头、恢复 `rowspan` 左移 1 列、合并无编号左移 2 列续行）、Topic 边界分块、单 Part 内 `seen_codes` 去重、PUA/裸 LaTeX 修复、自检告警与单 Part 局部重跑；实现按激活路线计算的覆盖率接口与 M1 教材兼容物化（透传 `point_id`），并以 Edexcel 9FM0 样本完成回归测试。建议编排：原生 `/swarm`（全员 `Gemini Helium (High)`，`workspace: "share"`）——先落地 DB/Schema 契约后双 Worker 并行：引擎 Worker 负责 Stage 1/2 预处理、API、路线覆盖率与 9FM0 离线单测，Prompt Worker 负责 Stage 1/2 LLM Prompt 工程、PUA/LaTeX 修复与 9FM0 真实样本抽检。
- [ ] **M1-5 考纲页「浏览态 / 维护态」重构、路线切换、考点删除迁移与 M1 打包核验**（依据 `ADR-006`、`ui_design.md`，依赖 M1-4）：后端新增 `points/{point_id}/references` 引用查询与删除考点接口（支持「解绑并删除」或「合并迁移到同考纲另一考点并同步改写已绑定教材 `mapping.json` / `syllabus_kp_links`」，含失败回滚单测）；前端重构 `SyllabusToolPage.tsx`，解析完成后默认全宽浏览态（路线选择与非阻断前置/超选校验提示、按 Part 分组覆盖率/阅读器/只读考点清单、顶部仅在任务运行/失败时显示状态条），显式维护态保留原 `SnapBoard` 布局 ID 并升级 `step2`（Stage 1 草案表与首页预览）、`step3`（单 Part 重跑与自检告警）及考点编辑与删除迁移弹窗；顶部降噪为「刷新 + 维护开关 + ⋯更多菜单」；全部验收后按 `RELEASE.md` 完成桌面打包供人工核验。建议编排：原生 `/swarm`（全员 `Gemini Helium (High)`，`workspace: "share"`）——后端 Worker 负责删除迁移 API 与回滚单测，前端 Worker 负责 `SyllabusToolPage` 重构与 UI 规范打磨，Coordinator 合并验收并执行桌面打包。

## 下一步待办（Next Up）

- M1 全部 5 条 `pending` 验收打包清零后，按 `roadmap/README.md` 启动 M2（教材去考纲强绑定与独立 `knowledge_mappings` 表）分析与拆单。
