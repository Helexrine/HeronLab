# M6 Batch 4b-2 加固 PR 2 详细执行方案：`feat/kg-split-blocks-and-transfer-materials`

> **上级总方案**：[M6-batch4b-2-hardening-plan.md](M6-batch4b-2-hardening-plan.md)（PR #90，已合入 `master`）  
> **前置 PR 1 方案与实现**：[M6-batch4b-2-hardening-pr1-plan.md](M6-batch4b-2-hardening-pr1-plan.md)（PR #92）与 PR #93（`38b9f37`，已合入 `master`，CI 全绿）  
> **基线提交**：`master`（`286b604`）  
> **目标实施分支**：`feat/kg-split-blocks-and-transfer-materials`  
> **涵盖范围**：问题 **1、6、8、15–18**（PR 1 已覆盖问题 2–5、7、9–14）  
> **硬性边界**：**零 SQLite Schema 变更**；工具总数由 16 升级为 **17**（新增 `kg_transfer_materials`，策略锁 `min_policy="ask"`）；严格遵循 [DATA_SCHEMA.md](../DATA_SCHEMA.md)、[ADR-011](../decisions/ADR-011-knowledge-cards.md)、[ADR-014](../decisions/ADR-014-materials-and-mapping-review.md)、[ADR-016](../decisions/ADR-016-updating-card-texts.md)、[ADR-017](../decisions/ADR-017-locked-block-approval-override.md) 与 [modules/knowledge/README.md](../modules/knowledge/README.md) 边界（`knowledge_mappings` 读写一律收口在 `backend/core/mapping_store.py`；`kg_*` 表读写收口在 `store.py` / `workspaces.py` / `runs.py`）。

---

## 1. 协同状态、基线与 PR 1 衔接核查

### 1.1 分支与在途 PR 碰撞检查
- 本地与远端 `master` 均位于 `286b604`（PR #90、#92、#93 均已合入），当前远端**零在途 open PR**。
- 本计划文档 PR 仅新增 `HeronLab/agents_documents/roadmap/M6-batch4b-2-hardening-pr2-plan.md`，不触碰 `roadmap/README.md`、`BOARD.md` 与 `changelog/UNRELEASED.md`，确保零合并冲突。
- PR 2 代码实施时从最新 `master` 切出新分支 `feat/kg-split-blocks-and-transfer-materials`。

### 1.2 PR 1 落地实现的 7 项调整与 PR 2 衔接核对

| # | PR 1 调整项（PR #93 已落地） | PR 2 衔接要求 |
| --- | --- | --- |
| 1 | `SAFE_TOOL_JSON_CHARS = 11_200` 统一上限覆盖读卡/材料/版本/搜索/邻域/写入回执 | 扩展 [`_fit_write_receipt`](../../backend/modules/knowledge/agent_tools.py) 覆盖 `kg_split_card`、`kg_transfer_materials` 与 `merge_cards` 新增数组字段（`item_number_map`、`auto_included_keys`、`deduped_parent_branches`、`deduped_child_items`、`merged_aliases`、`children[*].item_number_map`、`locked_blocks`、`to_locked_blocks`），确保回执始终为合法 JSON 且 `<= 11_200` |
| 2 | `kg_read_card(version_id=...)` 以 `version["body"]` 为准、`marked` 仅补旧链接 ID | 块级搬运（`transfer_materials`）写库时 `kind="transfer"` 经 `write_text_conn` 留底并传入各自 `before_sources`，历史版本阅读继续沿用 `version["body"]` 保真 |
| 3 | `kg_apply_changes` 允许连续/链式 `merge_cards`，仅拦 `write+write` / `write+merge` / `merge+write` | 纯材料搬运（不带 `move_blocks`）**不**登记正文操作，可与 `create_card` / `write_card_body` / `merge_cards` 同单组合；带 `move_blocks` 的 `transfer_materials` 对 `from_card_id` 与 `to_card_id` 均按 `"write"` 登记 `_register_body_op`（互斥报 `DUPLICATE_BODY_OP`）；允许空 `create_card(temp_id=t1)` 后紧跟 `transfer_materials(A -> t1, move_blocks=[...])` |
| 4 | 仅读正文或自身写入刷新已跟踪快照，防吞 `[外部变更]` | 拆分与搬运提交后，分别刷新母卡/新子卡、源卡/目标卡的快照；纯材料搬运仅更新 `meta_only`（不覆盖未知外部正文改动），含正文变更时按整篇正文核对后刷新 |
| 5 | 不在未接收 `item_keys` 的工具报错里提及 `item_keys` | `kg_write_card_body`（正文 `[#n]` 及 `drop_citations`）依然不接收 `item_keys`，其 `STALE_ITEM_NUMBERS` 报错**继续严禁提及 `item_keys`**；`kg_split_card` 与 `kg_transfer_materials` 新增接收 `item_keys`，这两处报错可提示重新读取或改用 `item_keys` |
| 6 | 新建卡片写 `[#n]` 单独返回 `CITATION_ERROR`（`is_new_card=True`） | `_dry_run_batch` 对 `temp_id` 新卡仍保持 `body_md` 手写 `[#n]` 返回 `CITATION_ERROR`；而经 `move_blocks` 迁入新 `temp_id` 卡的段落已含权威 `#src/...` 链接，可直接落地 |
| 7 | 写入提交后比对整篇正文（`actual_text.body == expected_body`）再沿用已读记录 | `kg_split_card` 的母卡与 `kg_transfer_materials`（含 `move_blocks`）的源/目标双卡提交后均执行整篇正文核对；若遇并发外部改动（即使段落总数相同），清空已读记录并在下一轮 `[Focus]` 报警 |

---

## 2. 分波次代码级执行方案（Wave A → Wave B → Wave C）

```mermaid
flowchart LR
    subgraph WA["Wave A：数据层与事务底座（问题 1, 6, 8, 15-17）"]
        A1["mapping_store.distribute_mappings_conn"]
        A2["split.resolve_block_numbers + 升级 split_apply 与 runs 同步"]
        A3["runs.sync_runs_on_transfer"]
        A4["store.plan_merge_dedup + merge_summary + transfer_materials op"]
    end

    subgraph WB["Wave B：Agent 工具、路由与前端提示（问题 1, 6, 8, 18）"]
        B1["kg_split_card 块级无损拆分与 manifest 预设"]
        B2["新增第 17 工具 kg_transfer_materials 与自动随行"]
        B3["kg_merge_cards 预览/回执增强与 place_card 重复预警"]
        B4["_fit_write_receipt 统一预算扩展"]
        B5["router merge_summary + MergeDialog 去重提示"]
    end

    subgraph WC["Wave C：测试与收口"]
        C1["既有测试适配 16 -> 17 与先读卡"]
        C2["新增后端与无头 UI 测试矩阵"]
        C3["文档同步、打包提醒与 PR 交付"]
    end

    WA --> WB --> WC
```

---

### Wave A：数据层与事务底座（问题 1、6、8、15–17）

#### A1. 共享映射分发：[mapping_store.py](../../backend/core/mapping_store.py)
- 新增 `distribute_mappings_conn(conn, target_type, from_target_id, *, keep_keys_on_source, assignments, to_target_scope_id=None, statuses=("confirmed",)) -> dict[str, int]`：
  - **状态过滤**：默认限定 `statuses=("confirmed",)`，与 [material.py](../../backend/modules/knowledge/material.py) 和 `_get_card_state_for_basis` 对齐，避免把源卡上的 `rejected` / `suggested` / `stale` 行悄悄带入目标卡。
  - **精确键匹配**：按 `f"{row['source_workspace_id']}/{row['source_id']}"` 匹配 `keep_keys_on_source` 与 `assignments`（`dict[str, Iterable[str]]` 或 `dict[str, set[str]]`，键为 `item_key` 或目标卡 ID 映射，明确接口为 `assignments: dict[str, Iterable[str]]` 即 `target_card_id -> item_keys`），消除旧 `transfer_mappings_conn` 仅按 `source_id` 匹配的隐患。
  - **唯一键冲突策略**：表唯一约束为 `(source_type, source_id, target_type, target_id)`；目标卡冲突时复用既有 `(_STATUS_PRIORITY, not is_auto)` 优先级合并规则。
  - **独享 vs 共享**：
    - 独享条目（不在 `keep_keys_on_source` 且仅分配给 1 个非源目标）：原地 `UPDATE target_id`（保留原行 `id` 与 `created_at`），计入 `migrated`；
    - 共享条目（在 `keep_keys_on_source` 或同时分配给 ≥2 个非源目标）：以新 `km-*` ID 为各目标复制行（目标已有同条目走优先级合并），计入 `copied` / `deduplicated`；若**不在** `keep_keys_on_source` 且分配给 ≥2 个目标，复制完成后删除源卡原行防止残留。
  - 返回 `{"migrated": int, "copied": int, "deduplicated": int, "total": int}`。

#### A2. 无损块级拆分与映射记录同步：[split.py](../../backend/modules/knowledge/split.py)
- 新增共享纯辅助函数 `resolve_block_numbers(before_blocks: list[updates.Block], raw_blocks: Any, *, label: str) -> tuple[list[int], str, list[str], set[str]]`：
  - 严格校验 `raw_blocks` 为 1-indexed 正整数列表（拒绝布尔、非整数、重复块号与越界块号）；
  - 按传入顺序原样提取 `blk.markdown.strip()`（已含权威 `#src/...` 链接），用 `"\n\n"` 拼装，按 `blk.locked` 布尔值确定性收集 `hand_blocks` 与 `cited_keys`。
- 升级 `split_apply`：
  - 支持可选 `parent_blocks: list[int]`（与 `parent_summary` 可单独或组合；组合时 `parent_summary` 在前走 `citations.render`，`parent_blocks` 在后**跳过** `citations.render` 保持表格/公式/引用逐字节无损）与 `children[].blocks: list[int]`（与 `body` / `body_md` 严格二选一；前端手动拆分只传 `body`，零破坏）。
  - 自动将各子卡/父卡迁移块及正文中已引用的父卡映射条目并入各自 `assigned_items` 集合，并改用 `mapping_store.distribute_mappings_conn` 单事务完成精准分发与父子/多子卡共享。
  - 增强回执（向后兼容 `SplitCardDialog.tsx`）：附父卡与各子卡的 `block_count`、`locked_blocks`、`material_count` 与 `item_keys`（由 `agent_tools.py` 结合会话编号表登记新编号并生成 `item_number_map: [{"old_n", "new_n", "key"}]`）。
- **修复 `_sync_runs_on_split`（问题 17）**：
  - 使用 `[*run["items"], *run.get("others", [])]` 建立 `item_key -> run_n` 映射，不再误用母卡 `[#n]` 去查 `run["assignments"]`；
  - 仅修改该 run 实际包含的条目编号（不在该 run 中的条目跳过）；
  - 父子/多子卡共享的条目保留 `parent_cid` 并追加对应 `child_cid`，同时同步更新母卡与子卡的 `ns`；失败仍仅记入 `warnings` 不回滚已提交图谱。

#### A3. 搬运后的映射记录同步：[runs.py](../../backend/modules/knowledge/runs.py)
- 新增 `sync_runs_on_transfer(db, from_card_id, to_card_id, to_card_title, moved_keys, copied_keys) -> list[str]`：
  - 按与拆分一致的 `key -> run_n` 映射遍历所有含 `from_card_id` 的 run，跳过零匹配条目的 run；
  - 若有匹配但 run 中尚无 `to_card_id`，按拆分同格式补一条卡记录；
  - `moved_keys` 从 `from_cid` 移到 `to_cid`，`copied_keys` 两卡同时保留；同步双方 `ns`，**不修改** `drafts`；
  - 捕获异常记日志并返回 `warnings`，不回滚已提交事务。

#### A4. 合并去重纯函数与 `transfer_materials` 事务：[store.py](../../backend/modules/knowledge/store.py)
- 抽取纯函数 `plan_merge_dedup(...)` 供 `_dry_run_batch` 与 `merge_cards_conn` 共用（问题 8、15、16）：
  - **同父卡去重**：仅处理合并引入的源/目标冲突；`child` 优先于 `related`，类型相同时保留目标卡原位置；若目标卡仅 `related` 而源卡有 `child`，目标卡接替源卡 `child` 位置并移除目标卡的 `related` 位置（问题 15）。
  - **共同下级/关联卡去重**：仅针对 `source_children_set & target_children_set`（排除 `source_id` / `target_id` 本身，**不动合并前已存在的重复**），按同规则 `child > related`、同类型留目标；因去重（或移除自环）由非空变空的源分支一并删除（问题 16）。
  - **执行顺序**：去重 → 删自环 → `_is_above` 成环检查。
  - 返回 `deduped_parent_branches` 与 `deduped_child_items` 结构化清单。
- 升级 `merge_cards_conn` 与外层 `merge_cards` 返回结构化 `merge_summary` dict（对忽略返回值的调用方完全兼容）：
  - `text_action`（`concatenated` / `kept_target` / `kept_source` / `both_empty`）
  - `merged_aliases`、`transferred_branches`、`deduped_parent_branches`、`deduped_child_items`、`migrated_mappings`、`preserved_versions_count`。
- 升级 `apply_batch_changes`：
  - `merge_cards` op 将上述 `merge_summary` 并入对应的 `results` 条目；
  - 新增 `transfer_materials` op：在同一 `BEGIN IMMEDIATE` 事务中调用 `mapping_store.distribute_mappings_conn` 执行 `move` / `copy`；携带正文更新（`move_blocks`）时，经 `write_text_conn(..., kind="transfer")` 并传入源/目标卡各自 `before` 留底历史版本。

---

### Wave B：Agent 工具升级、路由与前端提示（问题 1、6、8、18）

#### B1. `kg_split_card` 升级与预设提示：[agent_tools.py](../../backend/modules/knowledge/agent_tools.py)、[manifest.py](../../backend/modules/knowledge/manifest.py)
- 更新 `_OPENAI_TOOLS` 中 `kg_split_card` Schema 与描述：
  - 新增 `rev`、`parent_blocks`、`parent_item_keys`、`children[].blocks`、`children[].body_md`（兼容别名）、`children[].item_keys`；明确推荐 `children[].blocks` 按母卡 `[B#]` 无损拆分；明确 `items` 为母卡会话内 `[#n]` 编号。
- 干跑前置校验：
  - **`rev` 校验**：传了 `parent_blocks` 或任一子卡传了 `blocks` 时必填 `rev`（不符返 `STALE_BLOCK_NUMBERS`）；纯 `body` 模式若显式传了 `rev` 同样校验。
  - **`UNREAD_CARD_SPLIT` 双层已读**：母卡非空时，纯块级搬运（`parent_summary` 为空且所有子卡均使用 `blocks`）认**会话已读全**（跨轮续读生效）；凡含非空 `parent_summary` 或任一子卡使用 `body`（涉及重写），要求**本轮已读全**；未读全返回结构化错误并附 `missing_blocks` 与 `next_from_block`。
  - **输入约束**：子卡 `blocks` 与非空 `body`/`body_md` 严格二选一，禁止空子卡或两者同传；母卡非空时须至少提供 `parent_summary` 或 `parent_blocks`。
  - **分支与出处校验**：预检 `branch_title` 不能与母卡现有 `related` 分支同名冲突（返 `NAME_CONFLICT`）；校验显式 `#src/...` 引用不能伪造不存在的条目。
  - **锁定块精确比对**：按母卡锁定块号逐一比对；若有未保留在母卡或任一子卡中的锁定块，抬升 `risk_level="locked_override"` 并在 `warnings` 点名块号（如 `B1, B3`）。
  - **分配提示**：`blocks` 模式下若有块被重复分配给多张卡，或有非锁定块未被分配，在审批卡 `warnings` 给出提示。
- 提交后同步：刷新母卡及全部新子卡快照；母卡按整篇正文核对更新 `rev` 与已读状态；为母卡及新子卡登记会话材料编号表，返回增强回执（经 `_fit_write_receipt` 严守 `SAFE_TOOL_JSON_CHARS`）。
- 更新 [manifest.py](../../backend/modules/knowledge/manifest.py) 预设目标 `kg-split-long-card`，引导分页读完母卡后优先采用 `children[].blocks`。

#### B2. 新增第 17 个工具 `kg_transfer_materials` + 批量 `transfer_materials` op：[agent_tools.py](../../backend/modules/knowledge/agent_tools.py)
- 注册 `AgentToolSpec(name="kg_transfer_materials", group="module", access="write", destructive=False, default_enabled=True, default_policy="ask", min_policy="ask", ...)` 及对应 OpenAI Tool Schema；同步更新 `kg_apply_changes` 描述加入 `transfer_materials`。
- 参数：`from_card_id`、`to_card_id`、`items`（源卡 `[#n]`）或 `item_keys`、`mode: "move" | "copy"`（默认 `"move"`）、可选 `move_blocks: int[]`（源卡 `[B#]` 块号，按传入顺序迁移）、可选 `insert_after: int`（目标卡 `[B#]` 后插入，`0` 表示顶部，省略则追加至末尾）、`from_rev`（传 `move_blocks` 时必填）、`to_rev`（`insert_after >= 1` 时必填）。
- 校验与护栏：
  - `from_card_id != to_card_id`；`items` / `item_keys` 与 `move_blocks` 至少给一项；`move_blocks` 拒重复与越界；`insert_after` 校验 `0..len(to_blocks)`（空卡或同单新建 `temp_id` 卡只允许省略或 `0`）。
  - 跨区写入护栏覆盖 `{from_ws, to_ws}`；双方卡片及条目全部纳入 `basis` 防 `PLAN_STALE`。
  - 传 `move_blocks` 时强制 `from_card_id` 会话已读全（`UNREAD_CARD_TRANSFER`）；`from_rev` / `to_rev` 不符返 `STALE_BLOCK_NUMBERS`；迁出块含锁定块时抬升 `locked_override` 并在 `warnings` 点名块号，迁入目标卡后确定性保留 `sources.hand`；审批卡附源/目标双 `diffs`。
- **引用的材料自动随行（问题 18）**：
  - 扫描 `move_blocks` 中的 `cited_keys` 以及仅写到页码的旧链接（对照源卡 `before_text.known` 中 `cited=True` 条目）；
  - 未显式列出的源卡已确认条目自动加入 `auto_included_keys`：源卡剩余正文不再引用的随段落 `move`，仍引用的改为 `copy` 两卡共用，确保两卡都不出现 `gone`；
  - 已是 `gone` 的条目或无映射行的旧页码链接，把源卡 `sources.items` 对应记录带入目标卡 `sources.items`；
  - 审批卡明确列出自动随行条目。对显式 `mode="move"` 但源卡剩余正文仍引用的条目，允许移动并在审批卡 `warnings` 逐条提示改用 `mode="copy"` 或连相关段落一起迁出。
- **批量干跑规则与虚拟材料清单 `v_card_items`**：
  - `_dry_run_batch` 维护 `v_card_items`（`transfer_materials` 更新迁入/迁出，`merge_cards` 合并源卡材料到目标卡），供同单后续操作校验出处；
  - 支持搬运至本单新建 `temp_id` 卡；
  - 纯材料搬运不占 `body_op_by_card`；带 `move_blocks` 的 `transfer_materials` 对源/目标双卡均以 `"write"` 登记 `_register_body_op`。
- 执行与回执：
  - 提交后调用 `runs.sync_runs_on_transfer`（失败仅进 `warnings`）；
  - 源卡移走条目的会话编号永久作废，目标卡新迁入条目追加新编号（目标卡原编号不变），输出 `item_number_map`；
  - 含 `move_blocks` 时对两卡做整篇正文核对后更新 `from_rev` / `to_rev` 与已读状态，刷新快照（纯材料搬运仅 `meta_only`）；
  - 返回 `transferred_count`、`copied_count`、`deduplicated_count`、`auto_included_keys`、`item_number_map`、`from_total_materials`、`to_total_materials`（含 `move_blocks` 额外返回 `from_rev`、`to_rev`、`moved_blocks_count`、`from_total_blocks`、`to_total_blocks`、`to_locked_blocks`），经 `_fit_write_receipt` 严守 `SAFE_TOOL_JSON_CHARS`。

#### B3. `kg_merge_cards` 预览/回执增强 & `place_card` 重复挂载预警（问题 6 & 8）
- `_dry_run_batch` 处理 `merge_cards`：调用 `store.plan_merge_dedup` 预检文本合并方式、待迁素材数、待合并别名及会被自动去重的 `deduped_parent_branches` / `deduped_child_items`，全部写入审批卡 `summary` 与 `warnings`；同步更新 `v_card_items`；记录源卡合并前会话编号供提交后计算目标卡 `item_number_map` 与 `target_total_materials`（目标卡原有编号不变）。
- `_dry_run_batch` 处理 `place_card`：若目标卡已位于同一 `owner_id` 的另一分支且未传 `from_branch_id`，在审批卡 `warnings` 预警，并在执行回执附带 `duplicate_parent_placements`。

#### B4. 统一回执预算扩展：[agent_tools.py](../../backend/modules/knowledge/agent_tools.py)
- 扩展 `_fit_write_receipt` 支持对 `kg_split_card`（`children[*].item_number_map` / `locked_blocks`）、`kg_transfer_materials`（`item_number_map` / `auto_included_keys` / `to_locked_blocks`）与 `merge_cards`（`deduped_parent_branches` / `deduped_child_items` / `merged_aliases` / `item_number_map`）执行二分裁剪并保留真实总数与 `*_truncated` 标志。

#### B5. 手动合并路由与前端提示（问题 8）
- [router.py](../../backend/modules/knowledge/router.py) `merge_card`：返回 `{**get_graph(), "merge_summary": summary}`（原字段保持不变）。
- [knowledge.ts](../../frontend/src/api/knowledge.ts)：补充可选 `KnowledgeMergeSummary` 类型与 `mergeKnowledgeCard` 返回值类型。
- [CardDialogs.tsx](../../frontend/src/modules/knowledge/CardDialogs.tsx) `MergeDialog`、[KnowledgePage.tsx](../../frontend/src/modules/knowledge/KnowledgePage.tsx) 与 [i18n/locales/knowledge.ts](../../frontend/src/i18n/locales/knowledge.ts)：仅当 `deduped_parent_branches` 或 `deduped_child_items` 非空时，经现有 `setMsg` 展示一条简洁中英双语提示列出去掉的重复位置；无去重时静默。

---

### Wave C：测试适配、新增验证矩阵与文档收口

#### C1. 既有测试适配
- [test_knowledge_agent_tools.py](../../tests/test_knowledge_agent_tools.py)：工具数量断言 `16 → 17`；旧 `kg_split_card` 用例补先 `kg_read_card`。
- [knowledge-agent-dock.test.mjs](../../frontend/ui-tests/knowledge-agent-dock.test.mjs)：`expectedKgTools` 补充 `kg_transfer_materials`（17 个工具）。

#### C2. 新增测试矩阵
- [test_knowledge_mappings_store.py](../../tests/test_knowledge_mappings_store.py)：`distribute_mappings_conn` 独享原地更新、父子共享、多子共享删源行、跳过非 `confirmed` 行、冲突优先级合并。
- [test_knowledge_split_and_assets.py](../../tests/test_knowledge_split_and_assets.py)：`split_apply` 的 `blocks` / `parent_blocks` 逐字节无损（表格/公式/引用）、手写锁保留、父子/多子共享映射、增强回执、`_sync_runs_on_split` 映射记录编号 ≠ 卡内编号只改对应条目且保留共享归属。
- [test_knowledge_agent_tools.py](../../tests/test_knowledge_agent_tools.py)：
  - 17 工具与 `kg_transfer_materials` 策略锁（`min_policy="ask"`）；
  - `kg_split_card` 全矩阵（`blocks` / `parent_blocks` / `rev` / 拒空 / 拒双传 / `UNREAD_CARD_SPLIT` 双层已读 / `branch_title` 冲突 / 缺失锁块点名 / `item_number_map` / 回执预算 `<= 11_200`）；
  - `kg_transfer_materials` 全矩阵（`mode="move"` 剩余引用预警 / `mode="copy"` / `move_blocks` + `insert_after` 保锁 / `UNREAD_CARD_TRANSFER` / 自动随行与两卡共用 / `gone` 与旧页码链接 `sources.items` 保全 / `from_rev` 与 `to_rev` 过期 / 回执预算 / 整篇正文后校验）；
  - `kg_merge_cards` 去重预览与执行一致及回执、`place_card` 重复挂载预警。
- [test_knowledge_batch_changes.py](../../tests/test_knowledge_batch_changes.py)：
  - 批量 `transfer_materials`（含 `move_blocks` 中途失败原子回滚、纯搬运 + 写正文组合、搬到本单 `temp_id` 新卡、虚拟材料校验、搬运后 `kg_runs` 同步、`move_blocks` 与同单写/合并互斥）；
  - `merge_cards` 去重全场景（源 `child` / 目标 `related` 保留 `child`、共同下级卡只留一处且删变空源分支、不动合并前已有重复、连续合并 + 去重）。
- [knowledge-agent-dock.test.mjs](../../frontend/ui-tests/knowledge-agent-dock.test.mjs) & [knowledge-map.test.mjs](../../frontend/ui-tests/knowledge-map.test.mjs)：17 工具断言 + 手动合并遇去重展示提示（无去重不弹）。

#### C3. 自动化验证命令（工作目录：`HeronLab/`）
```bash
# 1. 知识图谱与核心契约针对性测试
.venv/bin/pytest \
  tests/test_knowledge_agent_tools.py \
  tests/test_knowledge_split_and_assets.py \
  tests/test_knowledge_batch_changes.py \
  tests/test_knowledge_cross_ws_guardrails.py \
  tests/test_knowledge_mappings_store.py \
  tests/test_agent_tool_policy.py \
  tests/test_claude_code_mcp.py \
  tests/test_data_contract_invariants.py \
  tests/test_module_contract.py -q

# 2. 后端全量测试（匹配 .github/workflows/ci.yml）
.venv/bin/pytest -n auto

# 3. 前端构建与无头浏览器 UI 测试
cd frontend && npm run build && npm run test:ui
```

#### C4. 文档同步清单（PR 2 代码实施收口时执行）
- [DATA_SCHEMA.md](../DATA_SCHEMA.md)：在 `kg_card_versions.kind` 加入 `transfer`（保持 ≤ 120 行）。
- [modules/knowledge/README.md](../modules/knowledge/README.md)：同步 17 个工具与拆分/搬运/合并入口（保持 ≤ 100 行）。
- [project_architecture.md](../project_architecture.md)：在 `mapping_store.py` 补上 `distribute_mappings_conn`（保持 ≤ 220 行）。
- [changelog/UNRELEASED.md](../changelog/UNRELEASED.md)：按 [MAINTENANCE.md](../MAINTENANCE.md) 追加 PR 2 变更条目。
- [BOARD.md](../../../BOARD.md)：清理已合入占坑项，补充 PR 1 / PR 2 打包验收清单。
- 人工核验提醒：按 `AGENTS.md` 硬约束 #3 与 [RELEASE.md](../RELEASE.md) 第 4 节，代码 PR 交付人工核验前须在 Windows 本机或经 `.github/workflows/release-windows.yml` 完成桌面端打包。

---

## 3. 审查确认点与默认决策

| # | 设计确认项 | 默认决策 |
| --- | --- | --- |
| 1 | `distribute_mappings_conn` 处理哪些映射状态 | 默认仅操作 `statuses=("confirmed",)`，跳过 `rejected` / `suggested` / `stale` 行 |
| 2 | `move_blocks` 迁入目标卡时的段落顺序 | 严格按 `move_blocks` 传入顺序插入目标卡，保留用户/AI 指定的编排顺序 |
| 3 | `kg_split_card` 纯 `body` 模式是否强制 `rev` | 传 `blocks` / `parent_blocks` 时强制 `rev`；纯 `body` 模式若显式传了 `rev` 则校验，未传时保持向后兼容（仍强制 `UNREAD_CARD_SPLIT` 本轮读全） |
| 4 | `STALE_ITEM_NUMBERS` 是否提及 `item_keys` | `kg_write_card_body`（含 `drop_citations`）仍**严禁**提及 `item_keys`；`kg_split_card` 与 `kg_transfer_materials` 支持 `item_keys`，报错可提示重新读取或改用 `item_keys` |
| 5 | 手动合并无去重时的界面提示 | 保持静默，仅当 `deduped_parent_branches` 或 `deduped_child_items` 非空时经 `setMsg` 展示简短提示，维持界面简洁 |
