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
- [x] 删除考纲改为将目录归档到 `syllabi/ARCHIVED/<原目录名>_<时间戳>`，再解绑教材工作区并删除 DB 行，响应含 `archived_to`；目录不存在时不创建归档目录，后续失败时恢复目录并重新绑定工作区

## 已知坑点与边界限制（Gotchas）

1. **后端路由暂未物理独立**：所有 `/syllabi*` 路由目前仍在 `backend/modules/textbook/router.py` 且 API 前缀为 `/api/modules/textbook/syllabi*`；改动路由前缀会破坏 `frontend/src/api.ts` 与现有测试，需按跨模块契约变更处理。
2. **SnapBoard 面板 ID 稳定**：`step1`、`step2`、`step3`、`results` 已持久化在用户 `localStorage`，不可随意改名。
3. **目录归属以 `syllabus.json` 为准**：考纲目录可因改名而不等于标题或 `syllabus_id`，`syllabus_dir()` 优先按 `syllabus.json` 的 `syllabus_id` 归属解析，不要手工移动目录。

## Pending

（当前无待办）

## 下一步待办（Next Up）

- 评估在后续版本将 `syllabus_library.py`、`syllabus_parser.py` 与 `/syllabi*` 路由物理迁出至 `backend/modules/syllabus/`（保持向后兼容路由别名）。
