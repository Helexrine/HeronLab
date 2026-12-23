# 真题题库（`modules/past_papers`）

> 从 Edexcel 官网下载 9MA0 试卷和评分标准，切成大题与小问，按关键词搜索，做完再翻评分标准。

**现状**：下载、切题、搜索、校对、AI 检查转写文字已实现（AI 检查只用假模型测过，未用真实试卷和真实模型试过），下载和切题用 2023 年 6 月试卷 1 跑通；试卷列表查询已对官网验证（2026-12，28 套）；PaddleOCR-VL 在 2023 年 6 月试卷 1 上跑过一遍（约 20 分钟），结果见下；待用户验收。

## 从哪里看代码

| 要改什么 | 从这里开始（`backend/modules/past_papers/`） |
| --- | --- |
| 模块声明、接口 | `manifest.py`、`router.py` |
| 官网列表查询、下载限制 | `source.py` |
| 切题、评分标准分页、告警 | `split.py` |
| 下载→切题→转写的流程 | `service.py` |
| AI 检查文字（提示词、程序把关、整卷任务） | `check.py`；存疑与决定用 `core/text_check.py` |
| 表与全文索引 | `store.py`（建表在 `backend/core/db.py`） |
| 页面 | `frontend/src/modules/past_papers/` |
| 测试 | `tests/test_past_papers.py`（PDF 在测试里现造，不联网）、`frontend/ui-tests/past-papers.test.mjs` |

## 数据流

官网试卷页里公开的查询参数 → Algolia 列表 → `catalog-9ma0.json` → 逐套下载 `paper.pdf`、`ms.pdf` → 按版面切题 → `question_papers` / `question_groups` / `question_parts` + `question_search`（FTS5）。

```text
<母目录>/workspaces/past_papers/
├── catalog-9ma0.json          # 上次读到的列表，只在用户点更新时重读
└── 9ma0/<YYYY-MM>-p<卷号>/    # paper.pdf、ms.pdf、qNN.png、msNN-k.png、ocr/
```

## 不能违反的边界

1. **只下公开文件**：`/secure/` 与带锁的条目一律不列、不下载；被拒绝（401/403/429/503）即停并冷却。
2. **Pearson 的试卷不进仓库**：不作测试夹具、不随软件分发、不贴进 PR。
3. **切题不调用模型**：边界只认卷面固定文字（`Total for Question N`、`(a)`、右侧分值）。对不上的地方记告警，让人校对。
4. **转写与原页并存**：题目和评分标准经 core 的 OCR 入口（`run_ocr_with_profile`）转写成 Markdown（公式为 LaTeX），原页面图始终保留供对照；文字层只用于搜索和未转写时的列表预览。一题一次请求、完成一题存一题，中途停止不丢已完成的。默认 OCR 在本机（MinerU、PaddleOCR-VL、命令行、本机服务）时下载后自动转写，其它引擎要用户手动点。
5. **题目 ID 稳定**：`<spec>-<YYYY-MM>-p<卷号>-q<题号>`，以后的考纲、图谱映射挂在上面。
6. **核对与校对不覆盖原文**：引擎返回的文字另存在 `ocr_markdown` / `ocr_ms_markdown`，只改 `markdown` / `ms_markdown`。整卷转写只补缺的；单题重新转写才覆盖，并清掉该题的存疑和决定（有过决定或手动修改时要确认）。
7. **模型只在用户点击检查时调用**，且只返回存疑清单，不返回改写后的全文。改动数字、符号、变量或分值的建议，PDF 文字层里也有新内容才算有把握，新增上下标或分数时文字层还要把两部分分开写；碰到图片引用、HTML 标签的丢掉。评分标准没翻开时不显示它的存疑内容。

## 文字核对

每道题的题目和评分标准各存 `base`（存疑位置所依据的文字）和存疑清单，显示的文字是 `text_check.shown(base, doubts)`。手动改全文后新文字成为 `base`：已处理的和已直接采用的并入文字，拿不准且未处理的能唯一找到原词才保留（数字里的一部分不算找到）。单题可“重新检查”：从 `base` 重新问模型，回答到了才替换旧结果和决定。存疑落在公式里时标整条公式（`frontend/src/modules/past_papers/markMarkdown.ts`）。

## 转写的实测质量（PaddleOCR-VL）

题干大部分可用；评分标准的公式有认错和整页丢失，以原页为准。引擎会丢掉右侧分值，页面另从文字层列出各小问分值；引擎略去的插图按版面框从题图裁回；只返回表头的页标「没有识别出来」。

## Pending

- 用户看过单套效果后再做批量下载。
- `paddle_vl` 引擎随 OCR 的 PR 合并后才存在；合并前题库只能用现有引擎。
- 考纲、知识图谱绑定（`knowledge_mappings`，`source_type = question_part`）。
- 只核对过 2023 年 6 月试卷 1 的版式；其它年份和试卷 3 下载后看告警。
