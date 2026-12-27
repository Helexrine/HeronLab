# M6 Batch 4b 代码级落地方案：框架级 AI 工具管理（含 MCP）与知识图谱 AI 对话窗

> **前置状态**：M6 Batch 1–3 与 Batch 4a Round 1（PR #83）已合入 `master`；Batch 4a Round 2（PR #84，`feat/m6-batch4a-r2`）CI 全绿待合入。本方案规划 **Batch 4b**，在 PR #84 合入后按 **4b-0 → 4b-1 → 4b-2 → 4b-3** 四个独立 PR 依次落地（**零 SQLite Schema 变更**，100% 遵循 [DATA_SCHEMA.md](../DATA_SCHEMA.md)、`ADR-005`、`ADR-014`、`ADR-016` 与 [test_module_contract.py](../../tests/test_module_contract.py) 契约红线）。总设计见 [M6-knowledge-graph-v2-and-notifications.md](M6-knowledge-graph-v2-and-notifications.md)。

---

## 1. 目标与已对齐的核心决策

| 维度 | 已拍板方案 |
| --- | --- |
| **交付拆分** | 拆为 4 个独立 PR：**PR 4b-0**（先修 `split_apply` 并让图谱写入函数能共用一个事务）→ **PR 4b-1**（框架级「模块管理 › AI 工具」含 MCP + 单工具策略 + 升级通用审批卡 + 动态上下文与共享渐进式材料检索底座）→ **PR 4b-2**（知识图谱右侧栏 AI 对话窗 + 完整图谱工具集 + `kg_apply_changes` 原子变更单 + 拆分工具 + 可调跨区护栏，只支持 API 引擎）→ **PR 4b-3**（把同一套工具和审批接给 Claude Code 引擎）。 |
| **MCP 纳管范围** | 4b 在框架层统一纳管**现有**声明了 `ModuleManifest.mcp` 的模块（`quiz`、`past_papers`）：单工具开关实时作用于 `tools/list` 与 `tools/call` + 客户端配置复制；暂不为知识图谱新增对外 MCP Server。 |
| **工具管理 UI 与作用域** | 模块详情页新增第 4 个标签页 **`AI 工具`**（仅对支持 Agent 或 MCP 的模块显示）。每个工具提供「启用开关（关=从模型 Tool Schema 剔除省 token）+ 执行策略（`auto` / `ask`，破坏性工具锁定下限为 `ask`）」。共享框架工具按**模块独立配置**（知识图谱默认关闭 `write_file`/`edit_file`/`run_command`），且对话底栏原 `commandPolicy` 与当前模块的 `run_command` 策略双向联动；没有单独设置过的模块沿用原来的全局选择，升级不会放宽权限（见 3.1）。 |
| **审批卡升级** | 框架升级通用 `ToolApprovalCard`：展示风险等级徽章（普通 / 跨区写 / 破坏性 / 锁定段落警示）、结构化操作清单、可折叠前后行级 diff，并支持「批准 / 拒绝 / 拒绝并附修改意见」（原因透传回 `tool_result`）。消息中心只能直接批准普通风险的操作，其余须进对话看完 diff 再批准。 |
| **复合变更单机制** | **显式原子工具 `kg_apply_changes` + 高频单点轻工具并存**。多步编排走 `kg_apply_changes`：后端先干跑校验（重名/成环/跨区/锁定/删除影响）→ 生成单张汇总审批卡 → 批准后在单个 SQLite `BEGIN IMMEDIATE` 事务中**先核对内容自干跑以来没有变过**，再原子执行并写 `kg_card_versions` 快照。 |
| **ADR-016 锁定段落** | 默认保护手改/锁定段落；当用户明确要求改写且 AI 显式提交变更时，弹出**强制审批卡**醒目标注「将修改手写/锁定段落」并展示 diff，用户批准后放行并自动写入 `kg_card_versions` 快照。这放宽了 ADR-016 第 3 条，4b-2 须新增 ADR 说明。 |
| **渐进式材料检索** | 做成**框架共享只读工具组**（`backend/core/material_agent_tools.py`），自动装配给声明了 `mapping_target` 的模块（知识图谱、考纲等），在对应模块的「AI 工具」页可独立开关。 |
| **AI 辅助拆分短文** | 由当前对话模型直接规划拆分，提供只读 `kg_get_card_materials`（取编号 `[#1..N]` 条目）+ 强审写工具 `kg_split_card`（复用 **4b-0 修好后**的 [split.py](../../backend/modules/knowledge/split.py) `split_apply` 完成映射迁移、版本留底与 `kg_runs` 同步），避免套娃调用后端小模型。 |
| **动态焦点与跨区归属** | 右侧栏会话始终绑定左侧栏当前 `activeWorkspaceId`；每轮通过 `StreamChatPayload.ui_context` 瞬态注入画布焦点（目标约 100 token，以 300 字符硬上限为准，不落库历史）；AI 写库后经 `workspace_mutated` 自动无感刷新图谱且保留未保存的手工编辑草稿。 |
| **跨区护栏默认值** | 跨区搜索默认开（紧凑列表，上限 `10`）；跨区读全文默认 `capped_auto`（单轮最多 `3` 卡 / `4000` 字，超限触发审批，可切 `always_ask` / `disabled`）；跨区写默认 `ask`（单张合并审批卡，可切 `disabled` / `auto`，破坏性仍强审）；**全部参数在知识图谱设置页开放手动调试**。 |
| **对话引擎** | 4b-2 的图谱对话只支持 API 引擎；Claude Code 目前只有 `Read,Glob,Grep`，看不到存在 SQLite 里的卡片，也不经过本方案的开关与审批。4b-3 再接入。 |

---

## 2. 总体架构与核心时序

```mermaid
flowchart TB
    subgraph FE["前端壳层与页面"]
        MM["ModuleManagerPage — 新增 AI 工具标签页"]
        KP["KnowledgePage — 同步 activeWorkspace / uiContext 与 workspace-mutated 刷新"]
        AD["AgentDockPanel + HarnessChatView — ToolApprovalCard (diff / 风险 / 拒因)"]
        KS["KnowledgeSettingsPanel / MappingSettings — AI 对话与跨区护栏调参"]
    end

    subgraph CORE["后端框架层 (PR 4b-1)"]
        POL["agent_tool_policy.py — 单工具元数据 / 开关 / 策略持久化"]
        MAT["material_agent_tools.py — 3 步渐进式只读材料检索"]
        HAR["agent_harness.py — Schema 过滤 / ui_context 注入 / prepare_tool_call / 审批门禁"]
        MCP["mcp.py — 按 mcp_tools 策略过滤 tools/list & call"]
        MMR["routers/module_manager.py — /modules/{id}/ai-tools API"]
    end

    subgraph KG["知识图谱模块 (PR 4b-2)"]
        KGT["knowledge/agent_tools.py — 读写工具 / kg_apply_changes / kg_split_card / 护栏预检"]
        KGS["knowledge/store.py — apply_batch_changes 单事务原子落库"]
        KGP["knowledge/split.py — split_apply 复用"]
    end

    MM <--> MMR
    MMR <--> POL
    POL --> HAR
    POL --> MCP
    KP --> AD
    AD <--> HAR
    HAR --> MAT
    HAR --> KGT
    KGT --> KGS
    KGT --> KGP
    KS <--> KGT
```

### 工具预检与审批时序（`prepare_tool_call` 异步门禁）

```mermaid
sequenceDiagram
    participant LLM as LLM Model
    participant HAR as "agent_harness (async loop)"
    participant POL as agent_tool_policy
    participant MOD as "Module prepare_tool_call / execute_tool"
    participant UI as "ToolApprovalCard (Frontend)"

    LLM->>HAR: "tool_call(name, args)"
    HAR->>POL: "resolve_agent_tool_policy(module, name)"
    alt disabled
        HAR-->>LLM: "tool_result(Tool disabled by policy)"
    else "enabled (auto / ask)"
        HAR->>MOD: "prepare_tool_call(ctx, name, args)"
        alt "validation error (重名 / 成环 / 护栏硬禁用)"
            MOD-->>HAR: "ToolCallPlan(action=error, error)"
            HAR-->>LLM: "tool_result(Validation failed)"
        else "needs approval (policy=ask / 跨区 / 破坏性 / 锁定段落 / 超限)"
            MOD-->>HAR: "ToolCallPlan(action=approve, approval, prepared_args, basis)"
            HAR->>UI: "SSE tool_approval_required (risk, warnings, ops, diffs)"
            UI-->>HAR: "POST /approve-tool {approved, reason?}"
            alt approved == true
                HAR->>POL: "重新读取策略（等待期间可能已被关闭）"
                HAR->>MOD: "execute_tool(ctx, name, prepared_args)，事务内核对 basis"
                alt "内容已变"
                    MOD-->>HAR: "PLAN_STALE，未写入任何内容"
                    HAR-->>LLM: "tool_result(内容已变，请重新读取后再提交)"
                else "内容未变"
                    MOD-->>HAR: "JSON {ok, workspace_mutated: true}"
                    HAR->>UI: "SSE tool_result + SSE workspace_mutated"
                end
            else approved == false
                HAR-->>LLM: "tool_result(Denied by user + reason)"
            end
        else auto execute
            HAR->>MOD: "execute_tool(ctx, name, prepared_args)"
            MOD-->>HAR: "result JSON"
            HAR-->>LLM: "tool_result"
        end
    end
```

**架构亮点（避免子线程异步桥接死锁）**：现有 `quiz` 模块是在 `asyncio.to_thread` 的子线程里用 `run_coroutine_threadsafe` 调回主循环等审批。4b-1 在 [module_registry.py](../../backend/core/module_registry.py) 的 `ModuleAgentCapability` 新增可选 `prepare_tool_call` 钩子，让 [agent_harness.py](../../backend/core/agent_harness.py) 在异步主循环里透明完成「干跑校验 → 风险升级 → 弹窗审批 → 放行落库」，同时 100% 向下兼容 `quiz` 现有实现。干跑要读库，须放在 `asyncio.to_thread` 里执行，主循环只负责等审批，避免卡住其他请求。

---

## 3. 数据存储与契约设计（零 SQLite Schema 变更）

遵循 [DATA_SCHEMA.md](../DATA_SCHEMA.md)，**不新增表、不加列**，复用既有配置表：

### 3.1 `global_settings` 表（框架级工具策略）

| `key` | 存储 JSON 格式 | 说明 |
| --- | --- | --- |
| `agent_tools.<module_id>` | `{"<tool_name>": {"enabled": true, "policy": "auto" \| "ask"}}` | 仅存用户改过的差量覆盖；未写入项实时回退到工具注册元数据里的 `default_enabled` / `default_policy`。 |
| `mcp_tools.<module_id>` | `{"<tool_name>": {"enabled": true}}` | MCP 单工具开关覆盖；关闭后 `tools/list` 隐藏该工具，`tools/call` 返回 `McpToolError("TOOL_DISABLED", ...)`（HTTP 与 stdio 双通道同步生效）。 |

- **`run_command` 双向联动**：对话底栏原 `commandPolicy`（`disabled` / `ask` / `auto`）与当前模块的 `agent_tools.<module_id>.run_command` 实时同步（`disabled` ↔ `enabled=false`；`ask` ↔ `enabled=true, policy="ask"`；`auto` ↔ `enabled=true, policy="auto"`），消除两处入口冲突。
- **升级不放宽权限**：原来的选择是前端 `localStorage` 里的全局 `agentCommandPolicy`，后端读不到，因此不做迁移，而是定回退顺序：模块单独设置 → 模块的 `default_shared_tool_overrides` → 请求带来的全局 `command_policy`。原来选“禁用”的用户，在每个模块里仍是禁用；`run_command` 不使用注册元数据里的默认值覆盖它。底栏改动写入当前模块的单独设置。

### 3.2 `tool_settings` 表（`module_id = "knowledge"` 扩展字段）

在 [backend/modules/knowledge/ai.py](../../backend/modules/knowledge/ai.py) 的 `get_settings()` / `save_settings()` 默认字典中新增 `agent_guardrails` 对象（老库读取时自动补全默认值）：

```python
DEFAULT_AGENT_GUARDRAILS = {
    "cross_workspace_search_enabled": True,      # 允许跨区紧凑搜索
    "cross_workspace_search_limit": 10,          # 跨区搜索单次上限 (1..50)
    "cross_workspace_read_mode": "capped_auto",  # "capped_auto" | "always_ask" | "disabled"
    "cross_workspace_read_max_cards": 3,         # 单轮自动跨区读全文卡数上限 (1..20)
    "cross_workspace_read_max_chars": 4000,      # 单次跨区读全文字符上限 (500..10000)
    "cross_workspace_write_mode": "ask",         # "ask" | "disabled" | "auto"（破坏性仍强审）
    "material_search_limit": 12,                 # 材料摘要搜索上限 (1..50)
    "material_read_max_chars": 4000,             # 单条材料详情阅读字符上限 (500..10000)
    "focus_max_open_cards": 4,                   # 动态焦点最多附带已展开卡数 (1..6)
}
```

**字符上限要真的生效**：现在 `build_llm_messages` 会把每条工具结果截到 `MAX_HISTORY_TOOL_CHARS = 4000` 字符，设置再大也没用。4b-1 改为：**当前这一轮**的工具结果按 `MAX_TOOL_OUTPUT_CHARS = 12000` 截断，之前各轮仍按 4000。上面两项上限定为 10000，给 JSON 外壳留余量。

---

## 4. PR 4b-0：修好拆分短文，让图谱写入能共用一个事务

现有功能的缺陷，手动拆分也会碰到，因此先单独修，不带 AI 功能。

1. **[MODIFY] [split.py](../../backend/modules/knowledge/split.py) `split_apply`** 改为单事务，任何一步失败都整体回滚。现状是先覆盖母卡短文，再逐张建子卡。已复现的问题与要求：
   - 子卡与母卡（含别名）同名时，会在母卡已被改成摘要之后才报错。改为写入前拒绝。
   - 子卡与已有卡片同名时报重名，不得悄悄挂上那张已有卡片。
   - 拆分后母卡手写段落的锁定丢失（`hand` 被写成空）。改为：原样留在母卡或移到子卡的手写段落仍记为手写。
   - 记录来源时须用 `material.source_entry` / `key_of`，不直接存材料条目，否则键不对。
   - 子卡正文里的 `[#n]` 须经 `citations.render` 变成出处链接，不得原样存入。
2. **[MODIFY] [store.py](../../backend/modules/knowledge/store.py)、[workspaces.py](../../backend/modules/knowledge/workspaces.py)、[mapping_store.py](../../backend/core/mapping_store.py)**：写入函数拆出接收 `conn` 的内部版本，原函数签名和行为不变。范围包括建卡、改名、分支操作、挂卡、`write_text`、合并、删除、`move_card`，以及 `transfer_mappings` / `migrate_target`。现在它们各开各的连接，在 `BEGIN IMMEDIATE` 里互相调用会等 30 秒后报 `database is locked`（已用 `merge_cards` 复现）。
3. `ensure_default_workspace_materialized` 自己开写事务并写磁盘，须在外层事务**之前**调用。`kg_runs` 同步若不在同一张表的事务里，须在提交后执行，失败时记录并提示，不影响已提交的图谱。

---

## 5. PR 4b-1：框架级「模块管理 › AI 工具」（含 MCP）与审批/焦点底座

### 5.1 后端框架层改动

1. **[MODIFY] [module_registry.py](../../backend/core/module_registry.py)**
   - 新增数据类：
     - `AgentToolSpec(name, group, access, destructive, default_enabled, default_policy, min_policy, label_zh, label_en, description_zh, description_en)`（其中 `min_policy="ask"` 的工具在后端校验与 UI 上均禁止降为 `auto`）。
     - `ToolApprovalSpec(title, summary, risk_level, warnings, operations, diffs, details)`（`risk_level` 取 `"normal" | "cross_workspace" | "destructive" | "locked_override"`）。
     - `ToolCallPlan(action, error="", approval=None, prepared_args=None, basis=None)`（`action` 取 `"run" | "approve" | "error"`）。`basis` 是干跑时所依据内容的指纹，由模块生成，写入时由模块在事务内核对，框架只负责原样传回。
   - 扩展 `AgentToolContext`：新增 `ui_context: dict[str, Any]` 与 `turn_state: dict[str, Any]`（单轮共享计数，如已自动跨区读卡数）。
   - 扩展 `ModuleAgentCapability`：新增 `tool_specs`、`default_shared_tool_overrides`、`prepare_tool_call`、`format_ui_context`（全为可选，旧模块零改动兼容）。
   - 扩展 `ModuleManifest.to_public_dict()`：增加 `has_mcp: bool` 与 `has_ai_tools: bool`。

2. **[NEW] `backend/core/agent_tool_policy.py`**
   - 统一汇总四类工具并管理覆盖配置：
     - 共享文件工具（`list_files`/`read_file`/`search_files`/`get_workspace_summary` 标 `read`/`auto`；`write_file`/`edit_file` 标 `write`/`auto`；`run_command` 标 `write`/`ask`）。
     - 共享材料检索工具（来自 `material_agent_tools.py`，仅对 `manifest.mapping_target is not None` 的模块装配）。
     - 模块专属 Agent 工具（来自 `manifest.agent.tool_specs()`，未声明时从 `list_tools()` 自动回退生成）。
     - 模块对外 MCP 工具（来自 `manifest.mcp().server.tools()`）。
   - 提供 `list_module_ai_tools(db, module_id)`、`update_module_agent_tool(...)`、`update_module_mcp_tool(...)`、`reset_module_ai_tools(db, module_id)`、`resolve_agent_tool_policy(db, module_id, tool_name)`、`is_mcp_tool_enabled(db, module_id, tool_name)`。

3. **[NEW] `backend/core/material_agent_tools.py`**（三步渐进式只读材料检索共享工具组）
   - 严格通过 [materials.py](../../backend/core/materials.py) 读取（零业务模块导入）：
     - `materials_list_sources(module?, kind?, container_id?)`（Step 1）：列来源与容器；三项都传时返回该容器目录树（`unit_key`、`label`、`page`、`state`、`item_count`）。同一本书在教材里有 `text_item`、`chapter_point`、`chapter` 三种材料，只给 `container_id` 分不清是哪种。
     - `materials_search_items(query, module, kind, container_id, unit_key?, limit=12)`（Step 2）：**必须先选定一本书**。框架没有搜索接口，只能用 `load_items` 读出条目再匹配，不限定书就要读遍所有书。同一轮内读过的条目缓存在 `turn_state`。在就绪单元内关键词检索，仅返紧凑摘要列表 `{item_id, source_type, match_level, container_id, container_title, unit_key, page, item_kind, snippet<=160}` + `total_matched`。
     - `materials_read_item(container_id, item_id, source_type, match_level, max_chars=4000)`（Step 3）：复用 `materials.item_detail` 读取分段正文并按 `max_chars` 截断。

4. **[MODIFY] [agent_tools.py](../../backend/core/agent_tools.py)**
   - `get_openai_tools` 新增可选 `db: HeronDB | None = None`：传入时装配共享文件 + 共享材料（若 `mapping_target`）+ 模块工具，并按 `agent_tool_policy` 剔除所有 `enabled=False` 的工具（真正省 token）；未传 `db` 时保持旧签名完全兼容。
   - `execute_tool` 透传 `ui_context` / `turn_state` 并接入 `material_agent_tools` 分发。

5. **[MODIFY] [agent_harness.py](../../backend/core/agent_harness.py)、[agent_run_manager.py](../../backend/core/agent_run_manager.py)、[chat_engines/base.py](../../backend/core/chat_engines/base.py)、[chat_engines/api.py](../../backend/core/chat_engines/api.py)**
   - 审批结果升级为 `ApprovalDecision(approved: bool, reason: str = "")`；新增 `request_tool_approval_decision(...)`，原 `request_tool_approval(...)` 保持返回 `bool` 向后兼容。
   - `agent_run_manager` 保存待审批信息时只留固定几个字段，会丢掉 `risk_level` / `warnings` / `operations` / `diffs`；`set_waiting_approval` 与 `_apply_event_state` 两处都要补上，否则刷新页面后审批卡缺内容。
   - `EngineTurn` / `start_run` / `run_agent_turn_stream` 新增可选 `ui_context: dict[str, Any] | None = None`；在 `build_llm_messages` 中**仅挂到当轮最后一条 `user` 消息末尾**（不写库、不动 `system_prompt`，`system_prompt` 与更早各轮的 Prompt Cache 不受影响；上一轮从其 `user` 消息起会失效一次，属于可接受的代价）。
   - 工具调用主循环接入 `resolve_agent_tool_policy` → `prepare_tool_call` → 统一审批门禁（带 `risk_level` / `warnings` / `operations` / `diffs` / 拒绝原因回传）→ 重新读取策略 → `execute_tool`。这一整段抽成**与引擎无关的一个函数**，4b-3 直接复用。若有效工具列表为空，发送请求时省略 `tools` 字段防止兼容接口报 400。

6. **[MODIFY] [mcp.py](../../backend/core/mcp.py)**（及 `quiz` / `past_papers` 的 MCP 入口透传）
   - `handle_jsonrpc` 与 `http_router` / `run_module` 接入 `mcp_tools.<module_id>` 过滤：禁用的工具不出现在 `tools/list`，调用时直接拒绝返回 `TOOL_DISABLED`。

7. **[MODIFY] [module_manager.py](../../backend/routers/module_manager.py) & [agent_chat.py](../../backend/routers/agent_chat.py)**
   - 新增：
     - `GET /api/modules-manager/modules/{module_id}/ai-tools`
     - `PATCH /api/modules-manager/modules/{module_id}/ai-tools`
     - `POST /api/modules-manager/modules/{module_id}/ai-tools/reset`
   - `ApproveCommandPayload` 增加可选 `reason: str = ""`；`StreamChatPayload` 增加可选 `ui_context: dict[str, Any] | None = None`。

### 5.2 前端框架层改动（PR 4b-1）

1. **[NEW] `frontend/src/modules/module_manager/ModuleAiToolsTab.tsx`** & **[MODIFY] [ModuleManagerPage.tsx](../../frontend/src/modules/module_manager/ModuleManagerPage.tsx)**
   - 模块详情页新增第 4 标签页 `detailTab = "ai_tools"`（`selectedModule.has_ai_tools` 时显示）。
   - 分三组展示：**模块内置 AI 工具**、**共享框架工具**（文件 + 材料检索）、**对外 MCP 工具（含客户端配置一键复制）**；每行含「只读/写入」与「强审」标签、启用开关、策略下拉（`auto` / `ask`，`min_policy === "ask"` 时锁定 `ask`），顶部提供「恢复默认」。
2. **[NEW] `frontend/src/components/framework/chat/ToolApprovalCard.tsx`** & **[MODIFY] [ChatMessageList.tsx](../../frontend/src/components/framework/chat/ChatMessageList.tsx)**
   - 替代原 `JSON.stringify` 审批展示，支持风险横幅（普通 / 跨区 / 破坏性 / 锁定段落）、警示条、结构化操作清单、可折叠轻量行级 diff 对比、以及「批准 / 拒绝 / 拒绝并附修改意见」交互（对旧版 `run_command` / `quiz` 优雅降级）。
   - **[MODIFY] [MessageCenter.tsx](../../frontend/src/components/framework/MessageCenter.tsx)**：它也能批准操作，但只显示标题和摘要。`risk_level` 不是 `normal` 时，去掉「允许」，只留「拒绝」与「去对话查看」。
3. **[MODIFY] [types.ts](../../frontend/src/components/framework/types.ts)、[AgentDockPanel.tsx](../../frontend/src/components/framework/AgentDockPanel.tsx)、[HarnessChatView.tsx](../../frontend/src/components/framework/HarnessChatView.tsx)、[useHarnessChatStream.ts](../../frontend/src/components/framework/chat/useHarnessChatStream.ts)、[ChatComposer.tsx](../../frontend/src/components/framework/chat/ChatComposer.tsx)、[api/modules.ts](../../frontend/src/api/modules.ts)、[api/agent.ts](../../frontend/src/api/agent.ts)、`frontend/src/i18n/locales/{zh,en}.ts`**
   - `ActiveWorkspaceRef` 增加可选 `uiContext?: Record<string, unknown>` 并透传至 `streamAgentChat`。
   - `handleApproveCommand(approvalId, approved, reason?)` 传递拒因。
   - `ChatComposer` 底栏命令策略与当前模块 `run_command` 策略双向同步。

---

## 6. PR 4b-2：知识图谱右侧栏 AI 对话窗、图谱工具集、复合变更单与可调跨区护栏

### 6.1 知识图谱工具清单（`backend/modules/knowledge/agent_tools.py`）

#### A. 只读工具（默认 `enabled=True, policy="auto"`）
| 工具名 | 功能与省 token 设计 | 跨区护栏 |
| --- | --- | --- |
| `kg_list_workspaces` | 列出所有图谱工作区（`id / title / slug / card_count / is_default`）与当前区标记。 | 无限制 |
| `kg_search_cards` | 当前区或跨区按标题/别名/正文搜索；**仅返紧凑列表** `{id, title, aliases, workspace_id, workspace_title, has_body, snippet?}`，不返全文。 | 受 `cross_workspace_search_enabled` 与 `cross_workspace_search_limit`（默认 10）约束 |
| `kg_get_card_neighborhood` | 读单卡邻域：标题、别名、所属区、所有分支与子卡 ID/标题、上级卡、入向关联卡、是否有短文（不含全文）。 | 允许查看跨区邻居摘要 |
| `kg_read_card` | 读单卡正文（按 `[B1, locked]` 编号段落返回以便精准编辑）与版本数，超过字符上限时按段落分页（`from_block`），并返回 `truncated` 与总段数，不在段落中间截断。 | 跨区读：`disabled` 拒绝 / `always_ask` 审批 / `capped_auto` 按 `turn_state` 计卡数（≤3）与字符上限（≤4000），超限弹审批 |
| `kg_get_card_materials` | 复用 `material.py` 返回卡片已映射材料清单（带 `[#1..N]` 编号、书名缩写、页码、引用状态），供改写或 `kg_split_card` 拆分使用。 | 同 `kg_read_card` |
| `kg_list_card_versions` | 返回历史版本元数据列表（`version_id / kind / created_at / preview`）。 | 同 `kg_read_card` |

> 另由框架自动装配 `materials_list_sources`、`materials_search_items`、`materials_read_item`（读取 `agent_guardrails.material_search_limit` / `material_read_max_chars`）。

#### B. 高频单点轻写工具
| 工具名 | 功能 | 默认策略 | 审批升级 |
| --- | --- | --- | --- |
| `kg_create_card` | 建卡（可选别名、初稿、直接挂入某分支）。 | `auto` | 跨区写 → 合并审批卡 |
| `kg_update_card_meta` | 改标题与别名（全库 `kg_card_names` 查重）。 | `auto` | 跨区写 → 合并审批卡 |
| `kg_manage_branch` | 单点分支操作：`create_branch` / `rename_branch` / `set_branch_kind` / `reorder_branches` / `place_card` / `remove_from_branch`。 | `auto` | 跨区写 → 合并审批卡 |
| `kg_move_card_workspace` | 移卡到另一工作区（调用 `workspaces.move_card`）。 | `ask`（`min_policy="ask"`） | 跨区合并审批卡 |
| `kg_write_card_body` | 写单卡短文：支持段落补丁（`edits`）或全文覆盖（`body_md`），经 `store.write_text` 写版本快照。全文覆盖要求本轮已读完该卡**全部**段落，否则拒绝，防止长卡片丢掉后半篇。出处规则见 6.1 D。 | `ask`（`min_policy="ask"`） | 干跑检测全文覆盖长文、触碰 [updates.py](../../backend/modules/knowledge/updates.py) 的 `split` 锁定段落（`locked_override`）、跨区写，统一合并单张 diff 审批卡 |

#### C. 复合变更单 & 强审破坏性工具（`min_policy = "ask"`，不可降为 `auto`）
- **`kg_apply_changes`**：接收 `summary` + `operations[]`（支持 `create_card` 含 `temp_id`、`update_card_meta`、`write_card_body`、`create_branch` 含 `temp_id`、`update_branch`、`delete_branch`、`place_card`、`remove_from_branch`、`move_card_workspace`、`merge_cards`、`delete_card`）。
  - `prepare_tool_call` 先在内存干跑：查重名、防成环、跨区写校验（`disabled` 时直接报校验错误不弹窗）、锁定段落检测、删除影响统计 → 输出 **1 张汇总审批卡**（含跨区授权警示 + 破坏性/锁定警示 + 操作清单 + 全部短文 diff）。
  - 批准后调用 `store.apply_batch_changes(...)` 在单个 SQLite `BEGIN IMMEDIATE` 事务中先核对 `basis` 再原子执行，失败整批回滚，短文变动全部写 `kg_card_versions`。
- **`kg_split_card`**（承接 4a `SplitCardDialog` 移交项）：接收 `card_id`、`parent_summary`、`parent_items`、`children[{title, body, items}]`、`branch_title`。预检冲突/跨区/锁定并弹强制审批卡，批准后复用 4b-0 修好的 [split.py](../../backend/modules/knowledge/split.py) 的 `split_apply` 落库、迁映射、留版本并同步 `kg_runs`。
- **`kg_delete_card`** / **`kg_delete_branch`** / **`kg_merge_cards`**：均锁定 `min_policy="ask"`，展示删除/合并影响面，复用 [store.py](../../backend/modules/knowledge/store.py) 对应方法。**能否撤销要如实写在审批卡上**：
  - 删卡会连 `kg_card_versions` 一起删除，撤销凭证只在内存里，重启应用后失效。工具结果带回 `undo_token`，对话里的结果卡显示「撤销删除」，调用现有恢复接口；审批卡写明“重启应用前可以撤销”。变更单里的删除同样逐张给出凭证。
  - 删分支与合并卡片没有撤销，审批卡写明“不能撤销”。合并前须像现有接口一样先调用 `Material.keep_sources(always=True)`，两张卡的旧短文才会留在版本里。

#### D. 所有写入共同遵守的规则
- **批准后重新核对**：审批没有时限，其间用户可能改过图谱。`basis` 覆盖涉及卡片的短文、标题、别名、所属区、分支及其卡片，以及引用到的材料条目。写入事务内任一项不一致，返回 `PLAN_STALE` 且不写入，由模型重新读取后再提交；不自动合并。`auto` 执行的操作也走同一核对。
- **材料编号先换成条目键**：`[#n]` 只在一次读取内有效。`prepare_tool_call` 时就换成 `<书>/<条目>`，等待期间编号变动不会引错。
- **沿用 ADR-016 的出处检查**：引用不存在的条目、丢失原有出处的写入一律拒绝，`edits` 与 `body_md` 同样检查。整篇覆盖确实要去掉某条出处时，须在参数里列明，并显示在审批卡上。
- **记录来源**：参照 `runs._put_on_card` 写 `sources`。AI 写的新段落不算手写；未改动的手写段落保持手写；经批准改写的锁定段落**仍然锁定**。

### 6.2 知识图谱后端与前端改动（PR 4b-2）

1. **[MODIFY] [store.py](../../backend/modules/knowledge/store.py)**：新增单事务原子落库函数 `apply_batch_changes(db, operations, *, default_workspace_id)`（所有 `kg_*` 写入仍严格收口在 `store.py`）。
2. **[NEW] `backend/modules/knowledge/agent_tools.py`**：实现 16 个工具的 Schema、`tool_specs`、`prepare_tool_call`、`execute_tool` 以及 `format_ui_context`（总长 ≤ 300 字符，按优先级填：当前工作区名 → 中心卡 id/标题 → 分支名 → 已展开卡 id/标题。长标题先缩短，放不下的卡只写“另有 N 张”，不截断 id）。
3. **[MODIFY] [manifest.py](../../backend/modules/knowledge/manifest.py)**：开启 `supports_agent_dock=True`，挂接上述 `agent` 能力与 `default_shared_tool_overrides={"write_file": {"enabled": False}, "edit_file": {"enabled": False}, "run_command": {"enabled": False}}`，扩充 `preset_goals`（含拆分长卡、梳理分支）。
4. **[MODIFY] [ai.py](../../backend/modules/knowledge/ai.py)**：在 `get_settings`/`save_settings` 中支持 `agent_guardrails` 校验与范围夹紧。
5. **[MODIFY] [moduleRegistry.ts](../../frontend/src/moduleRegistry.ts)**：`knowledge` 改为 `usesAgentDock: true`。
   - 图谱对话在 4b-3 之前只能选 API 引擎：由模块声明支持的引擎，前端禁用 Claude Code 并说明原因，默认引擎是 Claude Code 时自动改用 API；后端 `POST /sessions` 与 `PATCH /sessions/{id}` 同样拒绝。
6. **[MODIFY] [KnowledgePage.tsx](../../frontend/src/modules/knowledge/KnowledgePage.tsx)**：
   - 接入 `onActiveWorkspaceChange`（`workspaceId = activeWorkspaceId` + `uiContext = { view, center_card_id, open_card_ids }`，用标量依赖稳定化防编辑打字触发会话重拉）。
   - 监听 `heron:workspace-mutated`（`detail.moduleType === "knowledge"`）：自动刷新图谱与侧栏计数，并增量刷新 `openCards` 正文——**对存在未保存草稿（`draft !== undefined && draft !== body`）的卡绝不静默覆盖**；若中心卡被删则平滑回退。
7. **[MODIFY] [MappingSettings.tsx](../../frontend/src/modules/knowledge/mapping/MappingSettings.tsx)**：新增「AI 对话与跨区护栏」调参分区（与 `KnowledgeSettingsPanel` 共用）+ 一键恢复默认。
8. **[NEW] ADR**：说明用户逐次批准后可以改写锁定段落，修订 ADR-016 第 3 条，并在 ADR-016 与索引中互相链接。

---

## 7. PR 4b-3：把图谱工具接给 Claude Code 引擎

**现状**：Claude Code 能写短文，是因为 HeronLab 把材料放进提示词，它只返回文字，由 HeronLab 存库（[text_models.py](../../backend/core/text_models.py)，没有任何工具）。对话则要它自己查卡片、改卡片，而 [claude_code.py](../../backend/core/chat_engines/claude_code.py) 只开放了读文件。`ADR-010` 规定先接入审批流程，才能开放写入或模块工具。

**前提**：4b-2 的工具已在 API 引擎上经用户验收。

1. **先做小验证，不通过就停下来重新讨论**：
   - `--restricted`、`--strict-mcp-config` 与 `--mcp-config` 能否同时使用，`dontAsk` 下能否只放行指定的 MCP 工具。
   - 等待审批时调用会不会超时。按[官方文档](https://code.claude.com/docs/en/mcp.md)，HTTP 服务器的调用默认 5 分钟没有响应就失败，可以用该服务器的 `timeout` 放宽；须实测等待 30 分钟以上再批准。
   - `--resume` 续接后工具是否仍可用；取消对话时，等待中的审批是否一并结束。
2. **工具通道**：由正在运行的后端提供本机 HTTP MCP 入口，只在一次对话运行期间有效，用一次性令牌绑定会话、模块与工作区，运行结束即失效。不用 `heron-backend mcp <模块>` 那种独立进程，因为它碰不到主程序里的审批与事件。配置写入临时文件，用后删除。
3. **同一套规则**：工具列表与调用都走 4b-1 抽出的公共函数，开关、策略、护栏、`basis` 核对、审批卡与 `workspace_mutated` 和 API 引擎一致。只放行 HeronLab 的工具，不开放 Claude Code 自带的写文件与命令工具。
4. **界面**：事件翻译去掉 MCP 工具名前缀，沿用同一张工具卡与审批卡；把图谱的引擎限制放开；画布焦点附在当轮提示词末尾。
5. **文档**：更新 `ADR-010` 第 4 条与 `MIN_VERSION`（若所需参数要求更高版本）。

---

## 8. 关键坑点与门禁约束

1. **老库只读零副作用（`DATA_SCHEMA.md` 铁律 2）**：`/api/agent/tree` 等只读探测绝不建目录或写库；仅在创建会话 / 写 `Agents.md` / 写图谱时惰性物化默认工作区。
2. **模块边界零违规（[test_module_contract.py](../../tests/test_module_contract.py)）**：`backend/core/` 绝不导入或硬编码业务模块名；图谱读材料只经 `materials.py` 共享工具。
3. **空 `tools` 数组保护**：模块全部工具被关时省略请求中的 `tools` 字段，防兼容网关返回 HTTP 400。
4. **Prompt Cache 保护**：动态焦点 `ui_context` 仅瞬态追加至当轮最后一条 `user` 消息，绝不改动 `system_prompt`。
5. **CSS / i18n 契约**：新增组件严格复用全局 token 与控件样式，零硬编码色值/字体，中英 `zh.ts`/`en.ts` 键同步补齐。
6. **并发编辑防丢稿**：`KnowledgePage` 响应 `heron:workspace-mutated` 刷新 `openCards` 时，必须保留用户仍在编辑框中未保存的 `draft`，不可直接覆盖。用户随后保存这份草稿时，若短文已被 AI 改过，须先提示，不能悄悄盖掉。
7. **事务里不再开第二个连接**：批量写入只调用接收 `conn` 的版本。
8. **文档同步**：按 [MAINTENANCE.md](../MAINTENANCE.md) 随各 PR 更新模块 `README.md`、`project_architecture.md`、`project_state.md`、`UNRELEASED.md` 与 `NEW_MODULE.md`（新增的模块声明项）。

---

## 9. 验证计划

### PR 4b-0 门禁
- `tests/test_knowledge_split_and_assets.py` 新增：子卡与母卡同名、与已有卡同名、中途失败整体回滚、手写段落仍锁定、`[#n]` 变成链接、来源键正确。
- 回归必过：`test_knowledge_graph.py`、`test_knowledge_workspaces.py`、`test_card_material.py`、`test_knowledge_mappings_store.py`。

### PR 4b-1 门禁
- 后端新增单测：`tests/test_agent_tool_policy.py`、`tests/test_material_agent_tools.py`、`tests/test_mcp_tool_policy.py`
- 回归必过：`test_module_contract.py`、`test_data_contract_invariants.py`、`test_materials_and_review.py`、`test_agent_sessions.py`、`test_agent_background_runs.py`、`test_quiz_mcp.py`、`test_past_papers.py`、`test_css_contract.py`、`test_i18n_keys.py`
- 前端：`npm run build` + 新增 `frontend/ui-tests/module-ai-tools.test.mjs` + `sessions.test.mjs`

- 重点用例：全局“禁用命令”升级后仍禁用；等待审批期间关闭工具则不执行；刷新页面后审批卡内容完整；消息中心不能直接批准高风险操作；当前轮超过 4000 字符的工具结果能完整送达；不指定书时材料搜索被拒绝。

### PR 4b-2 门禁
- 重点用例：等待审批期间卡片被改则返回 `PLAN_STALE` 且不写入；变更单含合并、移区、删除时中途失败整批回滚；未读完的长卡片拒绝全文覆盖；丢失出处与引用不存在的条目被拒绝；批准改写后的锁定段落仍锁定；删卡后可在对话里撤销；图谱会话不能使用 Claude Code。
- 后端新增单测：`tests/test_knowledge_agent_tools.py`、`tests/test_knowledge_batch_changes.py`、`tests/test_knowledge_cross_ws_guardrails.py`
- 全量后端回归：`.venv/bin/python -m pytest -v`
- 前端：`npm run build` + 新增 `frontend/ui-tests/knowledge-agent-dock.test.mjs`（伪造 `/engines` 与 `/stream`，零真实额度）+ `npm run test:ui`
- 人工核验前在 Windows 本机执行完整打包（前端 build → `build_sidecar.py` → `tauri build`）并对照验收清单核验。

### PR 4b-3 门禁
- 后端：用假的 Claude Code 程序测试令牌过期、越权访问其他工作区、关闭的工具、批准、拒绝、取消与超时，零真实额度。
- 回归必过：`test_chat_engines.py`、`test_local_access.py`、`test_agent_background_runs.py`、`frontend/ui-tests/chat-engine.test.mjs`。
- 第 7 节第 1 条的小验证需要在 Windows 本机用真实 Claude Code 做，会用到少量订阅额度，做之前先告诉用户。
