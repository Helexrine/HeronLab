# HeronLab 中长期演进路线图（Roadmap）

> **定位**：按需读取的中长期规划目录（**不进入常规单模块冷启动**）。每个里程碑独立成文，供新对话读取分析、细化 ADR 并按需拆解为可执行的 `pending` 条目。  
> **规划基线**：`v0.6.9`（2026-12-19 对齐定稿）

## 1. 全局四大原则与硬红线

1. **严格模块化与低耦合**：先立内置模块标准契约与独立「模块管理」框架页，再规模化新增模块；不同业务模块不强行耦合（`Memory Quiz` 的私有知识拓展小卡与知识图谱**彻底解耦、不复用**）。
2. **材料层与目标层分离**：`textbook`（教材）与 `past_papers`（题库）是纯粹的材料加工模块，不强绑考纲；`syllabus`（考纲）是目标组织与消费模块，知识图谱是共享卡片层，也是普通模块（`ADR-011`、`ADR-012`），两者各有一套独立映射。
3. **先治标再造新框架**：近期优先在现有界面下把考纲修到结构准确、稳定可用；全新的思维导图单列为 M4。
4. **明确收缩与剪枝项（非目标红线）**：
   - 永久不做：通用 MCP 远程安装并执行新功能、侧边栏内置 LLM 热改应用源码、内置开发者 Git 回滚台；
   - 已剪枝：AI 有机化学人名反应分类试点；
   - 非阻塞现状：Obsidian 发布暂沿用现有 `ADR-002` 契约，不额外加负担。

## 2. 里程碑顺序与索引（`M1 → M2 → M3 → M4 → M5`）

| 里程碑 | 文档 | 核心定位 | 前置依赖 | 启动前所需外部输入 |
| --- | --- | --- | --- | --- |
| **M1** | 已完成，[归档](../ARCHIVED/M1-module-contract-and-syllabus.md) | 内置模块契约与独立「模块管理」页 + `syllabus` 后端独立 + 考纲三层模型与逐 Part 解析 + 现有界面减负 | 无 | Edexcel 9MA0 / Further Math 考纲 `raw.md`（如有 `toc.json` 更好） |
| **M2** | 已完成，[归档](../ARCHIVED/M2-material-decouple-and-mapping.md) | 独立 `knowledge_mappings` 表 + 教材模块彻底去考纲强绑定 + 映射入口反转至考纲页 | M1 | 无（复用现有教材工作区） |
| **M3** | 已完成，[归档](../ARCHIVED/M3-memory-quiz.md) | 完全独立的 `Memory Quiz` 模块（网格入口、双模式、SQLite 私有小卡、地图/词书试点、受控领域 MCP） | M1（模块规范） | 1 个 JetPunk 地图 Quiz 样例 + 1 份单词书扫描样张 |
| **M4** | [M4-mindmap-html-and-knowledge-graph.md](M4-mindmap-html-and-knowledge-graph.md) | 共用知识卡片与可缩放导图 → 用两本教材整合「氮」 → 考纲浏览复用导图 | M1、M2 | Greenwood 与 Housecroft 的相应章节 |
| **M5** | [M5-question-bank.md](M5-question-bank.md) | 独立综合题库 `past_papers`（大题/小问两级模型 + FTS5 增量检索 + 双侧确认映射） | M1、M2（双侧映射需 M4） | 1~2 份典型综合试卷及 Mark Scheme |
| **M6** | [M6-knowledge-graph-v2-and-notifications.md](M6-knowledge-graph-v2-and-notifications.md)、[M6-batch4b-plan.md](M6-batch4b-plan.md)、[M6-batch4b-2-hardening-plan.md](M6-batch4b-2-hardening-plan.md)、[PR 1 方案](M6-batch4b-2-hardening-pr1-plan.md)、[PR 2 方案](M6-batch4b-2-hardening-pr2-plan.md) | 通知、基础清理、Batch 1–3、4a、4b-0/4b-1/4b-2/4b-3 及 4b-2 加固 PR 1（读预算/编号校验/观测）与 PR 2（无损按块拆分/材料搬运/合并去重）已完成 | 待 Windows 实机联调（4b-3）与桌面端打包验收 | 无 |

## 3. 新对话启动某里程碑的标准流程（滚动波 `pending`）

1. **按需读文档**：只读 `project_state.md` + 本文件 + 目标里程碑文档 `roadmap/M*.md` + 相关模块文档。
2. **收齐输入与定契约**：确认该里程碑前置样本是否齐备，必要时先撰写简短 ADR（`decisions/ADR-NNN-*.md`，≤ 80 行）锁定跨会话不可逆契约。
3. **仅拆当前里程碑的 `pending`**：将当前里程碑拆为 3~5 个单会话可闭环、可独立验证提交的原子条目，按 `MAINTENANCE.md` 第 2.1 节写入 `project_state.md` 与对应模块文档，不要提前将后续里程碑写入 `pending`。
4. **逐条执行并清零**：每完成一条即自测、同步文档并自动清理该条 `pending`；整个里程碑全部验收打包后，再开启下一里程碑的拆单。
