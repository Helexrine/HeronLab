# Syllabus 模块 — 技术架构（Architecture）

> **去重声明**：不重复框架层说明（见 `project_architecture.md`）。本文仅声明本模块复用的框架能力、独特解析流水线及与 `textbook` 的兼容边界。

## 1. 复用的框架能力（点名）

- **前端壳层**：`HeronModuleProps`、`DirectorySidebar`（`module_type="syllabus"`）、`SnapBoard`（4 块默认行：`step1`/`step3` split、`step2`、`results`）、`AgentDockPanel`（预设目标 `syl-summary-md`、`syl-audit-points`）、`MarkdownReader`、`InlineJobProgress`、`FilePickerInput`。
- **后端核心**：`HeronDB`（`syllabi`、`syllabus_parts`、`syllabus_library_points`、`syllabus_routes`、`folders`、`tool_settings['syllabus']`）、`ModuleManifest`（`api_prefix="/api/modules/syllabus"`，只读/读写目录解析器委托至 `backend.modules.syllabus.library`）、`ocr_providers`（含 MinerU `load_ocr_output_dir`）、`llm_client`、`jobs`。

## 2. 三层权威模型、选修路线与存储产物

目录路径：`heron_data/workspaces/syllabus/<安全标题>/`（标题冲突时为 `<安全标题>_<syllabus_id 末6位>`；兼容旧版 `syllabi/` 目录会在启动时自动幂等迁入并重写 `source_file`；目录创建即写入初始 `syllabus.json` 归属标记，归属优先以 `syllabus.json` 的 `syllabus_id` 为准）
- **SQLite 三层权威表（ADR-006）**：
  - `syllabi`：扩展元信息 `exam_board`、`spec_code`、`spec_version`、`route_rules_json`、`schema_version`。
  - `syllabus_parts`：支持 `paper_codes`（多 Paper 共用 1 Part）、`requirement`（`compulsory | optional | shared_meta`）、`option_group`、`requires_part_ids`、`page_ranges`（`pdf_page` 区间 + `role: content | glossary | reference`）与独立 `extract_status` / `extract_warnings`。
  - `syllabus_library_points`：全局不可变主键 `point_id`（`spt-xxxxxxxx`），`UNIQUE(part_id, code)` 在 Part 内隔离编号，拆分 `topic_code` / `topic_title` / `code` / `parent_code` / `title` / `description` / `guidance` / `pdf_pages`。
  - `syllabus_routes`：选修 Part 组合与唯一激活态；`library.validate_syllabus_route()` 执行**非阻断式**校验（缺少必修、前置依赖如 `FP2 -> FP1`、低于 `min_optional`、以及允许超选时的超选提示）。
- **磁盘产物**：
  - `ocr/`：OCR 引擎原始产物
  - `raw.md`：数字化原始全文；若缺失或为空，`library.recover_raw_md_from_ocr()` 会自动从 `ocr/` 重建
  - `toc.json` & `toc_raw.md`：旧版 v1 切分产物（无 Part 考纲兼容保留）
  - `parts/<part_id>.json`：逐 Part 提取的 `cleaned_markdown` 与 `appendix_markdown` 缓存，供单 Part 重跑后无损重渲染全文 Markdown
  - `syllabus.json`：`schema_version: 2` 原子同步快照（汇总元信息、`parts`、`routes`、`active_route_id`、`points`）；读取时 DB 优先并平滑兼容旧版 v1 文件
  - `Syllabus_Points.md`：面向阅读与 Agent 检视的考点汇总 Markdown（含 `glossary`/`reference` 阅读附录，不入考点表/不计覆盖率分母）

删除的考纲目录归档到 `heron_data/workspaces/syllabus/ARCHIVED/<原目录名>_<YYYYMMDD-HHMMSS>`（冲突时追加 `-2`、`-3`…）；目录不存在时不创建归档目录。

## 3. 核心流水线、覆盖率与 M1 兼容物化

1. **Step 1（数字化输入）**：新建考纲条目，支持文件上传或本地路径导入 + `page_offset`，调用所选 `OCRProfile`（默认读取 `tool_settings['syllabus'].default_ocr_profile_id`）生成 `ocr/` 与 `raw.md`。
2. **Step 2（Part 识别 / 人工校对）**：`POST /api/modules/syllabus/{id}/analyze-parts` 执行 Stage 1 混合识别，映射 `requires_part_codes -> requires_part_ids` 落库并自动创建默认路线；`GET/PUT /{id}/parts` 读写人工校对后的草案，`GET /{id}/page-preview?pdf_page=` 提供锚定 `pdf_page` 的单页预览（只读不建目录）。
3. **Step 3（逐 Part 提取与局部重跑）**：`POST /{id}/extract` 在存在 `syllabus_parts` 时走 v2 逐 Part 全量提取（无 Part 时回退旧版 v1 切分提取），完成后置状态 `ready`；`POST /{id}/parts/{part_id}/extract` 支持单 Part 局部重跑并保留既有 `point_id` 及其他 Part 缓存。
4. **按路线覆盖率与 M1 物化桥**：
   - `compute_cross_book_coverage(syllabus_id, route_id=...)`：以指定路线或当前激活路线（无激活路线则取全部 Part）内的 `content` 考点为分母，按 Part 分组输出汇总；匹配教材 `mapping.json` 同时兼容 `point_id`、`<part_code>:<code>` 与单 Part 下的 `<code>`（多 Part 不匹配裸 `<code>` 以防撞号）。
   - `materialize_to_workspace(...)`：v2 考纲按激活路线筛选物化到 `<ws>/parsed/syllabus.json` 与 `syllabus_points` 表；单 Part 保留原始 `code`，多 Part 格式化为 `<part_code>:<code>`（含 `parent_code`），并透传 `point_id`、`part_id`、`part_code`；v1 考纲维持原逻辑。
5. **默认浏览态 / 显式维护态与顶部降噪**：
   - 解析就绪（`ready`/`done` 且有考点）时默认进入全宽**浏览态**，隐藏 Step 1~3（仅在存在运行中/失败任务时于顶部显示紧凑状态条与重跑入口）；提供路线切换/管理弹窗与非阻断校验提示条、按 Part 分组跨书覆盖率、Markdown 阅读器（`points` / `toc` / `raw`）与只读考点清单。
   - 点击顶部「编辑 / 维护」进入**维护态**（保留原 `SnapBoard` 布局 ID `step1`/`step2`/`step3`/`results`），升级 `step2` 为 Stage 1 Part 草案编辑表与锚定 `pdf_page` 只读单页预览弹窗（无 Part 旧考纲保留 TOC 回退）、`step3` 支持全量与单 Part 局部重跑及 `extract_warnings` 展示、考点编辑表删除已落库考点时弹出引用检查与「解绑 / 合并迁移」弹窗。顶部操作收敛为「刷新 + 维护开关 + ⋯更多菜单」。

## 4. 独立设置存储（`tool_settings['syllabus']`）

由 `backend/modules/syllabus/settings.py` 管理，Schema 为：
`{"default_ocr_profile_id": "", "extract_profile_id": ""}`
- **首读回退**：当 SQLite `tool_settings` 尚未保存过 `syllabus` 行（或存为空对象）时，自动回退读取 `tool_settings['textbook']` 的 `default_ocr_profile_id` 与 `toc_profile_id`（若空再回退 `chapter_profile_id`）。
- **保存后独立**：一旦调用 `PUT /api/modules/syllabus/settings` 落库（即使显式保存空字符串），后续读取一律以 `tool_settings['syllabus']` 为准，不再回退 `textbook`。

## 5. 专有 API 路由（`/api/modules/syllabus`）

静态路由均声明在 `/{syllabus_id}` 之前以避免路径遮蔽：
- 设置：`GET /settings`、`PUT /settings`
- 列表与创建：`GET ""`、`POST ""`、`POST /upload`、`POST /import-local`（仅 `POST ""` 校验归一化标题唯一性，冲突返回 409；upload/import-local 等内部创建路径不校验）
- 流水线：`POST /{syllabus_id}/digitize-upload`、`POST /{syllabus_id}/digitize-local`、`POST /{syllabus_id}/slice`（v1 兼容）、`POST /{syllabus_id}/analyze-parts`、`GET/PUT /{syllabus_id}/parts`、`POST /{syllabus_id}/parts/{part_id}/extract`、`POST /{syllabus_id}/extract`（v2 逐 Part / v1 兼容）、`GET /{syllabus_id}/page-preview?pdf_page=`
- 选修路线：`GET /{syllabus_id}/routes`、`POST /{syllabus_id}/routes`、`PUT /{syllabus_id}/routes/{route_id}`、`DELETE /{syllabus_id}/routes/{route_id}`、`POST /{syllabus_id}/routes/{route_id}/activate`（均返回 `route` 与非阻断 `validation`）
- 考点引用与安全删除/迁移：`GET /{syllabus_id}/points/{point_id}/references`（纯只读不建目录，统计已绑定教材 `mapping.json` 与 `syllabus_kp_links` 引用）、`DELETE /{syllabus_id}/points/{point_id}`（支持 `mode="unbind"` 解绑删除或 `mode="migrate"` 合并迁移至同考纲另一考点并同步物化与快照，异常完整回滚）
- 详情、读写与覆盖率：`GET /{syllabus_id}`（返回 v2 元信息、`parts`、`routes`、`active_route`、`route_validation` 与 `points`）、`PUT /{syllabus_id}`、`DELETE /{syllabus_id}`、`GET /{syllabus_id}/markdown`、`GET /{syllabus_id}/coverage?route_id=`
  - `PUT /{syllabus_id}`：标题改为其他已存在标题（归一化后）返回 409；成功改名会同步重命名目录、修复 `source_file` 并刷新已绑定教材工作区；失败时回滚目录、DB 与工作区状态
  - `DELETE /{syllabus_id}`：目录归档至 `ARCHIVED`，解绑全部教材工作区并删除 DB 行，响应含 `archived_to`；目录不存在时仅删 DB 行（`archived_to` 为空、不建 `ARCHIVED`），后续步骤失败时恢复目录并重新绑定工作区
- **向后兼容别名**：`backend/modules/syllabus/router.py` 同时导出 `legacy_router`（前缀 `/api/modules/textbook`），将全部 `/syllabi*` 旧路径映射到同一组 handler。
