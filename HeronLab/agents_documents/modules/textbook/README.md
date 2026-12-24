# 教材解构（`modules/textbook`）

> 把教材 PDF 数字化、切章，用子 Agent 按章精炼成笔记，并发布到 Obsidian。只加工材料，不要求绑定考纲。

**现状**：功能已全部落地。考纲映射由考纲模块负责（`ADR-007`），本模块只显示被引用的摘要。

## 从哪里看代码

| 要改什么 | 从这里开始 |
| --- | --- |
| 模块声明与 Agent 预设目标 | `backend/modules/textbook/manifest.py` |
| 接口、导入、改名、归档 | `router.py` |
| 目录识别与切章 | `book_ingestor.py` |
| 按章精炼与版本切换 | `chapter_harness.py` |
| 大部头按章识别 | `on_demand.py` |
| 扫描版找目录页、整理章节表、算默认页码偏移 | `contents_pages.py` |
| 读印刷页码、核对章节首末页、给识别页编号 | `page_numbers.py` |
| 按小节提取条目与识别存疑 | `items.py`（读写在 `backend/core/material_items.py`，规则在 `text_check.py`，见 `frameworks/text_check.md`） |
| 把条目、页图和存疑交给其它模块映射 | `materials.py`（见 `frameworks/materials.md`） |
| 把精读知识点和章节目录交给其它模块映射 | `chapter_materials.py` |
| 用 PDF 文字层查证 AI 改过的数字和符号 | `text_layer.py`（整页是图的扫描页不取） |
| 精炼格式（Preset） | `settings.py` |
| 发布到 Obsidian | `mapper.py`（只生成 `output/manifest.json` 并发布，不做考纲映射） |
| 工作区状态 | `state.py`（实现在 `backend/core/workspace_state.py`） |
| 页面 | `frontend/src/modules/textbook/TextbookToolPage.tsx`（维护态）、`TextbookBrowseView.tsx`（浏览态） |
| 测试 | `tests/test_chapter_slicing_and_gate.py`、`test_textbook_m2_versions.py`、`test_progressive_mapping_and_vault.py` |

## 数据流

导入 PDF → OCR → 目录草案，用户确认后切章 → 按章精炼，每次产生新版本 → 发布。另一条线：选小节提取带页码的条目 → 对照原书页图核对识别存疑 → 经材料接口映射到其它模块（映射审核时也能核对）。

工作区内：`raw/` 原件、`ocr/` 识别结果、`parsed/` 章节、知识点与小节条目（`parsed/items/`）、`output/` 成品，`state.json` 是步骤与章节状态的唯一来源。

## 不能违反的边界

1. **`state.json` 只通过 `save_state()` 写入**，不直接覆盖文件。
2. **知识点编号必须稳定**：`source_id = tbkp-<工作区>-<章>-<知识点>`，`source_version = vN`。章节目录条目是 `tbtoc-<工作区>-<章>`。已有映射靠它们认出材料，改格式会让映射失效。
3. **精炼结果不带考纲判断**：不写“超纲”标记，也不编造 `syllabus_id`。
4. **新版本或切换版本后**，对该章调用 `mapping_store.mark_chapter_mappings_stale`；只影响这一章，不恢复用户拒绝过的映射。
5. **旧版本归档而不是覆盖**：Markdown 与知识点 JSON 成对归档，切换版本时一起换回。

## 已知坑点

- 扫描件中途可能多出或缺页，全书没有唯一的页码偏移。`state.json` 的 `page_offset` 只是起始猜测；每章识别前按页面上印的页码核对首末页，记在章节行的 `pdf_start`/`pdf_end`，识别出的页按各自印的页码编号，改默认偏移不重编已识别的页。
- 抽出部分页做 OCR 时传 `page_offset=0`，页锚点是子文件内的序号，由调用方换成原书页；测试里的假 OCR 必须用真实的 `_assemble_pages` 拼页码。
- 按需识别的书里，`parsed/pages.json` 是已识别页的来源，`book_full.md` 由它重建；章节起始处写分节标记，补识别别的章不能改变已有小节的内容和编号。
- 按需识别依赖原 PDF 留在导入时的位置。
- 条目只与小节原文比对数字、单位和化学式，因为 AI 会拆句、补主语；找不到的列为没有建议的存疑。旧小节文件没有 `places`，不做这项比对。
- 小节条目按小节版本编号（`tbitem-…`），重新提取会把旧映射标为过期。
- 模型常在 JSON 里写单个反斜杠的 LaTeX，`\t`、`\f`、`\n` 开头的命令会被静默读坏；统一由 `llm_client.extract_json_payload` 补齐，模型回答不要绕过它解析。
- PaddleOCR-VL 依赖用户本机环境，测试用假的 `paddleocr` 包跑真实的工作进程脚本；HeronLab 只读那个目录，输出写在工作区内。
- PaddleOCR 工作进程全局只有一个（`backend/core/paddle_service.py`），模型常驻、闲置 5 分钟后结束；任务取消、出错或应用退出时一起结束。

- `SnapBoard` 面板 ID（`stepB`、`stepB2`、`stepC`）存在用户的 `localStorage` 里，不要改名。
- 删除是归档：只移动目录，聊天记录、考纲库和 Obsidian 文件都保留。
- `tb-coverage-gaps` 预设目标仍让 Agent 检查考纲覆盖，它依赖工作区里已有的映射信息。

## Pending

（暂无）
