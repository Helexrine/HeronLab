# ADR-008: Memory Quiz 生产消费解耦、私有小卡与受控领域 MCP

- **Status**: Accepted
- **Date**: 2026-12-20
- **Scope**: `backend/modules/quiz/`, `frontend/src/modules/quiz/`, `backend/core/{module_registry,db,config,agent_tools}.py`, `backend/routers/module_manager.py`, `scripts/heron_quiz_mcp_stdio.py`

## 背景（Context）

M3 需新增完全独立的 `Memory Quiz` 模块（`modules/quiz`），涵盖普通 Quiz 与 Anki 间隔复习、私有知识拓展小卡，以及 JetPunk 地图、单词书 OCR 与外部 Agent 等多来源题库导入。若将具体爬虫/OCR 生产逻辑写死在消费核心，或与未来的知识图谱（M4）强耦合，模块将迅速膨胀为难以维护的“大泥球”；同时桌面端 Sidecar 使用动态随机端口（`ADR-001`），外部 MCP 客户端若仅依赖固定 HTTP 端口会在重启后失效。

## 决策（Decision）

1. **生产端与消费端单向解耦（单一入库闸门）**：
   - 消费端核心（`backend/modules/quiz/`）只认唯一标准交换契约 `QuizImportPayload`（v1），**严禁 import** 任何具体来源适配器。
   - 所有导入源（内置标准 JSON、`importers/jetpunk.py`、`importers/wordbook_ocr.py` 及外部/侧边栏 Agent）统一经过单一入库服务 `ingestion.py`，并共享通用「待校对草案（`quiz_drafts`）」前置闸门。
   - 题型渲染与答案校验通过 `QuestionTypePlugin` 隔离（首批 `text_recall`、`svg_map_click`），核心调度禁止写题型特判分支。
2. **`1 Deck = 1 Workspace`、独立排程与私有小卡（与 M4 彻底解耦）**：
   - 每套 Deck 对应 `workspaces/quiz/<slug>/`（创建即写 `deck.json` 归属文件，归档至 `workspaces/quiz/ARCHIVED/`），模块级共享素材（国旗/通用配图）存 `<HERON_DATA_ROOT>/assets/quiz/`，不污染 `workspaces/quiz/` 契约布局；同步泛化 `module_manager.py` 消除硬编码分支。
   - 私有知识拓展小卡以 SQLite 为主存储，采用稳定 UUID `card_id`（绝不以名称当主键）+ `quiz_card_aliases` 消歧表 + 按类型扩展字段（`word` 义项、`country` ISO/国旗/带时间戳事实）+ Markdown 正文，**绝不与 M4 知识图谱复用底稿**；支持按需 JSON/Markdown 导入导出。
   - 间隔复习排程采用零外部依赖的纯 Python **FSRS-5**（`review_cards` 按具体 `item_id` 独立排程）；跨词书命中同词自动共享同一 `card_id`，但复习进度独立；“记住不再用”映射为可恢复的 `retired` 状态（保留历史，区别于物理删除）。
3. **受控领域 MCP 工具边界（双通道复用 `ingestion.py`）**：
   - 仅暴露 3 个白名单数据工具：`quiz_validate_payload`、`quiz_upsert_deck`、`quiz_card_upsert`，**零代码执行与任意文件读写权限**。
   - 强制校验结构/题型/素材与小卡引用完整性，显式冲突策略 `create_new | new_version | reject`（**禁止静默覆盖**），事务失败完整回滚并写入 `quiz_import_audits` 审计日志。
   - 双通道挂载：侧边栏 `AgentDock`（`module_type == "quiz"` 自动注入）；外部客户端提供轻量 JSON-RPC 2.0 **stdio 入口**（`scripts/heron_quiz_mcp_stdio.py`，自动读 `data_root_pointer.json` 直连 SQLite WAL，不受随机端口影响）与 FastAPI `/api/mcp/quiz` HTTP 端点。

## 放弃的备选方案（Rejected Alternatives）

- **在 `quiz` 核心中直连 JetPunk 爬虫与单词书 OCR**：每新增一种题库来源都会侵入核心代码与 UI，破坏消费端纯净性。
- **与 M4 知识图谱共享知识条目表，或用硬盘零散 `.md` 存小卡**：前者造成跨里程碑强耦合，后者导致大量小文件难以消歧与事务回滚。
- **仅通过 HTTP 暴露外部 MCP，或静默覆盖同名 Deck**：动态端口会导致外部客户端反复失联；静默覆盖易破坏用户本地编辑后的 Deck 与复习历史。

## 后果与约束（Consequences）

- 新增题库来源只需实现 `QuizImporterPlugin` 或通过 MCP 推送标准 `QuizImportPayload`，消费核心零改动；`M3-4`（JetPunk）与 `M3-5`（单词书 OCR）可完全并行开发。
- **必须遵守**：JetPunk 适配器仅生成本地副本，**严禁向第三方网站写回**，遇反爬/人机验证必须停止并提示改用本地 HTML 导入；所有 `quiz` 只读接口遵守 `DATA_SCHEMA.md` 5 条铁律并通过 `tests/test_data_contract_invariants.py`。
