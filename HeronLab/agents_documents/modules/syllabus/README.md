# Syllabus 模块 — 小地图（README）

> **一句话定位**：全局考纲库与考纲解析工作台——独立管理各学科考纲的导入、OCR 数字化、目录切分、考点结构化提取、手工校对及跨教材覆盖率统计。

## 核心入口文件

| 层级 | 路径 | 职责 |
| --- | --- | --- |
| 前端页面 | `frontend/src/modules/syllabus/SyllabusToolPage.tsx` | 考纲库主页面（注册为 `HERON_TABS` 的 `syllabus`） |
| 后端考纲库 | `backend/modules/syllabus/library.py` | 全局考纲目录管理、`raw.md` 自动恢复、工作区绑定、旧目录迁移与跨教材覆盖率聚合 |
| 后端解析器 | `backend/modules/syllabus/parser.py` | 考纲 OCR 文本切分、LLM 考点提取与 `Syllabus_Points.md` 生成 |
| 后端设置 | `backend/modules/syllabus/settings.py` | `tool_settings['syllabus']` 独立设置读写（未保存时首读回退 `textbook` 默认值） |
| 后端 Schema | `backend/modules/syllabus/schemas.py` | 考纲模块专属 Pydantic 请求体定义 |
| 后端路由 | `backend/modules/syllabus/router.py` | 扁平主路由 `/api/modules/syllabus*` 及向后兼容别名 `legacy_router`（`/api/modules/textbook/syllabi*`） |
| 兼容导出层 | `backend/modules/textbook/{syllabus_library,syllabus_parser}.py` | 薄 re-export shim，保障历史导入零破坏 |
| 自动化测试 | `tests/test_syllabus_library_and_ocr.py`、`tests/test_syllabus_module_extraction.py` | 考纲库导入/OCR/解析/覆盖率测试与 M1-3 模块迁出/路由/设置回归测试 |

## 跨模块交互边界

- **独立挂载**：后端模块已物理独立于 `backend/modules/syllabus/`，主 API 前缀为 `/api/modules/syllabus`（`module_registry.py` 已登记 `api_prefix="/api/modules/syllabus"`）。
- **被 `textbook` 消费**：`textbook` 工作区通过 `syllabus_id` 绑定本模块产出的考纲；`/api/modules/textbook/workspaces/{workspace_id}/syllabus/*` 仍留在 `textbook/router.py` 并调用本模块接口；本模块 `/coverage` 反向聚合已绑定教材的映射覆盖率（调用 `mapper.load_mapping`）。
- **向后兼容**：保留 `backend/modules/textbook/{syllabus_library,syllabus_parser}.py` 薄 shim 与 `/api/modules/textbook/syllabi*` 旧路由别名，供旧调用方与迁移期过渡。

## Swarm 隔离提示

修改本模块时，只需读本目录 `architecture.md` + `state.md`；**无需读取** `modules/sessions/*` 或 `modules/textbook` 的切章/精炼代码。后端考纲路由与逻辑已完全收口在 `backend/modules/syllabus/`，无需修改 `textbook/router.py`。
