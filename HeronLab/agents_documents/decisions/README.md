# Architecture Decision Records（ADR 索引）

> **使用规则**：常规任务**不需要**读取本目录。仅当你准备重构或改动某项底层机制、不确定“为什么当初这么设计”时，按下方索引点开对应 ADR，避免跨对话反复推翻已有权衡。

## 决策索引

| 编号 | 标题 | 状态 | 适用范围 |
| --- | --- | --- | --- |
| [ADR-001](ADR-001-tauri-pyinstaller-sidecar.md) | 采用 Tauri v2 + PyInstaller FastAPI Sidecar 与动态端口 | Accepted | `src-tauri/`, `backend/sidecar_entry.py`, `scripts/build_sidecar.py` |
| [ADR-002](ADR-002-mother-child-output-contract.md) | Mother/Child `output/manifest.json` 隔离与 `heron_managed` 保护 | Accepted | `backend/core/vault_publisher.py`, 各模块发布器 |
| [ADR-003](ADR-003-snapboard-custom-layout.md) | 自研轻量指针拖拽分栏 `SnapBoard` 替代第三方停靠库 | Accepted | `frontend/src/components/framework/SnapBoard.tsx` |
| [ADR-004](ADR-004-sqlite-and-json-hybrid-state.md) | 全局 SQLite 索引 + 工作区本地 JSON/Markdown 文件混合存储 | Accepted | `backend/core/db.py`, `backend/core/config.py`, 模块工作区 |
| [ADR-005](ADR-005-builtin-module-contract-and-archive-lifecycle.md) | 内置模块标准契约、专属设置与归档生命周期 | Accepted | `backend/core/{module_registry,archive,db}.py`, `frontend/src/{moduleRegistry,App}.tsx`, 模块管理页 |
| [ADR-006](ADR-006-syllabus-three-layer-model-and-partwise-parsing.md) | 考纲三层数据模型、选修路线与两段式逐 Part 解析 | Accepted | `backend/core/db.py`, `backend/modules/syllabus/*`, `frontend/src/modules/syllabus/*` |
| [ADR-007](ADR-007-knowledge-mappings-and-material-decoupling.md) | 独立共享映射层（`knowledge_mappings`）、教材解耦与映射入口反转 | Accepted | `backend/core/{db,mapping_store}.py`, `backend/modules/{textbook,syllabus}/*`, `frontend/src/modules/{textbook,syllabus}/*` |
| [ADR-008](ADR-008-memory-quiz-decoupled-architecture-and-controlled-mcp.md) | Memory Quiz 生产消费解耦、私有小卡与受控领域 MCP（`ADR-007` 预留给并行 M2 分支） | Accepted | `backend/modules/quiz/*`, `frontend/src/modules/quiz/*`, `backend/routers/module_manager.py`, `scripts/heron_quiz_mcp_stdio.py` |
| [ADR-009](ADR-009-separately-installed-modules.md) | 核心与业务模块分开打包，启动时加载本地安装的模块 | Accepted | `backend/core/{installed_modules,module_package}.py`, `frontend/src/{installedModules,moduleHost}.ts`, `scripts/build_module.py` |
| [ADR-010](ADR-010-pluggable-chat-engines.md) | 对话引擎可替换，Claude Code 以官方程序方式接入 | Accepted | `backend/core/chat_engines/`, `agent_run_manager.py`, `chat_sessions` |
| [ADR-011](ADR-011-knowledge-cards.md) | 知识图谱采用独立卡片模型 | Accepted，第 1、17 条被 ADR-012 取代 | `backend/modules/knowledge/`, `frontend/src/modules/knowledge/` |
| [ADR-012](ADR-012-knowledge-module-and-framework-declarations.md) | 知识图谱改为普通模块，模块声明所用框架 | Accepted | `backend/core/module_registry.py`, `backend/modules/*/manifest.py`, `tests/test_module_contract.py` |
| [ADR-013](ADR-013-review-module.md) | 复习从测验拆出成独立模块，排期做成框架（取代 ADR-008 的复习归属） | Accepted | `backend/core/review.py`, `backend/modules/{review,quiz,knowledge}/` |
| [ADR-014](ADR-014-materials-and-mapping-review.md) | 材料接口与映射审核框架 | Accepted | `backend/core/{materials,materials_api,mapping_review}.py`, `frontend/src/components/framework/{materials,mapping}/` |
| [ADR-015](ADR-015-question-import-interface.md) | 题库的统一导入接口：一种格式、一个入口、可插的导入模块、只能新增的 MCP | Accepted | `backend/modules/past_papers/*`, `backend/core/mcp.py` |
| [ADR-016](ADR-016-updating-card-texts.md) | 往已有短文里补第二本书：只做编辑、锁定手改段落、写入前留底 | Accepted（第 3 条对话例外见 ADR-017） | `backend/modules/knowledge/*` |
| [ADR-017](ADR-017-locked-block-approval-override.md) | 经用户逐次批准后允许 Agent 改写锁定段落（改写后仍锁定并留底） | Accepted | `backend/modules/knowledge/{agent_tools,store,split}.py` |
| [ADR-018](ADR-018-modules-own-their-tables.md) | 模块自己声明数据表，框架不再写模块的表名 | Accepted | `backend/core/{module_registry,db}.py`, `backend/modules/*/tables.py` |
| [ADR-019](ADR-019-modules-own-their-frontend-api-and-texts.md) | 模块自己带前端接口和界面文字 | Accepted | `frontend/src/{api,i18n,moduleRegistry}.ts`, `frontend/src/modules/*/{api,locale}.ts` |

## 新增 ADR 轻量模板（单篇 ≤ 80 行）

```markdown
# ADR-NNN: <简短标题>

- **Status**: Accepted | Superseded by ADR-XXX
- **Date**: YYYY-MM-DD
- **Scope**: `<受影响的目录或文件>`

## 背景（Context）
用 2-4 句话说明面临的问题与约束。

## 决策（Decision）
明确说明选定的方案与核心边界。

## 放弃的备选方案（Rejected Alternatives）
- 方案 A：放弃原因。
- 方案 B：放弃原因。

## 后果与约束（Consequences）
- 正面收益。
- 必须遵守的副作用或维护约束（防 Agent 踩坑）。
```
