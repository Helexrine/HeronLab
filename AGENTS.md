# HeronLab — Agent 工作约束与冷启动入口

> **项目定位**：HeronLab 是一个本地优先、具备工作区级 LLM Agent Harness 与 Obsidian 知识库发布能力的模块化学习工具箱（Tauri v2 + React/TS + FastAPI Sidecar）。

## 硬性约束（始终生效）

1. 有较大改动必须提交 git。
2. 不要把用户需求放到应用内的功能介绍中，应用界面需要保持简洁。
3. 交给人工核验前必须打包（纯文档变更除外），即使不发布版本。

## 冷启动引导（新对话必读）

在搜索或修改任何代码之前，**必须先查看协作白板、远端 PR 状态并阅读总地图**：
- [BOARD.md](BOARD.md)（开工前先执行 `git fetch && gh pr list --state open`，确认不与另一工具撞车）
- [HeronLab/agents_documents/README.md](HeronLab/agents_documents/README.md)

按总地图的路由表只读取与当前任务相关的文档与模块入口，**禁止无目的全仓扫描**。凡涉及数据库表、磁盘目录布局、工作区/考纲新建改名删除归档或新增业务模块的任务，动手前**必须先阅读** [HeronLab/agents_documents/DATA_SCHEMA.md](HeronLab/agents_documents/DATA_SCHEMA.md) 并确保通过 `tests/test_data_contract_invariants.py`。

## 任务收尾门禁（Doc-Sync Closeout Gate）

凡涉及代码行为、架构或接口改动，提交 git 前按 [HeronLab/agents_documents/MAINTENANCE.md](HeronLab/agents_documents/MAINTENANCE.md) 同步受影响的文档，并在 `changelog/UNRELEASED.md` 追加条目。

## 单 Agent、subagent 与 Swarm

默认由当前 Agent 直接完成。只有过程很长、只需要结论的旁支，或互不依赖、文件不重叠的几块工作，才调用 subagent 或 Swarm；由 Agent 自行判断，调用前先读 [HeronLab/agents_documents/SWARM.md](HeronLab/agents_documents/SWARM.md)。
