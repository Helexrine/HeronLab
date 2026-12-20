# Syllabus 模块 — 技术架构（Architecture）

> **去重声明**：不重复框架层说明（见 `project_architecture.md`）。本文仅声明本模块复用的框架能力、独特解析流水线及与 `textbook` 的兼容边界。

## 1. 复用的框架能力（点名）

- **前端壳层**：`HeronModuleProps`、`DirectorySidebar`（`module_type="syllabus"`）、`SnapBoard`（4 块默认行：`step1`/`step3` split、`step2`、`results`）、`AgentDockPanel`（预设目标 `syl-summary-md`、`syl-audit-points`）、`MarkdownReader`、`InlineJobProgress`、`FilePickerInput`。
- **后端核心**：`HeronDB`（`syllabi`、`folders`、`tool_settings['syllabus']`）、`ModuleManifest`（`api_prefix="/api/modules/syllabus"`，只读/读写目录解析器委托至 `backend.modules.syllabus.library`）、`ocr_providers`（含 MinerU `load_ocr_output_dir`）、`llm_client`、`jobs`。

## 2. 考纲存储目录与产物

目录路径：`heron_data/workspaces/syllabus/<安全标题>/`（标题冲突时为 `<安全标题>_<syllabus_id 末6位>`；兼容旧版 `syllabi/` 目录会在启动时自动幂等迁入并重写 `source_file`；目录创建即写入初始 `syllabus.json` 归属标记，归属优先以 `syllabus.json` 的 `syllabus_id` 为准）
- `ocr/`：OCR 引擎原始产物
- `raw.md`：数字化原始全文；若缺失或为空，`library.recover_raw_md_from_ocr()` 会自动从 `ocr/` 重建
- `toc.json` & `toc_raw.md`：切分后的考纲章节目录结构与原始目录 Markdown
- `syllabus.json`：结构化考点列表（`code`, `title`, `description`, `parent_code` 等）
- `Syllabus_Points.md`：面向阅读与 Agent 检视的考点汇总 Markdown

删除的考纲目录归档到 `heron_data/workspaces/syllabus/ARCHIVED/<原目录名>_<YYYYMMDD-HHMMSS>`（冲突时追加 `-2`、`-3`…）；目录不存在时不创建归档目录。

## 3. 核心三步流水线与结果视图

1. **Step 1（数字化输入）**：新建考纲条目，支持文件上传或本地路径导入 + `page_offset`，调用所选 `OCRProfile`（默认读取 `tool_settings['syllabus'].default_ocr_profile_id`）生成 `ocr/` 与 `raw.md`。
2. **Step 2（目录切分）**：`POST /api/modules/syllabus/{id}/slice` 生成 `toc.json` 草案，前端支持手工增删改章节区间。
3. **Step 3（考点提取）**：`POST /api/modules/syllabus/{id}/extract` 调用所选 `LLMProfile`（默认读取 `tool_settings['syllabus'].extract_profile_id`）按目录结构提取考点，写入 `syllabus.json` 与 `Syllabus_Points.md`，同步更新 SQLite `syllabi.point_count` 与状态。
4. **Results 面板（三标签）**：
   - `reader`：切换预览 `points` / `toc` / `raw` 三种 Markdown
   - `points`：在线手工编辑标题、学科与逐条考点并 `PUT /api/modules/syllabus/{id}` 保存
   - `coverage`：查询 `GET /api/modules/syllabus/{id}/coverage` 展示该考纲在各已绑定教材工作区中的覆盖情况

## 4. 独立设置存储（`tool_settings['syllabus']`）

由 `backend/modules/syllabus/settings.py` 管理，Schema 为：
`{"default_ocr_profile_id": "", "extract_profile_id": ""}`
- **首读回退**：当 SQLite `tool_settings` 尚未保存过 `syllabus` 行（或存为空对象）时，自动回退读取 `tool_settings['textbook']` 的 `default_ocr_profile_id` 与 `toc_profile_id`（若空再回退 `chapter_profile_id`）。
- **保存后独立**：一旦调用 `PUT /api/modules/syllabus/settings` 落库（即使显式保存空字符串），后续读取一律以 `tool_settings['syllabus']` 为准，不再回退 `textbook`。

## 5. 专有 API 路由（`/api/modules/syllabus`）

静态路由均声明在 `/{syllabus_id}` 之前以避免路径遮蔽：
- 设置：`GET /settings`、`PUT /settings`
- 列表与创建：`GET ""`、`POST ""`、`POST /upload`、`POST /import-local`（仅 `POST ""` 校验归一化标题唯一性，冲突返回 409；upload/import-local 等内部创建路径不校验）
- 流水线：`POST /{syllabus_id}/digitize-upload`、`POST /{syllabus_id}/digitize-local`、`POST /{syllabus_id}/slice`、`POST /{syllabus_id}/extract`
- 详情、读写与覆盖率：`GET /{syllabus_id}`、`PUT /{syllabus_id}`、`DELETE /{syllabus_id}`、`GET /{syllabus_id}/markdown`、`GET /{syllabus_id}/coverage`
  - `PUT /{syllabus_id}`：标题改为其他已存在标题（归一化后）返回 409；成功改名会同步重命名目录、修复 `source_file` 并刷新已绑定教材工作区；失败时回滚目录、DB 与工作区状态
  - `DELETE /{syllabus_id}`：目录归档至 `ARCHIVED`，解绑全部教材工作区并删除 DB 行，响应含 `archived_to`；目录不存在时仅删 DB 行（`archived_to` 为空、不建 `ARCHIVED`），后续步骤失败时恢复目录并重新绑定工作区
- **向后兼容别名**：`backend/modules/syllabus/router.py` 同时导出 `legacy_router`（前缀 `/api/modules/textbook`），将全部 `/syllabi*` 旧路径映射到同一组 handler。
