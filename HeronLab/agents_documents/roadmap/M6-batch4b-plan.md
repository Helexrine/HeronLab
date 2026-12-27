# M6 Batch 4b 代码级落地方案：框架级 AI 工具管理（含 MCP）与知识图谱 AI 对话窗

> **前置状态**：M6 Batch 1–3 与 Batch 4a Round 1（PR #83）已合入 `master`；Batch 4a Round 2（PR #84，`feat/m6-batch4a-r2`）CI 全绿待合入。本方案规划 **Batch 4b**，按两个独立 PR 依次落地（**零 SQLite Schema 变更**，100% 遵循 [DATA_SCHEMA.md](../DATA_SCHEMA.md)、`ADR-005`、`ADR-014`、`ADR-016` 与 [test_module_contract.py](../../tests/test_module_contract.py) 契约红线）。总设计见 [M6-knowledge-graph-v2-and-notifications.md](M6-knowledge-graph-v2-and-notifications.md)。

---

## 1. 目标与已对齐的核心决策

| 维度 | 已拍板方案 |
| --- | --- |
| **交付拆分** | 拆为 2 个独立 PR：**PR 4b-1**（框架级「模块管理 › AI 工具」含 MCP + 单工具策略 + 升级通用审批卡 + 动态上下文与共享渐进式材料检索底座）→ **PR 4b-2**（知识图谱右侧栏 AI 对话窗 + 完整图谱工具集 + `kg_apply_changes` 原子变更单 + 拆分工具 + 可调跨区护栏）。 |
| **MCP 纳管范围** | 4b 在框架层统一纳管**现有**声明了 `ModuleManifest.mcp` 的模块（`quiz`、`past_papers`）：单工具开关实时作用于 `tools/list` 与 `tools/call` + 客户端配置复制；暂不为知识图谱新增对外 MCP Server。 |
| **工具管理 UI 与作用域** | 模块详情页新增第 4 个标签页 **`AI 工具`**（仅对支持 Agent 或 MCP 的模块显示）。每个工具提供「启用开关（关=从模型 Tool Schema 剔除省 token）+ 执行策略（`auto` / `ask`，破坏性工具锁定下限为 `ask`）」。共享框架工具按**模块独立配置**（知识图谱默认关闭 `write_file`/`edit_file`/`run_command`），且对话底栏原 `commandPolicy` 与当前模块的 `run_command` 策略双向联动。 |
| **审批卡升级** | 框架升级通用 `ToolApprovalCard`：展示风险等级徽章（普通 / 跨区写 / 破坏性 / 锁定段落警示）、结构化操作清单、可折叠前后行级 diff，并支持「批准 / 拒绝 / 拒绝并附修改意见」（原因透传回 `tool_result`）。 |
| **复合变更单机制** | **显式原子工具 `kg_apply_changes` + 高频单点轻工具并存**。多步编排走 `kg_apply_changes`：后端先干跑校验（重名/成环/跨区/锁定/删除影响）→ 生成单张汇总审批卡 → 批准后在单个 SQLite `BEGIN IMMEDIATE` 事务中原子执行并写 `kg_card_versions` 快照。 |
| **ADR-016 锁定段落** | 默认保护手改/锁定段落；当用户明确要求改写且 AI 显式提交变更时，弹出**强制审批卡**醒目标注「将修改手写/锁定段落」并展示 diff，用户批准后放行并自动写入 `kg_card_versions` 快照。 |
| **渐进式材料检索** | 做成**框架共享只读工具组**（`backend/core/material_agent_tools.py`），自动装配给声明了 `mapping_target` 的模块（知识图谱、考纲等），在对应模块的「AI 工具」页可独立开关。 |
| **AI 辅助拆分短文** | 由当前对话模型直接规划拆分，提供只读 `kg_get_card_materials`（取编号 `[#1..N]` 条目）+ 强审写工具 `kg_split_card`（复用 [split.py](../../backend/modules/knowledge/split.py) 的 `split_apply` 完成映射迁移、版本留底与 `kg_runs` 同步），避免套娃调用后端小模型。 |
| **动态焦点与跨区归属** | 右侧栏会话始终绑定左侧栏当前 `activeWorkspaceId`；每轮通过 `StreamChatPayload.ui_context` 瞬态注入 `< 100 token` 画布焦点（不落库历史）；AI 写库后经 `workspace_mutated` 自动无感刷新图谱且保留未保存的手工编辑草稿。 |
| **跨区护栏默认值** | 跨区搜索默认开（紧凑列表，上限 `10`）；跨区读全文默认 `capped_auto`（单轮最多 `3` 卡 / `4000` 字，超限触发审批，可切 `always_ask` / `disabled`）；跨区写默认 `ask`（单张合并审批卡，可切 `disabled` / `auto`，破坏性仍强审）；**全部参数在知识图谱设置页开放手动调试**。 |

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
            MOD-->>HAR: "ToolCallPlan(action=approve, approval, prepared_args)"
            HAR->>UI: "SSE tool_approval_required (risk, warnings, ops, diffs)"
            UI-->>HAR: "POST /approve-tool {approved, reason?}"
            alt approved == true
                HAR->>MOD: "execute_tool(ctx, name, prepared_args)"
                MOD-->>HAR: "JSON {ok, workspace_mutated: true}"
                HAR->>UI: "SSE tool_result + SSE workspace_mutated"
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

**架构亮点（避免子线程异步桥接死锁）**：现有 `quiz` 模块是在 `asyncio.to_thread` 的子线程里用 `run_coroutine_threadsafe` 调回主循环等审批。4b-1 在 [module_registry.py](../../backend/core/module_registry.py) 的 `ModuleAgentCapability` 新增可选 `prepare_tool_call` 钩子，让 [agent_harness.py](../../backend/core/agent_harness.py) 在异步主循环里透明完成「干跑校验 → 风险升级 → 弹窗审批 → 放行落库」，同时 100% 向下兼容 `quiz` 现有实现。

---

## 3. 数据存储与契约设计（零 SQLite Schema 变更）

遵循 [DATA_SCHEMA.md](../DATA_SCHEMA.md)，**不新增表、不加列**，复用既有配置表：

### 3.1 `global_settings` 表（框架级工具策略）

| `key` | 存储 JSON 格式 | 说明 |
| --- | --- | --- |
| `agent_tools.<module_id>` | `{"<tool_name>": {"enabled": true, "policy": "auto" \| "ask"}}` | 仅存用户改过的差量覆盖；未写入项实时回退到工具注册元数据里的 `default_enabled` / `default_policy`。 |
| `mcp_tools.<module_id>` | `{"<tool_name>": {"enabled": true}}` | MCP 单工具开关覆盖；关闭后 `tools/list` 隐藏该工具，`tools/call` 返回 `McpToolError("TOOL_DISABLED", ...)`（HTTP 与 stdio 双通道同步生效）。 |

- **`run_command` 双向联动**：对话底栏原 `commandPolicy`（`disabled` / `ask` / `auto`）与当前模块的 `agent_tools.<module_id>.run_command` 实时同步（`disabled` ↔ `enabled=false`；`ask` ↔ `enabled=true, policy="ask"`；`auto` ↔ `enabled=true, policy="auto"`），消除两处入口冲突。

### 3.2 `tool_settings` 表（`module_id = "knowledge"` 扩展字段）

在 [backend/modules/knowledge/ai.py](../../backend/modules/knowledge/ai.py) 的 `get_settings()` / `save_settings()` 默认字典中新增 `agent_guardrails` 对象（老库读取时自动补全默认值）：

```python
DEFAULT_AGENT_GUARDRAILS = {
    "cross_workspace_search_enabled": True,      # 允许跨区紧凑搜索
    "cross_workspace_search_limit": 10,          # 跨区搜索单次上限 (1..50)
    "cross_workspace_read_mode": "capped_auto",  # "capped_auto" | "always_ask" | "disabled"
    "cross_workspace_read_max_cards": 3,         # 单轮自动跨区读全文卡数上限 (1..20)
    "cross_workspace_read_max_chars": 4000,      # 单次跨区读全文字符上限 (500..24000)
    "cross_workspace_write_mode": "ask",         # "ask" | "disabled" | "auto"（破坏性仍强审）
    "material_search_limit": 12,                 # 材料摘要搜索上限 (1..50)
    "material_read_max_chars": 4000,             # 单条材料详情阅读字符上限 (500..24000)
    "focus_max_open_cards": 6,                   # 动态焦点最多附带已展开卡数 (1..12)
}
```

---

## 4. PR 4b-1：框架级「模块管理 › AI 工具」（含 MCP）与审批/焦点底座

### 4.1 后端框架层改动

1. **[MODIFY] [module_registry.py](../../backend/core/module_registry.py)**
   - 新增数据类：
     - `AgentToolSpec(name, group, access, destructive, default_enabled, default_policy, min_policy, label_zh, label_en, description_zh, description_en)`（其中 `min_policy="ask"` 的工具在后端校验与 UI 上均禁止降为 `auto`）。
     - `ToolApprovalSpec(title, summary, risk_level, warnings, operations, diffs, details)`（`risk_level` 取 `"normal" | "cross_workspace" | "destructive" | "locked_override"`）。
     - `ToolCallPlan(action, error="", approval=None, prepared_args=None)`（`action` 取 `"run" | "approve" | "error"`）。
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
     - `materials_list_sources(kind?, container_id?)`（Step 1）：列来源与容器；传 `container_id` 时返回该容器目录树（`unit_key`、`label`、`page`、`state`、`item_count`）。
     - `materials_search_items(query, container_id?, unit_key?, limit=12)`（Step 2）：在就绪单元内关键词检索，仅返紧凑摘要列表 `{item_id, source_type, match_level, container_id, container_title, unit_key, page, item_kind, snippet<=160}` + `total_matched`。
     - `materials_read_item(container_id, item_id, source_type?, match_level?, max_chars=4000)`（Step 3）：复用 `materials.item_detail` 读取分段正文并按 `max_chars` 截断。

4. **[MODIFY] [agent_tools.py](../../backend/core/agent_tools.py)**
   - `get_openai_tools` 新增可选 `db: HeronDB | None = None`：传入时装配共享文件 + 共享材料（若 `mapping_target`）+ 模块工具，并按 `agent_tool_policy` 剔除所有 `enabled=False` 的工具（真正省 token）；未传 `db` 时保持旧签名完全兼容。
   - `execute_tool` 透传 `ui_context` / `turn_state` 并接入 `material_agent_tools` 分发。

5. **[MODIFY] [agent_harness.py](../../backend/core/agent_harness.py)、[agent_run_manager.py](../../backend/core/agent_run_manager.py)、[chat_engines/base.py](../../backend/core/chat_engines/base.py)、[chat_engines/api.py](../../backend/core/chat_engines/api.py)**
   - 审批结果升级为 `ApprovalDecision(approved: bool, reason: str = "")`；新增 `request_tool_approval_decision(...)`，原 `request_tool_approval(...)` 保持返回 `bool` 向后兼容。
   - `EngineTurn` / `start_run` / `run_agent_turn_stream` 新增可选 `ui_context: dict[str, Any] | None = None`；在 `build_llm_messages` 中**仅挂到当轮最后一条 `user` 消息末尾**（不写库、不动 `system_prompt` 以保护 Prompt Cache）。
   - 工具调用主循环接入 `resolve_agent_tool_policy` → `prepare_tool_call` → 统一审批门禁（带 `risk_level` / `warnings` / `operations` / `diffs` / 拒绝原因回传）→ `execute_tool`。若有效工具列表为空，发送请求时省略 `tools` 字段防止兼容接口报 400。

6. **[MODIFY] [mcp.py](../../backend/core/mcp.py)**（及 `quiz` / `past_papers` 的 MCP 入口透传）
   - `handle_jsonrpc` 与 `http_router` / `run_module` 接入 `mcp_tools.<module_id>` 过滤：禁用的工具不出现在 `tools/list`，调用时直接拒绝返回 `TOOL_DISABLED`。

7. **[MODIFY] [module_manager.py](../../backend/routers/module_manager.py) & [agent_chat.py](../../backend/routers/agent_chat.py)**
   - 新增：
     - `GET /api/modules-manager/modules/{module_id}/ai-tools`
     - `PATCH /api/modules-manager/modules/{module_id}/ai-tools`
     - `POST /api/modules-manager/modules/{module_id}/ai-tools/reset`
   - `ApproveCommandPayload` 增加可选 `reason: str = ""`；`StreamChatPayload` 增加可选 `ui_context: dict[str, Any] | None = None`。

### 4.2 前端框架层改动（PR 4b-1）

1. **[NEW] `frontend/src/modules/module_manager/ModuleAiToolsTab.tsx`** & **[MODIFY] [ModuleManagerPage.tsx](../../frontend/src/modules/module_manager/ModuleManagerPage.tsx)**
   - 模块详情页新增第 4 标签页 `detailTab = "ai_tools"`（`selectedModule.has_ai_tools` 时显示）。
   - 分三组展示：**模块内置 AI 工具**、**共享框架工具**（文件 + 材料检索）、**对外 MCP 工具（含客户端配置一键复制）**；每行含「只读/写入」与「强审」标签、启用开关、策略下拉（`auto` / `ask`，`min_policy === "ask"` 时锁定 `ask`），顶部提供「恢复默认」。
2. **[NEW] `frontend/src/components/framework/chat/ToolApprovalCard.tsx`** & **[MODIFY] [ChatMessageList.tsx](../../frontend/src/components/framework/chat/ChatMessageList.tsx)**
   - 替代原 `JSON.stringify` 审批展示，支持风险横幅（普通 / 跨区 / 破坏性 / 锁定段落）、警示条、结构化操作清单、可折叠轻量行级 diff 对比、以及「批准 / 拒绝 / 拒绝并附修改意见」交互（对旧版 `run_command` / `quiz` 优雅降级）。
3. **[MODIFY] [types.ts](../../frontend/src/components/framework/types.ts)、[AgentDockPanel.tsx](../../frontend/src/components/framework/AgentDockPanel.tsx)、[HarnessChatView.tsx](../../frontend/src/components/framework/HarnessChatView.tsx)、[useHarnessChatStream.ts](../../frontend/src/components/framework/chat/useHarnessChatStream.ts)、[ChatComposer.tsx](../../frontend/src/components/framework/chat/ChatComposer.tsx)、[api/modules.ts](../../frontend/src/api/modules.ts)、[api/agent.ts](../../frontend/src/api/agent.ts)、`frontend/src/i18n/locales/{zh,en}.ts`**
   - `ActiveWorkspaceRef` 增加可选 `uiContext?: Record<string, unknown>` 并透传至 `streamAgentChat`。
   - `handleApproveCommand(approvalId, approved, reason?)` 传递拒因。
   - `ChatComposer` 底栏命令策略与当前模块 `run_command` 策略双向同步。

---

## 5. PR 4b-2：知识图谱右侧栏 AI 对话窗、图谱工具集、复合变更单与可调跨区护栏

### 5.1 知识图谱工具清单（`backend/modules/knowledge/agent_tools.py`）

#### A. 只读工具（默认 `enabled=True, policy="auto"`）
| 工具名 | 功能与省 token 设计 | 跨区护栏 |
| --- | --- | --- |
| `kg_list_workspaces` | 列出所有图谱工作区（`id / title / slug / card_count / is_default`）与当前区标记。 | 无限制 |
| `kg_search_cards` | 当前区或跨区按标题/别名/正文搜索；**仅返紧凑列表** `{id, title, aliases, workspace_id, workspace_title, has_body, snippet?}`，不返全文。 | 受 `cross_workspace_search_enabled` 与 `cross_workspace_search_limit`（默认 10）约束 |
| `kg_get_card_neighborhood` | 读单卡邻域：标题、别名、所属区、所有分支与子卡 ID/标题、上级卡、入向关联卡、是否有短文（不含全文）。 | 允许查看跨区邻居摘要 |
| `kg_read_card` | 读单卡正文（按 `[B1, locked]` 编号段落返回以便精准编辑）与版本数，按字符上限截断。 | 跨区读：`disabled` 拒绝 / `always_ask` 审批 / `capped_auto` 按 `turn_state` 计卡数（≤3）与字符上限（≤4000），超限弹审批 |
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
| `kg_write_card_body` | 写单卡短文：支持段落补丁（`edits`）或全文覆盖（`body_md`），经 `store.write_text` 写版本快照。 | `ask`（`min_policy="ask"`） | 干跑检测全文覆盖长文、触碰 [updates.py](../../backend/modules/knowledge/updates.py) 的 `split` 锁定段落（`locked_override`）、跨区写，统一合并单张 diff 审批卡 |

#### C. 复合变更单 & 强审破坏性工具（`min_policy = "ask"`，不可降为 `auto`）
- **`kg_apply_changes`**：接收 `summary` + `operations[]`（支持 `create_card` 含 `temp_id`、`update_card_meta`、`write_card_body`、`create_branch` 含 `temp_id`、`update_branch`、`delete_branch`、`place_card`、`remove_from_branch`、`move_card_workspace`、`merge_cards`、`delete_card`）。
  - `prepare_tool_call` 先在内存干跑：查重名、防成环、跨区写校验（`disabled` 时直接报校验错误不弹窗）、锁定段落检测、删除影响统计 → 输出 **1 张汇总审批卡**（含跨区授权警示 + 破坏性/锁定警示 + 操作清单 + 全部短文 diff）。
  - 批准后调用 `store.apply_batch_changes(...)` 在单个 SQLite `BEGIN IMMEDIATE` 事务中原子执行，失败整批回滚，短文变动全部写 `kg_card_versions`。
- **`kg_split_card`**（承接 4a `SplitCardDialog` 移交项）：接收 `card_id`、`parent_summary`、`parent_items`、`children[{title, body, items}]`、`branch_title`。预检冲突/跨区/锁定并弹强制审批卡，批准后直接复用 [split.py](../../backend/modules/knowledge/split.py) 的 `split_apply` 落库、迁映射、留版本并同步 `kg_runs`。
- **`kg_delete_card`** / **`kg_delete_branch`** / **`kg_merge_cards`**：均锁定 `min_policy="ask"`，展示删除/合并影响面，复用 [store.py](../../backend/modules/knowledge/store.py) 对应方法保留撤销/版本安全网。

### 5.2 知识图谱后端与前端改动（PR 4b-2）

1. **[MODIFY] [store.py](../../backend/modules/knowledge/store.py)**：新增单事务原子落库函数 `apply_batch_changes(db, operations, *, default_workspace_id)`（所有 `kg_*` 写入仍严格收口在 `store.py`）。
2. **[NEW] `backend/modules/knowledge/agent_tools.py`**：实现 15 个工具的 Schema、`tool_specs`、`prepare_tool_call`、`execute_tool` 以及 `format_ui_context`（硬截断 ≤ 300 字符 ≈ < 100 token，含当前工作区名、中心卡 id/标题/分支名、若跨区标出其工作区名、已展开卡 id/标题）。
3. **[MODIFY] [manifest.py](../../backend/modules/knowledge/manifest.py)**：开启 `supports_agent_dock=True`，挂接上述 `agent` 能力与 `default_shared_tool_overrides={"write_file": {"enabled": False}, "edit_file": {"enabled": False}, "run_command": {"enabled": False}}`，扩充 `preset_goals`（含拆分长卡、梳理分支）。
4. **[MODIFY] [ai.py](../../backend/modules/knowledge/ai.py)**：在 `get_settings`/`save_settings` 中支持 `agent_guardrails` 校验与范围夹紧。
5. **[MODIFY] [moduleRegistry.ts](../../frontend/src/moduleRegistry.ts)**：`knowledge` 改为 `usesAgentDock: true`。
6. **[MODIFY] [KnowledgePage.tsx](../../frontend/src/modules/knowledge/KnowledgePage.tsx)**：
   - 接入 `onActiveWorkspaceChange`（`workspaceId = activeWorkspaceId` + `uiContext = { view, center_card_id, open_card_ids }`，用标量依赖稳定化防编辑打字触发会话重拉）。
   - 监听 `heron:workspace-mutated`（`detail.moduleType === "knowledge"`）：自动刷新图谱与侧栏计数，并增量刷新 `openCards` 正文——**对存在未保存草稿（`draft !== undefined && draft !== body`）的卡绝不静默覆盖**；若中心卡被删则平滑回退。
7. **[MODIFY] [MappingSettings.tsx](../../frontend/src/modules/knowledge/mapping/MappingSettings.tsx)**：新增「AI 对话与跨区护栏」调参分区（与 `KnowledgeSettingsPanel` 共用）+ 一键恢复默认。

---

## 6. 关键坑点与门禁约束

1. **老库只读零副作用（`DATA_SCHEMA.md` 铁律 2）**：`/api/agent/tree` 等只读探测绝不建目录或写库；仅在创建会话 / 写 `Agents.md` / 写图谱时惰性物化默认工作区。
2. **模块边界零违规（[test_module_contract.py](../../tests/test_module_contract.py)）**：`backend/core/` 绝不导入或硬编码业务模块名；图谱读材料只经 `materials.py` 共享工具。
3. **空 `tools` 数组保护**：模块全部工具被关时省略请求中的 `tools` 字段，防兼容网关返回 HTTP 400。
4. **Prompt Cache 保护**：动态焦点 `ui_context` 仅瞬态追加至当轮最后一条 `user` 消息，绝不改动 `system_prompt`。
5. **CSS / i18n 契约**：新增组件严格复用全局 token 与控件样式，零硬编码色值/字体，中英 `zh.ts`/`en.ts` 键同步补齐。
6. **并发编辑防丢稿**：`KnowledgePage` 响应 `heron:workspace-mutated` 刷新 `openCards` 时，必须保留用户仍在编辑框中未保存的 `draft`，不可直接覆盖。

---

## 7. 验证计划

### PR 4b-1 门禁
- 后端新增单测：`tests/test_agent_tool_policy.py`、`tests/test_material_agent_tools.py`、`tests/test_mcp_tool_policy.py`
- 回归必过：`test_module_contract.py`、`test_data_contract_invariants.py`、`test_materials_and_review.py`、`test_agent_sessions.py`、`test_agent_background_runs.py`、`test_quiz_mcp_server.py`、`test_past_papers.py`、`test_css_contract.py`、`test_i18n_keys.py`
- 前端：`npm run build` + 新增 `frontend/ui-tests/module-ai-tools.test.mjs` + `sessions.test.mjs`

### PR 4b-2 门禁
- 后端新增单测：`tests/test_knowledge_agent_tools.py`、`tests/test_knowledge_batch_changes.py`、`tests/test_knowledge_cross_ws_guardrails.py`
- 全量后端回归：`.venv/bin/python -m pytest -v`
- 前端：`npm run build` + 新增 `frontend/ui-tests/knowledge-agent-dock.test.mjs`（伪造 `/engines` 与 `/stream`，零真实额度）+ `npm run test:ui`
- 人工核验前在 Windows 本机执行完整打包（前端 build → `build_sidecar.py` → `tauri build`）并对照验收清单核验。
