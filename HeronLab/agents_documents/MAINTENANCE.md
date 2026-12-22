# 文档维护与任务收尾手册（MAINTENANCE）

> 每个模块只有一份文档：`modules/<name>/README.md`，写用途、代码入口、不能违反的边界、已知坑点与待办。`sessions` 与 `video_notes` 暂时仍是三份，合并前照旧更新。多 Agent 并行开发另见 `SWARM.md`。

## 1. 变更 → 文档更新触发矩阵

| 代码变更类型 | 必须更新的文档 | 无需更新 |
| --- | --- | --- |
| 模块内新增功能、修复已知坑点、完成待办 | `modules/<name>/README.md`（现状、坑点或待办有变化时）+ `changelog/UNRELEASED.md` | 顶层 `project_architecture.md` |
| 模块内新增/调整 API 路由、入口文件或核心数据流 | `modules/<name>/README.md`（只在代码入口、边界或数据流变化时）+ `changelog/UNRELEASED.md` | 其他模块文档 |
| 框架层（`backend/core` / `routers` / `components/framework` / `src-tauri`）架构或契约变动 | `project_architecture.md` + `project_state.md` + `changelog/UNRELEASED.md` | 未受影响的业务模块 |
| 数据库表、磁盘目录布局或工作区归档/恢复契约变动 | `DATA_SCHEMA.md` + `project_state.md` + `changelog/UNRELEASED.md`（并运行 `test_data_contract_invariants.py`） | 无关前端文档 |
| 做出重要且难逆的底层技术选型或架构权衡 | 新增 `decisions/ADR-NNN-*.md` 并在 `decisions/README.md` 加 1 行索引 | — |
| 仅内部重构、变量重命名、注释/样式微调（无行为与契约变化） | 无需改动文档 | 全部 |

## 2. 任务收尾门禁（Task Closeout / Doc-Sync Gate）

单 Agent 完成代码改动与验证后、提交 git 前，按以下 6 步收尾：

1. **判定影响域**：对照上表，确定本次改动属于框架层、某个业务模块，还是纯内部微调。
2. **更新现状**：删除已完成的 `pending`，补充新发现的坑点，必要时修正一句话现状。不写完成记录，它们属于更新日志。
3. **更新说明**：仅当代码入口、不能违反的边界、数据流或通用 UI 规范变化时，更新模块 `README.md`、`project_architecture.md` 或 `ui_design.md`。不列接口清单和逐个文件的说明，这些以代码为准。
4. **检查 ADR 需求**：若引入或推翻了重大架构权衡，在 `decisions/` 新增 ADR 并更新索引。
5. **追加 `changelog/UNRELEASED.md`**：在 `[Unreleased]` 下按 `Added / Changed / Fixed / Removed` 追加 1 行简明条目并刷新日期。
6. **篇幅防膨胀检查**：确认改动过的文档未超过 `README.md` 约定的行数上限；若超限，先压缩冗余描述或移除已解决的历史坑点再提交。

### 2.1 Pending 条目管理流程

- **登记位置**：模块专属 pending 写入对应模块文档的 `## Pending` 节；跨模块/全局框架与公共 UI pending 写入 `project_state.md` 的 `## Pending（框架与公共 UI）` 节。
- **数量透出**：在 `project_state.md` 的「各模块当前状态」表中，为存在 pending 的域/模块标注 `pending条目：(数字)`，每次增删 pending 同步更新数字。
- **新对话读取**：当用户在新对话中要求“完成 pending 条目”时，Agent 必须先读取 `project_state.md`（及对应模块文档），向用户**完整列举相关 pending 任务**后再推进执行。
- **完成收尾**：任务完成收尾时**自动从模块文档与 `project_state.md` 删除已完成的 pending 条目并刷新 `pending条目：(数字)`**。

### 2.2 发版流程

发版、Changelog 归档、打包与 GitHub Release 的统一流程见 `RELEASE.md`；其中 `changelog/UNRELEASED.md` 的归档由 `scripts/release_changelog.py <version>` 自动完成，属于发版必经步骤。

### 2.3 人工核验交付门禁

- 即使不发布版本，只要涉及代码或运行时行为改动，交付人工核验前也必须按 `RELEASE.md` 第 4 节完成桌面打包；纯文档变更无需打包。
- 未生成新的安装包时，不得将代码改动标记为可人工核验。

## 3. 新增业务模块的文档

1. 新建 `modules/<new_module>/README.md`（≤ 100 行），结构参照 `modules/quiz/README.md`。
2. 在 `README.md` 的任务路由表加一行。
3. 在 `project_state.md` 的「各模块当前状态」表加一行。
