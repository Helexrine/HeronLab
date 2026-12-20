# Textbook 模块 — 技术架构（Architecture）

> **去重声明**：不重复框架层说明（见 `project_architecture.md`）。本文仅声明本模块复用的框架能力及独有流水线与接口。

## 1. 复用的框架能力（点名）

- **前端壳层**：`HeronModuleProps`、`DirectorySidebar`（`module_type="textbook"`）、`SnapBoard`（4 块默认行：`stepA`/`stepB` split、`stepB2`、`stepC`、`stepD`）、`AgentDockPanel`（预设目标 `tb-summary-md`、`tb-coverage-gaps`）、`MarkdownReader`、`InlineJobProgress`、`FilePickerInput`。
- **后端核心**：`HeronDB`（`workspaces`, `tool_settings`, `syllabus_points`, `knowledge_points`, `syllabus_kp_links`）、`mapping_store`（`knowledge_mappings` 共享仓储）、`ocr_providers`、`llm_client`、`jobs`、`vault_publisher`（`output/manifest.json`）、`backend/core/archive.py`（删除目录归档 `move_to_archive`）。

## 2. 模块独有工作区结构与状态机

工作区路径：`heron_data/workspaces/textbook/<slug>/`
- `raw/`：原始 PDF 或导入源文件
- `ocr/`：OCR 引擎原始产物（含 MinerU `middle_json`）
- `parsed/`：切分后的章节文本、精炼 Markdown、映射 JSON、`summary.md` 等
- `output/`：面向 `vault_publisher.py` 的成品 Markdown、图片与 `manifest.json`
- `state.json`：由 `state.py` 原子写入（`state.json.tmp` → `os.replace`）的单点状态真相：
  - `syllabus.status`: `pending | done | failed`
  - `book.status`: `pending | ocr_done | sliced | failed`
  - `mapping.status`: `pending | coarse | progressive | failed`
  - `chapters`: 按章记录精炼状态、所选 Preset 与产出路径

## 3. 核心四步流水线

1. **Step A（考纲绑定）**：绑定全局考纲库条目（`/workspaces/{id}/syllabus/bind`）或直接上传/导入考纲写入 `syllabus_points`。
2. **Step B / B2（教材导入与 TOC 切章）**：`book_ingestor.py` 支持上传或本地路径导入 + `page_offset` 偏移，OCR 数字化后生成可编辑 TOC 草案，确认后执行 `/book/slice-toc` 物理切章。
3. **Step C（按章子 Agent 精炼与版本闭环）**：`chapter_harness.py` 按用户勾选章节 + 选定 `ExtractionPreset`（默认 `pure_math_derivation`，由 `settings.py` `ensure_builtin_presets` 初始化）+ 可选 `customFeedback` 并行/按序精炼，支持单章 Markdown 预览。精炼产物中性化（移除静态 `is_beyond_syllabus` 标记，未绑定考纲时不伪造 `syllabus_id`），为每个 KP 写入全局稳定 `source_id = tbkp-{workspace_id}-{ch_no}-{kp_id}` 与章节版本 `source_version = vN`；归档旧版时同步记录 `kp_archive_rel_path`（相对 `parsed/`）以支持 `activate_chapter_version` 双向切换（归档原当前版、恢复目标 Markdown 与 KP JSON、刷新 SQLite `knowledge_points` 并原子写入 `state.json`）。每次新版本落盘或版本激活后，仅对该章调用 `mapping_store.mark_chapter_mappings_stale(..., current_version=vN, source_types=("textbook_kp",))` 传播 `stale`（`rejected` 不复活、其他章不受影响）。
4. **Step D（渐进式映射与发布）**：`mapper.py` 将已精炼章节的 `knowledge_points` 与 `syllabus_points` 写入 `syllabus_kp_links`（区分覆盖/未覆盖/超纲），生成 `output/manifest.json`，调用 `vault_publisher.publish_workspace_output()` 同步 Obsidian。

## 4. 本模块专有 API 路由（前缀 `/api/modules/textbook`）

- 配置与预设：`GET/PUT /settings`、`GET/PUT /presets`
- 工作区生命周期：`GET/POST /workspaces`、`GET/DELETE /workspaces/{workspace_id}`（删除时目录归档至 `workspaces/textbook/ARCHIVED/<slug>_<时间戳>`，响应含 `archived_to`；归档/DB 删除失败时回滚目录并保留 DB 行，聊天与考纲库数据不受影响）
- 考纲绑定：`POST /workspaces/{workspace_id}/syllabus/{bind,upload,import-local}`、`PUT /workspaces/{workspace_id}/syllabus`
- 教材与切章：`POST /workspaces/{workspace_id}/book/{upload,import-local,slice-toc}`
- 精炼、版本激活、预览、引用摘要、映射与发布：`POST /workspaces/{workspace_id}/chapters/refine`、`GET /workspaces/{workspace_id}/chapters/{chapter_no}/markdown`、`POST /workspaces/{workspace_id}/chapters/{chapter_no}/versions/{version}/activate`、`GET /workspaces/{workspace_id}/references`（只读引用摘要）、`POST /workspaces/{workspace_id}/mapping/rebuild`、`POST /workspaces/{workspace_id}/publish`
