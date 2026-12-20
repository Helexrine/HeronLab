# Textbook 模块 — 当前状态（State）

- **当前状态（一句话客观描述）**：已彻底解除考纲强绑定并回归纯粹材料加工模块：支持无考纲教材工作区管理、OCR 与 TOC 切章、按章 Preset 子 Agent 精炼、多版本归档预览与激活回滚、`stale` 传播、只读跨模块引用摘要条及教材章节 Obsidian 发布。
- **最后核对日期**：2026-12-20

## 已落地能力清单

- [x] 工作区 CRUD、左侧文件夹分组与指针拖拽排序
- [x] 教材 PDF 上传/本地导入、`page_offset` 校正与可编辑 TOC 切章
- [x] 内置与自定义提取 Preset 管理（`TextbookSettingsPanel.tsx`）
- [x] 按章多选子 Agent 精炼 + 自定义反馈 + 单章 Markdown 预览（Preset 开关真正控制 Prompt 与渲染输出）
- [x] 章节重新精炼旧版本自动归档（`output/chapters/chNN/archive/` 与 `parsed/kp/archive/`，并在 `state.json` 记录 `versions` 列表及 `kp_archive_rel_path`）、多版本弹窗选择预览与「设为当前版本」激活回滚（`POST /workspaces/{id}/chapters/{ch_no}/versions/{version}/activate`）
- [x] 精炼块中性化（移除静态 `is_beyond_syllabus` 与未绑定考纲时的伪造 `syllabus_id`）、稳定 `source_id`（`tbkp-{ws_id}-{ch_no}-{kp_id}`）与 `source_version`（`vN`），并在重精炼/版本激活后按章调用 `mapping_store.mark_chapter_mappings_stale`
- [x] 只读跨模块引用摘要接口（`GET /workspaces/{id}/references`）与顶部极简只读引用摘要条（含快捷跳转至考纲页）
- [x] M2-5 旧绑定与旧映射彻底清理：删除 `/workspaces/{id}/syllabus/*`、`/mapping/rebuild`、`textbook/{syllabus_library,syllabus_parser}.py` shim 及 `TextbookToolPage.tsx` 的 `stepA`/`stepD`；`mapper.py` 精简为纯教材章节 `output/manifest.json` Obsidian 发布
- [x] 工作区级 AgentDock 预设目标（`tb-summary-md`、`tb-coverage-gaps`）
- [x] 删除工作区改为归档目录（`workspaces/textbook/ARCHIVED/<slug>_<时间戳>`），保留聊天记录与考纲库

## 已知坑点与边界限制（Gotchas）

1. **原子写约束**：任何修改工作区 `state.json` 的逻辑必须通过 `state.py` 的 `save_state()`，禁止直接 `write_text` 覆盖。
2. **SnapBoard 面板 ID 稳定**：当前保留 `stepB`、`stepB2`、`stepC`（`SnapBoard.normalizeRows` 自动平滑忽略旧 `localStorage` 中的 `stepA`/`stepD`），不可随意改名。
3. **删除即归档**：`DELETE /workspaces/{id}` 只移动工作区目录到 `workspaces/textbook/ARCHIVED/`，不删除聊天会话/消息、考纲库条目或 Obsidian 文件；归档失败时 DB 行保持不变，DB 删除失败时归档目录移回原路径且 DB 行保留。

## Pending

- *暂无待办（M2 全部完成）。*

## 下一步待办（Next Up）

- 视后续需求扩展更多学科内置 Preset（在 `settings.py` 注册）。
