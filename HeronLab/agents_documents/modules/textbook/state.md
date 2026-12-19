# Textbook 模块 — 当前状态（State）

- **当前状态（一句话客观描述）**：已完整实现工作区管理、考纲绑定、教材 OCR 与 TOC 切章、按章 Preset 子 Agent 精炼、渐进式考纲映射及 Obsidian 发布，并已接入 DirectorySidebar、SnapBoard 与 AgentDock。
- **最后核对日期**：2026-12-19

## 已落地能力清单

- [x] 工作区 CRUD、左侧文件夹分组与指针拖拽排序
- [x] 绑定全局考纲库或工作区内直接导入考纲
- [x] 教材 PDF 上传/本地导入、`page_offset` 校正与可编辑 TOC 切章
- [x] 内置与自定义提取 Preset 管理（`TextbookSettingsPanel.tsx`）
- [x] 按章多选子 Agent 精炼 + 自定义反馈 + 单章 Markdown 预览（Preset 开关真正控制 Prompt 与渲染输出）
- [x] 章节重新精炼旧版本自动归档（`output/chapters/chNN/archive/` 与 `parsed/kp/archive/`，并在 `state.json` 记录 `versions` 列表）及多版本弹窗选择预览
- [x] 渐进式考纲-知识点映射重建与 `output/manifest.json` Obsidian 发布
- [x] 工作区级 AgentDock 预设目标（`tb-summary-md`、`tb-coverage-gaps`）
- [x] 删除工作区改为归档目录（`workspaces/textbook/ARCHIVED/<slug>_<时间戳>`），保留聊天记录与考纲库

## 已知坑点与边界限制（Gotchas）

1. **共享路由文件冲突风险**：`backend/modules/textbook/router.py` 同时承载了 `syllabus` 模块的 `/syllabi*` 路由；修改本文件时切勿误删或改动考纲库路由段。
2. **原子写约束**：任何修改工作区 `state.json` 的逻辑必须通过 `state.py` 的 `save_state()`，禁止直接 `write_text` 覆盖。
3. **SnapBoard 面板 ID 稳定**：`stepA`、`stepB`、`stepB2`、`stepC`、`stepD` 已持久化在用户本地 `localStorage`，改名会导致用户自定义布局重置。
4. **删除即归档**：`DELETE /workspaces/{id}` 只移动工作区目录到 `workspaces/textbook/ARCHIVED/`，不删除聊天会话/消息、考纲库条目或 Obsidian 文件；归档失败时 DB 行保持不变，DB 删除失败时归档目录移回原路径且 DB 行保留。

## Pending

（当前无待办）

## 下一步待办（Next Up）

- 待 `syllabus` 路由独立拆分时，清理 `router.py` 中的考纲库路由残留。
- 视后续需求扩展更多学科内置 Preset（在 `settings.py` 注册）。
