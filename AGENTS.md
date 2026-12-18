# HeronLab — Agent 工作约束与冷启动入口

> **项目定位**：HeronLab 是一个本地优先、具备工作区级 LLM Agent Harness 与 Obsidian 知识库发布能力的模块化学习工具箱（Tauri v2 + React/TS + FastAPI Sidecar）。

## 硬性约束（始终生效）

1. 有较大改动必须提交 git。
2. 不要把用户需求放到应用内的功能介绍中，应用界面需要保持简洁。
3. 交给人工核验之前请打包（纯文档变更除外）。
4. 当用户要求提交 github 时，仅提交 `D:\Antigravity_Workspace\Heron_Lab\HeronLab`，并自动把打包的安装包提交 release。

## 冷启动引导（新对话必读）

在搜索或修改任何代码之前，**必须先阅读总地图**：
- [HeronLab/agents_documents/README.md](HeronLab/agents_documents/README.md)

按总地图的路由表只读取与当前任务相关的文档与模块入口，**禁止无目的全仓扫描**。

## 任务收尾门禁（Doc-Sync Closeout Gate）

凡涉及代码行为、架构或接口改动，提交 git 前必须按 [HeronLab/agents_documents/MAINTENANCE.md](HeronLab/agents_documents/MAINTENANCE.md) 同步受影响的文档：
- **单 Agent 任务**：同步受影响的模块/全局 `state.md`（及必要时的 `architecture.md` / ADR），并在 `CHANGELOG.md` 的 `[Unreleased]` 追加条目。
- **Swarm Worker**：仅更新自己负责模块的 `modules/<name>/*`，**禁止修改顶层文档**，完工汇报时必须附带标准 `Doc-Sync Summary`。
- **Swarm Coordinator**：汇总所有 Worker 的 `Doc-Sync Summary` 后统一更新顶层 `project_state.md`、`CHANGELOG.md`（及跨模块契约变动时的 `project_architecture.md`）。
