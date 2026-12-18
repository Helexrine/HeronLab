# HeronLab — Agent Bootstrap

> **项目定位**：HeronLab 是一个本地优先、具备工作区级 LLM Agent Harness 与 Obsidian 知识库发布能力的模块化学习工具箱（Tauri v2 + React/TS + FastAPI Sidecar）。

## 核心规则

1. **冷启动先读总地图**：修改或搜索代码前，先阅读 [agents_documents/README.md](agents_documents/README.md)，按路由表按需读取目标文档，避免全仓扫描。
2. **界面保持简洁**：不要把用户需求或内部开发说明写进应用 UI 的功能介绍里。
3. **代码与文档同步**：代码改动提交前，按 [agents_documents/MAINTENANCE.md](agents_documents/MAINTENANCE.md) 完成任务收尾文档同步；Swarm 模式下 Worker 仅改本模块文档，Coordinator 统一更新顶层文档。
4. **较大改动提交 git**：重大变更需提交 git，交付人工核验前完成桌面端打包。
