# ADR-005: 内置模块标准契约、专属设置与归档生命周期

- **Status**: Accepted
- **Date**: 2026-12-19
- **Scope**: `backend/core/{module_registry.py,archive.py,db.py}`, `backend/routers/module_manager.py`, `frontend/src/{moduleRegistry.ts,App.tsx,settings/appSettings.ts}`, `frontend/src/modules/module_manager/`

## 背景（Context）

在规模化新增 `memory_quiz`、`knowledge`、`past_papers` 等模块前，当前注册机制仍较松散：后端 `REGISTERED_MODULES` 仅登记了 `textbook`；前端 `App.tsx` 存在 4 处硬编码 `"sessions"` 来控制目录栏与 AgentDock 显隐；`syllabus` 借用 `textbook` 的设置；归档目录（`ARCHIVED/<名>_<时间戳>`）尚无恢复、冲突处理与关联 `chat_sessions` 级联清理契约。

## 决策（Decision）

1. **前后端统一内置模块契约**：
   - 后端建立 `backend/core/module_registry.py`（`ModuleManifest`），统一声明 `id`、`name`、`role`（`framework | source | target | tool`）、`api_prefix`、`supports_workspaces`、`supports_agent_dock`、`supports_directory_sidebar`、`has_module_settings`，以及工作区列表、目录只读/读写解析器（统一修复坑点 #8）、归档根目录与恢复回调。
   - 前端扩展 `HeronTabModule`（`role`、`usesDirectorySidebar`、`usesAgentDock`、`togglable`、`settingsComponent?`），消除 `App.tsx` 中所有 `"sessions"` 硬编码；`AppSettings` 增加 `hiddenModules: string[]` 控制业务模块导航显隐（`framework` 级页面不可隐藏）。
2. **模块专属设置自注册与独立存储**：
   - 每个需专属配置的模块独立落库于 `tool_settings[<module_id>]`（`syllabus` 独立出 `tool_settings['syllabus']`，首次为空时平滑回退一次 `textbook` 默认值）。
   - 模块在契约中可选声明 `settingsComponent`，在框架级独立页「模块管理」点进该模块详情时直接内嵌渲染。
3. **归档元数据、冲突恢复与会话安全清理**：
   - `archive.py::move_to_archive()` 在归档目录写入轻量侧车文件 `.heron_archive.json`（记录 `module_type`、`original_id`、`title`、`slug`、`subject`、`archived_at`）；兼容无此文件的历史归档（按 `state.json` / `syllabus.json` / 目录名降级推断）。
   - 恢复工作区时尽量沿用 `original_id` 写回 DB 以自动续接历史 `chat_sessions`；遇名称/slug 冲突时由前端弹出 4 选 1 冲突解决弹窗（**重命名恢复 / 自动加后缀恢复 / 先归档当前活跃项再无损覆盖 / 取消**）。
   - 彻底删除归档前必须预览关联的 `chat_sessions` 清单；「同时删除关联会话」勾选框**默认不勾选**，并附红色二次确认。

## 放弃的备选方案（Rejected Alternatives）

- **将全部业务模块设置塞入全局 `SettingsModal`**：模块增多后全局弹窗迅速膨胀，且模块管理页无法集中闭环单模块配置。
- **恢复冲突时静默自动追加后缀或生成新 ID**：静默改名不符合桌面文件冲突直觉，生成新 ID 会导致 SQLite 中保留的历史 `chat_sessions` 永久断联。
- **支持运行时动态加载第三方插件/远程 MCP**：超出本地可控边界，已在路线图红线中永久排除。（其中“运行时动态加载”已由 `ADR-009` 取代：可以加载用户从本地文件导入的模块；远程 MCP 仍排除。）

## 后果与约束（Consequences）

- 新增业务模块（M3/M4/M5）只需注册后端 `ModuleManifest` 与前端 `HeronTabModule`，即可自动获得导航显隐、模块管理详情、归档恢复与会话清理能力，无需修改壳层特判代码。
- **必须遵守**：`agent_chat.py::get_agent_tree` 等只读探测路径必须调用只读目录解析器（`create=False`），严禁在遍历树时凭空创建空目录；覆盖式恢复必须先安全归档冲突活跃项并在失败时回滚，禁止直接物理覆盖未归档数据。
