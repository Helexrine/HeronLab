# 真题题库（`modules/past_papers`）

> 从 Edexcel 官网下载 9MA0 试卷和评分标准，切成大题与小问，按关键词搜索，做完再翻评分标准。

**现状**：下载、切题、搜索、校对已实现，用 2023 年 6 月试卷 1 跑通；试卷列表查询已对官网验证（2026-12，28 套）；公式识别待在用户电脑上验收。

## 从哪里看代码

| 要改什么 | 从这里开始（`backend/modules/past_papers/`） |
| --- | --- |
| 模块声明、接口 | `manifest.py`、`router.py` |
| 官网列表查询、下载限制 | `source.py` |
| 切题、评分标准分页、告警 | `split.py` |
| 下载→切题→识别公式的流程 | `service.py` |
| 表与全文索引 | `store.py`（建表在 `backend/core/db.py`） |
| 页面 | `frontend/src/modules/past_papers/` |
| 测试 | `tests/test_past_papers.py`（PDF 在测试里现造，不联网） |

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
4. **题目以原页面图为准**：文字层只用于搜索；公式识别结果（LaTeX）是附加内容。默认 OCR 是本机 MinerU 时自动识别，其它引擎要用户手动点。
5. **题目 ID 稳定**：`<spec>-<YYYY-MM>-p<卷号>-q<题号>`，以后的考纲、图谱映射挂在上面。

## Pending

- 用户看过单套效果后再做批量下载。
- 考纲、知识图谱绑定（`knowledge_mappings`，`source_type = question_part`）。
- 只核对过 2023 年 6 月试卷 1 的版式；其它年份和试卷 3 下载后看告警。
