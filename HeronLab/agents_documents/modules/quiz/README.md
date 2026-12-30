# Memory Quiz（`modules/quiz`）

> 独立的记忆测试模块：卡组、几种玩法、私有小卡，以及供 Agent 使用的受控入库工具。设计原因见 `decisions/ADR-008`；间隔复习在复习模块里做（`ADR-013`、`frameworks/review.md`）。

**现状**：功能已全部落地，界面使用框架共享的页头、弹窗、网格导航与任务进度。

## 从哪里看代码

| 要改什么 | 从这里开始 |
| --- | --- |
| 模块声明（工作区、归档、Agent 工具、可复习条目） | `backend/modules/quiz/manifest.py` |
| 导入与入库 | `ingestion.py`（唯一写入口）、`drafts.py`、`schema.py`（`QuizImportPayload` v1） |
| 各种来源的导入器 | `importers/`；JetPunk 联网只走 `importers/polite_fetch.py` |
| 题型 | 后端 `plugins/`，前端 `frontend/src/modules/quiz/plugins/` |
| 玩法（逐题、整表填写、图片网格） | `modes/registry.ts`；整表填写是 `plugins/ListFillPlayer.tsx`，匹配走 `match-input` |
| 抽卡玩法、问题卡导出与修复 | `flash.py`、`flash_state.py`，前端 `plugins/FlashCardPlayer.tsx`；字段名见 [FLASH_CARDS.md](FLASH_CARDS.md) |
| 删除与暂停复习的撤销 | `quizUndo.ts`，后端 `deck_editor.restore_deck_item` |
| 作答记录 | `runtime.py` |
| 加入、暂停复习与复习时怎么显示 | 后端 `review_items.py`，前端 `QuizReviewFace.tsx`、`QuizManagerView.tsx` |
| 数据库读写与归档恢复 | `repository.py`、`storage.py` |
| Agent 编辑卡组、备份与恢复 | `mcp_service.py`、`deck_editor.py`、`deck_backup.py` |
| 首页与数据 | `QuizToolPage.tsx`、`useQuizLibrary.ts`、`QuizHomePanels.tsx` |
| 作答页、小卡抽屉 | `QuizPlayerView.tsx`、`SideCardDrawer.tsx` |
| 导入窗口（共用框架）、草案编辑、来源名称 | `QuizImportDialog.tsx`、`QuizDraftEditor.tsx`、`quizSources.ts`；每个来源的表单在 `importers/` |
| 测试 | `tests/test_quiz_*.py`、`frontend/ui-tests/quiz-*.test.mjs` |

表结构见 `DATA_SCHEMA.md`。

## 不能违反的边界

1. **不依赖其它业务模块**，也不与知识图谱共用卡片；只使用 `backend/core/*`。
2. **所有来源都产出 `QuizImportPayload`，经 `ingestion.py` 入库**。入库、作答、排程和小卡代码不得导入 `importers/` 下的具体来源。
3. **不静默覆盖**：入库必须指定 `create_new | new_version | reject`，失败时整体回滚。
4. **一个卡组对应一个工作区**，创建时立即写入 `deck.json`。卡组素材放自己的 `assets/`；共享素材放 `<数据目录>/assets/quiz/`，不能放进 `workspaces/quiz/`，否则数据契约测试会失败。
5. **小卡主键用 UUID，不用名称**；同名异义靠 `quiz_card_aliases` 区分。不同卡组的同一个词共用小卡，但复习排程各自独立。
6. **暂停复习保留历史，可恢复**，不等于删除。删题、归档、备份、换编号都要连排期一起处理。
7. **外部 MCP 只开放 3 个工具**：`quiz_validate_payload`、`quiz_upsert_deck`、`quiz_card_upsert`。侧边栏 Agent 另有 4 个只作用于当前卡组的工具，其中修改与恢复必须经用户批准，并先自动备份。
8. **JetPunk 只保存本地副本**，不写回网站。

## 已知坑点

- 新增按 `deck_id` 关联的表时，必须加入 `repository.py` 的 `_QUIZ_DECK_CHILD_TABLES` 与 `restore_deck_children`（自带编号的加进 `id_prefixes`；像 `quiz_flash_state` 沿用题目编号的单独处理），否则归档恢复会丢失该表数据。
- 桌面端选文件必须走 Tauri `pick_file` + 后端 `import-local`，不能只用 HTML `<input type=file>`。
- JetPunk 由 Cloudflare 保护：2026-12-22 在用户电脑上实测，如实标识的请求连 `robots.txt` 都被要求人机验证。URL 导入不保证可用，本地「网页，全部」HTML 才可靠。禁止用浏览器 UA、Cookie 或重试绕过；测试必须模拟请求。
- 卡组变更后调用 `quizEvents.notifyQuizMutated`，否则首页与角标不会刷新。
- 删除题目的撤销数据只存在后端内存里，重启后无法撤销。
- 地图题只能单张复习，其余题型也能在复习页的列表视图里作答。
- 复习时选哪个作答维度记在浏览器本地存储 `heron.quiz.dimension.<卡组>`。
- 界面上的类型（文字、图片、地图）由 `question_type` 和 `has_visual` 推出，不是数据库字段。
- 首页布局的 `BOARD_ID` 是 `quiz-home`；改名会丢掉用户保存的布局。
- 单词书导入是可取消的后台任务，完成后从 `result.draft_id` 取得待校对草案。
- 导入的来源及启用检查在 `sources.py`。每次导入先存草案：没有警告也不缺图就直接入库；有问题、重名或来自单词书识别的，先给用户看。
- 经 MCP 推来的草案，入库时审计仍记原来的 MCP 通道，来源统计靠它区分。

## Pending

（暂无）
