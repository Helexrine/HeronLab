# M6 Batch 4b-2 加固方案：知识图谱 Agent 读预算、无损拆分与素材迁移

> **前置状态**：`master`（`c76edc3`，PR #88 M6 Batch 4b-2 已合入）。  
> **触发背景**：在真实长卡片（「氨」，101 条已映射素材、含 Table 11.2 等复杂 Markdown 表格及 3 个手写加锁哈伯法段落）上使用 DeepSeek 执行知识图谱拆分与整理时，暴露了 9 个相互关联的工具层缺陷。  
> **硬性边界**：**零 SQLite Schema 变更**，100% 遵循 [DATA_SCHEMA.md](../DATA_SCHEMA.md)、[ADR-011](../decisions/ADR-011-knowledge-cards.md)、[ADR-014](../decisions/ADR-014-materials-and-mapping-review.md)、[ADR-016](../decisions/ADR-016-updating-card-texts.md)、[ADR-017](../decisions/ADR-017-locked-block-approval-override.md) 与 [modules/knowledge/README.md](../modules/knowledge/README.md) 边界（`knowledge_mappings` 读写一律收口在 `backend/core/mapping_store.py`；`kg_*` 表读写收口在 `store.py` / `workspaces.py` / `runs.py`）。相关总设计见 [M6-batch4b-plan.md](M6-batch4b-plan.md)。

---

## 1. 9 项反馈与代码级根因对照表

| # | 反馈问题 | 真实表现与影响 | 代码级根因 |
| --- | --- | --- | --- |
| **1** | `kg_split_card` 描述与实际行为不符（最严重） | 描述称「迁移素材映射并保留手写块锁」，实际拆出 7 张空正文子卡；原父卡正文被 `parent_summary` 覆盖仅留版本历史；3 个手写块丢锁；引用号重排无映射返回；`items` 编号口径不明导致误判跨抽取集 ID 跳跃。 | [agent_tools.py](../../backend/modules/knowledge/agent_tools.py) `prepare_tool_call`（约 L2237）仅读 `child.get("body")`、忽略 `body_md` 且不拦截空正文；不支持按父卡 `[B#]` 块号迁移，迫使模型把全文/表格/手写块重新默写进 JSON，极易触发输出截断与 [split.py](../../backend/modules/knowledge/split.py) `_kept_hand_blocks`（L256–L263）字符串匹配失败丢锁；无 `UNREAD_CARD_SPLIT` 拦截；`split_apply`（L480–L488）按 `source_ids` 调 `transfer_mappings_conn`，未按 `(source_workspace_id, source_id)` 隔离跨书同 ID 且不支持多目标共享；回执只含 `{id, title}`，Schema 未明示 `items` 为父卡 1-indexed 相对序号。 |
| **2** | 版本历史不可读 | `kg_list_card_versions` 只给约 200 字预览，无任何工具能读某历史版本的完整正文与锁标记；拆分丢文本时只能凭上下文记忆恢复。 | [agent_tools.py](../../backend/modules/knowledge/agent_tools.py) `_exec_list_card_versions`（L2619–L2637）受 `VERSION_PREVIEW_CHARS = 200`（L38）限制，且工具集中无版本全文读取入口。 |
| **3** | `kg_get_card_materials` 无分页，输出被硬截断 | 「氨」101 条只看到前 ~35 条、Liquid ammonia 104 条只看到前 ~32 条，尾部 `counts` 丢失，无法核对合并后追加条目编号。 | [agent_tools.py](../../backend/modules/knowledge/agent_tools.py) `_exec_get_card_materials`（L2576–L2616）一次性返回全部条目的完整 `text`，超过 30 余条即突破 [agent_harness.py](../../backend/core/agent_harness.py) / [agent_tools.py](../../backend/core/agent_tools.py) `MAX_TOOL_OUTPUT_CHARS = 12_000` 并被截断。 |
| **4** | `kg_read_card` 软预算与传输层脱节 | 返回 `truncated: false, next_from_block: null`，但 payload 中途被硬截（正好截断 Table 11.2），引发误判“已读全”与重建表格。 | [agent_tools.py](../../backend/modules/knowledge/agent_tools.py) `_exec_read_card`（L2507–L2573）仅约束 `formatted_parts <= 10_000`，却在同一 JSON 内**重复输出 `"blocks"` 与 `"formatted_text"` 两份全文**外加全量 `material_numbers`（体积翻倍 > 20k 字符），超过传输层 `12_000` 后被静默切断。 |
| **5** | `kg_write_card_body` 回执过于简略 | 仅回 `{ok, card_id, workspace_mutated}`，无法当场校验 `[#n]` 是否解析成功、总块数及锁状态，只能事后补调 `kg_read_card`。 | [agent_tools.py](../../backend/modules/knowledge/agent_tools.py) `execute_tool`（L2750–L2766）丢弃了干跑阶段已计算的引用解析与块统计，未读取落库后最新真值回传。 |
| **6** | `kg_merge_cards` 回执简略且缺「跨卡迁移素材」算子 | 不可逆合并仅回 `{op, source_id, target_id}`；无已有卡片间搬运素材映射的操作，模型被迫绕路「先拆中转卡再合并并删除」。 | [store.py](../../backend/modules/knowledge/store.py) `apply_batch_changes`（L1226）仅返精简字段；全工具集与 `kg_apply_changes` 的 `op` 列表均无 `transfer_materials`。 |
| **7** | `has_body` 粗粒度且多轮对话易过时 | 首轮 `kg_get_card_neighborhood` 显示 Liquid ammonia `has_body: false`，实际已有 57 块正文，误导后续决策。 | SQLite `TRIM(body_md) <> ''`（[store.py](../../backend/modules/knowledge/store.py) L222/L291/L485、[branch_review.py](../../backend/modules/knowledge/branch_review.py) L46）不裁剪 `\t\n\r`；邻域与搜索只给布尔 `has_body`，缺少 `block_count` / `material_count` / `updated_at`；多轮对话间无外部变更提示。 |
| **8** | 结构副作用无提示 | `merge_cards` 后 Liquid ammonia 同时留在旧「下级」与新「Sections」分支（同父重复挂载），零警告。 | [store.py](../../backend/modules/knowledge/store.py) `merge_cards_conn`（L817–L820）执行 `UPDATE OR IGNORE kg_branch_items SET card_id = target_id`，仅防同分支主键冲突，不防同父多分支重复挂载；`place_card` 不传 `from_branch_id` 同样静默双挂。 |
| **9** | 外部变更不可感知且错误非结构化 | 已删卡片返回纯文本 `卡片不存在：...` 而非结构化 JSON；多轮对话期间外部删改卡片无任何感知。 | [agent_tools.py](../../backend/modules/knowledge/agent_tools.py) `prepare_tool_call`（L1873–L1880 等处）返回纯文本 `ToolCallPlan(action="error", error=...)`，导致 [agent_harness.py](../../backend/core/agent_harness.py)（L744–L752）直接透传纯文本，使 `_exec_*` 中原有的 JSON `NOT_FOUND` 永远不可达。 |

---

## 2. 已拍板的核心决策汇总

| 维度 | 最终决策 |
| --- | --- |
| **补锁能力（`lock_blocks`）** | **不加**。不新增任何补锁或解锁参数；专注在 `kg_split_card` 与 `kg_transfer_materials` 源头按 `[B#]` 块号无损保留既有手写锁。 |
| **工具清单（16 → 17）** | 历史版本读取**复用 `kg_read_card(version_id=...)`**（不另增读工具）；新增顶层写工具 **`kg_transfer_materials`**（`min_policy="ask"`），并同步在 `kg_apply_changes` 增加 `transfer_materials` op。 |
| **`kg_split_card` 边界** | 子卡在 `blocks`（推荐，按母卡 `[B#]` 无损迁移）与非空 `body`（兼容别名 `body_md`）间**严格二选一**（禁空正文、禁双传防重复）；父卡支持 `parent_summary` 和/或 `parent_blocks`；强制 `UNREAD_CARD_SPLIT`；遗漏父卡手写锁块按 [ADR-017](../decisions/ADR-017-locked-block-approval-override.md) 走 `locked_override` 强审并点名缺失 `[B#]`；`items` 明确为父卡 1-indexed `[#1..N]` 并支持稳定 `item_keys`（`<workspace_id>/<item_id>`）。 |
| **`kg_transfer_materials` 边界** | 支持 `mode: "move" \| "copy"` 及可选 `move_blocks: int[]` 与 `insert_after: int`（默认追加目标卡末尾，`0` 表示顶部）；传 `move_blocks` 时源卡须已读全（`UNREAD_CARD_TRANSFER`），目标卡仅追加时不强制读全；`mode="move"` 若源卡剩余正文仍引用被迁条目则**允许移动，并在审批卡 `warnings` 明确列出提醒**（建议改用 `mode="copy"` 或把对应段落加入 `move_blocks`）；迁出锁定块触发 `locked_override` 且迁入目标卡后保持锁定。 |
| **`kg_merge_cards` 与重复挂载** | 合并保持**不可撤销**，补齐详尽审批预览与执行回执；同父多分支默认**自动去重**（优先保留目标卡原所在分支，移除源卡带来的同父重复挂载并在审批卡与回执中说明）；`place_card` 未传 `from_branch_id` 导致同父多分支时在审批卡预警并附 `duplicate_parent_placements`。 |
| **读取硬预算与材料分页** | `kg_read_card` 删除重复 `formatted_text`，以 `SAFE_TOOL_JSON_CHARS = MAX_TOOL_OUTPUT_CHARS - 800 = 11_200` 为真实序列化 JSON 硬上限，支持超大单块 `char_offset` 续读；`kg_get_card_materials` 默认 `mode="full"` 分页不截断，另提供 `mode="compact"` 摘要模式与 `state` 过滤，`counts` 与分页元数据前置且总长严格 `≤ 11_200`。 |
| **统一错误与外部变更感知** | 全部预检与执行错误统一返回标准 JSON `{ok: false, error, message, ...}`；邻域与搜索补 `block_count / material_count / updated_at`；内存有界 `_SESSION_TRACKED_CARDS`（最多 200 会话 × 64 卡）在每轮瞬态 `[Focus]` 附带极简 `外部变更` 提示（严守 300 字符硬上限且绝不截断卡片 ID）。 |
| **交付拆分** | 本计划 MD 文档先随独立文档 PR 提交；代码修复拆为 **2 个边界清晰的 PR（PR 1 → PR 2，栈深 ≤ 2）** 一次性落地。 |

---

## 3. 总体架构与 2-PR 拆分图

```mermaid
flowchart LR
    M["master (c76edc3)"] --> PRDOC["文档 PR: docs/m6-batch4b-2-hardening-plan"]
    M --> PR1["PR 1: fix/kg-agent-read-budget-and-observability"]
    PR1 --> PR2["PR 2: feat/kg-split-blocks-and-transfer-materials"]

    subgraph P1["PR 1 范围（问题 2, 3, 4, 5, 7, 9）"]
        A1["store / branch_review: 空白裁剪修正 + get_version"]
        A2["kg_read_card: 去重 formatted_text + 硬 JSON 预算 + version_id"]
        A3["kg_get_card_materials: 分页 + compact + state 过滤 + 硬预算"]
        A4["kg_write_card_body: 引用/块数/锁详尽回执"]
        A5["统一 JSON 错误 + 邻域/搜索统计 + 会话 [外部变更] Focus"]
    end

    subgraph P2["PR 2 范围（问题 1, 6, 8）"]
        B1["mapping_store.distribute_mappings_conn 按 (ws, id) 共享分发"]
        B2["split.py + kg_split_card: 无损 blocks/parent_blocks 迁移与新旧号回执"]
        B3["新增 kg_transfer_materials 工具 & 批量 op（含可选 move_blocks）"]
        B4["merge_cards 同父自动去重 + 预览/回执 + place_card 重复警告"]
    end

    PR1 --- P1
    PR2 --- P2
```

---

## 4. PR 1 代码级实施设计（`fix/kg-agent-read-budget-and-observability`）

覆盖问题 **2、3、4、5、7、9**。

### 4.1 空白正文修补与单版本只读查询
- **`backend/modules/knowledge/store.py`**：
  - 将 `get_graph`（L222）、`list_bodies`（L291）、`describe_for_review`（L485）中的 `TRIM(body_md) <> ''` 替换为 `TRIM(body_md, char(9, 10, 13, 32)) <> ''`，确保纯换行/制表符正文不误判为有正文。
  - 新增只读方法 `get_version(db: HeronDB, card_id: str, version_id: str) -> dict[str, Any] | None`，按 `(id, card_id)` 查询 `kg_card_versions` 并经 `_version(row)` 返回（含 `body`、`kind`、`created_at`、`sources`），严格维持 `kg_*` 表只在 `store.py` 访问的模块边界。
- **`backend/modules/knowledge/branch_review.py`**：
  - 将 L46 的 `TRIM(body_md) <> ''` 同步替换为 `TRIM(body_md, char(9, 10, 13, 32)) <> ''`。

### 4.2 `backend/modules/knowledge/agent_tools.py`

#### (a) 统一结构化 JSON 错误（问题 9）
- 新增 `_error_plan(code: str, message: str, **extra: Any) -> ToolCallPlan`，其 `error` 字段固定为序列化 JSON：`{"ok": false, "error": code, "message": message, ...}`。
- 将 `prepare_tool_call` 与 `_dry_run_batch` 内所有纯文本 `ToolCallPlan(action="error", error=...)` 全部替换为 `_error_plan(...)`。
- 统一错误码清单：
  - `NOT_FOUND`（附 `entity_type`、`entity_id`、`hint`，缺失卡片时提示可能已被删除或合并）
  - `VALIDATION_ERROR`
  - `NAME_CONFLICT`
  - `CYCLE_DETECTED`
  - `CROSS_WORKSPACE_DISABLED`
  - `UNREAD_CARD_OVERWRITE`（附 `card_id`、`missing_blocks`、`next_from_block`）
  - `CITATION_ERROR`

#### (b) `kg_read_card` 硬 JSON 预算与历史版本读取（问题 2 & 4）
- 从 `backend.core.agent_tools` 引入 `MAX_TOOL_OUTPUT_CHARS`（`12_000`），定义 `SAFE_TOOL_JSON_CHARS = MAX_TOOL_OUTPUT_CHARS - 800`（`11_200`）。
- Schema 新增可选参数：
  - `version_id: string`（读取历史版本全文与锁标记，不写当前正文已读集合）
  - `char_offset: integer`（仅当超大单块触发 `block_truncated: true` 时按字符偏移续读）
- **删除重复字段 `"formatted_text"`**，仅保留结构化 `"blocks": [{"n", "locked", "markdown"}]`；响应 JSON 中的 `"material_numbers"` 仅输出本页实际引用的 `[#n]`（`ctx.turn_state["_kg_card_material_numbers"][card_id]` 始终缓存全量映射）。
- **按真实序列化长度分页**：逐块组装响应对象并校验 `len(_dump(payload)) <= SAFE_TOOL_JSON_CHARS` 与软预算 `max_chars`，任一超限即停止装填并置 `truncated: true, next_from_block: n`；仅将真正返回且完整的块写入 `_kg_read_blocks[card_id]`。
- **超大单块防御**：若本页第一块独自超过 `SAFE_TOOL_JSON_CHARS`，在合法 JSON 内按 `char_offset` 截断该块并返回 `block_truncated: true`、`char_offset`、`next_char_offset`、`total_block_chars`（未读至块尾前不记入完整已读集合），彻底杜绝传输层切坏 JSON。
- **历史版本模式（`version_id`）**：调用 `knowledge_store.get_version(ctx.db, card_id, version_id)`，依据 `sources.marked` / `sources.hand` 构造 `CardText` 后调用 `updates.split` 还原块列表与每块 `locked` 布尔值；复用同一套跨区读护栏与硬 JSON 预算；不污染当前正文的 `_kg_read_blocks`。
- **`kg_list_card_versions` 增强**：每版补充 `block_count`、`locked_block_count`、`char_count`，对总 JSON 长度施以 `SAFE_TOOL_JSON_CHARS` 保护（支持截断标记与可选起始偏移），并在工具描述中明确提示传 `version_id` 给 `kg_read_card` 可读完整内容。

#### (c) `kg_get_card_materials` 分页与 `compact` 摘要模式（问题 3）
- Schema 新增可选参数：
  - `from_item: integer`（1-indexed，默认 `1`）
  - `limit: integer`（可选条数上限）
  - `max_chars: integer`（可选软字符预算）
  - `mode: "full" | "compact"`（默认 `"full"`；`"compact"` 每条仅返 `n, key, short, page, kind, state, cited, preview` 首行或 ≤ 100 字符，便于一次扫完 100+ 条大卡目录）
  - `state: "all" | "written" | "changed" | "new" | "unused" | "gone"`（默认 `"all"`）
- **元数据前置**：`counts`、`total_items`、`matched_items`、`from_item`、`to_item`、`truncated`、`next_from_item` 置于 JSON 顶部字段。
- **硬长度封顶**：逐条按真实 `len(_dump(payload)) <= SAFE_TOOL_JSON_CHARS` 装填；单条 `text` 过长时在合法 JSON 内截断并标 `text_truncated: true`；`ctx.turn_state["_kg_card_material_numbers"][card_id]` 始终缓存完整 `1..N` 映射。
- `prepare_tool_call` 中跨区读取字符估算同步考虑 `from_item`、`limit`、`max_chars` 与 `mode`。

#### (d) `kg_write_card_body` 详尽回执（问题 5）
- `_prepare_body_write` 记录本次解析生效的 `resolved_citations`（`[{"n", "key", "label", "page"}]`，返回数组上限 50 条并附 `resolved_citation_count`）与 `dropped_citations`。
- `kg_write_card_body` 与 `kg_apply_changes` 中的 `write_card_body` 落库后重新读取最新 `mat.text(card_id)` 真值并返回：
  ```json
  {
    "ok": true,
    "card_id": "kg-...",
    "total_blocks": 12,
    "locked_blocks": [1, 2, 3],
    "locked_override_applied": false,
    "resolved_citations": [{"n": 1, "key": "ws/it-1", "label": "G p. 513", "page": 513}],
    "resolved_citation_count": 1,
    "dropped_citations": [],
    "version_saved": true,
    "workspace_mutated": true
  }
  ```

#### (e) 新鲜卡片统计摘要与会话级外部变更追踪（问题 7 & 9）
- 新增 `_card_summary_stats(db, card_ids)`：批量查询 `kg_cards(id, body_md, updated_at)` 与 `knowledge_mappings` 聚合计数，为 `kg_get_card_neighborhood`（当前卡 + 各分支子卡 + `parents` + `incoming_related`）与 `kg_search_cards` 统一补充实时 `has_body`、`block_count`、`material_count`、`updated_at`。
- 新增内存有界追踪缓存 `_SESSION_TRACKED_CARDS: OrderedDict[str, dict[str, dict[str, str]]]`（最多 200 会话、单会话最多 64 卡），记录本会话访问/操作卡片的 `(title, updated_at, body_sha)`，并提供 `clear_session_tracking(session_id)` 辅助清理：
  - 每次 Agent 读卡及每次成功写卡后刷新对应卡片快照，防止将 Agent 自身写入误报为外部变更。
  - 在 `format_ui_context` 中对比当前会话已追踪卡片与数据库最新状态；若存在外部删除或 `updated_at` / `body_sha` 变化，在 `[Focus]` 尾部追加紧凑段 `外部变更:已删<id>(<title>),已改<id>(<title>)`（严格 ≤ 300 字符且绝不截断卡片 ID），随后更新/清理记录，确保每条外部变动仅提示一次。

### 4.3 PR 1 测试与文档同步
- **`tests/test_knowledge_agent_tools.py`**：覆盖读硬预算/去重 `formatted_text`/超大单块 `char_offset`、`version_id` 历史读与 `locked` 还原、`kg_get_card_materials` 105 条分页与 `compact`/`state` 过滤、`kg_write_card_body` 详尽回执、全工具结构化 JSON 错误、`block_count / material_count / updated_at` 实时性、会话 `[外部变更]` 提示及自写不误报。
- **`tests/test_knowledge_cross_ws_guardrails.py`**：覆盖 `kg_read_card(version_id=...)` 与 `kg_get_card_materials(mode=...)` 跨区护栏。
- **文档**：同步更新 `agents_documents/modules/knowledge/README.md` 与 `agents_documents/changelog/UNRELEASED.md`。

---

## 5. PR 2 代码级实施设计（`feat/kg-split-blocks-and-transfer-materials`）

基于 PR 1，覆盖问题 **1、6、8**。

### 5.1 精准共享映射分发：`backend/core/mapping_store.py`
- 新增 `distribute_mappings_conn(conn, target_type, from_target_id, *, keep_keys_on_source, assignments, to_target_scope_id=None) -> dict[str, int]`：
  - 按 `(source_workspace_id, source_id)` 精确匹配源卡上的映射行（消除跨书同 `source_id` 串行风险）。
  - **独享条目**（不在 `keep_keys_on_source` 中且仅分配给单个目标）原地 `UPDATE target_id`，保留原行 ID 与创建时间。
  - **共享条目**（留在源卡或同时分配给多个目标）使用新 `km-*` ID 复制 `confirmed` 行，目标卡已存在同条目时复用既有优先级合并去重规则。
  - 返回 `{"migrated": int, "copied": int, "deduplicated": int, "total": int}`。

### 5.2 无损块级拆分：`backend/modules/knowledge/split.py`
- 新增共享辅助函数 `resolve_block_numbers(before_blocks: list[updates.Block], raw_blocks: Any, *, label: str) -> tuple[list[int], str, list[str], set[str]]`：校验 1-indexed 非空整数块号、拒绝重复与越界；原样提取 `blk.markdown.strip()`（已含权威 `#src/...` 链接）；按 `blk.locked` 布尔值确定性收集 `hand_blocks` 与 `cited_keys`。
- 升级 `split_apply`：
  - 支持可选 `parent_blocks: list[int]`（与 `parent_summary` 可单独或组合使用，组合时 `parent_summary` 在前）与各子卡 `blocks: list[int]`（与 `body`/`body_md` 严格二选一；传 `blocks` 时跳过 `citations.render` 保持表格/公式/引用逐字节无损，并确定性写入 `sources.hand`）。
  - 自动将各子卡/父卡迁移块或正文中已引用的父卡映射条目并入其分配集合，并改用 `mapping_store.distribute_mappings_conn` 单事务完成精准分发与共享。
  - 提交后计算父卡及各子卡的 `block_count`、`locked_blocks`、`material_count` 与 `item_number_map`（`[{"old_n", "new_n", "key"}]`），作为增强回执返回（完全向后兼容 `SplitCardDialog.tsx`）。

### 5.3 合并去重与批量迁移事务：`backend/modules/knowledge/store.py`
- 升级 `merge_cards_conn`（L808–L864）：
  - **同父多分支自动去重**：在 `UPDATE OR IGNORE kg_branch_items` 前扫描 `source_id` 所在分支的父卡 `owner_id`；若该父卡下已有分支挂载了 `target_id`，则删除 `source_id` 在该父卡的冗余挂载并记入 `deduped_parent_branches`（优先保留目标卡原所在分支）。
  - 返回结构化合并摘要 dict：`text_action`（`concatenated` / `kept_target` / `kept_source` / `both_empty`）、`merged_aliases`、`transferred_branches`、`deduped_parent_branches`、`migrated_mappings`、`preserved_versions_count`（外层 `merge_cards` 保持返回 `None` 不破既有签名）。
- 升级 `apply_batch_changes`（L1055–L1250）：
  - `merge_cards` op 将上述合并摘要并入 `results` 条目。
  - 新增 `transfer_materials` op：在同一 `BEGIN IMMEDIATE` 事务中调用 `mapping_store.distribute_mappings_conn` 执行 `move` / `copy`，并在携带正文更新（`move_blocks`）时经 `write_text_conn(..., kind="transfer")` 同时落库源/目标卡正文与历史版本留底。

### 5.4 工具层升级：`backend/modules/knowledge/agent_tools.py` & `manifest.py`

#### (a) `kg_split_card` 升级（问题 1）
- 更新 Schema 与说明：明确推荐用 `children[].blocks`（及可选 `parent_blocks`）按母卡 `[B#]` 无损迁移正文、表格、引用与手写锁；明确 `items` 为父卡 1-indexed 相对序号 `[#1..N]`，同时支持 `item_keys`（`<workspace_id>/<item_id>`）。
- 干跑前置校验：
  - 强制 `UNREAD_CARD_SPLIT`（母卡有未读段落时返回结构化错误并给出 `next_from_block`）。
  - 子卡兼容 `body` / `body_md`，严格要求 `blocks` 与非空 `body` 二选一，禁止空子卡或两者同传；父卡原本非空时须至少提供 `parent_summary` 或 `parent_blocks`。
  - 干跑预检 `branch_title` 不能与父卡现有 `related` 分支同名冲突；校验显式 `#src/...` 引用不能伪造条目。
  - 精确比对母卡所有锁定块号：若有未保留在父卡或任意子卡中的锁定块，抬升 `risk_level="locked_override"` 并在 `warnings` 点名块号（如 `B1, B2, B3`）。
  - `blocks` 模式若有块被重复分配给多张卡，或有非锁定块未被分配，在审批卡 `warnings` 给出提示。
- 更新 [manifest.py](../../backend/modules/knowledge/manifest.py)（L149–L154）预设目标 `kg-split-long-card` 的提示词，引导分页读完母卡后优先采用 `children[].blocks`。

#### (b) 新增第 17 个工具 `kg_transfer_materials` + `kg_apply_changes` 的 `transfer_materials` op（问题 6）
- 注册 `AgentToolSpec(name="kg_transfer_materials", access="write", default_policy="ask", min_policy="ask", ...)` 及对应 OpenAI Tool Schema。
- 参数：`from_card_id`、`to_card_id`、`items`（源卡 `[#n]`）或 `item_keys`、`mode: "move" | "copy"`（默认 `"move"`）、可选 `move_blocks: int[]`（源卡 `[B#]` 块号）、可选 `insert_after: int`（目标卡 `[B#]` 后插入，`0` 表示顶部，省略则追加到末尾）。
- 干跑校验与护栏：
  - 跨区写入护栏覆盖 `{from_ws, to_ws}`；双方卡片及条目全部纳入 `basis` 防 `PLAN_STALE`。
  - 传 `move_blocks` 时强制 `from_card_id` 已读全（`UNREAD_CARD_TRANSFER`）；校验 `insert_after` 在 `0..len(to_blocks)` 范围内（仅追加时不强制读全目标卡）；迁出块含锁定块时抬升 `locked_override`，迁入目标卡后确定性保留锁定状态；审批卡同时展示源卡与目标卡 `diffs`。
  - `mode="move"` 时检测源卡剩余正文是否仍引用被移走条目：**允许移动**，但在审批卡 `warnings` 逐条列出并提示可改用 `mode="copy"` 或将相关段落加入 `move_blocks`。
- 执行回执：返回 `transferred_count`、`copied_count`、`deduplicated_count`、`item_number_map`（`old_n -> new_n`, `key`）、`from_total_materials`、`to_total_materials`；若含 `move_blocks`，额外返回 `moved_blocks_count`、`from_total_blocks`、`to_total_blocks`、`to_locked_blocks`。

#### (c) `kg_merge_cards` 预览/回执增强 & `place_card` 重复挂载检测（问题 6 & 8）
- `_dry_run_batch` 处理 `merge_cards`：预检文本合并方式、待迁素材数、待合并别名及会被自动去重的 `deduped_parent_branches`，全部写入审批卡 `summary` 与 `warnings`；记录源卡合并前 `old_num_by_key`，供提交后计算目标卡 `item_number_map` 与 `target_total_materials`。
- `_dry_run_batch` 处理 `place_card`：若目标卡已位于同一 `owner_id` 的另一分支且未传 `from_branch_id`，在审批卡 `warnings` 明确预警，并在执行回执附带 `duplicate_parent_placements`。

### 5.5 PR 2 测试与文档同步
- **`tests/test_knowledge_agent_tools.py`**：工具数量断言 `16 → 17`；`kg_transfer_materials` 策略锁与完整流程测试（含 `mode="move"` 剩余引用预警、`mode="copy"`、`move_blocks` + `insert_after` 保锁、`UNREAD_CARD_TRANSFER`）；`kg_split_card` `blocks` / `parent_blocks` / 拒空 / 拒双传 / `UNREAD_CARD_SPLIT` / 共享映射 / `item_number_map` / 缺失锁块点名测试；`kg_merge_cards` 自动去重与回执测试；`place_card` 重复挂载预警测试。
- **`tests/test_knowledge_split_and_assets.py`**：新增 `split_apply` 的 `blocks` / `parent_blocks`、跨书同 `source_id`、父子/多子卡共享映射与回执断言。
- **`tests/test_knowledge_batch_changes.py`**：新增批量 `transfer_materials`（含 `move_blocks` 中途失败原子回滚）与 `merge_cards` 同父自动去重测试。
- **`frontend/ui-tests/knowledge-agent-dock.test.mjs`**：将 `expectedKgTools` 补充 `kg_transfer_materials`（17 个工具）。
- **文档**：同步更新 `agents_documents/modules/knowledge/README.md`、`agents_documents/changelog/UNRELEASED.md` 与 [BOARD.md](../../../BOARD.md)。

---

## 6. 验证计划、关键不变量与人工核验门禁

### 6.1 自动化测试命令

在 `HeronLab/` 目录下依次执行：

```bash
# 1. 知识图谱与核心契约针对性测试（PR 1 与 PR 2 各自执行）
.venv/bin/pytest \
  tests/test_knowledge_agent_tools.py \
  tests/test_knowledge_split_and_assets.py \
  tests/test_knowledge_batch_changes.py \
  tests/test_knowledge_cross_ws_guardrails.py \
  tests/test_knowledge_mappings_store.py \
  tests/test_agent_tool_policy.py \
  tests/test_data_contract_invariants.py \
  tests/test_module_contract.py -q

# 2. 后端全量测试（匹配 .github/workflows/ci.yml）
.venv/bin/pytest -n auto

# 3. 前端构建与无头浏览器 UI 测试（PR 2 更新了 knowledge-agent-dock.test.mjs）
cd frontend && npm run build && npm run test:ui
```

### 6.2 关键验证不变量
- `kg_read_card`（当前正文、历史 `version_id`、含超大单块）与 `kg_get_card_materials`（105 条长材料、`full` / `compact` 模式）在任何情况下返回值长度严格 `<= MAX_TOOL_OUTPUT_CHARS (12_000)` 且可完整 `json.loads`；`truncated == False` 时绝不含被截断内容。
- `kg_split_card(blocks=...)` 拆出 7 张子卡（含复杂表格与 3 个手写锁定块）后：零空子卡、表格逐字节原样保留、3 个手写块锁定 100% 保留、共用素材两卡均可查且无 `gone` 失效、回执包含精确 `item_number_map`。
- `kg_transfer_materials(mode="move", move_blocks=...)` 原子迁移映射与锁定块并保持锁定；中途失败整体回滚；源卡剩余正文仍引用时审批卡发出明确警告。
- `kg_merge_cards` 对同父多分支自动去重并返回完整回执；外部删改卡片后新一轮 `[Focus]` 附带 `外部变更` 提示，缺失卡片返回结构化 JSON `NOT_FOUND`。

### 6.3 人工核验与打包门禁
- 按 `AGENTS.md` 硬约束 #3 与 [RELEASE.md](../RELEASE.md) 第 4 节，涉及运行时代码改动交付人工核验前须完成桌面端安装包打包（若在 Linux DevBox 完成代码与 CI，须在 Windows 本机或通过 `.github/workflows/release-windows.yml` 出包）。
- 打包验收重点：打开「氨」等长卡使用 DeepSeek 实测分页阅读 → `kg_split_card(blocks=...)` 无损拆分 → `kg_transfer_materials` 跨卡迁素材/段落 → 模块管理 › 知识图谱 › AI 工具页确认显示 17 个内置工具（含策略锁定 `ask` 的 `kg_transfer_materials`）。
