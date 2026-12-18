# Syllabus 模块 — 当前状态（State）

- **当前状态（一句话客观描述）**：已完整实现独立考纲库的创建、OCR 数字化与 `raw.md` 自动恢复、目录切分、LLM 考点提取、三视图预览/手工编辑与跨教材覆盖率查看，并接入 DirectorySidebar、SnapBoard 与 AgentDock。
- **最后核对日期**：2026-12-18

## 已落地能力清单

- [x] 全局考纲库 CRUD、左侧文件夹分组与指针拖拽排序
- [x] 上传/本地导入 PDF 并通过 OCR Profile 数字化（兼容 MinerU 4.1.7 `middle_json`）
- [x] `raw.md` 缺失或空白时从 `ocr/` 目录自动恢复
- [x] 可编辑 TOC 目录切分与 LLM 考点结构化提取
- [x] Markdown 三视图阅读（`points` / `toc` / `raw`）与考点在线编辑保存
- [x] 跨教材工作区的考纲覆盖率聚合统计（`coverage` 标签）
- [x] 工作区级 AgentDock 预设目标（`syl-summary-md`、`syl-audit-points`）

## 已知坑点与边界限制（Gotchas）

1. **后端路由暂未物理独立**：所有 `/syllabi*` 路由目前仍在 `backend/modules/textbook/router.py` 且 API 前缀为 `/api/modules/textbook/syllabi*`；改动路由前缀会破坏 `frontend/src/api.ts` 与现有测试，需按跨模块契约变更处理。
2. **SnapBoard 面板 ID 稳定**：`step1`、`step2`、`step3`、`results` 已持久化在用户 `localStorage`，不可随意改名。

## Pending

- [ ] 考纲在 `HeronData/syllabi/` 里的文件夹名称改为应用内设定的考纲名称（当前为随机 ID 形式）
- [ ] 创建考纲去掉“学科”字段；工作区栏考纲底下灰字去掉
- [ ] 点开考纲界面后默认打开“跨书覆盖”而非“文档阅读”，并将“跨书覆盖”按钮移到最左边

## 下一步待办（Next Up）

- 评估在后续版本将 `syllabus_library.py`、`syllabus_parser.py` 与 `/syllabi*` 路由物理迁出至 `backend/modules/syllabus/`（保持向后兼容路由别名）。
