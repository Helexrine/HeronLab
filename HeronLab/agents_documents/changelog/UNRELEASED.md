# Unreleased

## [Unreleased]

### Added
- 2026-12-20: 新增 `ADR-007`（独立共享映射层 `knowledge_mappings`、教材解耦与映射入口反转），并完成 M2 五条分会话/多 Agent 并行 `pending` 条目（`M2-1`~`M2-5`）拆解与路线图同步。
- 2026-12-20: 完成 M2-1 共享映射层底座：在 `backend/core/db.py` 幂等新增 `knowledge_mappings` 表及 3 个索引，新增 `backend/core/mapping_store.py` 统一收口映射 CRUD、`stale` 传播、考点删除/迁移与引用摘要，并补齐 `tests/test_knowledge_mappings_store.py`。
