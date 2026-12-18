# Changelog

本文件遵循 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/) 规范。未定版本号的变更统一记录在 `[Unreleased]` 下并标注日期；发版时归档到对应版本号下。

## [Unreleased] - 2026-12-18

### Added
- 建立 `HeronLab/agents_documents/` 分层 Agent 引导库（总地图、框架架构、全局状态、4 篇核心 ADR、自维护与 Swarm 协作手册，以及 `textbook` / `syllabus` / `sessions` 模块三件套文档）。
- 升级根目录 `AGENTS.md` 并新增 `HeronLab/AGENTS.md` 独立克隆薄入口，固化冷启动导航与任务收尾文档同步门禁。

## [0.6.7] - 2026-12-18

### Added
- 框架级能力：左侧 `DirectorySidebar` 文件夹分组与指针拖拽排序、左/顶双模式模块导航、`SnapBoard` 可拖拽分栏布局、母数据目录与 Obsidian 存储迁移、右侧 `AgentDockPanel` 流式 Harness 与 `SessionManagerPage` 会话管理页。
- 支持 MinerU 4.1.7 `middle_json` 解析与 `raw.md` 自动恢复，新增实时 `ReasoningPanel`。

### Fixed
- 优化滚动条样式、`CustomSelect`、`FilePickerInput` 国际化、侧栏指针拖拽、顶栏悬停态与表单对齐。
