# Unreleased

## [Unreleased]

### Added
- 知识图谱支持多工作区（`kg_workspaces`、`kg_workspace_cards`、`workspaces/knowledge/<slug>/workspace.json`）：只读接口对旧库零写库零建子目录，首次写操作事务性落盘默认工作区与归属；支持 CRUD、移卡、归档至 `ARCHIVED/` 并写入 `.heron_archive_state.json`，恢复遇全库重名返 409 并保全归档、安全处理跨区引用（2026-12-26）。
- 知识图谱新增双模式侧栏 `KnowledgeSidebar`（「工作区切入式 / 单树嵌套式」，`localStorage` 记忆），左侧切换/展开/双击工作区不跳转右侧画布，嵌套式支持多区同展跨区拖拽；侧栏底部接入模块「已归档」入口（2026-12-26）。

### Changed
- 导图框架 `ItemMap`/`mapLayout`/`types` 新增通用 `eyebrow` 提示并在布局、拖动换算及临时卡高度中统一计入 `BADGED_HEIGHT = 58`；跨工作区引用卡片标题上方显示所属工作区名灰色小字，四边连接点跨区拖拽直接建立虚线关联（同区保持二选一浮层）（2026-12-26）。
- `ItemOutline` 新增可选 `footer` 插槽并在 `centerId` 不在当前条目列表时自动切回全部条目树、修复空列表显示空白的问题（2026-12-26）。
- 模块恢复接口 `module_manager.py` 在 `HTTPException` 时同样回滚已移动的归档/被替换项，避免恢复冲突丢失数据（2026-12-26）。
### Fixed
- 修复 Tauri 打包改写主目录文件的问题：补齐 `src-tauri/Cargo.lock` 缺失的 `tauri-plugin-notification` 依赖条目、取消追踪并忽略自动生成的 `src-tauri/gen/schemas/`，并在 Windows CI 中启用 `cargo check --locked` 与干净工作区检查。
