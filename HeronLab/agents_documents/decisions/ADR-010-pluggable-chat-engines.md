# ADR-010: 对话引擎可替换，Claude Code 以官方程序方式接入

- **Status**: Accepted
- **Date**: 2026-12-22
- **Scope**: `backend/core/chat_engines/`, `backend/core/agent_run_manager.py`, `backend/core/process_tree.py`, `chat_sessions`

## 背景（Context）

对话原先只能走 OpenAI 兼容 API。用户希望用自己已有的 Claude 订阅（通过 Claude Code）对话，后续还可能接入 Antigravity。这些工具自带执行循环、上下文和登录，不能当作又一个 LLM Profile。

## 决策（Decision）

1. **引擎层**：`ChatEngine` 只有 `probe()`（状态）与 `run_turn()`（把一轮对话翻译成现有 SSE 事件并写入 SQLite）。`AgentRunManager` 的后台运行、断线续接与取消对所有引擎通用；原执行循环即 `api` 引擎。
2. **一个会话固定一个引擎**：`chat_sessions.engine_id` 在首条消息后不可更改，因为各引擎各自保存上下文。外部引擎的会话 ID 存 `engine_session_id`，SQLite 始终保留完整的显示记录。
3. **直接运行官方 Claude Code**：每轮启动一次 `claude -p`，提示词走 stdin，规则（基础约束 → 文件夹 `Agents.md` → 工作区 `Agents.md` → preset）走临时文件，`--resume` 续接。
4. **文件只读，模块工具走受控 HTTP MCP 桥**：文件系统仍为只读（`--restricted` + `--strict-mcp-config` + `--tools Read,Glob,Grep` + `--permission-mode dontAsk`，工作目录为当前工作区）；当前模块已启用的非文件 HeronLab 工具经主进程临时回环 HTTP MCP 桥（`/api/agent/mcp`，一次性 Bearer 令牌绑定会话/模块/工作区、临时 `--mcp-config`、`--allowedTools mcp__heron__*`，`timeout: 86400000` + `CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT=0` + SSE keepalive）挂载，复用统一策略、干跑、审批卡与 `workspace_mutated`。`MIN_VERSION` 维持 `(2, 1, 355)`。
5. **设置**：启用与默认模型存于 `global_settings`（键 `engine.<id>.*`），模型只用别名（`opus` 等），由 Claude Code 解析为当前版本；留空则不传 `--model`。
6. **独立配置目录**：固定使用 `~/.claude-heronlab`，并清除继承的 `CLAUDE*` / `ANTHROPIC*` 环境变量，避免请求被终端里的第三方 API 配置改道。

## 放弃的备选方案（Rejected Alternatives）

- **读取订阅凭证后自行调用 API**：违反 Anthropic 条款，也会让 HeronLab 接触凭证。
- **沿用用户默认的 `~/.claude`**：该目录可能配置了第三方 API、钩子与 MCP，结果不可预期。
- **通过 npm 的 `claude.cmd` 启动**：命令行会被重新解析，且拿不到真实进程；改为定位 `claude.exe`。
- **`--bare` / `--dangerously-skip-permissions`**：前者不读订阅登录，后者取消全部限制。

## 后果与约束（Consequences）

- **不得**读取、保存或转发 Claude 凭证，不提供登录入口，只显示 `claude auth status` 的状态与登录命令。
- 参数以 `MIN_VERSION` 为准，低于该版本时提示更新；升级参数时同步修改它。
- 工作区被移动或 Claude Code 清理记录后无法续接，会话会提示并从头开始。
- 模块与共享材料工具已接入 HeronLab 统一审批流程并仅在单轮运行期间授权；直接写文件与执行命令工具仍不对 Claude Code 开放。
