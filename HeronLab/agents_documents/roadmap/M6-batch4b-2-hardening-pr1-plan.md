# M6 Batch 4b-2 加固 PR 1 详细执行方案：`fix/kg-agent-read-budget-and-observability`

> **上级总方案**：`M6-batch4b-2-hardening-plan.md`（PR #90，未合入 `master` 前仅以文件名引用，不作相对链接）  
> **基线提交**：`master`（`9a280d5`，已合入 PR #88 M6 Batch 4b-2 与 PR #89 M6 Batch 4b-3）  
> **目标实施分支**：`fix/kg-agent-read-budget-and-observability`  
> **涵盖范围**：问题 **2–5、7、9–14**（PR 1 全部项；问题 1、6、8、15–18 归属 PR 2）  
> **硬性边界**：**零 SQLite Schema 变更**；严格遵循 [DATA_SCHEMA.md](../DATA_SCHEMA.md)、[ADR-011](../decisions/ADR-011-knowledge-cards.md)、[ADR-014](../decisions/ADR-014-materials-and-mapping-review.md)、[ADR-016](../decisions/ADR-016-updating-card-texts.md)、[ADR-017](../decisions/ADR-017-locked-block-approval-override.md) 与 [modules/knowledge/README.md](../modules/knowledge/README.md) 边界（`knowledge_mappings` 读写一律收口在 `backend/core/mapping_store.py`；`kg_*` 表读写收口在 `store.py` / `workspaces.py` / `runs.py`）。

---

## 1. 协同状态与开工前置核查

### 1.1 分支与在途 PR 碰撞检查
- 本地与远端 `master` 位于 `9a280d5`（基线知识图谱与策略单测 `21 passed`）。
- 远端在途 PR：
  - **PR #90**（`docs/m6-batch4b-2-hardening-plan`）：纯文档 PR，修改 `roadmap/M6-batch4b-2-hardening-plan.md` 与 `roadmap/README.md`。
  - **PR #91**（`fix/directory-sidebar-hover-expand`）：仅改前端侧栏/教材预览与 `changelog/UNRELEASED.md`。
- 与 PR 1 后端改动**零代码重叠**；仅收口更新 `changelog/UNRELEASED.md` 时留意与 PR #91 合并顺序。
- 本计划文档 PR 仅新增 `HeronLab/agents_documents/roadmap/M6-batch4b-2-hardening-pr1-plan.md`，不触碰 `roadmap/README.md`、`BOARD.md` 与 `changelog/UNRELEASED.md`，确保与 PR #90、PR #91 任意顺序合并均零冲突。
- PR 1 实施时从最新 `master` 切出新分支 `fix/kg-agent-read-budget-and-observability`。

### 1.2 问题 #7（`has_body`）根因核查结果
- 对照代码审计：[schema.py](../../backend/core/db_parts/schema.py) 定义 `kg_cards.body_md TEXT NOT NULL DEFAULT ''`；[store.py](../../backend/modules/knowledge/store.py) 中 `TRIM(body_md) <> ''` 在 SQLite 里**不可能**对有实质正文（如 57 段）的卡片返回 `false`——它只会把纯 `\t\n\r` 空白误判为 `true`。
- 代码层不存在“已有 57 段正文却返回 `has_body: false`”的路径。
- 远端 Linux DevBox 无本机 Windows `heron.db`，如需本机二次核验原 DeepSeek 会话记录，可执行：
  ```sql
  SELECT created_at, tool_name, substr(content, 1, 300)
  FROM chat_messages
  WHERE tool_name = 'kg_get_card_neighborhood'
    AND content LIKE '%Liquid ammonia%'
  ORDER BY rowid;
  ```
  将返回时间与 `kg_card_versions` 中该卡首次写入时间对照，即可确认是否为旧轮结果。

---

## 2. 分波次代码级执行方案（Wave A → Wave B → Wave C）

严格按 PR #90 优先级推进：**先落地防改错/防丢正文底座（Wave A：问题 9–13），再落地读预算、历史版本、详尽回执、外部变更感知与历史截断提示（Wave B：问题 2–5、7、9、14），最后完成测试适配、新增验证与文档收口（Wave C）**。

```mermaid
flowchart LR
    subgraph WA["Wave A：底座与强状态（问题 9–13）"]
        A1["store / branch_review / mapping_store 边界补齐"]
        A2["_error_plan 统一结构化 JSON 错误"]
        A3["_SESSION_TRACKED_CARDS 有界线程安全状态"]
        A4["rev + 双层已读记录 + 固定材料编号"]
        A5["_dry_run_batch 同卡重复改正文拦截"]
    end

    subgraph WB["Wave B：读预算与观测（问题 2–5, 7, 9, 14）"]
        B1["kg_read_card 硬预算 + version_id + list_versions"]
        B2["kg_get_card_materials 分页 + compact + state"]
        B3["kg_write_card_body 详尽回执 + 自写刷新"]
        B4["实时统计 + [外部变更] Focus + 空 ui_context"]
        B5["agent_harness 往轮截断提示前置"]
    end

    subgraph WC["Wave C：测试与收口"]
        C1["既有测试适配（rev / JSON 错误）"]
        C2["新增单测与端到端 MCP 测试"]
        C3["文档同步与 PR 交付"]
    end

    WA --> WB --> WC
```

### Wave A：存储边界、结构化错误与会话级强状态（问题 9–13）

#### A1. 存储层与映射计数只读补齐
- **[store.py](../../backend/modules/knowledge/store.py)**：
  - 将 `get_graph`（L222）、`list_bodies`（L291）、`describe_for_review`（L485）中的 `TRIM(body_md) <> ''` 替换为 `TRIM(body_md, char(9, 10, 13, 32)) <> ''`，消除纯 `\t\n\r` 空白误判。
  - 新增只读方法 `get_version(db: HeronDB, card_id: str, version_id: str) -> dict[str, Any] | None`：按 `(id, card_id)` 查询 `kg_card_versions` 并经 `_version(row)` 返回（含 `id`、`body`、`kind`、`created_at`、`sources`），严格维持 `kg_*` 表只在 `store.py` 访问的边界。
  - 新增只读方法 `list_card_snapshots(db: HeronDB, card_ids: Iterable[str]) -> dict[str, dict[str, Any]]`：分批（每批 ≤ 500 个 ID）查询 `kg_cards(id, title, body_md, updated_at)`，供邻域/搜索统计与外部变更检测复用。
- **[branch_review.py](../../backend/modules/knowledge/branch_review.py)**：
  - 将 L46 的 `TRIM(body_md) <> ''` 同步替换为 `TRIM(body_md, char(9, 10, 13, 32)) <> ''`。
- **[mapping_store.py](../../backend/core/mapping_store.py)**：
  - 新增只读聚合方法 `count_by_targets(db: HeronDB, target_type: str, target_ids: Iterable[str], *, statuses: Iterable[str] | None = None) -> dict[str, int]`：分批执行 `GROUP BY target_id` 计数，遵守 `ADR-007` 与 [DATA_SCHEMA.md](../DATA_SCHEMA.md)「`knowledge_mappings` 读写一律收口在 `mapping_store.py`」的契约。

#### A2. 统一结构化 JSON 错误（问题 9）
- **[agent_tools.py](../../backend/modules/knowledge/agent_tools.py)**：
  - 新增 `_error_plan(code: str, message: str, **extra: Any) -> ToolCallPlan`，其 `error` 字段固定为 `_dump({"ok": False, "error": code, "message": message, **extra})`。
  - 将 `_check_cross_ws_read_plan`、`_dry_run_batch`、`prepare_tool_call` 内全部 **78 处**纯文本 `ToolCallPlan(action="error", error=...)` 统一替换为 `_error_plan(...)`。
  - `_prepare_body_write` 与 `_resolve_and_render_marks` 改为直接返回结构化错误（错误码、消息、扩展字段）；`_exec_*` 中 `NOT_FOUND` 与预检错误保持完全一致的字段结构。
- 统一错误码清单与必填扩展字段：

| 错误码 | 触发场景 | 必填扩展字段 / 说明 |
| --- | --- | --- |
| `NOT_FOUND` | 卡片、分支、工作区或历史版本不存在 | `entity_type`（`card` / `branch` / `workspace` / `version`）、`entity_id`、`hint`（缺失卡片时提示可能已被删除或合并） |
| `VALIDATION_ERROR` | 参数缺失、类型/范围错误、空数组、`char_offset` 越界等 | 视具体字段附说明 |
| `NAME_CONFLICT` | 标题、别名、分支名或 `temp_id` 冲突 | 提示冲突对象 |
| `CYCLE_DETECTED` | `place_card`、`update_branch(kind="child")`、`merge_cards` 成环 | 提示相关卡片 ID |
| `CROSS_WORKSPACE_DISABLED` | 跨区搜索/读/写被护栏设置为 `disabled` | 提示目标工作区或卡片 |
| `CITATION_ERROR` | 从未出现过的 `[#n]`、伪造 `#src/...`、丢失原有出处或链接 | 提示缺失或非法出处 |
| `UNREAD_CARD_OVERWRITE` | 未读全就全文覆盖 `body_md`，或 `edits` 点到未读段落 | `card_id`、`missing_blocks`（前 20 个）、`next_from_block` |
| `STALE_BLOCK_NUMBERS` | `rev` 缺失（必填场景）或与当前正文不符 | `card_id`、`current_rev`，提示重新读取 |
| `STALE_ITEM_NUMBERS` | 本会话无该卡编号表，或所用 `[#n]` 已从卡上移走作废 | `card_id`、可选 `invalid_numbers`，提示重调 `kg_get_card_materials` / `kg_read_card` 或改用 `item_keys` |
| `DUPLICATE_BODY_OP` | 同一 `kg_apply_changes` 变更单多次修改同一张卡的正文 | `card_id`、`first_op_index`、`duplicate_op_index` |

#### A3. 线程安全有界会话状态 `_SESSION_TRACKED_CARDS`（问题 9、10、12、13）
- **[agent_tools.py](../../backend/modules/knowledge/agent_tools.py)**：
  - 新增模块级 `_SESSION_TRACK_LOCK = threading.Lock()` 与 `_SESSION_TRACKED_CARDS: OrderedDict[str, _SessionTrackState]`：
    - 最多缓存 **200** 个会话、单会话 `cards: OrderedDict[str, _CardTrackState]` 最多 **64** 张卡，采用 LRU 淘汰。
    - 因为 `agent_harness` 在 `asyncio.to_thread` 线程池里执行 `prepare_tool_call` / `execute_tool` / `format_ui_context`，全部读写必须加锁。
  - 每个 `_SessionTrackState` 记录 `db_path = str(ctx.db.db_path)`：若存储迁移或测试复用了相同 `session_id` 但切换了数据库路径，自动清空并重建该会话桶，杜绝串库污染。
  - 若 `ctx.session_id` 为空，降级使用 `ctx.turn_state` 内的局部桶，不写入全局字典。
  - 暴露公开清理函数 `clear_session_tracking(session_id: str | None = None) -> None`（传 `None` 清空全部，供测试夹具隔离）。
  - `_CardTrackState` 完整字段：
    - 外部变更追踪：`title: str`、`updated_at: str`、`body_sha: str`
    - 已读与版本：`read_rev: str`、`read_blocks: set[int]`、`partial_block_progress: dict[int, int]`（记录超大单块连续读取进度 `block_n -> next_expected_char_offset`）
    - 固定材料编号：`material_initialized: bool`、`material_num_to_key: dict[int, str]`、`material_key_to_num: dict[str, int]`、`material_next_num: int`、`material_removed_nums: set[int]`

#### A4. `rev` 校验、双层已读记录与会话固定材料编号（问题 10、12、13）
- **`rev` 计算**：`_compute_card_rev(card_text, blocks) -> str`
  - 以 `f"{card_text.marked}\x00{lock_sig}"`（`lock_sig` 为各非空段 `locked` 布尔值拼接 `"1"`/`"0"`）计算 SHA-256，取前 **12** 位十六进制字符。
- **双层已读记录**：
  - **会话级**（`_CardTrackState.read_rev` + `read_blocks`）：跨轮保留；API 与 Claude Code `--resume` 共用 HeronLab `session_id`，天然共享同一套状态。只要当前 `rev != read_rev`，立即清空 `read_blocks` 与 `partial_block_progress`。
  - **本轮级**（`ctx.turn_state["_kg_turn_read"]`，按 `card_id -> {"rev": str, "blocks": set[int]}`）：每轮新建；本轮内 `rev` 变化同样清空该卡记录。
- **写入校验矩阵**（为 `kg_write_card_body` 与 `kg_apply_changes` 的 `write_card_body` Schema 新增 `rev`）：

| 写入场景 | `rev` 要求 | 已读记录要求 | 不满足时的错误 |
| --- | --- | --- | --- |
| `edits` 模式（`replace: N` 或 `after: N`，`N >= 1`） | 必填，须等于 `current_rev` | **会话级** `(session, card_id, current_rev)` 包含所有 `N` | `STALE_BLOCK_NUMBERS` / `UNREAD_CARD_OVERWRITE` |
| `edits` 模式（仅 `after: 0`） | 必填，须等于 `current_rev` | 不要求已读正文块 | `STALE_BLOCK_NUMBERS` |
| `body_md` 覆盖已有非空正文 | 必填，须等于 `current_rev` | **本轮级** `turn_state` 包含全部非空段 | `STALE_BLOCK_NUMBERS` / `UNREAD_CARD_OVERWRITE` |
| `body_md` 写入空白已有卡或新建卡（`is_new_card=True`） | 可选（若传入且与当前不符仍拒） | 不要求 | `STALE_BLOCK_NUMBERS`（仅在传错时） |

- **固定材料编号**（`_sync_session_material_numbers(ctx, card_id, items_list)`）：
  - 首次由 `kg_read_card` 或 `kg_get_card_materials` 建立编号表时，沿用 `_card_material_snapshot` 的当前顺序编号 `1..N`。
  - 后续每次同步全量条目：仍在 `items_list` 的保留原编号；已消失的键从活跃表移除并将编号登记进 `material_removed_nums`（作废且永不复用）；新出现的键取 `material_next_num` 递增分配。
  - 写入解析（`kg_write_card_body`、`write_card_body` op、`kg_split_card`）凡用到 `[#n]`、数字型 `drop_citations`、`parent_items`、`children[].items` 时，仅查会话编号表：
    - 无该卡编号表，或所用编号位于 `material_removed_nums`：返回 `STALE_ITEM_NUMBERS`，**绝不**退回按当前顺序猜测；
    - 从未出现过的编号：返回 `CITATION_ERROR`；
    - 未使用任何数字编号（或使用稳定 `item_keys`）时不受阻拦。
- `basis` 继续负责“提交之后、批准之前”的并发变化检测；应用重启或缓存淘汰后状态丢失的结果只是要求重读，不会误写。

#### A5. 同变更单重复改正文拦截（问题 11）
- 在 `_dry_run_batch` 维护 `body_op_by_card: dict[str, int]`（记录每张卡首次改正文的 1-indexed 操作序号）：
  - `create_card`：仅当带有非空 `body_md`/`body` 时登记；无正文新建卡允许同一单内再跟 1 次 `write_card_body`。
  - `write_card_body`：登记 `cid`。
  - `merge_cards`：同时登记 `source_id` 与 `target_id`（拦截 `write_card_body` + `merge_cards` 或反向静默互覆）。
- 同一 `card_id` 再次命中即返回 `_error_plan("DUPLICATE_BODY_OP", ..., card_id=..., first_op_index=..., duplicate_op_index=...)`，整单拒收、零写入。

---

### Wave B：读硬预算、历史版本、详尽回执、外部变更与往轮截断（问题 2–5、7、9、14）

#### B1. `kg_read_card` 硬 JSON 预算、历史版本读取与 `kg_list_card_versions` 增强（问题 2 & 4）
- 从 [backend/core/agent_tools.py](../../backend/core/agent_tools.py) 引入 `MAX_TOOL_OUTPUT_CHARS`（`12_000`），定义 `SAFE_TOOL_JSON_CHARS = MAX_TOOL_OUTPUT_CHARS - 800`（`11_200`）。
- **`kg_read_card` Schema 新增可选参数**：`version_id: string`、`char_offset: integer`（默认 `0`）。
- **删除重复字段 `"formatted_text"`**，仅保留结构化 `"blocks": [{"n", "locked", "markdown"}]`；响应 JSON 的 `"material_numbers"` 仅输出本页 `blocks` 实际引用的 `[#n]`（会话编号表始终保存全量映射）。
- **软 + 硬双预算分页**：
  - 软预算 `max_chars` 约束本页正文块累计字符数（至少尝试装填第 1 块，兼容低 `max_chars` 分页）。
  - 硬预算对每次候选响应对象真实检查 `len(_dump(candidate_payload)) <= SAFE_TOOL_JSON_CHARS`（预置 `truncated=True` / `next_from_block` 占位防翻旗超限），任一超限即停止装填并标 `truncated: true, next_from_block: n`；仅将真正返回且**完整**的块写入已读记录。
- **超大单块 `char_offset` 防御**：
  - 若起始块独自超过 `SAFE_TOOL_JSON_CHARS`，用二分查找确定满足 `len(_dump(payload)) <= SAFE_TOOL_JSON_CHARS` 的最大字符切片（兼容多字节字符与 JSON 转义膨胀），返回 `block_truncated: true`、`char_offset`、`next_char_offset`、`total_block_chars`、`truncated: true`、`next_from_block: n`。
  - 连续阅读校验：借助 `partial_block_progress`，仅当从 `char_offset=0` 连续读至 `total_block_chars` 才将该块记为已读，跳读直达末尾不算已读；`char_offset < 0` 或 `char_offset >= total_block_chars` 返回 `VALIDATION_ERROR`。
- **翻页期间 `rev` 变动检测**：
  - 若会话里已有旧 `read_rev` 且 `current_rev != read_rev`，清空会话与本轮已读记录并更新为 `current_rev`；若 `from_block > 1`，响应附带 `"rev_changed": true` 与明确 `"notice"` 提示从 `from_block=1` 重读。
- **历史版本模式（`version_id`）**：
  - 调用 `knowledge_store.get_version(ctx.db, card_id, version_id)`（不存在返 `NOT_FOUND`）；抽取公共辅助 `_blocks_from_version(version) -> list[updates.Block]`，依据 `sources.marked` / `sources.hand` 构造 `CardText` 后调 `updates.split` 还原块列表与逐段 `locked` 布尔值。
  - 共用跨区读护栏（按历史版本起始块长度预估）与 `SAFE_TOOL_JSON_CHARS` 分页 / `char_offset`。
  - 返回 `is_historical_version: true`、`version_id`、`version_kind`、`version_created_at`；**不返回 `rev`**、**不写当前正文已读集合**、**不覆盖外部变更快照**。
- **`kg_list_card_versions` 增强**：
  - Schema 新增可选参数 `from_index`（1-indexed，默认 `1`）；每版通过 `_blocks_from_version` 补充 `block_count`、`locked_block_count`、`char_count`。
  - 总 JSON 施加 `SAFE_TOOL_JSON_CHARS` 封顶并附 `total_versions`、`from_index`、`to_index`、`truncated`、`next_from_index`。
  - 工具描述明确提示把 `version_id` 传给 `kg_read_card` 可读完整内容。

#### B2. `kg_get_card_materials` 分页、`compact` 模式与 `state` 过滤（问题 3）
- Schema 新增可选参数：
  - `from_item: integer`（1-indexed 列表位置，默认 `1`）
  - `limit: integer`（可选条数上限）
  - `max_chars: integer`（可选软字符预算）
  - `mode: "full" | "compact"`（默认 `"full"`；`"compact"` 每条仅返 `n, key, short, page, kind, state, cited, preview`——首非空行折叠空白 ≤ 100 字符）
  - `state: "all" | "written" | "changed" | "new" | "unused" | "gone"`（默认 `"all"`）
- 全量条目先同步会话固定编号表，再按 `state` 过滤与 `from_item` 切片（`from_item` 是列表位置，不是 `[#n]`）。
- **元数据前置**：`counts`、`total_items`、`matched_items`、`from_item`、`to_item`、`truncated`、`next_from_item` 置于 JSON 顶部字段（`items` 之前）。
- **硬封顶 `<= SAFE_TOOL_JSON_CHARS`**：逐条校验 `len(_dump(candidate)) <= SAFE_TOOL_JSON_CHARS`；单条 `text` 独自超限时在合法 JSON 内二分截断，标 `text_truncated: true`、`total_text_chars`，并提示用 `materials_read_item` 读全文。
- `prepare_tool_call` 跨区读字符预估同步计入 `state`、`from_item`、`limit`、`max_chars` 与 `mode`（`capped_auto` 自动回传剩余额度至 `prepared["max_chars"]`）。

#### B3. `kg_write_card_body` 与批量 `write_card_body` 详尽回执（问题 5 & 10）
- `_resolve_and_render_marks` 记录本次生效引用 `resolved_citations`（`[{"n", "key", "label", "page"}]`）。
- `_prepare_body_write` 对 `edits` 模式在应用前后按块号推算 `old_n -> new_n`（兼容 `after: 0`、同一位置多次 `after`、以及单条 `markdown` 内含空行拆出多段的情况），生成 `block_number_map`（仅列编号变化项）与 `remapped_read_blocks`。
- `kg_write_card_body` 与 `kg_apply_changes` 中 `write_card_body` 落库后重读最新 `mat.text(card_id)` 真值并返回：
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
  - `resolved_citations` 最多返回 50 条（`resolved_citation_count` 为真实总数）；`block_number_map` 仅 `edits` 模式返回。
- **落库后状态同步**：
  - `edits` 写入后，校验新块总数一致即把会话/本轮已读记录换算到新 `rev` 与新块号（不一致时保守清空）；全文覆盖后全部非空块视为已读。旧 `rev` 随即失效。
  - 所有成功写工具（`create` / `rename` / `write` / `batch` / `split` / `merge` / `delete` / `branch` / `move`）均刷新涉及卡片的 `_SESSION_TRACKED_CARDS` 快照（删卡及被合并源卡移出追踪），防止将 Agent 自身写入误报为 `外部变更`。

#### B4. 实时卡片统计与会话级 `[外部变更]` Focus（问题 7 & 9）
- 新增 `_card_summary_stats(db, card_ids)`：组合 `store.list_card_snapshots` + `mapping_store.count_by_targets` + `citations.split_blocks`，返回 `{has_body, block_count, material_count, updated_at}`。
- 接入 `_exec_neighborhood`（当前卡 + `branches[*].cards` + `parents` + `incoming_related`）与 `_exec_search_cards`（仅对命中的 `limit` 条结果批量统计）。
- 读工具（`kg_read_card` 当前正文、`kg_get_card_neighborhood` 中心卡、`kg_get_card_materials`、`kg_list_card_versions`）访问后刷新该卡在 `_SESSION_TRACKED_CARDS` 的快照。
- **[agent_harness.py](../../backend/core/agent_harness.py) `_format_ui_context_text`**：
  - 只要模块声明了 `manifest.agent.format_ui_context`，即使 `ui_context` 为空字典或 `None` 也照常调用（`ctx_dict = dict(ui_context) if isinstance(ui_context, dict) else {}`），仅在无自定义格式化器且 `ctx_dict` 为空时返回 `""`。
- **`agent_tools.py` `format_ui_context`**：
  - 对比本会话已追踪卡片与数据库最新状态（按最近访问倒序优先），检测外部删除或 `updated_at` / `body_sha` 变动。
  - 若 `ui_context` 为空且无外部变更返回 `""`；有外部变更时，先为 `外部变更:已删<id>(<title>),已改<id>(<title>)` 预留最多 **120** 字符（`ui_context` 为空时可用全部 300 字符），总长严格 `<= MAX_UI_CONTEXT_CHARS (300)` 且**绝不截断卡片 ID**，装不下追加 `,另有N张`；画布焦点填充剩余预算。
  - **仅清理/更新真正写出的那几张卡**，未写出的保持旧快照留待下一轮继续提醒。

#### B5. 往轮工具结果截断提示前置（问题 14）
- **[agent_harness.py](../../backend/core/agent_harness.py)**：
  - 新增框架级 `_truncate_history_tool_content(text: str, limit: int = MAX_HISTORY_TOOL_CHARS) -> str`：当 `len(text) > limit` 时，在**开头**写入简明提示（保留 `truncated` 关键字以兼容既有测试，同时用中英文注明内容不完整、其中的 `truncated` / `next_*` 不再可信、需要时重新读取），并截断正文使总长严格 `<= limit`（`4000`）。
  - `build_llm_messages` 仅对往轮（`not is_current_turn`）工具消息调用该函数；本轮工具结果处理不变。

---

### Wave C：测试覆盖、既有测试适配与文档收口

#### C1. 既有测试适配
- **[test_knowledge_agent_tools.py](../../tests/test_knowledge_agent_tools.py)**：适配 `rev` 必填（4 处已有非空卡写入测试传入 `rev`），并在 fixture 中调用 `clear_session_tracking()` 做好用例隔离。
- **[test_claude_code_mcp.py](../../tests/test_claude_code_mcp.py)**：在 `FAKE_CLAUDE_MCP` 中记录 `kg_read_card` / `kg_write_card_body` 返回的 `rev`，支持脚本参数 `"rev": "$last_rev"` 自动回传，适配现有 6 个端到端 MCP 用例。

#### C2. 新增测试矩阵
- **[test_knowledge_agent_tools.py](../../tests/test_knowledge_agent_tools.py)**：
  - 纯 `\t\n\r` 空白正文在 `get_graph` / `list_bodies` / `describe_for_review` / `branch_review` 均判为无正文，以及 `store.get_version`；
  - `kg_read_card` 无 `formatted_text`、序列化 JSON 严格 `<= 11_200`、超大单块 `char_offset` 二分续读与连续性校验（跳读到末尾不算已读）、翻页期间 `rev` 变更清空记录并返回 `rev_changed` + `notice`；
  - `kg_read_card(version_id=...)` 历史全文与 `locked` 还原、不返回 `rev`、不污染当前已读与追踪状态；`kg_list_card_versions` 新增 `block_count` / `locked_block_count` / `char_count` 与分页；
  - `kg_get_card_materials` 105 条长材料分页（`from_item` / `limit` / `max_chars`）、`compact` / `state` 过滤、顶部前置 `counts`、超长单条安全截断、硬预算 `<= 11_200`；
  - `kg_write_card_body` 详尽回执（含多段插入 `block_number_map`、自写后旧 `rev` 失效、已读号自动换算）；
  - 全工具结构化 JSON 错误断言（`NOT_FOUND`、`STALE_BLOCK_NUMBERS`、`STALE_ITEM_NUMBERS`、`UNREAD_CARD_OVERWRITE` 等）；
  - `kg_get_card_neighborhood` 与 `kg_search_cards` 实时 `block_count` / `material_count` / `updated_at`；
  - 会话 `[外部变更]`（外改/外删提醒、自写不误报、放不下留到下一轮、`ui_context` 为空仍输出、总长 ≤ 300 且不断卡片 ID）；
  - 读后外部插段再用旧 `rev` 提交被拒（`STALE_BLOCK_NUMBERS` 且零写入）；移走条目后旧 `[#n]` 不变义不复用、无编号表返回 `STALE_ITEM_NUMBERS`；跨轮续读后允许 `edits` 提交而 `body_md` 全文覆盖仍要求本轮读全。
- **[test_knowledge_batch_changes.py](../../tests/test_knowledge_batch_changes.py)**：同单两次改同一张卡（`write`+`write`、`write`+`merge`、`merge`+`write`、`create(含正文)`+`write`）均返 `DUPLICATE_BODY_OP` 且零写入；`create(无正文)`+`write` 放行；批量 `write_card_body` 返回详尽回执。
- **[test_knowledge_cross_ws_guardrails.py](../../tests/test_knowledge_cross_ws_guardrails.py)**：覆盖 `kg_read_card(version_id=...)` 与 `kg_get_card_materials(mode="compact"|"full", limit=...)` 跨区护栏。
- **[test_agent_tool_policy.py](../../tests/test_agent_tool_policy.py)**：覆盖往轮工具结果截断提示位于开头且总长 `<= 4000`、本轮不受影响；`ui_context` 为空时仍调用模块 `format_ui_context`。
- **[test_claude_code_mcp.py](../../tests/test_claude_code_mcp.py)**：验证 Claude Code `--resume` 跨轮下 `rev`、会话级已读记录与固定材料编号同样生效。
- **[test_knowledge_mappings_store.py](../../tests/test_knowledge_mappings_store.py)**：补充 `mapping_store.count_by_targets` 单元测试。

#### C3. 验证命令（工作目录：`HeronLab/`）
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
```

#### C4. 文档同步清单（PR 1 代码实施收口时执行）
- [DATA_SCHEMA.md](../DATA_SCHEMA.md)：在 `kg_card_versions.kind` 补上现已在用的 `split`（保持 ≤ 120 行）。
- [modules/knowledge/README.md](../modules/knowledge/README.md)：简明同步 `store.py` / `agent_tools.py` 入口变化（保持 ≤ 100 行）。
- [project_architecture.md](../project_architecture.md)：简明同步 `mapping_store.count_by_targets` 与 `agent_harness` 往轮截断/空 `ui_context` 行为（保持 ≤ 220 行）。
- [changelog/UNRELEASED.md](../changelog/UNRELEASED.md)：按 [MAINTENANCE.md](../MAINTENANCE.md) 追加 PR 1 变更条目。
- 人工核验提醒：按 `AGENTS.md` 硬约束 #3 与 [RELEASE.md](../RELEASE.md) 第 4 节，代码 PR 交付人工核验前须在 Windows 本机或经 CI 出包。

---

## 3. 为 PR 2 预留的衔接接口（零返工）

PR 1 落地的以下 4 个内部接口供 PR 2（`feat/kg-split-blocks-and-transfer-materials`）直接复用：
1. `_compute_card_rev` 与 `_SESSION_TRACKED_CARDS`：供 `kg_split_card(blocks=...)` 与 `kg_transfer_materials(move_blocks=...)` 复用会话级已读与 `rev` 校验。
2. 会话固定材料编号辅助 `_sync_session_material_numbers` / 编号登记入口：供拆分与搬运后登记新卡编号并输出 `item_number_map`。
3. `_dry_run_batch` 的 `body_op_by_card` 冲突表：PR 2 仅需为携带 `move_blocks` 的 `transfer_materials` 调用同一检查逻辑。
4. `_error_plan` 结构化错误工厂：PR 2 新增 `UNREAD_CARD_SPLIT` / `UNREAD_CARD_TRANSFER` 直接复用。

---

## 4. 审查确认点与默认决策

| # | 待确认项 | 默认/推荐方案 |
| --- | --- | --- |
| 1 | **问题 #7 本机历史库核查**：远端环境无本机 `heron.db`，代码审计已确认无误报路径 | 直接推进空白裁剪修补 + 实时统计 + `[外部变更]` 提示 |
| 2 | **`edits` 引用未读段落的错误码** | 沿用 PR #90 既定错误码 `UNREAD_CARD_OVERWRITE`（附 `card_id`、`missing_blocks`、`next_from_block`），不新增 `UNREAD_BLOCK` |
| 3 | **空白已有卡首次写 `body_md`** | 正文为空且不含 `[#n]` 时不强制 `rev` 或先查材料；已有非空正文或使用 `edits` 时强制校验 `rev` |
