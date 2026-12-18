# ADR-004: 全局 SQLite 索引 + 工作区本地 JSON/Markdown 文件混合存储

- **Status**: Accepted
- **Date**: 2026-12-18（回填自既有架构）
- **Scope**: `backend/core/db.py`, `backend/core/config.py`, `backend/modules/textbook/state.py`, `heron_data/`

## 背景（Context）

HeronLab 既需要跨工作区的关系查询（文件夹分组、全局考纲库、跨教材考点覆盖率、会话历史、LLM/OCR 配置），又需要让每个工作区内的 LLM Agent Harness 直接读写可读的 Markdown/JSON 文件，并支持大体积 PDF/OCR 产物与原子断点续传。

## 决策（Decision）

采用 **SQLite + 工作区本地文件** 的混合存储模型：
1. **全局 SQLite（`heron_data/heron.db`）**：存储配置、LLM/OCR Profile、文件夹树、工作区元数据索引、考纲/知识点关系链接、Vault 文档登记表与 Agent 会话消息。
2. **工作区文件系统（`heron_data/workspaces/<module>/<slug>/` 与 `heron_data/syllabi/<id>/`）**：存储原始 PDF、OCR 输出、章节 Markdown、映射结果以及工作区级 `state.json`（使用 `state.json.tmp` + `os.replace` 原子写入）和 `Agents.md`。

## 放弃的备选方案（Rejected Alternatives）

- **全量存入 SQLite BLOB/TEXT**：不利于工作区 Agent Harness 用文件工具直接 inspect/edit，大文件会导致数据库膨胀且难以人工排查。
- **纯文件系统无数据库**：跨工作区聚合查询（如考纲跨书覆盖率、全局会话树、文件夹拖拽排序）性能差且易出现一致性问题。

## 后果与约束（Consequences）

- 兼顾关系查询速度与文件系统透明性，工作区可直接作为 Agent 工具沙箱根目录。
- **必须遵守**：删除工作区或迁移母数据目录时，必须同时清理/同步 SQLite 记录与对应磁盘目录（参见 `storage_migrator.py`）；修改工作区 `state.json` 必须走 `save_state()` 原子写。
