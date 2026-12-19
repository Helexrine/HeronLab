# M1：内置模块规范立基与考纲可用性重构

> **定位**：五阶段路线图第一站（无前置里程碑依赖）。目标是在大规模扩展新功能前立好框架级模块规范，并把考纲功能在现有界面下彻底修顺、做到结构准确且清爽可用。  
> **状态**：已完成架构分析与契约落盘（见 `decisions/ADR-005`、`decisions/ADR-006`），已拆解为 5 条可分会话执行的 `pending` 条目（`project_state.md` 中 `M1-1`~`M1-2`、`modules/syllabus/state.md` 中 `M1-3`~`M1-5`），待逐条推进执行。

## 1. 核心目标（Scope）

### A. 框架级内置模块契约与独立「模块管理」页
- 制定前后端统一的标准内置模块契约（建议沉淀为 `ADR-005`）：声明 `id`、名称、`role`（`framework | source | target | tool`）、`api_prefix`、工作区与归档目录解析器、模块设置入口、是否接入 `DirectorySidebar` / 会话树 / `Agents.md`、导航显隐等。
- 新增与 `sessions` 并列的框架级独立页面「**模块管理**」：
  - 展示已注册业务模块及显隐开关、模块元信息；
  - **点进某个模块**后，集中管理该模块下的活跃工作区、模块设置入口以及**归档工作区（`ARCHIVED/<名>_<时间戳>`）**：支持一键恢复；执行彻底删除前预览关联的 `chat_sessions` 清单，允许用户勾选是否级联删除会话并附红色二次确认。

### B. 扶正 `syllabus` 为物理独立模块
- 将寄宿在 `backend/modules/textbook/` 中的 `syllabus_library.py`、`syllabus_parser.py` 及 `/syllabi*` 路由物理迁出至 `backend/modules/syllabus/`（保留原 `/api/modules/textbook/syllabi*` 路由兼容别名以防破坏前端与旧测试）。
- 将 `syllabus` 正式登记进 `REGISTERED_MODULES` 与新模块契约。
- 顺手修复 `project_state.md` 已知坑点 #8：`backend/core/agent_tools.py::resolve_workspace_root` 与 `backend/routers/agent_chat.py` 中考纲 `Agents.md` 目录解析未跟进 `syllabus_dir()` 归属解析的问题。

### C. 考纲三层数据模型与两段式逐 Part 解析
- **源码级已知根因**（已在 `backend/modules/textbook/syllabus_parser.py` 核实）：
  1. 第 372 / 407-410 行使用全局 `seen_codes` 硬去重，导致 Edexcel 9MA0 中不连续且重新从 `1.1` 编号的 Paper 3（Applied Math）被静默丢弃；
  2. 第 102 行仅取 PDF 一级书签、第 175 行仅截取前 18000 字且按 40000 字硬切块，无 `Paper / Part` 命名空间与不连续页码段概念。
- **目标结构**（建议结合真实考纲沉淀为 `ADR-006`）：
  - 三层模型：`syllabi`（考纲本体：考试局、代码、版本）→ `syllabus_parts`（单元/试卷/选修组：支持**多段不连续页码**、`requirement: compulsory | optional` 及组约束）→ `syllabus_points`（全局不可变 `point_id`，归属 `(syllabus_id, part_id)`，在 Part 内隔离编号命名空间，彻底杜绝跨 Part 撞号）；
  - 新增 `syllabus_routes`（个人选修路线）：用户勾选自己报考的 Part 组合（如 Further Math 选修路线），覆盖率按所选路线动态计算；普通无选修考纲即 1 个必修 Part 的特例，向后兼容。
- **两段式解析流程**：
  - Stage 1：基于多级 PDF 书签 + 全文标题骨架 + 考核结构说明，先识别所有 Paper/Part 清单、各自不连续页码段与必修/选修属性，呈现在可编辑草案表中供人工核对；
  - Stage 2：逐 Part 独立切分并调用 LLM 提取考点与清洗 Markdown，去重严格限定在单个 Part 内部。

### D. 考纲页现有界面「过程态 / 结果态」分离与按钮降噪
- **默认浏览态**（解析已完成时）：主区域仅展示稳定结果（按 Part/路线查看的跨书覆盖率、阅读器、考点清单），隐藏 Step 1~3 构建面板；仅在存在运行中或失败任务时于顶部显示紧凑状态条与重跑入口。
- **显式维护态**：通过顶部「编辑 / 维护」入口展开 Step 1~3 流水线及考点增删改表；删除多余考点前提示已关联教材映射，支持解除绑定或合并迁移至另一考点。
- **顶部操作降噪**：不合并语义不同的 `Refresh` 与 `Reset Layout`；改为轻量刷新动作 + 维护态开关 + 「更多（⋯）」下拉菜单收纳重置布局、归档删除等低频/危险操作。

## 2. 明确非目标（Out of Scope for M1）

- **不做**思维导图 HTML 新框架（留待 M4，届时直接复用 M1 的三层数据）。
- **不做**教材页去考纲强绑定及 Mapping 入口反转（留待 M2，M1 期间保持现有教材绑定与覆盖率兼容不坏）。
- **不做**运行时第三方插件加载或 MCP 安装新功能。

## 3. 关键源码锚点与约束

- 模块注册：`backend/main.py`（`REGISTERED_MODULES`）、`frontend/src/moduleRegistry.ts`（`HERON_TABS`）
- 考纲后端与解析：`backend/modules/textbook/{router.py,syllabus_library.py,syllabus_parser.py}`、`backend/core/{db.py,archive.py,agent_tools.py}`
- 考纲前端：`frontend/src/modules/syllabus/SyllabusToolPage.tsx`（注意兼容已有 `SnapBoard` 的 `localStorage` 布局持久化 ID）
- 必守规范：`agents_documents/ui_design.md`（折叠三角无外框、禁双层描边、危险操作红字二次确认）、桌面端文件选择走 Tauri `pick_file`、旧版 `heron.db` 幂等迁移与回滚安全。

## 4. 新对话分析 M1 与拆 `pending` 的建议入口

1. 向用户索取 **Edexcel 9MA0 及/或 Further Math 的 OCR `raw.md`**（如有 `toc.json` 或考试局版本说明一并核对），用真实考纲校验 `syllabus_parts` 与选修路线边界。
2. 核对上述源码锚点，确定 `ADR-005`（模块契约）与 `ADR-006`（考纲三层模型与逐 Part 解析）的具体字段与迁移方案。
3. 将 M1 拆为可单会话独立闭环与提交的 `pending` 条目，分别登记到 `project_state.md`（`framework`）与 `modules/syllabus/state.md`（`syllabus`）。

## 5. 里程碑验收标准（DoD）

- 独立「模块管理」页可按模块查看活跃/归档工作区，完成恢复及带会话预览的彻底删除；
- `backend/modules/syllabus/` 物理独立、旧测试全绿且考纲 `Agents.md` 目录解析一致；
- Edexcel 9MA0（不连续 Paper 3）与 Further Math（必修+选修路线）均能准确拆 Part、不漏点、不撞号、按路线计算覆盖率；
- 考纲页完成浏览态/维护态分离与顶部降噪，并完成桌面打包人工核验。
