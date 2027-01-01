# 新建模块指南（NEW_MODULE）

> 从零加一个业务模块要做的事，以及现成的框架怎么用。能照抄的例子是 `tests/example_module/`：它跟着测试运行，不会过期，也不进安装包。设计原因见 `decisions/ADR-005`、`ADR-012`、`ADR-014`。

## 1. 步骤

以下 `<id>` 用小写加下划线，定了就不要改：数据目录、设置和会话都用它。

1. **后端文件夹** `backend/modules/<id>/`：`__init__.py`、`manifest.py`、`router.py`。照 `tests/example_module/` 写。
   - `manifest.py` 只声明，业务代码在函数里再导入，避免循环导入。
   - 接口地址用 `/api/modules/<id>/…`，路由由 `get_routers` 交出，不改 `backend/main.py`。
   - `supports_workspaces`、`supports_agent_dock`、`supports_directory_sidebar` 默认都是 `True`，没有的要写成 `False`。
2. **登记后端**：把 `<id>` 加进 `backend/modules/builtin.py` 的 `BUILTIN_MODULE_IDS`，顺序就是模块管理里的显示顺序。
3. **前端页面** `frontend/src/modules/<id>/`：页面组件接收 `HeronModuleProps`。先读 `ui_design.md`，第 7 节列出了要复用的页头、弹窗和列表组件。
4. **登记前端**：在 `frontend/src/modules/<id>/module.tsx` 默认导出一个 `HeronTabModule`，再在 `frontend/src/moduleRegistry.ts` 导入并加进 `IN_THIS_BUILD`。`role`、`togglable` 必须与 manifest 相同；`navigationMode` 为 `directory` 时，manifest 的 `supports_directory_sidebar` 必须为 `True`；页面自己管导航时用 `none`。`remembers` 写离开后要记住的位置（打开的项、页签、滚动），没有就写 `"nothing"`，见 `frameworks/place.md`。图标用 `TabIcon` 直接画在 `icon` 里。
5. **界面文字和接口**（`ADR-019`）：中英文都写进 `frontend/src/modules/<id>/locale.ts`，至少要有 `tab.<id>`，文件末尾照别的模块补上 `ModuleTexts` 声明，再在 `module.tsx` 写 `texts`。请求和类型写进 `frontend/src/modules/<id>/api.ts`，框架的从 `../../api` 取。别的模块的文字和接口不能用：几个模块都要的放进框架（`i18n/locales/`、`api/`），其余各写一份。
6. **数据**（需要时）：先读 `DATA_SCHEMA.md`。新表写在模块的 `tables.py`，用 `CREATE TABLE IF NOT EXISTS` 建，再由 manifest 的 `tables` 声明（照 `backend/modules/syllabus/tables.py`，见 `ADR-018`）；模块自己的设置用 `db.get_tool_settings("<id>", 默认值)`，不建表。
   - 有工作区的模块（`supports_workspaces=True`）还要声明 `list_workspaces`、`resolve_workspace_dir`、`get_archive_root`、`restore_handler`、`rewrite_stored_paths` 和 `agent`。使用 `workspaces` 表的，照 `backend/modules/video_notes/manifest.py` 写最省事。
7. **声明框架**：在 manifest 的 `uses` 里写上第 2 节用到的名字。漏写、多写或写错名字，测试或启动会报错。
8. **测试**：
   - `tests/test_module_contract.py` 的 `_LIST_URLS` 加一行（一个不带参数就能访问的 GET 接口），“拿掉这个模块后应用仍能启动”就会自动检查。
   - `tests/test_module_registry_and_archives.py` 里写死的模块顺序加上 `<id>`。
   - 业务逻辑写 `tests/test_<id>*.py`，页面写 `frontend/ui-tests/<id>.test.mjs`；不能依赖网络、显卡或真实模型。
9. **文档**：按 `MAINTENANCE.md` 第 3 节新增模块文档并登记，再按第 2 节收尾。
10. **能单独安装**（`ADR-009`，业务模块都要做）：加 `backend/modules/<id>/module.json`（照 `video_notes`），用 `scripts/build_module.py <id>` 打包。脚本报缺少的组件，加进 `frontend/src/moduleHost.ts`；框架的样式由框架组件自己导入，模块不导入，也不用别的模块的样式类。`<id>` 加进 `moduleRegistry.ts` 的 `ORDER`。改了数据格式、旧版本读不了时，把 manifest 的 `data_version` 加一。
11. **打包验收**：按 `RELEASE.md` 第 4 节打包，再交给用户核验。

运行测试的命令见 `project_architecture.md` 第 5 节；界面测试跑的是构建产物，改完前端要先 `npm run build`。

## 2. 想要某种功能，用哪个框架

### 要写进 `uses` 的

清单以 `backend/core/module_registry.py` 的 `FRAMEWORKS` 为准。

| 我想要 | 写 | 怎么用 | 看哪里的例子 |
| --- | --- | --- | --- |
| 耗时操作在后台跑，有进度、能停止 | `jobs` | `job_manager.submit(...)`；用 `job_manager.reporter(job)` 汇报进度；页面用 `JobBanner` 或 `InlineJobProgress` | `tests/example_module/router.py` |
| 隔几天再看或再答一次 | `review` | 声明 `ReviewSource`，前端提供 `reviewFace`，见 `frameworks/review.md` | `backend/modules/knowledge/manifest.py` |
| 把扫描件或 PDF 变成文字 | `ocr` | `run_ocr_with_profile(...)`，识别方案由用户在设置里选 | `backend/modules/syllabus/router.py` |
| 把成稿同步到 Obsidian | `publish` | 写好工作区的 `output/manifest.json`，再调用 `publish_workspace_output(...)`（`ADR-002`） | `backend/modules/textbook/mapper.py` |
| 把内容画成可缩放的导图，左侧配大纲 | `map` | 把条目转成 `MapItem`，交给 `ItemMap` 和 `ItemOutline`；见 `frameworks/map.md` | `frontend/src/modules/knowledge/KnowledgePage.tsx` |
| 让用户核对转写、识别或 AI 改过的文字 | `text_check` | 存疑用 `text_check.new_doubt` 建，页面用 `TextDoubtList`、`MarkedText`；说明见 `frameworks/text_check.md` | `backend/modules/video_notes/notes/`、`backend/modules/past_papers/check.py` |
| 让别的模块映射我的内容，或接收别人的材料 | `materials` | manifest 的 `materials` 或 `mapping_target`，页面用 `MapToButtons`、`MapFromButton`、`MaterialPicker`；说明见 `frameworks/materials.md` | `backend/modules/textbook/materials.py`、`tests/example_module/materials.py` |
| AI 提议材料归到哪里，用户批准后才算数 | `mapping_review` | 后端用 `mapping_review.py`，页面用 `MappingReview`；说明见 `frameworks/mapping_review.md` | `backend/modules/knowledge/runs.py` |
| 从外面导入内容，来源可以单独停用 | `import_sources` | manifest 的 `import_sources`，入口调 `require_enabled`，页面用 `ImportDialog`；说明见 `frameworks/import_sources.md` | `backend/modules/past_papers/manifest.py` |
| 左侧目录栏，带文件夹和拖动排序 | `directory` | `supports_directory_sidebar=True`，页面调用 `registerDirectory` | `frontend/src/modules/video_notes/VideoNotesPage.tsx` |

### 不用声明、直接可用的

| 我想要 | 用什么 |
| --- | --- |
| 向模型要一段文字或 JSON | `backend/core/text_models.py` 的 `TextClient` |
| 语音识别 | `backend/core/speech.py`、`speech_api.py` |
| 记录“材料的某一条对应某个目标” | `backend/core/mapping_store.py`（`ADR-007`） |
| 让外部 AI 经 MCP 推送数据 | `backend/core/mcp.py`；例子 `backend/modules/past_papers/mcp_service.py` |
| 右侧对话 | `supports_agent_dock=True`，加 manifest 的 `agent`（可选声明 `tool_specs`、`default_shared_tool_overrides`、`supported_engines`、`prepare_tool_call`、`format_ui_context`；`AgentToolContext` 含 `ui_context`/`turn_state`/`basis`；`ToolApprovalSpec` 与 `ToolCallPlan` 用于干跑校验与风险审批；`mapping_target` 模块自动装配共享渐进式材料检索工具；有 Agent 或 MCP 的模块自动在「模块管理 › AI 工具」显示并对外暴露 `has_mcp` / `has_ai_tools` / `supported_engines`） |
| 导航角标和提醒条 | manifest 的 `get_attention`，加前端的 `attention` |
| 模块管理里的设置页 | 前端的 `settingsComponent`，manifest 的 `has_module_settings=True` |
| 首页用网格而不是目录栏 | `navigationMode: "grid"` 与 `GridNavigator` |
| 可拖动的分栏面板 | `SnapBoard`（`ADR-003`） |
| 回来时停在原来打开的地方（每个模块都要表态） | 注册项的 `remembers` 与 `place`，见 `frameworks/place.md` |
| 做完可以撤销的提示 | `components/framework/undo.ts` 的 `offerUndo` |

## 3. 不能做的事

1. **不导入别的模块**。两个模块都要用的代码放进 `backend/core/` 或 `frontend/src/components/`。
2. **不在代码里写别的模块名**，框架代码也不写任何业务模块名。要映射就用材料接口生成按钮；其它跳转从 `mapping_target` 等声明里找目标，并用 `isTabVisible` 判断它有没有打开。
3. **不直接读写别的模块的表**，只用 `backend/core/` 提供的读写函数。
4. **不假设别的模块存在**。任何一个模块被拿掉，应用都必须能启动。

## 4. 新增一个框架

共用代码抽进 `backend/core/` 之后，在 `FRAMEWORKS` 加一行，给用到它的模块补上 `uses`，在 `i18n` 加 `modules.framework.<名字>` 并登记到 `ModuleManagerPage.tsx` 的 `FRAMEWORK_LABEL_KEYS`，最后更新本文第 2 节。只登记已经有模块在用的，不预留。
