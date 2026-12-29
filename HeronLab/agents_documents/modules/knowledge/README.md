# 知识图谱（`modules/knowledge`）

> 把多本教材的内容整合成可共用的知识卡片，用可缩放的导图浏览，并可从材料条目映射、写成短文。设计原因见 `decisions/ADR-011`、`ADR-012`、`ADR-014`、`ADR-016`、`ADR-017`，后续计划见 `roadmap/M4-*`、`roadmap/M6-*`。

**现状**：导图、大纲（真实「卡片 › 分支 › 子卡片」树）、卡片管理、工作区切入式侧栏、四向吸附与上级箭头连线、从材料映射、右侧栏 AI 对话窗（支持 API 与 Claude Code 引擎，17 个图谱工具、批量变更单、无损块级拆分/搬运、合并去重与跨区护栏）已完成；尚未用真实教材和模型试用。可在模块管理里关闭，内容会保留。

## 从哪里看代码

| 要改什么 | 从这里开始 |
| --- | --- |
| 模块声明 | `backend/modules/knowledge/manifest.py`（`supports_workspaces=True`、`supports_agent_dock=True`、默认禁用 `write_file`/`edit_file`/`run_command`、归档恢复与 `.heron_archive_state.json`） |
| 工作区 CRUD、默认区迁移、移卡、归档恢复（409 重名保全归档） | `backend/modules/knowledge/workspaces.py`；目录 `<HERON_DATA_ROOT>/workspaces/knowledge/<slug>/` |
| 卡片、分支（含建空分支、改名、`child` ↔ `related` 切换防环、调序）、名称查重、合并去重/同名不同类型改名（`plan_merge_dedup`、`merge_summary`）、短文（含 `expected_body` 409 `BODY_CONFLICT` 并发保护）、格子位置（`keep_sides` 自动整理保方位）；共用连接写入 `*_conn`、单事务批量落库 `apply_batch_changes`（含 `transfer_materials` op）、只读 `get_version`/`list_card_snapshots` 与空白安全 `has_body` SQL（`char(9,10,13,32)`） | `store.py`；接口在 `router.py`（`/api/knowledge/*`，合并返回 `merge_summary`） |
| 图谱 AI 对话工具、干跑校验、`PLAN_STALE` 核对、`rev` 段落版本锁与双层已读、分页/超长段 `char_offset` 续读、历史版本查阅、统一工具输出预算上限（`SAFE_TOOL_JSON_CHARS`）、固定会话材料编号、结构化错误码、写入回执与 `[Focus]` 外部变更提醒、`locked_override` 审批、按块无损拆分（`blocks`/`parent_blocks`/`drop_blocks`）/材料段落搬运（自动随行与已读换算）及跨区护栏 | `agent_tools.py`（17 个 `kg_*` 工具，含 `kg_apply_changes`、`kg_split_card`、`kg_transfer_materials`；并拦截共享材料检索工具上限） |
| 示例卡片 | `sample.py` |
| 加入复习、复习时怎么显示 | `store.py`；分支菜单「整支加入复习」在 `branch_review.py` 与 `useBranchReview.ts`（下级分支连同更下层一起，相关分支只算列出的卡片）；前端 `KnowledgeReviewFace.tsx`、`ReviewMark.tsx` |
| 删除卡片与撤销 | `store.delete_card`、`restore_card`；前端 `knowledgeUndo.ts` 与对话内通用 `undo_actions` |
| 一次映射的卡片清单、草稿与出处检查 | `runs.py`（归属与重复的规则在 `backend/core/mapping_review.py`，见 `frameworks/mapping_review.md`；含搬运/合并后同步 `sync_runs_on_transfer`/`sync_runs_on_merge`）；接口在 `mapping_router.py`（`/api/knowledge/mapping/*`） |
| 卡片的全部材料、短文里有没有、材料变化、书名缩写 | `material.py` |
| 出处链接、段落切分与新旧对比 | `citations.py` |
| 往已有短文里补内容：段落编辑与检查 | `updates.py`；界面 `mapping/UpdateDraft.tsx` |
| 短文留底与换回 | `store.write_text`、`restore_version`；界面 `CardVersions.tsx`、`CardMaterialView.tsx` |
| 提示词、模型调用、映射/导图/护栏设置（`auto_confirm`、`related_display_mode`、`related_collapse_threshold`、`reader_header_style`、`agent_guardrails`） | `ai.py`；界面 `mapping/MappingSettings.tsx`（含「导图与卡片」「AI 对话与跨区护栏」页签），映射页弹窗与模块设置 `KnowledgeSettingsPanel.tsx` 共用 |
| 页面：当前卡片、展开状态、返回历史、导图与映射记录切换、对接右侧对话栏（`onActiveWorkspaceChange` 标量稳定化 + `uiContext`）与 `heron:workspace-mutated` 无感刷新（保留未保存草稿、忽略 `review-toggle`） | `frontend/src/modules/knowledge/KnowledgePage.tsx` |
| 工作区切入式左侧栏（展开/切换不跳右侧画布，切入后复用真实层级大纲） | `KnowledgeSidebar.tsx`（复用 `SidebarFrame`/`SidebarRow` 与 `ItemOutline`） |
| 导图和大纲（四向吸附与上级箭头 `A ← B`、对称虚线直连与阈值切换、展开卡仅连线悬停显目标点、方形连接点、触摸板双指平移/捏合、真实层级文件树、跨区灰色小字） | 框架 `components/framework/map/`，见 `frameworks/map.md`；卡片转条目与跨区 `eyebrow` 在 `cardItems.ts` |
| 增删改与新建分支弹窗（`MergeDialog` 仅在去重/改名/警告时提示）、同区连线三选一浮层（关联/下级/上级）、短文阅读与编辑（双行/单行表头、阅读态段落插入选择器、冲突条覆盖/重载、桌面端 `/api/` 图片地址解析） | `CardDialogs.tsx`、`ConnectPopover.tsx`、`CardReader.tsx`、`markdownBlocks.ts` |
| 原书页图侧挂卡片（复用框架 `SidecarPageCard`/`ResizeCorner` 注入教材页与裁图） | `PageImageCard.tsx`、`CardReader.tsx`；框架组件在 `components/framework/` |
| 短文插图上传、页图高清裁剪与持久化 | `router.py`（`/api/knowledge/cards/{card_id}/assets`，文件存 `<HERON_DATA_ROOT>/assets/knowledge/<card_id>/`） |
| 短文拆分（`…` 菜单入口，弹窗 Portal 到 `document.body`；前端 `manual` 段落切分线 + 人工编辑，AI 辅助拆分经对话 `kg_split_card` 承接；后端 `split_apply` 支持 `verify_basis`、`item_keys`、`blocks`/`parent_blocks` 无损拼装（`join_moved_blocks`/`resolve_block_numbers`）、`distribute_mappings_conn` 共享分发与增强回执，提交后按条目键精准同步 `kg_runs`） | `split.py`、`SplitCardDialog.tsx`；接口在 `router.py`（`/api/knowledge/cards/{card_id}/split/{preview,apply}`） |
| 「从材料映射」的各步界面（第 4 步支持行内卡片改名与没用上条目页码打开） | `mapping/`（`DraftStep.tsx`）；选材料和审核是共用部件，在 `frontend/src/components/framework/{materials,mapping}/` |
| 测试 | `tests/test_knowledge_*.py`（含 `agent_tools`/`batch_changes`/`cross_ws_guardrails`）、`test_textbook_to_cards.py`、`test_card_material.py`、`test_knowledge_split_and_assets.py`、`test_knowledge_workspaces.py`、`frontend/ui-tests/knowledge-*.test.mjs`、`textbook-mapping.test.mjs`、`mapping-review.test.mjs`、`card-material.test.mjs` |

表结构见 `DATA_SCHEMA.md`。

## 数据流

来源模块经材料接口交出条目 → `runs.create_run()` 记下所选小节 → AI 列卡片清单 → 用户确认后建卡 → AI 提议归属与重复 → 用户核对拿不准的文字并批准后写入 `knowledge_mappings` → 和卡片上原有的条目查重 → AI 按批准的条目写草稿（已有短文的卡片只写改动）→ 用户确认后留底并写入卡片。

## 不能违反的边界

1. **不导入其它业务模块**：材料只经 `core/materials.py` 读取，映射只经 `core/mapping_store.py` 读写。
2. **读写 `kg_*` 表**：`kg_runs` 只经 `runs.py`，`kg_workspaces`/`kg_workspace_cards` 只经 `workspaces.py`（只读接口对未迁移老库零写库、零建子目录），其余只经 `store.py`。
3. **AI 只提议**：没有用户确认的内容不进入图谱和 `knowledge_mappings`。
4. **名称全局唯一**：标题与别名归一后登记在 `kg_card_names`，跨工作区同样禁止重名。
5. **引用可以成环**：遍历时按需展开，不能无限递归；上下级（`child`）不允许成环。
6. **删除卡片时一并清理它的映射和复习排期**，撤销时一起恢复；合并时两者都迁移。
7. **表名、接口地址、设置键 `knowledge` 和 `kg_entry` 不能改**，旧数据靠它们打开（`tests/test_knowledge_module_move.py`）。
8. **手写或手改过的段落默认锁定**：后台补充经 `updates.check` 拦截（`ADR-016`）；对话 Agent 触碰锁定段落须经 `locked_override` 审批并留底，改写后仍保持锁定（`ADR-017`）。
9. **程序改短文只经 `store.write_text` / `write_text_conn`**，否则没有留底。

## 已知坑点

- 左侧大纲与会话管理共用侧栏组件，改动要验两处（见 `project_architecture.md`）。
- 一张卡片的短文同一时间只在一处打开；若被 AI 或外部更新且存在本地草稿，`CardReader` 会弹出冲突条而非静默覆盖。
- 条目重新提取后编号会变，短文里的旧编号显示为“材料已失效”，重新映射并更新短文后消失。
- 只有写了短文的卡片能加入复习。
- 删除卡片的撤销数据只存在后端内存里，重启后无法撤销。
- 其他页面经 `MapToButtons` 打开映射窗口，图谱用 `startMapping` 接收所选的书和小节。
- 图谱对话在 Claude Code 引擎下经 `agent_mcp_bridge`（`/api/agent/mcp`）挂载非文件工具，共用同一套策略、护栏与审批流；真实 Claude Code 联调验证（`M6-batch4b-plan` 第 7 节第 1 条）待在 Windows 本机执行。

## Pending

见 `roadmap/M4-*`、`roadmap/M6-*`。
