# Agent 自维护与 Swarm 协作手册（MAINTENANCE）

> **Skill 化设计说明**：本手册按低耦合模块编写。其中 **第 2 节（任务收尾门禁）** 对应未来的 `task-closeout` Skill，**第 3 节（Swarm 派单与收口）** 对应未来的 `swarm-dispatch` Skill，后续可直接抽离复用。

## 1. 变更 → 文档更新触发矩阵

| 代码变更类型 | 必须更新的文档 | 无需更新 |
| --- | --- | --- |
| 模块内新增功能、修复已知坑点、完成待办 | `modules/<name>/state.md` + `changelog/UNRELEASED.md` | 顶层 `project_architecture.md` |
| 模块内新增/调整 API 路由、入口文件或核心数据流 | `modules/<name>/architecture.md`（若入口变动同步 `modules/<name>/README.md`）+ `state.md` | 其他模块文档 |
| 框架层（`backend/core` / `routers` / `components/framework` / `src-tauri`）架构或契约变动 | `project_architecture.md` + `project_state.md` + `changelog/UNRELEASED.md` | 未受影响的业务模块 |
| 数据库表、磁盘目录布局或工作区归档/恢复契约变动 | `DATA_SCHEMA.md` + `project_state.md` + `changelog/UNRELEASED.md`（并运行 `test_data_contract_invariants.py`） | 无关前端文档 |
| 做出重要且难逆的底层技术选型或架构权衡 | 新增 `decisions/ADR-NNN-*.md` 并在 `decisions/README.md` 加 1 行索引 | — |
| 仅内部重构、变量重命名、注释/样式微调（无行为与契约变化） | 无需改动文档 | 全部 |

## 2. 任务收尾门禁（Task Closeout / Doc-Sync Gate）

单 Agent 完成代码改动与验证后、提交 git 前，按以下 6 步收尾：

1. **判定影响域**：对照上表，确定本次改动属于框架层、某个业务模块，还是纯内部微调。
2. **更新 `state.md`**：删除已完成的 `pending` 条目，补充新发现的坑点（Gotchas），必要时修正模块的一句话客观现状。**「已落地能力清单」只记录较大的新增功能**，纯前端 UI 样式/细节调整无需写入已落地清单（由 Agent 自行判断）。
3. **更新 `architecture.md` / `README.md` / `ui_design.md`**：仅当文件入口、核心流程、表结构、对外接口或通用 UI 规范发生变化时更新；禁止写实现级代码细节。
4. **检查 ADR 需求**：若引入或推翻了重大架构权衡，在 `decisions/` 新增 ADR 并更新索引。
5. **追加 `changelog/UNRELEASED.md`**：在 `[Unreleased]` 下按 `Added / Changed / Fixed / Removed` 追加 1 行简明条目并刷新日期。
6. **篇幅防膨胀检查**：确认改动过的文档未超过 `README.md` 约定的行数上限；若超限，先压缩冗余描述或移除已解决的历史坑点再提交。

### 2.1 Pending 条目管理流程

- **登记位置**：模块专属 pending 写入对应 `modules/<name>/state.md` 的 `## Pending` 节；跨模块/全局框架与公共 UI pending 写入 `project_state.md` 的 `## Pending（框架与公共 UI）` 节。
- **数量透出**：在 `project_state.md` 的「各模块当前状态」表中，为存在 pending 的域/模块标注 `pending条目：(数字)`，每次增删 pending 同步更新数字。
- **新对话读取**：当用户在新对话中要求“完成 pending 条目”时，Agent 必须先读取 `project_state.md`（及对应 `modules/*/state.md`），向用户**完整列举相关 pending 任务**后再推进执行。
- **完成收尾**：任务完成收尾时**自动从对应 `state.md` / `project_state.md` 删除已完成的 pending 条目并刷新 `pending条目：(数字)`**；仅较大的新增功能需要追加进「已落地能力清单」，普通 UI 调整或小修不写入已落地清单。

### 2.2 发版流程

发版、Changelog 归档、打包与 GitHub Release 的统一流程见 `RELEASE.md`；其中 `changelog/UNRELEASED.md` 的归档由 `scripts/release_changelog.py <version>` 自动完成，属于发版必经步骤。

### 2.3 人工核验交付门禁

- 即使不发布版本，只要涉及代码或运行时行为改动，交付人工核验前也必须按 `RELEASE.md` 第 4 节完成桌面打包；纯文档变更无需打包。
- 未生成新的安装包时，不得将代码改动标记为可人工核验。

## 3. Swarm 多 Agent 协作协议

### 3.1 分支隔离与写入权隔离
- **分支隔离**：Coordinator 派单前必须为每个 Worker 准备独立分支（推荐命名 `swarm/<task>/<worker>`）；并行 Worker 必须使用各自独立的 git worktree，禁止共用工作树或直接在 `master` 上提交。环境无法隔离时改为串行派发。
- **Coordinator 独占写入**：`README.md`、`project_architecture.md`、`project_state.md`、`changelog/*`、`RELEASE.md`、`decisions/*`。
- **Worker 独占写入**：仅限被指派模块的 `modules/<name>/{README,architecture,state}.md`。**Worker 严禁编辑顶层文档或其他模块的任何文档与代码。**
- **Worker 完工提交**：Worker 完成代码修改、模块文档更新与相关自测后，只在自身分支暂存 `Allowed Write Scope` 内文件并提交，禁止 push、禁止 merge。提交信息使用 `swarm(<module>): <summary>`，回报必须附带 commit hash、验证结果与 `Doc-Sync Summary`。不得把无关工作区改动混入提交。

### 3.2 Coordinator 派单标准模板
Coordinator 拆单前仅读 `README.md` + `project_state.md` + 目标模块 `modules/<name>/README.md`，向每个 Worker 派单时必须包含以下字段：

```markdown
- **Target Module**: `<module_name>`
- **Task**: <合并拆分后的明确目标与验收标准>
- **Git Branch**: `swarm/<task>/<worker>`（并行 Worker 使用独立 worktree）
- **Allowed Read Docs**: `HeronLab/agents_documents/modules/<module_name>/{README,architecture,state}.md`（如需框架契约，仅指明 `project_architecture.md` 的具体章节）
- **Allowed Write Scope**: `<代码路径清单>` + `HeronLab/agents_documents/modules/<module_name>/*`
- **Forbidden Scope**: 严禁读取或修改其他模块（`modules/<other>/*` 及对应源码），严禁修改 `changelog/*`、`RELEASE.md`、`project_state.md`、`README.md`、`project_architecture.md`。
- **Commit Requirement**: 完工后仅在自身分支提交 Allowed Write Scope 内改动并回报 commit hash；禁止 push/merge，禁止提交工作区其他改动。
- **Closeout Requirement**: 完工后更新本模块文档、提交 git，并在回复末尾附带 commit hash 与标准 `Doc-Sync Summary`。
```

### 3.3 Worker 交付 `Doc-Sync Summary` 标准格式
每个 Worker 完工回报必须附带以下 4 行摘要，供 Coordinator 无痛收口：

```markdown
### Doc-Sync Summary
- **Module**: `<module_name>`
- **Module Docs Updated**: `<已更新的模块文档或 None>`
- **Cross-Module / Contract Impact**: `<None 或 简述影响的共享契约/路由>`
- **Suggested Changelog Entry**: `<Added/Changed/Fixed: 一句话描述>`
```

### 3.4 Coordinator 审核合并与统一收口
1. 收集每个 Worker 的 commit hash、验证结果与 `Doc-Sync Summary`，先审查各自 diff；禁止直接合并未经检查或验证失败的提交。
2. 按依赖顺序逐个把 Worker 分支合并回 `master`（`git merge --no-ff <worker-branch>` 或 `git cherry-pick <commit>`）；冲突只能由 Coordinator 解决，每次合并后运行相关测试。
3. **局部回档**：某部分不满意时，未合并的直接退回对应 Worker 分支返修或弃用该分支；已合并的只回退该 Worker 的合并提交（`git revert -m 1 <merge-commit>`）。不得 `reset` 共享分支或整仓覆盖，确保其他 Worker 的改动不受影响。
4. 全部合并完成后，再单独提交顶层文档更新：`changelog/UNRELEASED.md` 与 `project_state.md`（若模块现状或跨模块坑点变化），以及必要的 `project_architecture.md` / ADR。
5. 运行完整测试/构建验证后完成最终提交；交付人工核验前按 2.3 完成打包。除非用户明确要求，不 push，也不清理尚未验收的 Worker 分支。

## 4. 新增业务模块文档脚手架（4 步）

当新增 `past_papers`、`video_notes` 等模块时：
1. 新建 `HeronLab/agents_documents/modules/<new_module>/` 下的 `README.md`（≤80 行）、`architecture.md`（≤150 行）、`state.md`（≤100 行）。
2. 在 `modules/<new_module>/architecture.md` 中**点名复用的框架能力**，只展开本模块独有的流水线、状态机与路由。
3. 在顶层 `README.md` 的「任务路由表」与「已注册模块」中各追加 1 行。
4. 在 `project_state.md` 的「各模块当前状态」表中更新该模块的一句话客观描述。
