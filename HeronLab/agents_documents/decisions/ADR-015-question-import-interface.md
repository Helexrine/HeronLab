# ADR-015: 题库的统一导入接口

- **Status**: Accepted
- **Date**: 2026-12-24
- **Scope**: `backend/modules/past_papers/`, `backend/core/mcp.py`, `scripts/heron_questions_mcp_stdio.py`

## 背景（Context）

题库原来只认 Edexcel 9MA0：下载、切题、入库、页面文字都写死。之后要接其它考试局、练习册，也要让外部 AI 直接推送题目；这些来源没有统一的年份、卷号和分值，有的没有答案。

## 决策（Decision）

1. **一种格式、一个入口**。所有来源都产出 `QuestionSetPayload`（`payload.py`），只经 `ingestion.py` 校验、自查、入库；一套题在一次事务里写完，失败不留文件和行。
2. **来源没有的内容留空，不编造**。没有年份、分值、答案都可以入库；表里分值 0 表示未知。
3. **自查代替逐题校对**。题号、分值、答案对不上的地方记告警，没有告警的不用看，直接入库。
4. **导入模块只管自己的来源**。实现 `QuestionImporter` 的列清单、下载、产出三步，登记在 `importers/__init__.py`，不碰数据库和页面。
5. **题目集 `question_collections` 是归类单位**（一个考试局的一门课、一本练习册）；`question_papers.spec` 就是它的 ID。9MA0 的题目 ID、目录和已有行都不变。
6. **MCP 只能新增**：`question_validate`、`question_add_set`。已有的整套拒收、不覆盖，因为可能校对过。图片随内容一起给，不接受网址。
7. **MCP 的协议部分放进 `core/mcp.py`**，测验与题库共用。

## 放弃的备选方案（Rejected Alternatives）

- **沿用测验的导入格式**：测验按卡片和题型组织，没有大题、小问、分值和评分标准图。
- **推送后先进待审核区**：多一次人工确认，而自查已经指出该看的地方。
- **另建一组新表**：要迁移已有的校对和核对结果，得不到新能力。

## 后果与约束（Consequences）

- 新来源只加一个导入模块，或由外部 AI 按格式推送。
- 格式变动要升 `schema_version`，并继续接受旧版本。
- 推送的题目没有原页图时，页面不显示原卷对照，也不能转写。
