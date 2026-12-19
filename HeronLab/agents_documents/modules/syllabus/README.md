# Syllabus 模块 — 小地图（README）

> **一句话定位**：全局考纲库与考纲解析工作台——独立管理各学科考纲的导入、OCR 数字化、目录切分、考点结构化提取、手工校对及跨教材覆盖率统计。

## 核心入口文件

| 层级 | 路径 | 职责 |
| --- | --- | --- |
| 前端页面 | `frontend/src/modules/syllabus/SyllabusToolPage.tsx` | 考纲库主页面（注册为 `HERON_TABS` 的 `syllabus`） |
| 后端考纲库 | `backend/modules/textbook/syllabus_library.py` | 全局考纲目录管理、`raw.md` 自动恢复、工作区绑定与跨教材覆盖率聚合 |
| 后端解析器 | `backend/modules/textbook/syllabus_parser.py` | 考纲 OCR 文本切分、LLM 考点提取与 `Syllabus_Points.md` 生成 |
| 后端路由（共享文件） | `backend/modules/textbook/router.py`（`/syllabi*` 路由段） | `/api/modules/textbook/syllabi*` 全部考纲 API 路由 |
| 自动化测试 | `tests/test_syllabus_library_and_ocr.py` | 考纲库导入、OCR 恢复、解析与覆盖率测试 |

## 跨模块交互边界

- **被 `textbook` 消费**：`textbook` 工作区通过 `syllabus_id` 绑定本模块产出的考纲；本模块的 `/syllabi/{id}/coverage` 反向聚合已绑定教材的映射覆盖率（调用 `mapper.load_mapping`）。
- **物理路由寄宿**：当前后端文件与路由前缀仍在 `backend/modules/textbook/` 下（历史遗留，见 `state.md`）。

## Swarm 隔离提示

修改本模块时，只需读本目录 `architecture.md` + `state.md`；**无需读取** `modules/sessions/*` 或 `modules/textbook` 的切章/精炼代码。若需修改 `router.py`，仅允许编辑 `/syllabi*` 路由段并在汇报中注明。
