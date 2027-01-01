# Unreleased

## [Unreleased]

### Added
- 桌面端开屏页：窗口打开即显示标志、黄色进度条和当前阶段（随界面语言与日间/夜间主题），取代启动时的黑屏；后台启动失败时显示原因并可重新启动。各次启动用时记在 `startup.log`（2027-01-01）。
- 卡组可开启「按人名反应判答案」（省略类型词、只写一个人名也算对，有歧义时要求写完整）；抽卡选章节改为带卡数的单列勾选列表（2026-12-30）。
- 抽卡正面可输入名称作答并预选自评；卡组可声明 `meta.play_modes` 只用部分玩法（只用抽卡时不提供加入复习与小卡抽屉）；选章节改为可搜索列表；卡组文件导入支持 zip（图片不内嵌）（2026-12-30）。
- 记忆测验新增「抽卡」玩法（`text_recall` 卡组，可设为默认）：整组/选章节/只抽没想起来，一轮不重复，翻面自评并记下结果（新表 `quiz_flash_state`）；知识小卡支持多张背面图（`structured.images`）；「有问题」标记、问题卡列表、导出文件夹与按原编号导回修复（字段见 `modules/quiz/FLASH_CARDS.md`）（2026-12-30）。
- 知识图谱支持多工作区（`kg_workspaces`、`kg_workspace_cards`、`workspaces/knowledge/<slug>/workspace.json`）：只读接口对旧库零写库零建子目录，首次写操作事务性落盘默认工作区与归属；支持 CRUD、移卡、归档至 `ARCHIVED/` 并写入 `.heron_archive_state.json`，恢复遇全库重名返 409 并保全归档、安全处理跨区引用（2026-12-26）。
- 知识图谱新增侧栏 `KnowledgeSidebar`（Batch 4a 移除单树嵌套式，保留并打磨工作区切入式），左侧切换/展开工作区不跳转右侧画布，侧栏底部接入模块「已归档」入口（2026-12-26）。
- 导图框架新增四向吸附高光（上方贴顶黄色窄条专属上级卡片、左/右/下斜线平分绿色分支区）、上级连线方向箭头 `A ← B`（`#kg-parent-arrow`），以及连线三选一弹窗「设为上级」柔和切入目标卡并聚焦游离卡（2026-12-26）。
- 考纲新增 `GET /api/modules/syllabus/{syllabus_id}/pdf-page` 原 PDF 页面渲染接口（含高亮查找），抽取模块无关 `SidecarPageCard`/`ResizeCorner` 至 `components/framework/` 供知识图谱与考纲导图共用侧挂 PDF 原页卡（2026-12-27）。
- 知识图谱阅读模式插图/裁图进入段落间隙插入选择器；知识设置新增「导图与卡片」页签（虚线关联 `自动切换 / 始终直连 / 始终收进关联分支`、自动阈值默认 `6`、展开卡表头 `双行 / 单行`）（2026-12-27）。
- 框架新增「模块管理 › AI 工具」标签页（`ModuleAiToolsTab`）与 `GET/PATCH/POST /api/modules-manager/modules/{id}/ai-tools` 接口，统一管理模块内置工具、共享框架工具（文件 + 材料检索）及对外 MCP 工具（`quiz` / `past_papers` HTTP 与 stdio 实时过滤，禁调返回 `TOOL_DISABLED`），策略以差量存入 `global_settings`（零 SQLite Schema 变更）（2026-12-27）。
- 框架新增共享 3 步渐进式只读材料检索工具组（`backend/core/material_agent_tools.py`：`materials_list_sources`、`materials_search_items`、`materials_read_item`），自动装配给声明了 `mapping_target` 的模块并支持同轮 `turn_state` 缓存（2026-12-27）。
- 框架升级通用审批卡 `ToolApprovalCard`（风险等级横幅、警示列表、操作清单、可折叠行级 diff 与「拒绝并附修改意见」透传拒因）；`agent_run_manager` 完整保留并回放审批元数据（2026-12-27）。
- 框架支持按模块声明对话引擎限制（`ModuleAgentCapability.supported_engines` / `supports_chat_engine`，前端 `supportedEngines` 自动回退并禁用不支持的引擎，后端 `POST`/`PATCH /sessions` 与 `start_run` 拒绝）与对话内通用 `undo_actions` 按钮条（`ChatMessageList.tsx`，仅允许 `POST /api/*` 并在成功后触发 `workspace_mutated`）（2026-12-27）。
- 知识图谱接入右侧栏 AI 对话窗（暂限 `api` 引擎，默认关闭 `write_file`/`edit_file`/`run_command`），新增 16 个 `kg_*` 图谱工具（`backend/modules/knowledge/agent_tools.py`）、单事务 `store.apply_batch_changes` 原子变更单（提交后登记删除撤销凭证）、`PLAN_STALE` basis 校验、`[#n]` 预解析、未读完长卡拒覆写、经审批改写锁定段落（仍锁定并留底，见 `ADR-017`）、`kg_split_card` 拆分工具与 9 项可调跨区护栏 `agent_guardrails`（`MappingSettings` 新增「AI 对话与跨区护栏」页签）（2026-12-27）。
- 新增面向外部对话引擎的单轮临时回环 HTTP MCP 桥 `backend/core/agent_mcp_bridge.py`（`/api/agent/mcp`），以一次性 Bearer 令牌绑定 `(session_id, module_type, workspace_id, ws_root)`，支持 Streamable HTTP（`2025-03-26` / `2024-11-05`）、通知 `202`、SSE `: keepalive` 保活、结束/取消即刻吊销，并仅暴露已启用的非文件 HeronLab 工具（排除 `SHARED_FILE_TOOL_SPECS`），统一复用 `invoke_agent_tool` 策略、干跑、审批与 `workspace_mutated`（2026-12-28）。
- 新增全局设置「目录栏折叠时鼠标悬停自动展开」（`settings.directorySidebarHoverExpand`，默认开启，位于「设置 › 通用」），统一控制所有模块的目录栏/大纲侧栏与映射审核侧栏，并移除 `VideoNotesPage` 的 `disableHoverExpand` 局部硬编码（2026-12-28）。
- 知识图谱新增第 17 个 AI 工具 `kg_transfer_materials`（`min_policy="ask"`）及批量 `transfer_materials` op（零 SQLite Schema 变更）：支持按 `items`/`item_keys` 做 `move`/`copy`、可选 `move_blocks`/`insert_after` 无损块级搬运（`kind="transfer"` 留底并更新 `from_rev`/`to_rev`）、引用材料自动随行（剩文不引 `move`、仍引 `copy`，保全 `gone`/旧页码 `sources.items`）、搬运前会话读全门禁 `UNREAD_CARD_TRANSFER` 与 `locked_override` 审批、同单 `v_card_items` 虚拟材料校验与 `[#n]` 分次提交提示（R5）、以及 `kg_runs.sync_runs_on_transfer`（2026-12-29）。
- `backend/core/mapping_store.py` 新增 `distribute_mappings_conn`，按 `workspace_id/source_id` 精确匹配且默认限定 `confirmed` 状态：独享条目原地更新保留 `id`/`created_at`，父子/多子共享复制新 `km-*` ID（多子不留源时删除源行），目标冲突按 `(_STATUS_PRIORITY, not is_auto)` 合并（2026-12-29）。
- 模块可以单独安装：在「模块管理 › 导入模块」选择 `.heronmod` 文件，重启后生效，可以当场重启；版本和出错原因在模块自己的卡片上，换回上一个版本和卸载在模块的管理页里并要再次确认，生效前都可以撤销。只接受 HeronLab 签名的包，每次启动核对文件；出错或让应用中断的模块自动停用，其余照常。数据格式升级前自动备份数据库，卸载不删数据。视频笔记是第一个能单独安装的模块；现在的安装包仍内置全部模块（`ADR-009`，2027-01-01）。

### Changed
- 打开应用默认进入「模块管理」，不再固定进入「教材结构」（2027-01-01）。
- 每个模块的页面、图标和登记内容移入 `modules/<id>/module.tsx`（`ADR-009`，2027-01-01）。
- 数据表改由各模块自己声明（`ModuleTables`、`backend/modules/*/tables.py`），考纲读写函数移入 `modules/syllabus/store.py`；框架不再写模块的表名，没装考纲时教材也能恢复。表结构与数据不变（`ADR-018`，2027-01-01）。
- 前端各模块的请求与界面文字移入 `modules/<id>/{api,locale}.ts`，由 `moduleRegistry.ts` 登记；材料与映射审核的接口归框架（`api/{materials,mapping}.ts`）。界面文字内容不变（`ADR-019`，2027-01-01）。
- 知识图谱完成 M6 Batch 4b-2 加固 PR 2（16 → 17 个工具、零 SQLite Schema 变更）：`kg_split_card` 与 `split_apply` 支持 `rev`、`parent_blocks`、`children[].blocks`/`body_md`/`item_keys` 与 `drop_blocks`，经 `resolve_block_numbers` + `join_moved_blocks` 保留缩进/相邻间隔并回读核对边界（异常报 `BLOCK_BOUNDARY_BROKEN` 且零写入）、未分配段落报 `UNASSIGNED_BLOCKS`（R4）、双层 `UNREAD_CARD_SPLIT`（纯按块拆分认会话读全，含重写认本轮读全）、`branch_title` 冲突与锁块精确点名、撤销说明（R7）及增强回执；`_finalize_body_write` 新增 `mode="blocks"` 按会话/本轮独立换算段落已读状态（R3），`_fit_write_receipt` 覆盖拆分/搬运/合并全部新数组并严守 `SAFE_TOOL_JSON_CHARS = 11200`；`manifest.py` 更新 `kg-split-long-card` 预设优先按块无损拆分（2026-12-29）。
- 知识图谱合并升级（`store.plan_merge_dedup`、`merge_cards_conn`、`router.merge_card`、`MergeDialog`）：按 `child > related`、同型留目标自动去重同父挂载与共同下级（删除因去重变空的源分支，不动合并前已有重复）；同名不同类型分支双方保留并改名为 `<原名>（<源卡标题>）`（R2）；`merge_cards` 返回结构化 `merge_summary` 并在审批预览与回执中对齐，`place_card` 重复挂载预警并附 `duplicate_parent_placements`；手动合并仅在发生去重、改名或同步警告时经 `setMsg` 展示简短提示（2026-12-29）。
- 知识图谱 Agent 工具与 Harness 完成 M6 Batch 4b-2 加固 PR 1（仍为 16 个工具、零 SQLite Schema 变更）：新增 `rev` 段落版本锁与会话/当轮双层已读、`kg_read_card` 支持 `version_id`（以版本正文为准、`marked` 仅补出处保留 `---`）与 `char_offset` 超长段续读并移除 `formatted_text`、`kg_get_card_materials` 支持 `from_item`/`limit`/`max_chars`/`mode`/`state` 与固定会话编号（作废编号不复用且不提示不存在的 `item_keys`）、`kg_list_card_versions` 支持 `from_index`；统一 `kg_read_card`、`kg_get_card_materials`、`kg_list_card_versions`、`kg_search_cards`、`kg_get_card_neighborhood` 与写入/批量回执至 `SAFE_TOOL_JSON_CHARS = 11200` 上限并附实时统计（`mapping_store.count_by_targets`）；全部错误转为结构化 JSON（新卡引用 `[#n]` 单独返回 `CITATION_ERROR`）；`kg_apply_changes` 允许连续/链式合并仅拦正文与合并混写或双写；写入提交后比对整篇正文再沿用已读记录并输出 `block_number_map`；`agent_harness` 历史轮工具输出改为前置提示截断（`MAX_HISTORY_TOOL_CHARS = 4000`）并在 `ui_context` 为空时仍调用 `format_ui_context` 播报 `[Focus] 外部变更:`（2026-12-28）。
- `ClaudeCodeEngine` 在有已启用非文件工具时通过临时 `--mcp-config`（`type: "http"`、`alwaysLoad: true`、`discoveryCache: false`、`timeout: 86400000`）、`--allowedTools mcp__heron__*` 与 `build_env(with_mcp=True)`（`CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT=0`）挂载工具，保持 `--restricted` / `--strict-mcp-config` / `--tools Read,Glob,Grep` / `--permission-mode dontAsk`；事件翻译剥离 `mcp__heron__` 前缀并按实时 `tool_use` 关联审批卡与 `denied` 状态，瞬态 `ui_context` 仅追加到当轮提示词末尾；同步放开知识图谱 `Claude Code` 引擎限制并更新 `ADR-010`（2026-12-28）。
- `agent_harness.py` / `agent_tools.py` 支持瞬态 `ui_context` 注入（仅挂当轮最后一条 `user` 消息，不落库、不动 `system_prompt`）、当前轮工具输出保留上限升至 `MAX_TOOL_OUTPUT_CHARS = 12000`（历史轮维持 `4000`）、空工具列表省略 `tools` 字段防 400、抽取引擎无关 `run_tool_invocation_stream` / `invoke_agent_tool` 并在批准后复核策略；`ChatComposer` 命令策略与当前模块 `run_command` 双向联动且沿用升级不放宽的回退顺序（2026-12-27）。
- `MessageCenter` 对非 `normal` 风险等级审批隐藏直接「允许」按钮，仅保留「拒绝」与「看详情」（2026-12-27）。
- `ModuleManifest.to_public_dict()` 新增 `has_mcp`、`has_ai_tools` 与 `supported_engines`；`ModuleAgentCapability` 新增可选 `tool_specs`、`default_shared_tool_overrides`、`supported_engines`、`prepare_tool_call`、`format_ui_context`（2026-12-27）。
- `PUT /api/knowledge/cards/{card_id}/body` 支持可选 `expected_body`，冲突返 HTTP 409 `BODY_CONFLICT`；`CardReader` 新增冲突条（「用我的草稿覆盖」/「放弃草稿并重载」），`KnowledgePage` 以标量依赖同步 `uiContext` 并在 `heron:workspace-mutated` 时无感刷新干净卡片、保留未保存草稿及中心卡被删后平滑回退（忽略 `source: "review-toggle"`）；`split.split_apply` 支持 `verify_basis` 与 `item_keys`（2026-12-27）。
- 导图框架 `ItemMap`/`mapLayout`/`types` 新增通用 `eyebrow` 提示并在布局、拖动换算及临时卡高度中统一计入 `BADGED_HEIGHT = 58`；跨工作区引用卡片标题上方显示所属工作区名灰色小字，四边连接点跨区拖拽直接建立虚线关联（同区升级为三选一浮层）（2026-12-26）。
- `ItemOutline` 新增可选 `footer` 插槽并在 `centerId` 不在当前条目列表时自动切回全部条目树；「全部」视图重构为真实「卡片 › 分支 › 子卡片」递归层级（含空分支，关联分支收在末尾标灰），移除「也在/位于」前缀，多归属直接平权显示 `A、B`（2026-12-26）。
- `DELETE /api/knowledge/cards/{id}/positions` 支持 `keep_sides=1` 参数，「自动整理」保留各根分支与直连相关卡片已吸附方位仅重新排齐间距；画布分离触摸板双指捏合缩放、双指平移与鼠标滚轮缩放（2026-12-26 / 2026-12-27）。
- 统一导图与阅读器视觉：四边连接点改为直角方形（展开卡片改为仅连线悬停时显现的目标点）、卡片顶栏重构为双行（默认）/单行紧凑布局并补齐悬停高光、右下角缩放角标改为边框同色实心直角三角并扩至 `28×28px` 热区、`ZoomPane` 缩放条合并 `−/+` 消除双线重叠（2026-12-26 / 2026-12-27）。
- 知识图谱 `related` 关联改为对称双向呈现与双向断开，游离卡拉线建立关联后原地转为虚线直连卡片并支持绿色三向吸附；`SplitCardDialog` 移入卡片 `…` 菜单并重构为段落切分线 + 人工编辑（新增 `mode="manual"`）；考纲预览弹窗 `SyllabusPagePreviewModal` 默认展示 PDF 原页并支持切换「提取文字」（2026-12-27）。
- 模块恢复接口 `module_manager.py` 在 `HTTPException` 时同样回滚已移动的归档/被替换项，避免恢复冲突丢失数据（2026-12-26）。

### Fixed
- 语音识别设置里接连改两项时，先改的一项不再丢失（2027-01-01）。
- 两个进程同时打开旧版数据库时，不再因重复补列而启动失败（2027-01-01）。
- 教材切换工作区时，新书载入前不再显示上一本的章节表，避免刚填的页码丢失或存进另一本（2027-01-01）。
- 测验：中文（或中英混合）标题的卡组不再互相被当成重复；重名提示改为说明哪个卡组重复；名称带括号或 Cross-Coupling 时人名判定不再漏认（2026-12-30）。
- 修复拆分后 `_sync_runs_on_split` 误用卡内编号查 `run["assignments"]` 且丢失共享归属的问题（改用 `items` + `others` 建立精确条目键映射，并同步更新母卡与子卡 `ns`）；修复卡片合并后 `kg_runs` 仍指向已删除源卡导致后续批准写入不存在卡片的问题（新增 `runs.sync_runs_on_merge`，覆盖手动/Agent/批量合并）（2026-12-29）。
- 修复知识图谱多处 `TRIM(body_md) <> ''` 未识别制表符/换行纯空白正文的问题（`store.py` 与 `branch_review.py` 统一改用 `TRIM(body_md, char(9, 10, 13, 32)) <> ''`），修复只读邻域/材料/版本列表覆盖快照吞掉 `[外部变更]` 提示、超长卡片/回执静默截断破坏 JSON、`kg_read_card(version_id=...)` 丢失 `---` 分隔线以及写入后仅比对段落数导致并发改写误沿用已读记录的问题（2026-12-28）。
- 修复知识图谱展开侧挂页图卡导致主卡无限变宽且复原不复宽的问题（主卡显式 `560px` 宽、复原/双击同步重置宽高、关闭清尺寸缓存），修复卡片拉大后内容区留白，修复左侧卡片及中心卡展开遮挡另一侧分支（左侧反向外挂、中心卡锚定左缘推开右侧）（2026-12-26）。
- 修复页图卡框选截图松手后选区被覆盖与点不到插入按钮的问题（锁定选区 + 独立高 `z-index` 截图工具条「插入短文 / 重选 / 取消」），修复 `ZoomPane`「适应整页」在容器未就绪时被夹成 25% 超小图（2026-12-26）。
- 修复桌面端（Tauri）短文 `/api/...` 相对路径图片无法渲染的问题（渲染层按 `hostBridge` 解析后端地址，入库仍保持相对路径）；修复 `ModalDialog` 嵌在 `.kg-world` 变换层内弹出到卡片内部的问题（改为 `createPortal(..., document.body)`）；修复上级箭头三角形旁灰色描边圆环（`.kg-links > path` + `markerUnits="userSpaceOnUse"` + `stroke: none`）（2026-12-27）。
- 修复 Tauri 打包改写主目录文件的问题：补齐 `src-tauri/Cargo.lock` 缺失的 `tauri-plugin-notification` 依赖条目、取消追踪并忽略自动生成的 `src-tauri/gen/schemas/`，并在 Windows CI 中启用 `cargo check --locked` 与干净工作区检查。
- 修复知识图谱短文拆分 `split_apply` 非原子写入与数据丢失问题：改为单 `BEGIN IMMEDIATE` 事务（中途失败整批回滚）、写入前拒绝与母卡（含别名）或已有卡重名、保留母卡与子卡手写段落锁定（含 `## 标题` 单换行后段落）、经 `citations.render` 渲染 `[#n]` 出处链接、改用 `material.source_entry`/`key_of` 记录来源，并将 `kg_runs` 同步移至提交后（失败记日志并返回 `warnings`）；同步在 `store.py`/`workspaces.py`/`mapping_store.py` 拆出共用连接的 `*_conn` 写入版本（2026-12-27）。
- 修复教材解构目录栏悬停不自动展开与点击展开动画卡顿：移除 `TextbookToolPage` 的 `disableHoverExpand`，将 `SidebarFrame` 悬停展开改为不挤压工作区的浮层抽屉、展开/折叠过渡期间固定内容宽度并平滑过渡分隔条与支持减少动态效果，同时优化 `ZoomPane`（防抖 `ResizeObserver` 与跳过重复缩放）、`SnapBoard` / `TextbookBrowseView`（`React.memo`）与 `useDragPick`（限定 `tocPick` 作用域并跳过无变化布局测量）（2026-12-28）。

### Removed
- 移除知识图谱侧栏「单树嵌套式」模式及切换开关（2026-12-26）。
- 移除 `SplitCardDialog` 前端的「AI 辅助拆分」选项卡（移交 Batch 4b 知识图谱 Agent 工具，后端接口暂保留兼容）（2026-12-27）。
