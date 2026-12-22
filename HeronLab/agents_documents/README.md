# HeronLab Agent 引导库 — 总地图（README）

> **用途**：本文件是所有新对话与 Swarm Coordinator 的唯一导航入口。先定位任务属于「全局框架」还是「具体业务模块」，再只读对应文档，严禁把无关模块装入上下文。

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
| 修改**教材解构**（导入/切分/按章精炼/考纲映射/发布） | `modules/textbook/README.md` → `architecture.md` + `state.md` | `modules/syllabus`, `modules/sessions` |
| 修改**考纲库与考纲解析**（导入/OCR/切分/提取/覆盖率） | `modules/syllabus/README.md` → `architecture.md` + `state.md` | `modules/textbook`（除共享路由声明）, `modules/sessions` |
| 修改**会话管理与工作区/文件夹 Agents.md 编辑器** | `modules/sessions/README.md` → `architecture.md` + `state.md` | `modules/textbook`, `modules/syllabus` |
| 开发/修改**Memory Quiz**（消费核心、私有小卡、FSRS-5、受控 MCP 与生产适配器） | `modules/quiz/README.md` → `architecture.md` + `state.md`（底层权衡见 `decisions/ADR-008`） | `modules/textbook`, `modules/syllabus`, `modules/sessions` |
| 开发/修改**视频笔记**（转写、AI 整理、页面） | `modules/video_notes/README.md` → `architecture.md` + `state.md` | 其它 `modules/*` |
| 开发/修改**知识图谱**（框架级卡片与导图） | `decisions/ADR-011` → `roadmap/M4-*` → `project_architecture.md` | `modules/*` |
| 了解项目当前状态、已知坑点、待办或近期变更 | `project_state.md` → `changelog/UNRELEASED.md`（历史版本：`changelog/CHANGELOG.md` 索引 → 按需读取 `releases/<version>.md`） | 业务代码 |
| 修改数据库表、磁盘目录布局、工作区/考纲新建改名删除归档或新增业务模块 | `DATA_SCHEMA.md` → 对应模块 `architecture.md` + `project_architecture.md` | 无关前端样式 |
| 修改前端 UI 视觉、交互控件、滚动条、折叠三角或布局 | `ui_design.md` → 对应模块或 `project_architecture.md` | 无关后端代码 |
| 发版、Changelog 归档、桌面打包或提交 GitHub Release | `RELEASE.md` | 业务代码 |
| 新增业务模块、执行任务收尾、或发起 Swarm 拆单派发 | `MAINTENANCE.md` | 业务代码 |
| 查看中长期演进规划、或启动某里程碑分析与拆 `pending` | `roadmap/README.md` → 对应 `roadmap/M*.md` | 无关里程碑、业务代码 |

## Swarm Coordinator 速查

- **拆单阶段**：仅读本文件 + `project_state.md` + 涉及模块的 `modules/<name>/README.md`。
- **派单阶段**：按 `MAINTENANCE.md` 中的派单模板，为每个 Worker 分配独立分支/worktree，并指定唯一的 `Allowed Write Scope`、`Forbidden Scope` 与提交要求（完工仅在自身分支提交，禁止 push/merge）。
- **收口阶段**：收集各 Worker 的 commit hash、验证结果与 `Doc-Sync Summary`，逐个审核并合并 Worker 分支；可单独回退某个 Worker 的合并提交，再统一更新 `project_state.md` 与 `changelog/UNRELEASED.md`。

## 文档库索引与行数预算

| 路径 | 职责（正交分工） | 建议行数上限 |
| --- | --- | --- |
| `README.md` | 总地图与任务路由表（本文件） | ≤ 120 行 |
| `project_architecture.md` | 框架层静态架构、跨模块契约与构建命令 | ≤ 220 行 |
| `project_state.md` | 版本基线、模块客观现状、主线任务与跨模块坑点 | ≤ 120 行 |
| `MAINTENANCE.md` | Agent 自维护、任务收尾门禁与 Swarm 协作手册 | ≤ 180 行 |
| `RELEASE.md` | 发版、Changelog 归档、桌面打包与 GitHub Release | ≤ 120 行 |
| `DATA_SCHEMA.md` | 磁盘母目录布局、SQLite 全表清单与数据/归档生命周期 5 条铁律（动 DB/目录必读） | ≤ 120 行 |
| `ui_design.md` | 全局 UI 视觉与交互约束规范（修改 UI 必读） | ≤ 120 行 |
| `decisions/README.md` | 架构决策记录（ADR）索引与模板（按需读取） | 索引 ≤ 60 / 单篇 ≤ 80 |
| `roadmap/README.md` | 中长期演进路线图总索引与分里程碑规划（按需读取，不进日常冷启动） | 索引 ≤ 60 / 单篇 ≤ 120 |
| `changelog/CHANGELOG.md` | 版本索引（只存版本、日期与归档链接，按需读取） | ≤ 80 行 |
| `changelog/UNRELEASED.md` | 唯一活跃变更日志（每次开发读写，发版后重置） | 发版前按需增长 |
| `changelog/releases/<version>.md` | 单版本完整变更记录（按需读取） | 无上限 |
| `modules/<name>/README.md` | 模块小地图、入口文件表与隔离边界 | ≤ 80 行 |
| `modules/<name>/architecture.md` | 模块复用的框架能力 + 独特数据流与专有路由 | ≤ 150 行 |
| `modules/<name>/state.md` | 模块一句话现状、已落地清单、已知坑点与待办 | ≤ 100 行 |
| `ARCHIVED/` | 已完成的阶段性目标规划与跨对话交接文档（工作即时文档，日常冷启动不读） | 按需归档 |

## 当前已注册模块

- `modules/textbook/` — 教材解构工作台（`backend/modules/textbook` + `frontend/src/modules/textbook`）
- `modules/syllabus/` — 全局考纲库与考纲解析（`backend/modules/syllabus` + `frontend/src/modules/syllabus`）
- `modules/video_notes/` — 视频转写与 AI 整理（`backend/modules/video_notes`、`frontend/src/modules/video_notes`）
- `modules/sessions/` — 跨工作区会话管理与工作区/文件夹两级 `Agents.md` 编辑器（`frontend/src/modules/sessions` + `/api/agent/*`）
- `modules/quiz/` — 独立 Memory Quiz 消费端模块（`backend/modules/quiz` + `frontend/src/modules/quiz`，已完成 `M3-1`~`M3-5` 全部实施）
