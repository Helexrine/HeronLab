# M6 Batch 4b-2 加固方案：知识图谱 Agent 读预算、无损拆分与素材迁移

> **前置状态**：`master`（`9a280d5`，PR #88 M6 Batch 4b-2 与 PR #89 M6 Batch 4b-3 已合入；同一套图谱工具现由 API 引擎与 Claude Code 引擎共用）。  
> **触发背景**：在真实长卡片（「氨」，101 条已映射素材、含 Table 11.2 等复杂 Markdown 表格及 3 个手写加锁哈伯法段落）上使用 DeepSeek 执行知识图谱拆分与整理时，暴露了 9 个相互关联的工具层缺陷；方案审查时又对照代码并用临时数据库复现，补充了 9 项（见 1.1）。文中行号以 `c76edc3` 为准，动手时按函数名定位。  
> **硬性边界**：**零 SQLite Schema 变更**，100% 遵循 [DATA_SCHEMA.md](../DATA_SCHEMA.md)、[ADR-011](../decisions/ADR-011-knowledge-cards.md)、[ADR-014](../decisions/ADR-014-materials-and-mapping-review.md)、[ADR-016](../decisions/ADR-016-updating-card-texts.md)、[ADR-017](../decisions/ADR-017-locked-block-approval-override.md) 与 [modules/knowledge/README.md](../modules/knowledge/README.md) 边界（`knowledge_mappings` 读写一律收口在 `backend/core/mapping_store.py`；`kg_*` 表读写收口在 `store.py` / `workspaces.py` / `runs.py`）。相关总设计见 [M6-batch4b-plan.md](M6-batch4b-plan.md)。

---

## 1. 问题与代码级根因对照表

实测反馈的 9 项：

| # | 反馈问题 | 真实表现与影响 | 代码级根因 |
| --- | --- | --- | --- |
| **1** | `kg_split_card` 描述与实际行为不符（最严重） | 描述称「迁移素材映射并保留手写块锁」，实际拆出 7 张空正文子卡；原父卡正文被 `parent_summary` 覆盖仅留版本历史；3 个手写块丢锁；引用号重排无映射返回；`items` 编号口径不明导致误判跨抽取集 ID 跳跃。 | [agent_tools.py](../../backend/modules/knowledge/agent_tools.py) `prepare_tool_call`（约 L2237）仅读 `child.get("body")`、忽略 `body_md` 且不拦截空正文；不支持按父卡 `[B#]` 块号迁移，迫使模型把全文/表格/手写块重新默写进 JSON，极易触发输出截断与 [split.py](../../backend/modules/knowledge/split.py) `_kept_hand_blocks`（L256–L263）字符串匹配失败丢锁；无 `UNREAD_CARD_SPLIT` 拦截；`split_apply`（L480–L488）按 `source_ids` 调 `transfer_mappings_conn`，不支持多目标共享；回执只含 `{id, title}`，Schema 未明示 `items` 为父卡 1-indexed 相对序号。 |
| **2** | 版本历史不可读 | `kg_list_card_versions` 只给约 200 字预览，无任何工具能读某历史版本的完整正文与锁标记；拆分丢文本时只能凭上下文记忆恢复。 | [agent_tools.py](../../backend/modules/knowledge/agent_tools.py) `_exec_list_card_versions`（L2619–L2637）受 `VERSION_PREVIEW_CHARS = 200`（L38）限制，且工具集中无版本全文读取入口。 |
| **3** | `kg_get_card_materials` 无分页，输出被硬截断 | 「氨」101 条只看到前 ~35 条、Liquid ammonia 104 条只看到前 ~32 条，尾部 `counts` 丢失，无法核对合并后追加条目编号。 | [agent_tools.py](../../backend/modules/knowledge/agent_tools.py) `_exec_get_card_materials`（L2576–L2616）一次性返回全部条目的完整 `text`，超过 30 余条即突破 [agent_harness.py](../../backend/core/agent_harness.py) / [agent_tools.py](../../backend/core/agent_tools.py) `MAX_TOOL_OUTPUT_CHARS = 12_000` 并被截断。 |
| **4** | `kg_read_card` 软预算与传输层脱节 | 返回 `truncated: false, next_from_block: null`，但 payload 中途被硬截（正好截断 Table 11.2），引发误判“已读全”与重建表格。 | [agent_tools.py](../../backend/modules/knowledge/agent_tools.py) `_exec_read_card`（L2507–L2573）仅约束 `formatted_parts <= 10_000`，却在同一 JSON 内**重复输出 `"blocks"` 与 `"formatted_text"` 两份全文**外加全量 `material_numbers`（体积翻倍 > 20k 字符），超过传输层 `12_000` 后被静默切断。 |
| **5** | `kg_write_card_body` 回执过于简略 | 仅回 `{ok, card_id, workspace_mutated}`，无法当场校验 `[#n]` 是否解析成功、总块数及锁状态，只能事后补调 `kg_read_card`。 | [agent_tools.py](../../backend/modules/knowledge/agent_tools.py) `execute_tool`（L2750–L2766）丢弃了干跑阶段已计算的引用解析与块统计，未读取落库后最新真值回传。 |
| **6** | `kg_merge_cards` 回执简略且缺「跨卡迁移素材」算子 | 不可逆合并仅回 `{op, source_id, target_id}`；无已有卡片间搬运素材映射的操作，模型被迫绕路「先拆中转卡再合并并删除」。 | [store.py](../../backend/modules/knowledge/store.py) `apply_batch_changes`（L1226）仅返精简字段；全工具集与 `kg_apply_changes` 的 `op` 列表均无 `transfer_materials`。 |
| **7** | `has_body` 粗粒度且多轮对话易过时 | 首轮 `kg_get_card_neighborhood` 显示 Liquid ammonia `has_body: false`，实际已有 57 块正文，误导后续决策。 | **最可能**是模型沿用了前几轮的旧结果：邻域与搜索只给布尔 `has_body`，缺少 `block_count` / `material_count` / `updated_at`，多轮对话间也无变更提示。**尚未证实**，PR 1 开工时先查原会话的工具记录（见 4.1）。另有一个独立小缺陷：`TRIM(body_md) <> ''`（[store.py](../../backend/modules/knowledge/store.py) L222/L291/L485、[branch_review.py](../../backend/modules/knowledge/branch_review.py) L46）不裁剪 `\t\n\r`，但它只会把空白卡误判为**有**正文，解释不了本条。 |
| **8** | 结构副作用无提示 | `merge_cards` 后 Liquid ammonia 同时留在旧「下级」与新「Sections」分支（同父重复挂载），零警告。 | [store.py](../../backend/modules/knowledge/store.py) `merge_cards_conn`（L817–L820）执行 `UPDATE OR IGNORE kg_branch_items SET card_id = target_id`，仅防同分支主键冲突，不防同父多分支重复挂载；`place_card` 不传 `from_branch_id` 同样静默双挂。 |
| **9** | 外部变更不可感知且错误非结构化 | 已删卡片返回纯文本 `卡片不存在：...` 而非结构化 JSON；多轮对话期间外部删改卡片无任何感知。 | [agent_tools.py](../../backend/modules/knowledge/agent_tools.py) `prepare_tool_call`（L1873–L1880 等处）返回纯文本 `ToolCallPlan(action="error", error=...)`，导致 [agent_harness.py](../../backend/core/agent_harness.py)（L744–L752）直接透传纯文本，使 `_exec_*` 中原有的 JSON `NOT_FOUND` 永远不可达。 |

### 1.1 方案审查补充的 9 项

| # | 问题 | 现状与后果 | 归属 |
| --- | --- | --- | --- |
| **10** | 段落号会过期（已复现） | 读卡后卡片前部插入一段，再提交 `replace: 2` 会改到另一段：`basis` 在提交时才采集，核对不到“读取之后、提交之前”的变化。按 `[B#]` 搬运后会整段搬错。 | PR 1 |
| **11** | 同一变更单两次改同一张卡会丢掉前一次（已复现） | `_dry_run_batch` 每次都从数据库里的原文计算，后一次整篇覆盖前一次，仍返回 `ok: true`。 | PR 1 |
| **12** | 材料编号有新旧两套（已复现） | `[#n]` 按当前顺序重排；移走一条后数据库里的 #2 已是另一条，而本轮缓存仍按旧编号解析。回执若给出新编号，模型照用会引错出处。 | PR 1 |
| **13** | 长卡片可能一直读不完 | 默认每轮 12 步；`turn_state` 每轮新建，用户发送“继续”后已读记录清空，又要从头读。 | PR 1 |
| **14** | 历史工具结果被截断却仍写着“未截断” | 往轮结果只留前 4,000 字符，开头的 `truncated: false` 仍在。 | PR 1 |
| **15** | 合并去重可能丢掉上下级关系 | 若目标卡在同父的 `related` 分支、源卡在 `child` 分支，一律保留目标卡位置会删掉下级关系。 | PR 2 |
| **16** | 合并后下级卡重复（已复现） | 源卡与目标卡都有同一张下级卡且分支名不同时，合并后它在目标卡下出现两次。 | PR 2 |
| **17** | 拆分把卡内编号当成映射记录编号（已复现） | [split.py](../../backend/modules/knowledge/split.py) `_sync_runs_on_split` 用母卡 `[#n]` 去查 `run["assignments"]`，两套编号不同，会改错条目；搬运材料也需要同步映射记录。 | PR 2 |
| **18** | 搬段落可能漏带其引用的材料 | 段落到了目标卡而材料没有随行，目标卡会显示出处失效（`gone`）。 | PR 2 |

---

## 2. 已拍板的核心决策汇总

| 维度 | 最终决策 |
| --- | --- |
| **补锁能力（`lock_blocks`）** | **不加**。不新增任何补锁或解锁参数；专注在 `kg_split_card` 与 `kg_transfer_materials` 源头按 `[B#]` 块号无损保留既有手写锁。 |
| **段落号校验（`rev`）** | `kg_read_card` 返回当前正文的 `rev`；凡按 `[B#]` 指定段落的写入都必须带回它，不一致即返回 `STALE_BLOCK_NUMBERS` 且零写入。 |
| **材料编号** | 每个会话内，一张卡的 `[#n]` 一经给出就不变、不复用：新来的条目取最大编号 + 1，移走的编号作废。写入参数同时接受稳定的 `item_keys`。 |
| **已读记录** | 会话级保存并与 `rev` 绑定，“继续”后不必从头读。跨轮记录只用于按块搬运（程序原样搬，不经模型重写）；`body_md` 全文覆盖，以及拆分中用 `body` / `parent_summary` 重写正文，仍须**本轮**读全，因为模型已看不到往轮的完整文字。 |
| **同一变更单** | 每张已有卡最多一项改正文的操作，重复即返回 `DUPLICATE_BODY_OP`，提示合成一项或分两次提交。 |
| **工具清单（16 → 17）** | 历史版本读取**复用 `kg_read_card(version_id=...)`**（不另增读工具）；新增顶层写工具 **`kg_transfer_materials`**（`min_policy="ask"`），并同步在 `kg_apply_changes` 增加 `transfer_materials` op。 |
| **`kg_split_card` 边界** | 子卡在 `blocks`（推荐，按母卡 `[B#]` 无损迁移）与非空 `body`（兼容别名 `body_md`）间**严格二选一**（禁空正文、禁双传防重复）；父卡支持 `parent_summary` 和/或 `parent_blocks`；强制 `UNREAD_CARD_SPLIT` 与 `rev`；遗漏父卡手写锁块按 [ADR-017](../decisions/ADR-017-locked-block-approval-override.md) 走 `locked_override` 强审并点名缺失 `[B#]`；`items` 明确为父卡的会话内编号 `[#n]` 并支持稳定 `item_keys`（`<workspace_id>/<item_id>`）。 |
| **`kg_transfer_materials` 边界** | 支持 `mode: "move" \| "copy"`（只管显式列出的材料）及可选 `move_blocks: int[]` 与 `insert_after: int`（默认追加目标卡末尾，`0` 表示顶部）；传 `move_blocks` 时段落总是搬走，源卡须已读全（`UNREAD_CARD_TRANSFER`）并带 `from_rev`；段落引用的材料**自动随行**，源卡剩余正文仍引用的改为两卡共用；目标卡仅追加或插到顶部时不要求读过，插到某段之后须带 `to_rev`；`mode="move"` 若源卡剩余正文仍引用**显式列出**的被迁条目则**允许移动，并在审批卡 `warnings` 明确列出提醒**（建议改用 `mode="copy"` 或把对应段落加入 `move_blocks`）；迁出锁定块触发 `locked_override` 且迁入目标卡后保持锁定。 |
| **`kg_merge_cards` 与重复挂载** | 合并保持**不可撤销**，补齐详尽审批预览与执行回执；同父多分支默认**自动去重**：`child` 优先于 `related`，同类型才优先保留目标卡原位置；合并造成的下级卡重复按同一规则处理；只清理本次合并造成的重复，合并前已有的不动。手动合并走同一规则，完成后在界面提示去掉了哪些重复位置；`place_card` 未传 `from_branch_id` 导致同父多分支时在审批卡预警并附 `duplicate_parent_placements`。 |
| **读取硬预算与材料分页** | `kg_read_card` 删除重复 `formatted_text`，以 `SAFE_TOOL_JSON_CHARS = MAX_TOOL_OUTPUT_CHARS - 800 = 11_200` 为真实序列化 JSON 硬上限，支持超大单块 `char_offset` 续读；`kg_get_card_materials` 默认 `mode="full"` 分页不截断，另提供 `mode="compact"` 摘要模式与 `state` 过滤，`counts` 与分页元数据前置且总长严格 `≤ 11_200`。 |
| **统一错误与外部变更感知** | 全部预检与执行错误统一返回标准 JSON `{ok: false, error, message, ...}`；邻域与搜索补 `block_count / material_count / updated_at`；内存有界 `_SESSION_TRACKED_CARDS`（最多 200 会话 × 64 卡）在每轮瞬态 `[Focus]` 附带极简 `外部变更` 提示（总长仍守 300 字符且绝不截断卡片 ID）；为它预留 120 字符，放不下的留到下一轮，不清记录。 |
| **往轮工具结果** | 超过 4,000 字符时，在**开头**写明“内容不完整，其中的 `truncated` / `next_*` 不再可信，需要时重新读取”。 |
| **交付拆分** | 本计划 MD 文档先随独立文档 PR 提交；代码修复拆为 **2 个边界清晰的 PR（PR 1 → PR 2，栈深 ≤ 2）** 一次性落地。 |

---

## 3. 总体架构与 2-PR 拆分图

```mermaid
flowchart LR
    M["master (9a280d5)"] --> PRDOC["文档 PR: docs/m6-batch4b-2-hardening-plan"]
    M --> PR1["PR 1: fix/kg-agent-read-budget-and-observability"]
    PR1 --> PR2["PR 2: feat/kg-split-blocks-and-transfer-materials"]

    subgraph P1["PR 1 范围（问题 2–5, 7, 9–14）"]
        A1["store / branch_review: 空白裁剪修正 + get_version"]
        A2["kg_read_card: 去重 formatted_text + 硬 JSON 预算 + version_id"]
        A3["kg_get_card_materials: 分页 + compact + state 过滤 + 硬预算"]
        A4["kg_write_card_body: 引用/块数/锁详尽回执"]
        A5["统一 JSON 错误 + 邻域/搜索统计 + 会话 [外部变更] Focus"]
        A6["会话状态: rev + 已读记录 + 固定材料编号"]
        A7["变更单同卡重复改正文拦截 + 历史截断提示"]
    end

    subgraph P2["PR 2 范围（问题 1, 6, 8, 15–18）"]
        B1["mapping_store.distribute_mappings_conn 共享分发"]
        B2["split.py + kg_split_card: 无损 blocks/parent_blocks 迁移与新旧号回执"]
        B3["新增 kg_transfer_materials 工具 & 批量 op（含可选 move_blocks）"]
        B4["merge_cards 上下级去重 + 预览/回执 + place_card 重复警告"]
        B5["映射记录按条目 ID 同步（拆分修正 + 搬运新增）"]
    end

    PR1 --- P1
    PR2 --- P2
```

---

## 4. PR 1 代码级实施设计（`fix/kg-agent-read-budget-and-observability`）

覆盖问题 **2–5、7、9–14**。先做第 10、11 项（现有缺陷，会改错或丢失正文），再做其余。

### 4.1 空白正文修补与单版本只读查询
- **先查第 7 项根因**：在原会话的工具记录里找到返回 `has_body: false` 的那次调用，对比当时该卡的版本时间。若当时确实没有正文，即为旧结果，按 (e) 处理；若当时已有正文，先复现并补上真正的根因再修，不以下面的空白修补代替。
- **`backend/modules/knowledge/store.py`**：
  - 将 `get_graph`（L222）、`list_bodies`（L291）、`describe_for_review`（L485）中的 `TRIM(body_md) <> ''` 替换为 `TRIM(body_md, char(9, 10, 13, 32)) <> ''`，确保纯换行/制表符正文不误判为有正文（独立小缺陷，与第 7 项无关）。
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
  - `STALE_BLOCK_NUMBERS`（附 `card_id`、`current_rev`，提示重新读取）
  - `STALE_ITEM_NUMBERS`（本会话没有该卡的编号表，或编号已作废；提示重新读取或改用 `item_keys`）
  - `DUPLICATE_BODY_OP`（附 `card_id` 与冲突的操作序号）

#### (b) `kg_read_card` 硬 JSON 预算与历史版本读取（问题 2 & 4）
- 从 `backend.core.agent_tools` 引入 `MAX_TOOL_OUTPUT_CHARS`（`12_000`），定义 `SAFE_TOOL_JSON_CHARS = MAX_TOOL_OUTPUT_CHARS - 800`（`11_200`）。
- 返回 `rev`；`[#n]` 使用会话内固定编号（见 (f)）。
- Schema 新增可选参数：
  - `version_id: string`（读取历史版本全文与锁标记，不写当前正文已读集合）
  - `char_offset: integer`（仅当超大单块触发 `block_truncated: true` 时按字符偏移续读）
- **删除重复字段 `"formatted_text"`**，仅保留结构化 `"blocks": [{"n", "locked", "markdown"}]`；响应 JSON 中的 `"material_numbers"` 仅输出本页实际引用的 `[#n]`（会话编号表始终保存全量映射）。
- **按真实序列化长度分页**：逐块组装响应对象并校验 `len(_dump(payload)) <= SAFE_TOOL_JSON_CHARS` 与软预算 `max_chars`，任一超限即停止装填并置 `truncated: true, next_from_block: n`；仅将真正返回且完整的块写入已读记录。
- **超大单块防御**：若本页第一块独自超过 `SAFE_TOOL_JSON_CHARS`，在合法 JSON 内按 `char_offset` 截断该块并返回 `block_truncated: true`、`char_offset`、`next_char_offset`、`total_block_chars`（须从头连续读至块尾才记为已读，直接跳到末尾不算），彻底杜绝传输层切坏 JSON。
- **历史版本模式（`version_id`）**：调用 `knowledge_store.get_version(ctx.db, card_id, version_id)`，依据 `sources.marked` / `sources.hand` 构造 `CardText` 后调用 `updates.split` 还原块列表与每块 `locked` 布尔值；复用同一套跨区读护栏与硬 JSON 预算；不写入当前正文的已读记录，也不返回可用于写入的 `rev`。
- **`kg_list_card_versions` 增强**：每版补充 `block_count`、`locked_block_count`、`char_count`，对总 JSON 长度施以 `SAFE_TOOL_JSON_CHARS` 保护（支持截断标记与可选起始偏移），并在工具描述中明确提示传 `version_id` 给 `kg_read_card` 可读完整内容。

#### (c) `kg_get_card_materials` 分页与 `compact` 摘要模式（问题 3）
- Schema 新增可选参数：
  - `from_item: integer`（1-indexed，默认 `1`）
  - `limit: integer`（可选条数上限）
  - `max_chars: integer`（可选软字符预算）
  - `mode: "full" | "compact"`（默认 `"full"`；`"compact"` 每条仅返 `n, key, short, page, kind, state, cited, preview` 首行或 ≤ 100 字符，便于一次扫完 100+ 条大卡目录）
  - `state: "all" | "written" | "changed" | "new" | "unused" | "gone"`（默认 `"all"`）
- **元数据前置**：`counts`、`total_items`、`matched_items`、`from_item`、`to_item`、`truncated`、`next_from_item` 置于 JSON 顶部字段。
- **硬长度封顶**：逐条按真实 `len(_dump(payload)) <= SAFE_TOOL_JSON_CHARS` 装填；单条 `text` 过长时在合法 JSON 内截断并标 `text_truncated: true`，并提示用 `materials_read_item` 读全文；会话编号表始终保存全量映射，`from_item` 是列表位置，不是 `[#n]`。
- `prepare_tool_call` 中跨区读取字符估算同步考虑 `from_item`、`limit`、`max_chars` 与 `mode`。

#### (d) `kg_write_card_body` 详尽回执（问题 5）
- `_prepare_body_write` 记录本次解析生效的 `resolved_citations`（`[{"n", "key", "label", "page"}]`，返回数组上限 50 条并附 `resolved_citation_count`）与 `dropped_citations`。
- `kg_write_card_body` 与 `kg_apply_changes` 中的 `write_card_body` 落库后重新读取最新 `mat.text(card_id)` 真值并返回：
  ```json
  {
    "ok": true,
    "card_id": "kg-...",
    "rev": "9f2c41d07ab3",
    "block_number_map": [{"old_n": 2, "new_n": 3}],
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

  `block_number_map` 仅 `edits` 模式返回，只列编号有变的段落。

#### (e) 新鲜卡片统计摘要与会话级外部变更追踪（问题 7 & 9）
- 新增 `_card_summary_stats(db, card_ids)`：批量查询 `kg_cards(id, body_md, updated_at)` 与 `knowledge_mappings` 聚合计数，为 `kg_get_card_neighborhood`（当前卡 + 各分支子卡 + `parents` + `incoming_related`）与 `kg_search_cards` 统一补充实时 `has_body`、`block_count`、`material_count`、`updated_at`。
- 新增内存有界缓存 `_SESSION_TRACKED_CARDS`（最多 200 会话、单会话最多 64 卡，读写加锁，因为工具在线程池里执行），记录本会话访问/操作卡片的 `(title, updated_at, body_sha)` 以及 (f) 的状态，并提供 `clear_session_tracking(session_id)` 辅助清理：
  - 每次 Agent 读卡及每次成功写卡后刷新对应卡片快照，防止将 Agent 自身写入误报为外部变更。
  - 在 `format_ui_context` 中对比当前会话已追踪卡片与数据库最新状态；若存在外部删除或 `updated_at` / `body_sha` 变化，在 `[Focus]` 尾部追加紧凑段 `外部变更:已删<id>(<title>),已改<id>(<title>)`。总长仍 ≤ 300 字符且绝不截断卡片 ID：先为它预留最多 120 字符，再填画布焦点；放不下的写“另有 N 张”。**只清理真正写出的那几条**，其余留到下一轮。
  - [agent_harness.py](../../backend/core/agent_harness.py) `_format_ui_context_text` 现在遇到空 `ui_context` 直接返回空串；改为模块声明了 `format_ui_context` 就调用，否则画布没有焦点时提示发不出去。

#### (f) 会话级 `rev`、已读记录与固定材料编号（问题 10、12、13）
- **`rev`**：由 `CardText.marked` 与逐段锁定标记算出的短哈希（12 位）。`kg_read_card` 每页都返回；翻页期间 `rev` 变了就清空该卡已读记录，并在返回里注明要从第 1 段重读。
- **提交时校验**：`kg_write_card_body(edits=...)`（及变更单里的同名操作）新增必填 `rev`；`rev` 与当前正文不符返回 `STALE_BLOCK_NUMBERS`，`edits` 点到的段落还须在已读记录里（`after: 0` 只校验 `rev`）。`body_md` 覆盖已有正文时同样必填。`basis` 继续负责“提交之后、批准之前”的变化。
- **已读记录**：按 `(会话, 卡片, rev)` 保存已读段落；另在 `turn_state` 记本轮读过的段落。全文覆盖只认本轮记录，按块搬运认会话记录。
- **自己写入之后**：`edits` 写入由程序把已读记录换算到新段落号，并在回执给出新 `rev` 与 `block_number_map`；全文覆盖后全部段落视为已读。旧 `rev` 随即失效，模型沿用旧段落号会被拒绝，不会改错段。
- **固定材料编号**：`_card_material_snapshot` 的当前顺序只用于首次编号；之后按会话编号表显示和解析。新条目取最大编号 + 1，移走的编号作废且不复用。写入涉及的卡没有编号表时返回 `STALE_ITEM_NUMBERS`，不再退回当前顺序猜测。
- 应用重启或缓存淘汰后状态丢失，结果只是要求重读，不会误写。

#### (g) 变更单同卡多次改动（问题 11）
- `_dry_run_batch` 记录每张卡已有的改正文操作；同一张卡再次出现（`write_card_body`、`merge_cards` 的源卡或目标卡，PR 2 起含带 `move_blocks` 的 `transfer_materials`）即返回 `DUPLICATE_BODY_OP`，整单不执行。
- 变更单内新建的卡：建卡时没写正文的，可再有一项改正文的操作。

### 4.3 往轮工具结果的截断提示（问题 14）
- `backend/core/agent_harness.py` 组装消息时，往轮工具结果超过 `MAX_HISTORY_TOOL_CHARS` 的，把不完整提示放在**开头**，总长仍不超过上限。这是框架级改动，对所有模块生效；本轮结果的处理不变。

### 4.4 PR 1 测试与文档同步
- **`tests/test_knowledge_agent_tools.py`**：覆盖读硬预算/去重 `formatted_text`/超大单块 `char_offset`、`version_id` 历史读与 `locked` 还原、`kg_get_card_materials` 105 条分页与 `compact`/`state` 过滤、`kg_write_card_body` 详尽回执、全工具结构化 JSON 错误、`block_count / material_count / updated_at` 实时性、会话 `[外部变更]` 提示及自写不误报、放不下时留到下一轮、`ui_context` 为空仍提示；读后插段再用旧 `rev` 提交被拒且零写入、自己写入后旧 `rev` 失效且 `block_number_map` 正确；移走条目后 `[#n]` 不变义、编号不复用；跨轮续读后可按块提交而全文覆盖仍要求本轮读全；同单两次改同一张卡被拒且正文不变。
- **`agent_harness` 与 `tests/test_claude_code_mcp.py`**：往轮截断提示在开头且不超上限；Claude Code 引擎下跨轮的 `rev`、已读记录与编号表同样有效。
- **`tests/test_knowledge_cross_ws_guardrails.py`**：覆盖 `kg_read_card(version_id=...)` 与 `kg_get_card_materials(mode=...)` 跨区护栏。
- **文档**：同步更新 `agents_documents/modules/knowledge/README.md` 与 `agents_documents/changelog/UNRELEASED.md`；在 `DATA_SCHEMA.md` 的 `kg_card_versions.kind` 补上现已在用的 `split`。

---

## 5. PR 2 代码级实施设计（`feat/kg-split-blocks-and-transfer-materials`）

基于 PR 1，覆盖问题 **1、6、8、15–18**。

### 5.1 共享映射分发：`backend/core/mapping_store.py`
- 新增 `distribute_mappings_conn(conn, target_type, from_target_id, *, keep_keys_on_source, assignments, to_target_scope_id=None) -> dict[str, int]`：
  - 分配以条目键 `<workspace_id>/<item_id>` 表示。表上的唯一约束是 `(source_type, source_id, target_type, target_id)`，不含工作区，所以一张卡上不可能有两条同类型、同 `source_id` 的材料；目标卡冲突检查沿用该唯一键，不另做跨书同编号处理。
  - **独享条目**（不在 `keep_keys_on_source` 中且仅分配给单个目标）原地 `UPDATE target_id`，保留原行 ID 与创建时间。
  - **共享条目**（留在源卡或同时分配给多个目标）使用新 `km-*` ID 复制 `confirmed` 行，目标卡已存在同条目时复用既有优先级合并去重规则。
  - 返回 `{"migrated": int, "copied": int, "deduplicated": int, "total": int}`。

### 5.2 无损块级拆分：`backend/modules/knowledge/split.py`
- 新增共享辅助函数 `resolve_block_numbers(before_blocks: list[updates.Block], raw_blocks: Any, *, label: str) -> tuple[list[int], str, list[str], set[str]]`：校验 1-indexed 非空整数块号、拒绝重复与越界；原样提取 `blk.markdown.strip()`（已含权威 `#src/...` 链接）；按 `blk.locked` 布尔值确定性收集 `hand_blocks` 与 `cited_keys`。
- 升级 `split_apply`：
  - 支持可选 `parent_blocks: list[int]`（与 `parent_summary` 可单独或组合使用，组合时 `parent_summary` 在前）与各子卡 `blocks: list[int]`（与 `body`/`body_md` 严格二选一；传 `blocks` / `parent_blocks` 时须带 `rev`，并跳过 `citations.render` 保持表格/公式/引用逐字节无损，并确定性写入 `sources.hand`）。界面上的手动拆分只传 `body`，不受影响。
  - 自动将各子卡/父卡迁移块或正文中已引用的父卡映射条目并入其分配集合，并改用 `mapping_store.distribute_mappings_conn` 单事务完成精准分发与共享。
  - 提交后计算父卡及各子卡的 `block_count`、`locked_blocks`、`material_count` 与 `item_number_map`（`[{"old_n", "new_n", "key"}]`），作为增强回执返回（完全向后兼容 `SplitCardDialog.tsx`）。`old_n` 为母卡的会话内编号，`new_n` 为子卡的新编号，并登记到会话编号表。
- **映射记录同步（问题 17）**：`_sync_runs_on_split` 改为按条目键在 `run["items"]` 与 `run["others"]` 里查出该记录自己的编号，再改 `assignments` 和子卡的 `ns`；不在该记录里的条目跳过。两卡共用的条目保留母卡归属并加上子卡，不再一律移走。

### 5.3 合并去重与批量迁移事务：`backend/modules/knowledge/store.py`
- 升级 `merge_cards_conn`（L808–L864）：
  - **去重规则（问题 8、15、16）**：抽成一个纯函数，干跑与执行共用，避免预览和结果不一致。
    - 源卡与目标卡在同一父卡下：`child` 优先于 `related`；类型相同时保留目标卡原位置。若留下的是源卡的位置，目标卡接替该位置，并移除目标卡的 `related` 位置。
    - 源卡与目标卡有同一张下级卡：按同一规则只留一处；因此变空的源卡分支一并删除。
    - 合并前就已存在的重复不处理。去重后再做成环检查。
    - 去掉的位置记入 `deduped_parent_branches` 与 `deduped_child_items`。
  - 返回结构化合并摘要 dict：`text_action`（`concatenated` / `kept_target` / `kept_source` / `both_empty`）、`merged_aliases`、`transferred_branches`、`deduped_parent_branches`、`deduped_child_items`、`migrated_mappings`、`preserved_versions_count`；外层 `merge_cards` 也返回它。
  - **手动合并**：[router.py](../../backend/modules/knowledge/router.py) `merge_card` 在返回的图谱旁附上摘要（新增 `merge_summary` 字段，原字段不变），前端有去重时提示去掉了哪些位置。
- 升级 `apply_batch_changes`（L1055–L1250）：
  - `merge_cards` op 将上述合并摘要并入 `results` 条目。
  - 新增 `transfer_materials` op：在同一 `BEGIN IMMEDIATE` 事务中调用 `mapping_store.distribute_mappings_conn` 执行 `move` / `copy`，并在携带正文更新（`move_blocks`）时经 `write_text_conn(..., kind="transfer")` 同时落库源/目标卡正文与历史版本留底。
  - 干跑维护每张卡的虚拟材料清单，使同一变更单里后面的操作按搬运、合并后的归属校验出处；目标可以是本单新建的卡（`temp_id`）。
- **搬运后的映射记录同步（问题 17）**：在 `runs.py` 新增按条目键同步的函数。提交后，对含源卡的记录，把被搬条目的归属改到目标卡（`copy` 则两边都留）；记录里没有目标卡时补一条，写法与拆分一致。短文草稿不改。同步失败不回滚，写进回执 `warnings`。

### 5.4 工具层升级：`backend/modules/knowledge/agent_tools.py` & `manifest.py`

#### (a) `kg_split_card` 升级（问题 1）
- 更新 Schema 与说明：明确推荐用 `children[].blocks`（及可选 `parent_blocks`）按母卡 `[B#]` 无损迁移正文、表格、引用与手写锁；明确 `items` 为父卡的会话内编号 `[#n]`，同时支持 `item_keys`（`<workspace_id>/<item_id>`）。
- 干跑前置校验：
  - 传 `blocks` / `parent_blocks` 时校验 `rev`，不符返回 `STALE_BLOCK_NUMBERS`。
  - 强制 `UNREAD_CARD_SPLIT`（全部按块搬运时认会话已读记录；含 `body` 或非空 `parent_summary` 时须本轮读全；母卡有未读段落时返回结构化错误并给出 `next_from_block`）。
  - 子卡兼容 `body` / `body_md`，严格要求 `blocks` 与非空 `body` 二选一，禁止空子卡或两者同传；父卡原本非空时须至少提供 `parent_summary` 或 `parent_blocks`。
  - 干跑预检 `branch_title` 不能与父卡现有 `related` 分支同名冲突；校验显式 `#src/...` 引用不能伪造条目。
  - 精确比对母卡所有锁定块号：若有未保留在父卡或任意子卡中的锁定块，抬升 `risk_level="locked_override"` 并在 `warnings` 点名块号（如 `B1, B2, B3`）。
  - `blocks` 模式若有块被重复分配给多张卡，或有非锁定块未被分配，在审批卡 `warnings` 给出提示。
- 更新 [manifest.py](../../backend/modules/knowledge/manifest.py)（L149–L154）预设目标 `kg-split-long-card` 的提示词，引导分页读完母卡后优先采用 `children[].blocks`。

#### (b) 新增第 17 个工具 `kg_transfer_materials` + `kg_apply_changes` 的 `transfer_materials` op（问题 6）
- 注册 `AgentToolSpec(name="kg_transfer_materials", access="write", default_policy="ask", min_policy="ask", ...)` 及对应 OpenAI Tool Schema。
- 参数：`from_card_id`、`to_card_id`、`items`（源卡 `[#n]`）或 `item_keys`、`mode: "move" | "copy"`（默认 `"move"`）、可选 `move_blocks: int[]`（源卡 `[B#]` 块号）、可选 `insert_after: int`（目标卡 `[B#]` 后插入，`0` 表示顶部，省略则追加到末尾）、`from_rev`（传 `move_blocks` 时必填）、`to_rev`（`insert_after` ≥ 1 时必填）。`items` / `item_keys` 与 `move_blocks` 至少给一项。
- 干跑校验与护栏：
  - 跨区写入护栏覆盖 `{from_ws, to_ws}`；双方卡片及条目全部纳入 `basis` 防 `PLAN_STALE`。
  - 传 `move_blocks` 时强制 `from_card_id` 已读全（`UNREAD_CARD_TRANSFER`）；校验 `insert_after` 在 `0..len(to_blocks)` 范围内；`from_rev` / `to_rev` 不符返回 `STALE_BLOCK_NUMBERS`；迁出块含锁定块时抬升 `locked_override`，迁入目标卡后确定性保留锁定状态；审批卡同时展示源卡与目标卡 `diffs`。
  - **引用的材料自动随行（问题 18）**：`move_blocks` 中引用、但未显式列出的条目自动加入。源卡剩余正文不再引用的随段落移走，仍引用的改为两卡共用，两边都不会失效。已是 `gone` 的条目和只写到页码的旧链接没有映射可搬，把源卡 `sources.items` 里的对应记录带到目标卡。审批卡列出自动随行的条目。
  - `mode="move"` 时检测源卡剩余正文是否仍引用**显式列出**的被移走条目：**允许移动**，但在审批卡 `warnings` 逐条列出并提示可改用 `mode="copy"` 或将相关段落加入 `move_blocks`。
- 执行回执：返回 `transferred_count`、`copied_count`、`deduplicated_count`、`auto_included_keys`、`item_number_map`（源卡 `old_n` → 目标卡 `new_n`，`key`）、`from_total_materials`、`to_total_materials`；若含 `move_blocks`，额外返回两张卡的新 `from_rev` / `to_rev`、`moved_blocks_count`、`from_total_blocks`、`to_total_blocks`、`to_locked_blocks`。

#### (c) `kg_merge_cards` 预览/回执增强 & `place_card` 重复挂载检测（问题 6 & 8）
- `_dry_run_batch` 处理 `merge_cards`：预检文本合并方式、待迁素材数、待合并别名及会被自动去重的 `deduped_parent_branches` / `deduped_child_items`，全部写入审批卡 `summary` 与 `warnings`；记录源卡合并前的会话编号，供提交后计算目标卡 `item_number_map` 与 `target_total_materials`；目标卡原有编号不变。
- `_dry_run_batch` 处理 `place_card`：若目标卡已位于同一 `owner_id` 的另一分支且未传 `from_branch_id`，在审批卡 `warnings` 明确预警，并在执行回执附带 `duplicate_parent_placements`。

### 5.5 PR 2 测试与文档同步
- **`tests/test_knowledge_agent_tools.py`**：工具数量断言 `16 → 17`；`kg_transfer_materials` 策略锁与完整流程测试（含 `mode="move"` 剩余引用预警、`mode="copy"`、`move_blocks` + `insert_after` 保锁、`UNREAD_CARD_TRANSFER`）；`kg_split_card` `blocks` / `parent_blocks` / 拒空 / 拒双传 / `UNREAD_CARD_SPLIT` / 共享映射 / `item_number_map` / 缺失锁块点名测试；引用材料自动随行与两卡共用、`from_rev` / `to_rev` 过期被拒；`kg_merge_cards` 自动去重与回执测试（预览与执行结果一致）；`place_card` 重复挂载预警测试。
- **`tests/test_knowledge_split_and_assets.py`**：新增 `split_apply` 的 `blocks` / `parent_blocks`、父子/多子卡共享映射与回执断言；映射记录编号与卡内编号不同时只改对应条目。
- **`tests/test_knowledge_batch_changes.py`**：新增批量 `transfer_materials`（含 `move_blocks` 中途失败原子回滚）、搬到本单新建的卡、搬运后映射记录同步，以及 `merge_cards` 去重测试：源 `child` / 目标 `related` 时保留下级关系、共同下级卡只留一处、合并前已有的重复不动。
- **`frontend/ui-tests/knowledge-agent-dock.test.mjs`**：将 `expectedKgTools` 补充 `kg_transfer_materials`（17 个工具）；另测手动合并有去重时出现提示。
- **文档**：同步更新 `agents_documents/modules/knowledge/README.md`、`agents_documents/changelog/UNRELEASED.md` 与 [BOARD.md](../../../BOARD.md)；`DATA_SCHEMA.md` 的 `kg_card_versions.kind` 加入 `transfer`。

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
  tests/test_claude_code_mcp.py \
  tests/test_data_contract_invariants.py \
  tests/test_module_contract.py -q

# 2. 后端全量测试（匹配 .github/workflows/ci.yml）
.venv/bin/pytest -n auto

# 3. 前端构建与无头浏览器 UI 测试（PR 2 改了前端）
cd frontend && npm run build && npm run test:ui
```

### 6.2 关键验证不变量
- `kg_read_card`（当前正文、历史 `version_id`、含超大单块）与 `kg_get_card_materials`（105 条长材料、`full` / `compact` 模式）在任何情况下返回值长度严格 `<= MAX_TOOL_OUTPUT_CHARS (12_000)` 且可完整 `json.loads`；`truncated == False` 时绝不含被截断内容。往轮结果被截短时，开头必有不完整提示。
- 过期的段落号或材料编号只会被拒绝，绝不改到别的段落或引到别的条目；一张变更单返回成功时，其中每项改动都在最终正文里。
- 默认 12 步内读不完的长卡片，发送“继续”后从断点接着读，读全后可按块拆分。
- `kg_split_card(blocks=...)` 拆出 7 张子卡（含复杂表格与 3 个手写锁定块）后：零空子卡、表格逐字节原样保留、3 个手写块锁定 100% 保留、共用素材两卡均可查且无 `gone` 失效、回执包含精确 `item_number_map`。
- `kg_transfer_materials(mode="move", move_blocks=...)` 原子迁移映射与锁定块并保持锁定；中途失败整体回滚；源卡剩余正文仍引用显式移走的条目时审批卡发出明确警告；自动随行的条目在两张卡上都不出现 `gone`。
- `kg_merge_cards` 去重后不丢失任何上下级关系，并返回完整回执；外部删改卡片后新一轮 `[Focus]` 附带 `外部变更` 提示，缺失卡片返回结构化 JSON `NOT_FOUND`。

### 6.3 人工核验与打包门禁
- 按 `AGENTS.md` 硬约束 #3 与 [RELEASE.md](../RELEASE.md) 第 4 节，涉及运行时代码改动交付人工核验前须完成桌面端安装包打包（若在 Linux DevBox 完成代码与 CI，须在 Windows 本机或通过 `.github/workflows/release-windows.yml` 出包）。
- 打包验收重点：用 DeepSeek 与 Claude Code 引擎各走一遍「氨」等长卡（Claude Code 会用到订阅额度，先告诉用户）：分页阅读，中途发送“继续” → `kg_split_card(blocks=...)` 无损拆分 → `kg_transfer_materials` 跨卡迁素材/段落 → 读取后手动改卡片，确认 AI 用旧段落号提交会被拒 → 手动合并两张同父卡片，确认去重提示 → 模块管理 › 知识图谱 › AI 工具页确认显示 17 个内置工具（含策略锁定 `ask` 的 `kg_transfer_materials`）。
