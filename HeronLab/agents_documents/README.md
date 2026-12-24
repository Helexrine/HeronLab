# HeronLab Agent 引导库 — 总地图（README）

> **用途**：本文件是所有新对话的导航入口。先定位任务属于「全局框架」还是「具体业务模块」，再只读对应文档，严禁把无关模块装入上下文。

## 三步冷启动

1. 已读完 `AGENTS.md` 中的用户硬约束。
2. 在下方**任务路由表**找到当前目标对应的文档路径。
3. 只读取命中文档及其指向的代码入口；涉及底层权衡修改时再按需查阅 `decisions/`。

## 任务目标 → 文档路由表

| 你的任务目标 | 必读文档（按顺序） | 不需要读 |
| --- | --- | --- |
| 修改顶栏/侧栏/文件夹树/SnapBoard/主题/i18n/设置弹窗 | `project_architecture.md`（前端壳层节）→ `project_state.md` | `modules/*` |
| 修改全局设置/存储迁移/LLM池/OCR管理/Agent Harness/任务队列/Obsidian发布 | `project_architecture.md`（后端核心节）→ `project_state.md` | `modules/*` |
| 修改 Tauri 桌面壳、PyInstaller Sidecar 或打包脚本 | `project_architecture.md`（桌面与构建节）→ `decisions/ADR-001-*` | `modules/*` |
| 修改**教材解构**（导入/切分/按章精炼/发布） | `modules/textbook/README.md` | `modules/syllabus`, `modules/sessions` |
| 修改**考纲库与考纲解析**（导入/OCR/切分/提取/教材映射/覆盖率） | `modules/syllabus/README.md` | `modules/textbook`（除共享路由声明）, `modules/sessions` |
| 修改**会话管理与工作区/文件夹 Agents.md 编辑器** | `modules/sessions/README.md` | `modules/textbook`, `modules/syllabus` |
| 开发/修改**Memory Quiz**（消费核心、私有小卡、FSRS-5、受控 MCP 与生产适配器） | `modules/quiz/README.md`（底层权衡见 `decisions/ADR-008`） | `modules/textbook`, `modules/syllabus`, `modules/sessions` |
| 开发/修改**复习**（排期、复习页、让模块的内容能复习） | `modules/review/README.md` → `frameworks/review.md`（底层权衡见 `decisions/ADR-013`） | 来源模块的其它代码 |
| 开发/修改**题库**（来源与导入、切题、搜索） | `modules/past_papers/README.md` | 其它 `modules/*` |
| 开发/修改**视频笔记**（转写、AI 整理、页面） | `modules/video_notes/README.md` | 其它 `modules/*` |
| 开发/修改**知识图谱**（卡片、导图、从材料映射） | `modules/knowledge/README.md`（底层权衡见 `decisions/ADR-011`、`ADR-012`；规划见 `roadmap/M4-*`） | 其它 `modules/*` |
| 让模块核对转写、识别或 AI 清洗过的文字，或修改这套核对 | `frameworks/text_check.md` | 其它模块的业务代码 |
| 让模块把内容画成导图和大纲，或修改这套导图 | `frameworks/map.md` | 其它模块的业务代码 |
| 让模块交出可映射的材料，或接收别的模块的材料 | `frameworks/materials.md` | 其它模块的业务代码 |
| 审核 AI 提议的归属，或修改这套审核 | `frameworks/mapping_review.md` → `frameworks/materials.md` | 其它模块的业务代码 |
| 让模块记住打开的位置，或修改这套记忆 | `frameworks/place.md` | 其它模块的业务代码 |
| 给模块加导入来源，或修改导入窗口 | `frameworks/import_sources.md` | 其它模块的业务代码 |
| **新建模块**，或让模块用上某个框架 | `NEW_MODULE.md` → `ui_design.md` | 其它模块的业务代码 |
| 了解项目当前状态、已知坑点、待办或近期变更 | `project_state.md` → `changelog/UNRELEASED.md`（历史版本：`changelog/CHANGELOG.md` 索引 → 按需读取 `releases/<version>.md`） | 业务代码 |
| 修改数据库表、磁盘目录布局、工作区/考纲新建改名删除归档或新增业务模块 | `DATA_SCHEMA.md` → 对应模块文档 + `project_architecture.md` | 无关前端样式 |
| 修改前端 UI 视觉、交互控件、滚动条、折叠三角或布局 | `ui_design.md` → 对应模块或 `project_architecture.md` | 无关后端代码 |
| 发版、Changelog 归档、桌面打包或提交 GitHub Release | `RELEASE.md` | 业务代码 |
| 执行任务收尾 | `MAINTENANCE.md` | 业务代码 |
| 准备调用 subagent 或 Swarm | `SWARM.md` | — |
| 查看中长期演进规划、或启动某里程碑分析与拆 `pending` | `roadmap/README.md` → 对应 `roadmap/M*.md` | 无关里程碑、业务代码 |

## 文档库索引与行数预算

| 路径 | 职责（正交分工） | 建议行数上限 |
| --- | --- | --- |
| `README.md` | 总地图与任务路由表（本文件） | ≤ 120 行 |
| `project_architecture.md` | 框架层静态架构、跨模块契约与构建命令 | ≤ 220 行 |
| `project_state.md` | 版本基线、每个模块的现状与待办、跨模块坑点 | ≤ 120 行 |
| `NEW_MODULE.md` | 新建模块的步骤、可用框架对照表与禁止事项 | ≤ 100 行 |
| `frameworks/<name>.md` | 一个共用框架的用法：什么时候用、要提供什么、例子、坑点 | ≤ 60 行 |
| `MAINTENANCE.md` | 文档更新规则与任务收尾步骤 | ≤ 100 行 |
| `SWARM.md` | 何时直接做、何时调用 subagent 或 Swarm，以及怎样交代和收口 | ≤ 80 行 |
| `RELEASE.md` | 发版、Changelog 归档、桌面打包与 GitHub Release | ≤ 120 行 |
| `DATA_SCHEMA.md` | 磁盘母目录布局、SQLite 全表清单与数据/归档生命周期 5 条铁律（动 DB/目录必读） | ≤ 120 行 |
| `ui_design.md` | 全局 UI 视觉与交互约束规范（修改 UI 必读） | ≤ 120 行 |
| `decisions/README.md` | 架构决策记录（ADR）索引与模板（按需读取） | 索引 ≤ 60 / 单篇 ≤ 80 |
| `roadmap/README.md` | 中长期演进路线图总索引与分里程碑规划（按需读取，不进日常冷启动） | 索引 ≤ 60 / 单篇 ≤ 120 |
| `changelog/CHANGELOG.md` | 版本索引（只存版本、日期与归档链接，按需读取） | ≤ 80 行 |
| `changelog/UNRELEASED.md` | 唯一活跃变更日志（每次开发读写，发版后重置） | 发版前按需增长 |
| `changelog/releases/<version>.md` | 单版本完整变更记录（按需读取） | 无上限 |
| `modules/<name>/README.md` | 模块用途、代码入口、边界、坑点与待办 | ≤ 100 行 |
| `ARCHIVED/` | 已完成的阶段性目标规划与跨对话交接文档（工作即时文档，日常冷启动不读） | 按需归档 |

## 当前已注册模块

- `modules/textbook/` — 教材解构工作台（`backend/modules/textbook` + `frontend/src/modules/textbook`）
- `modules/syllabus/` — 全局考纲库与考纲解析（`backend/modules/syllabus` + `frontend/src/modules/syllabus`）
- `modules/video_notes/` — 视频转写与 AI 整理（`backend/modules/video_notes`、`frontend/src/modules/video_notes`）
- `modules/past_papers/` — 题库（`backend/modules/past_papers` + `frontend/src/modules/past_papers`）
- `modules/sessions/` — 跨工作区会话管理与工作区/文件夹两级 `Agents.md` 编辑器（`frontend/src/modules/sessions` + `/api/agent/*`）
- `modules/quiz/` — 独立 Memory Quiz 消费端模块（`backend/modules/quiz` + `frontend/src/modules/quiz`）
- `modules/knowledge/` — 知识卡片、导图与从材料映射（`backend/modules/knowledge` + `frontend/src/modules/knowledge`）
- `modules/review/` — 各模块内容的间隔复习（`backend/modules/review` + `frontend/src/modules/review`）
