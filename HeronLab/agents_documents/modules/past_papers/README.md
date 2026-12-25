# 题库（`modules/past_papers`）

> 收集各种来源的题目和答案：从考试局官网下载试卷并切题，或由外部 AI 推送；按关键词搜索，做完再翻评分标准。

**现状**：下载、切题、搜索、校对、AI 检查转写文字已实现（AI 检查只用假模型测过，未用真实试卷和真实模型试过），下载和切题用 2023 年 6 月试卷 1 跑通；试卷列表查询已对官网验证（2026-12，28 套）；PaddleOCR-VL 在 2023 年 6 月试卷 1 上跑过一遍（约 20 分钟），结果见下；待用户验收。题目来源：Edexcel 9MA0、OCR 化学 A（H432）、OCR 物理 A（H556）（官网下载），MCP 推送。OCR 两科 2017–2025 年 54 套已用真实试卷离线切过，题数连续、总分与封面一致，每题都有评分标准。

## 从哪里看代码

| 要改什么 | 从这里开始（`backend/modules/past_papers/`） |
| --- | --- |
| 模块声明、接口 | `manifest.py`、`router.py` |
| 统一格式 | `payload.py` |
| 校验、自查、入库 | `ingestion.py` |
| 新增来源 | `importers/base.py` 的 `QuestionImporter`，登记在 `importers/__init__.py` |
| 各考试局共用：排版与切图；官网请求限制；“试卷 + 评分标准”两份 PDF 的导入 | `importers/layout.py`；`importers/web.py`；`importers/pdf_importer.py` |
| 9MA0：官网列表；切题与评分标准分页 | `importers/edexcel.py`；`importers/edexcel_split.py` |
| OCR：官网列表；切题与评分标准分条 | `importers/ocr.py`；`importers/ocr_split.py` |
| MCP 推送；题目文件的格式说明 | `mcp_service.py`（安装版由 `heron-backend.exe mcp past_papers` 提供） |
| 自己的试卷 PDF（认封面、复制、切题） | `importers/local_pdf.py`、`pdf_importer.py` 的 `read_cover` |
| 删除、恢复、重新切题 | `removal.py`；页面在 `RemoveDialog.tsx`、`RemovedList.tsx`、`restore.ts` |
| 下载→切题→转写的流程 | `service.py` |
| AI 检查文字（提示词、程序把关、整卷任务） | `check.py`；存疑与决定用 `core/text_check.py` |
| 表与全文索引 | `store.py`（建表在 `backend/core/db.py`） |
| 页面；导入窗口与设置 | `frontend/src/modules/past_papers/`；`BankImportDialog.tsx`、`WebsiteImport.tsx`、`PdfImport.tsx`、`QuestionFileImport.tsx`、`ManualEntry.tsx`、`PastPapersSettingsPanel.tsx`（框架见 `frameworks/import_sources.md`） |
| 测试 | `tests/test_question_import.py`、`tests/test_past_papers.py`（PDF 在测试里现造，不联网）、`frontend/ui-tests/past-papers.test.mjs` |

## 数据流

各来源都先变成 `QuestionSetPayload`，再经 `ingestion.py` 自查、入库（`ADR-015`）。

9MA0：官网试卷页里公开的查询参数 → Algolia 列表 → `catalog-9ma0.json` → 逐套下载 `paper.pdf`、`ms.pdf` → 按版面切题 → `QuestionSetPayload`。
OCR：课程的 assessment 页（一次请求含全部场次，只取 A level 的卷号，跳过勘误通知）→ `catalog-ocr-h432.json` / `catalog-ocr-h556.json` → 其余同上。题号认左边距的粗体数字，分值认右侧 `[n]`；评分标准是表格，按题号行切条，不合计其中的分值（写法不一，合计不可靠）。
MCP：`question_validate` 只检查，`question_add_set` 入库；图片随内容用 base64 给，存成 `fig-<文件名>`。

批量下载是一个任务：先把勾选的逐套下载并切好，再逐套转写。一套失败不影响其它；官网拒绝或连不上就停，已完成的保留；中途停止会先做完手上这一套。

试卷 PDF：按封面上的编号和日期预填科目、卷号、考季，之后与官网下载走同一流程；切不出题就不留文件。题目文件：一个 `QuestionSetPayload` 的 JSON，与 MCP 推送同一道检查。手动录入：一次一题，同名的题目集和套题接着加，题号重复则拒绝。

删除：整套或单题的所有行（校对、存疑、复习排期与记录、关联）写进 `.trash/<时间>-<随机>/rows.json`，整套的文件夹移到旁边的 `files/`；恢复就是反过来。保留 30 天，启动时清理。
重新切题：先在 `.trash/cut-*` 里切好，成功后把旧的一份移进 `.trash`，再入库；撤销就是用旧的换回新的。题目图逐字节相同的题保留文字、存疑和校对；复习排期和关联按题目 ID 保留。

导入来源：官网的每门课是一个来源（id 即题目集），另有 `pdf`、`file`、`manual`、`mcp`；停用后都拒绝新内容。「待处理」是有可疑题或整套告警的套数，整套告警点「知道了」即清除。

入库后：`question_collections` / `question_papers` / `question_groups` / `question_parts` + `question_search`（FTS5）。

```text
<母目录>/workspaces/past_papers/
├── catalog-<题目集>.json          # 上次读到的列表，只在用户点更新时重读
├── .trash/                        # 最近删除，30 天后清掉
└── <题目集>/[<YYYY-MM>-]p<卷号>/   # paper.pdf、ms.pdf、qNN.png、msNN-k.png、fig-*、ocr/
```

## 不能违反的边界

1. **只下公开文件**：`/secure/` 与带锁的条目一律不列、不下载；被拒绝（401/403/429/503）即停并冷却。
2. **Pearson、OCR 的试卷不进仓库**：不作测试夹具、不随软件分发、不贴进 PR。
3. **切题不调用模型**：边界只认卷面固定文字（`Total for Question N`、`(a)`、右侧分值）。题号、题数、分值、评分标准对不上的地方记告警，没有告警的不用逐题看。
4. **转写与原页并存**：题目和评分标准经 core 的 OCR 入口（`run_ocr_with_profile`）转写成 Markdown（公式为 LaTeX），原页面图始终保留供对照；文字层只用于搜索和未转写时的列表预览。一题一次请求、完成一题存一题，中途停止不丢已完成的。选择题的评分标准只有一个字母时直接取 PDF 文字层，不经 OCR；没有认出来的题在任务结果里写明题号；一长串答题点压成 `...`。转写引擎取模块设置，没选就跟随全局默认；它在本机（MinerU、PaddleOCR-VL、命令行、本机服务）时下载后自动转写，其它引擎要用户手动点。
5. **题目 ID 稳定**：`<题目集>-<YYYY-MM>-p<卷号>-q<题号>`（没有年份就省略，没有卷号时用标题的摘要），以后的考纲、图谱映射挂在上面。
6. **核对与校对不覆盖原文**：引擎返回的文字另存在 `ocr_markdown` / `ocr_ms_markdown`，只改 `markdown` / `ms_markdown`。整卷转写只补缺的；单题重新转写才覆盖，并清掉该题的存疑和决定（有过决定或手动修改时要确认）。
7. **模型只在用户点击检查时调用**，且只返回存疑清单，不返回改写后的全文。改动数字、符号、变量或分值的建议，PDF 文字层里也有新内容才算有把握，新增上下标或分数时文字层还要把两部分分开写；碰到图片引用、HTML 标签的丢掉。评分标准没翻开时不显示它的存疑内容。
8. **来源没有的内容留空**：没有年份、分值、答案都能入库，分值 0 表示未知，不编造。
9. **已有的整套不覆盖**：重复下载或推送一律拒绝；MCP 只能新增，不能读、改、删。要换掉只能由用户删除或重新切题，两者动手前都列出会受影响的校对、复习和关联，并且能撤销。

## 文字核对

每道题的题目和评分标准各存 `base`（存疑位置所依据的文字）和存疑清单，显示的文字是 `text_check.shown(base, doubts)`。手动改全文后新文字成为 `base`：已处理的和已直接采用的并入文字，拿不准且未处理的能唯一找到原词才保留（数字里的一部分不算找到）。单题可“重新检查”：从 `base` 重新问模型，回答到了才替换旧结果和决定。存疑落在公式里时标整条公式（`frontend/src/modules/past_papers/markMarkdown.ts`）。

## 转写的实测质量（PaddleOCR-VL）

题干大部分可用；评分标准的公式有认错和整页丢失，以原页为准。引擎会丢掉右侧分值，页面另从文字层列出各小问分值；引擎略去的插图按版面框从题图裁回；只返回表头的页标「没有识别出来」。

## Pending

- 考纲、知识图谱绑定（`knowledge_mappings`，`source_type = question_part`）。
- 9MA0 只核对过 2022、2023 年 6 月部分试卷的版式；其它年份下载后看告警。
