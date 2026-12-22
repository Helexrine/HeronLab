# Memory Quiz 模块小地图（`modules/quiz`）

> **模块定位**：完全独立的记忆测试与间隔复习消费端模块（`role: "tool"`），覆盖普通 Quiz、Anki FSRS-5 间隔复习、私有知识拓展小卡与受控领域 MCP 入库。**与 M4 知识图谱彻底解耦、零跨模块业务依赖**（架构权衡见 `decisions/ADR-008`）。

## 阅读顺序

1. 先读本文件确认入口路径与生产/消费隔离边界。
2. 查数据表、入库闸门、题型插件、FSRS-5 与 MCP 协议细节读 [architecture.md](architecture.md)。
3. 查当前进展、已知坑点与 `M3-1`~`M3-5` 待办读 [state.md](state.md)。
4. 涉及 DB 表、目录归属或归档/恢复契约时，同步必读 `../../DATA_SCHEMA.md`。

## 入口文件表（`M3-1`~`M3-5` 已全部落地）

| 层级 | 路径 | 职责 |
| --- | --- | --- |
| 后端消费核心 | `backend/modules/quiz/{router,storage,schema,repository,runtime,deck_editor}.py` | Deck 工作区、`QuizImportPayload` v1、8 张表仓库、作答/FSRS 运行时、本地编辑与只读素材服务 |
| 统一入库与小卡 | `backend/modules/quiz/{ingestion,drafts,cards}.py` | 唯一入库闸门、通用草案暂存与私有小卡/别名消歧 |
| 题型与排程引擎 | `backend/modules/quiz/plugins/{base,text_recall,svg_map_click}.py`, `scheduler.py` | `QuestionTypePlugin` 抽象与纯 Python FSRS-5 排程 |
| 受控领域 MCP | `backend/modules/quiz/{mcp_service,mcp_router}.py`, `scripts/heron_quiz_mcp_stdio.py` | 3 个白名单数据工具（侧边栏 Agent + stdio/HTTP 双通道） |
| 生产端适配器 | `backend/modules/quiz/importers/{base,json_package,jetpunk,polite_fetch,wordbook_ocr}.py` | 单向依赖 `QuizImportPayload` 的可插拔来源转换器 |
| 前端页面与插件 | `frontend/src/modules/quiz/{QuizToolPage,QuizImportModal,QuizPlayerView,SideCardDrawer}.tsx` | 网格卡片入口、通用草案校对、双模式作答与防剧透小卡 |
| 前端题型与导入 | `frontend/src/modules/quiz/plugins/{TextRecallPlayer,SvgMapPlayer}.tsx`, `frontend/src/modules/quiz/importers/{JetPunkImportPanel,WordbookImportPanel}.tsx` | 文本/地图作答器与 JetPunk / 单词书 OCR 导入面板 |

## 严格隔离边界

- **禁止耦合其他业务模块**：严禁 import `backend/modules/{textbook,syllabus}` 或复用未来 M4 知识图谱底稿；仅可复用 `backend/core/*` 全局基础设施（DB、OCR 池、LLM 池、Archive、AgentDock）。
- **生产/消费单向依赖**：消费核心（`ingestion`/`plugins`/`scheduler`/`cards`）**严禁 import** `importers/jetpunk.py` 或 `importers/wordbook_ocr.py`；所有来源必须产出标准 `QuizImportPayload` 经 `ingestion.py` 统一入库。
- **数据与安全红线**：JetPunk 仅生成本地副本、绝不写回第三方网站；MCP 工具零代码执行与文件逃逸权限，禁止静默覆盖。
