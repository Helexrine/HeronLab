"""Workspace-scoped multi-turn Agent Harness with streaming SSE, tool execution, and command approval."""
from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Literal

from openai import AsyncOpenAI

from .agent_tool_policy import resolve_agent_tool_policy
from .agent_tools import (
    MAX_TOOL_OUTPUT_CHARS,
    execute_tool,
    get_openai_tools,
    read_agents_md,
    read_folder_agents_md_for_workspace,
    resolve_workspace_root,
)
from .db import HeronDB
from .llm_client import ThinkTagStreamParser
from .module_registry import (
    AgentToolContext,
    ToolApprovalSpec,
    get_module,
    list_modules,
)
from .reasoning_effort import effort_kwargs, needs_reasoning_history, resolve_effort

MAX_AGENT_STEPS = 12
MAX_HISTORY_TOOL_CHARS = 4000


@dataclass(frozen=True)
class ApprovalDecision:
    """Result of waiting for a user approval decision."""

    approved: bool
    reason: str = ""


@dataclass
class ToolInvocationResult:
    """Outcome of running one tool through policy, prepare, approval, and execution."""

    output: str
    status: Literal["done", "denied", "error"]
    workspace_mutated: bool = False


def get_configured_max_steps(
    db: HeronDB, profile: dict[str, Any] | None = None
) -> int:
    """Resolve `agent_max_steps` (`0` = unlimited): per-model profile override > global_settings > MAX_AGENT_STEPS."""
    if profile is not None:
        raw_profile_steps = profile.get("agent_max_steps")
        if raw_profile_steps is not None and raw_profile_steps != "":
            try:
                pval = int(raw_profile_steps)
                if pval >= 0:
                    return pval
            except Exception:
                pass
    try:
        raw = str(db.get_global_settings().get("agent_max_steps", "")).strip()
        if raw != "":
            val = int(raw)
            if val >= 0:
                return val
    except Exception:
        pass
    return MAX_AGENT_STEPS


# approval_id -> (session_id, asyncio.Future[ApprovalDecision])
_pending_approvals: dict[str, tuple[str, asyncio.Future[ApprovalDecision]]] = {}


def list_preset_goals(module_type: str) -> list[dict[str, Any]]:
    manifest = get_module(module_type)
    if manifest is None:
        return []
    return [{**goal, "module_type": module_type} for goal in manifest.agent.preset_goals]


def get_preset_goal(preset_goal_id: str | None) -> dict[str, Any] | None:
    if not preset_goal_id:
        return None
    for manifest in list_modules():
        for goal in list_preset_goals(manifest.id):
            if goal["id"] == preset_goal_id:
                return goal
    return None


def resolve_tool_approval(
    session_id: str,
    approval_id: str,
    approved: bool,
    reason: str = "",
) -> bool:
    """Resolve a pending approval Future for any tool belonging to `session_id`."""
    entry = _pending_approvals.get(approval_id)
    if not entry:
        return False
    owner_session_id, fut = entry
    if owner_session_id != session_id:
        return False
    if not fut.done():
        fut.set_result(
            ApprovalDecision(approved=bool(approved), reason=(reason or "").strip())
        )
    try:
        from .agent_run_manager import agent_run_manager

        agent_run_manager.clear_waiting_approval(session_id, approval_id)
    except Exception:
        pass
    return True


def resolve_command_approval(
    session_id: str,
    approval_id: str,
    approved: bool,
    reason: str = "",
) -> bool:
    """Backward-compatible wrapper for command approval resolution."""
    return resolve_tool_approval(session_id, approval_id, approved, reason=reason)


def cancel_pending_approvals(session_id: str) -> int:
    """Cancel and remove all pending tool approval Futures owned by `session_id`."""
    cancelled = 0
    for approval_id, (owner_session_id, fut) in list(_pending_approvals.items()):
        if owner_session_id != session_id:
            continue
        _pending_approvals.pop(approval_id, None)
        if not fut.done():
            fut.cancel()
            cancelled += 1
    try:
        from .agent_run_manager import agent_run_manager

        agent_run_manager.clear_waiting_approval(session_id)
    except Exception:
        pass
    return cancelled


def _register_pending_approval(
    session_id: str,
    approval_id: str,
    approval_event: dict[str, Any],
    *,
    emit_event: bool,
) -> asyncio.Future[ApprovalDecision]:
    loop = asyncio.get_running_loop()
    fut: asyncio.Future[ApprovalDecision] = loop.create_future()
    _pending_approvals[approval_id] = (session_id, fut)
    try:
        from .agent_run_manager import agent_run_manager

        if emit_event:
            agent_run_manager.emit_external_event(session_id, approval_event)
        else:
            agent_run_manager.set_waiting_approval(session_id, approval_event)
    except Exception:
        pass
    return fut


async def _await_pending_approval(
    session_id: str,
    approval_id: str,
    fut: asyncio.Future[ApprovalDecision],
    *,
    timeout_seconds: float | None = None,
) -> ApprovalDecision:
    try:
        result = await asyncio.wait_for(fut, timeout=timeout_seconds)
        if isinstance(result, ApprovalDecision):
            return result
        return ApprovalDecision(approved=bool(result))
    except asyncio.TimeoutError:
        return ApprovalDecision(approved=False)
    finally:
        _pending_approvals.pop(approval_id, None)
        try:
            from .agent_run_manager import agent_run_manager

            agent_run_manager.clear_waiting_approval(session_id, approval_id)
        except Exception:
            pass


async def request_tool_approval_decision(
    session_id: str,
    approval_id: str,
    tool_name: str,
    title: str,
    summary: str,
    details: dict[str, Any] | None = None,
    *,
    risk_level: str = "normal",
    warnings: list[str] | None = None,
    operations: list[dict[str, Any]] | None = None,
    diffs: list[dict[str, Any]] | None = None,
    timeout_seconds: float | None = None,
    emit_event: bool = True,
    message_id: str | None = None,
    tool_call: dict[str, Any] | None = None,
) -> ApprovalDecision:
    """Generic approval gate returning ``ApprovalDecision(approved, reason)``.

    Stopping the chat or closing the app releases the wait (``cancel_pending_approvals``).
    """
    if emit_event and timeout_seconds is None:
        from .agent_run_manager import agent_run_manager

        if not agent_run_manager.has_active_run(session_id):
            return ApprovalDecision(approved=False)  # nobody would ever see the card

    approval_event: dict[str, Any] = {
        "type": "tool_approval_required",
        "approval_id": approval_id,
        "tool_name": tool_name,
        "title": title,
        "summary": summary,
        "details": dict(details or {}),
        "risk_level": risk_level or "normal",
        "warnings": list(warnings or []),
        "operations": list(operations or []),
        "diffs": list(diffs or []),
    }
    if message_id:
        approval_event["message_id"] = message_id
    if tool_call is not None:
        approval_event["tool_call"] = dict(tool_call)

    fut = _register_pending_approval(
        session_id,
        approval_id,
        approval_event,
        emit_event=emit_event,
    )
    return await _await_pending_approval(
        session_id,
        approval_id,
        fut,
        timeout_seconds=timeout_seconds,
    )


async def request_tool_approval(
    session_id: str,
    approval_id: str,
    tool_name: str,
    title: str,
    summary: str,
    details: dict[str, Any] | None = None,
    *,
    risk_level: str = "normal",
    warnings: list[str] | None = None,
    operations: list[dict[str, Any]] | None = None,
    diffs: list[dict[str, Any]] | None = None,
    timeout_seconds: float | None = None,
    emit_event: bool = True,
    message_id: str | None = None,
    tool_call: dict[str, Any] | None = None,
) -> bool:
    """Backward-compatible boolean wrapper around ``request_tool_approval_decision``."""
    decision = await request_tool_approval_decision(
        session_id=session_id,
        approval_id=approval_id,
        tool_name=tool_name,
        title=title,
        summary=summary,
        details=details,
        risk_level=risk_level,
        warnings=warnings,
        operations=operations,
        diffs=diffs,
        timeout_seconds=timeout_seconds,
        emit_event=emit_event,
        message_id=message_id,
        tool_call=tool_call,
    )
    return decision.approved


def emit_workspace_mutated(
    session_id: str,
    module_type: str,
    workspace_id: str,
    *,
    tool_name: str = "",
) -> bool:
    """Broadcast a `workspace_mutated` SSE event to subscribers of an active session run."""
    try:
        from .agent_run_manager import agent_run_manager

        event: dict[str, Any] = {
            "type": "workspace_mutated",
            "module_type": module_type,
            "workspace_id": workspace_id,
        }
        if tool_name:
            event["tool_name"] = tool_name
        return agent_run_manager.emit_external_event(session_id, event)
    except Exception:
        return False


def _truncate_tool_content(text: str, limit: int = MAX_HISTORY_TOOL_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated {len(text) - limit} chars]"


def _truncate_history_tool_content(text: str, limit: int = MAX_HISTORY_TOOL_CHARS) -> str:
    """Truncate earlier-turn tool results with a leading warning so cut-off flags are never trusted."""
    if len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    notice = (
        f"[Earlier turn tool output truncated ({len(text)} chars -> <= {limit} chars; "
        "往轮工具结果已截断，内容不完整，其中的 truncated / next_* 字段不再可信，需要时请重新读取)]\n"
    )
    if len(notice) >= limit:
        return notice[:limit]
    return notice + text[: limit - len(notice)]


def build_workspace_rules(
    base_rules: list[str],
    *,
    ws_root: Path,
    preset_goal_id: str | None = None,
    folder_agents_content: str = "",
) -> str:
    """Join base rules, folder `Agents.md`, workspace `Agents.md`, then the preset goal."""
    sys_parts = list(base_rules)

    folder_agents = (folder_agents_content or "").strip()
    if folder_agents:
        sys_parts.append(f"## Folder Agents.md Instructions\n{folder_agents}")

    has_agents, agents_content = read_agents_md(ws_root)
    if has_agents and agents_content.strip():
        sys_parts.append(f"## Workspace Agents.md Instructions\n{agents_content.strip()}")

    preset = get_preset_goal(preset_goal_id)
    if preset:
        hint = preset.get("target_hint") or "target artifact"
        sys_parts.append(
            f"## Preset Goal Directive ({preset['id']})\n"
            f"Goal: {preset['prompt']}\n"
            f"STRICT COMPLETION RULE: Finish writing/updating `{hint}` and stop immediately without filler prose."
        )
    return "\n\n".join(sys_parts)


def record_user_message(db: HeronDB, session: dict[str, Any], user_message: str) -> None:
    """Persist the user's message and title a new chat after its first line."""
    db.add_chat_message(session["id"], role="user", content=user_message)
    if session.get("title", "").strip() in ("", "New Chat") and user_message.strip():
        db.update_chat_session(session["id"], title=user_message.strip().splitlines()[0][:42])


def build_llm_messages(
    history_messages: list[dict[str, Any]],
    *,
    ws_root: Path,
    module_type: str,
    workspace_id: str,
    preset_goal_id: str | None = None,
    folder_agents_content: str = "",
    model: str = "",
    include_reasoning: bool = False,
    ui_context_text: str = "",
) -> list[dict[str, Any]]:
    """Build outbound OpenAI messages.

    Historical reasoning is left out unless the provider requires it (``include_reasoning``).
    Transient ``ui_context_text`` is appended only to the last ``user`` message so
    ``system_prompt`` (and prompt caching for earlier turns) stay intact.
    Current-turn tool messages are kept up to ``MAX_TOOL_OUTPUT_CHARS`` (12000),
    while tool messages from earlier turns stay capped at ``MAX_HISTORY_TOOL_CHARS`` (4000).
    """
    base_rules = [
        f"You are Heron Workspace Agent operating strictly inside the '{module_type}' workspace '{workspace_id}' (root: {ws_root}).",
        "Use the provided workspace tools to inspect, search, edit, or create files. Never attempt to access paths outside the workspace.",
    ]
    if model:
        # Models rarely know their own name; earlier replies may come from another one.
        base_rules.append(
            f"The model answering now is '{model}'. Say so when asked which model you are, "
            "even if an earlier reply in this chat named a different one."
        )
    system_prompt = build_workspace_rules(
        base_rules,
        ws_root=ws_root,
        preset_goal_id=preset_goal_id,
        folder_agents_content=folder_agents_content,
    )

    messages: list[dict[str, Any]] = [{"role": "system", "content": system_prompt}]

    last_user_idx = -1
    for i, msg in enumerate(history_messages):
        if msg.get("role", "") == "user":
            last_user_idx = i
    ctx_suffix = (ui_context_text or "").strip()

    for idx, msg in enumerate(history_messages):
        role = msg.get("role", "")
        if role == "user":
            content = str(msg.get("content") or "")
            if idx == last_user_idx and ctx_suffix:
                content = f"{content}\n\n{ctx_suffix}" if content else ctx_suffix
            messages.append({"role": "user", "content": content})
        elif role == "assistant":
            entry: dict[str, Any] = {
                "role": "assistant",
                "content": str(msg.get("content") or ""),
            }
            if include_reasoning:
                entry["reasoning_content"] = str(msg.get("reasoning") or "")
            raw_tcs = msg.get("tool_calls") or []
            if raw_tcs:
                oai_tcs = []
                for tc in raw_tcs:
                    args_obj = tc.get("arguments")
                    args_str = (
                        args_obj
                        if isinstance(args_obj, str)
                        else json.dumps(args_obj or {}, ensure_ascii=False)
                    )
                    oai_tcs.append(
                        {
                            "id": str(tc.get("id") or ""),
                            "type": "function",
                            "function": {
                                "name": str(tc.get("name") or ""),
                                "arguments": args_str,
                            },
                        }
                    )
                entry["tool_calls"] = oai_tcs
            messages.append(entry)
        elif role == "tool":
            is_current_turn = last_user_idx != -1 and idx > last_user_idx
            raw_content = str(msg.get("content") or "")
            content = (
                _truncate_tool_content(raw_content, limit=MAX_TOOL_OUTPUT_CHARS)
                if is_current_turn
                else _truncate_history_tool_content(raw_content, limit=MAX_HISTORY_TOOL_CHARS)
            )
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": str(msg.get("tool_call_id") or ""),
                    "content": content,
                }
            )
    return messages


def _extract_reasoning_delta(delta: Any) -> str:
    r = getattr(delta, "reasoning_content", None)
    if isinstance(r, str) and r:
        return r
    extra = getattr(delta, "model_extra", None)
    if isinstance(extra, dict):
        er = extra.get("reasoning_content")
        if isinstance(er, str) and er:
            return er
    return ""


def _usage_field(source: Any, key: str) -> Any:
    """Read a usage field from dicts, SDK models, or extra provider payloads."""
    if source is None:
        return None
    if isinstance(source, dict):
        return source.get(key)
    value = getattr(source, key, None)
    if value is not None:
        return value
    extra = getattr(source, "model_extra", None)
    if isinstance(extra, dict):
        return extra.get(key)
    return None


def _token_count(value: Any) -> int | None:
    """Coerce a reported token count; never fabricate a missing value as zero."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        return int(value) if value.is_integer() and value >= 0 else None
    if isinstance(value, str):
        raw = value.strip()
        return int(raw) if raw.isdigit() else None
    return None


def _first_token_count(*candidates: Any) -> int | None:
    for candidate in candidates:
        count = _token_count(candidate)
        if count is not None:
            return count
    return None


def normalize_usage(raw_usage: Any) -> dict[str, int]:
    """Normalize provider-specific usage into stable token fields.

    Supports OpenAI (`prompt_tokens_details.cached_tokens`), DeepSeek
    (`prompt_cache_hit_tokens` / `prompt_cache_miss_tokens`), and Anthropic-style
    aliases (`input_tokens`, `output_tokens`, `cache_read_input_tokens`,
    `cache_creation_input_tokens`). Missing fields are omitted rather than
    fabricated as zero.
    """
    if raw_usage is None:
        return {}

    prompt = _first_token_count(
        _usage_field(raw_usage, "prompt_tokens"),
        _usage_field(raw_usage, "input_tokens"),
    )
    completion = _first_token_count(
        _usage_field(raw_usage, "completion_tokens"),
        _usage_field(raw_usage, "output_tokens"),
    )
    total = _token_count(_usage_field(raw_usage, "total_tokens"))
    if total is None and prompt is not None and completion is not None:
        total = prompt + completion

    prompt_details = _usage_field(raw_usage, "prompt_tokens_details")
    input_details = _usage_field(raw_usage, "input_tokens_details")

    cache_hit = _first_token_count(
        _usage_field(raw_usage, "prompt_cache_hit_tokens"),
        _usage_field(raw_usage, "cache_read_input_tokens"),
        _usage_field(raw_usage, "cache_hit_tokens"),
        _usage_field(raw_usage, "input_cache_hit_tokens"),
        _usage_field(prompt_details, "cached_tokens"),
        _usage_field(input_details, "cached_tokens"),
        _usage_field(prompt_details, "cache_read_tokens"),
        _usage_field(raw_usage, "cached_tokens"),
    )
    cache_miss = _first_token_count(
        _usage_field(raw_usage, "prompt_cache_miss_tokens"),
        _usage_field(raw_usage, "cache_miss_tokens"),
        _usage_field(raw_usage, "input_cache_miss_tokens"),
        _usage_field(prompt_details, "cache_miss_tokens"),
        _usage_field(input_details, "cache_miss_tokens"),
    )
    # OpenAI reports only the cached portion; input - hit is the uncached miss.
    if cache_miss is None and prompt is not None and cache_hit is not None and prompt >= cache_hit:
        cache_miss = prompt - cache_hit
    # Providers that report cache writes explicitly but no miss counter.
    if cache_miss is None:
        cache_miss = _first_token_count(
            _usage_field(raw_usage, "cache_creation_input_tokens"),
            _usage_field(prompt_details, "cache_creation_tokens"),
            _usage_field(prompt_details, "cache_write_tokens"),
            _usage_field(input_details, "cache_creation_tokens"),
            _usage_field(raw_usage, "cache_write_tokens"),
        )

    usage: dict[str, int] = {}
    if prompt is not None:
        usage["prompt_tokens"] = prompt
    if completion is not None:
        usage["completion_tokens"] = completion
    if total is not None:
        usage["total_tokens"] = total
    if cache_hit is not None:
        usage["cache_hit_tokens"] = cache_hit
    if cache_miss is not None:
        usage["cache_miss_tokens"] = cache_miss
    return usage


def _extract_usage_from_chunk(chunk: Any) -> Any:
    return _usage_field(chunk, "usage")


def _should_retry_without_stream_options(exc: Exception) -> bool:
    """Detect providers that reject `stream_options` (often as a bare 400/422)."""
    message = str(exc).lower()
    if "stream_options" in message or "include_usage" in message:
        return True
    status = getattr(exc, "status_code", None)
    if status is None:
        response = getattr(exc, "response", None)
        status = getattr(response, "status_code", None)
    return status in (400, 422)


async def _close_stream_quietly(stream_resp: Any) -> None:
    if stream_resp is None:
        return
    for attr in ("aclose", "close"):
        closer = getattr(stream_resp, attr, None)
        if closer is None:
            continue
        try:
            result = closer()
            if hasattr(result, "__await__"):
                await result
        except Exception:
            pass
        return


async def _stream_chat_completion(
    client: AsyncOpenAI,
    request_kwargs: dict[str, Any],
) -> AsyncIterator[Any]:
    """Stream a chat completion, requesting usage and falling back once if unsupported.

    Some OpenAI-compatible providers reject `stream_options`; retrying only happens
    when the failed attempt produced no chunks, so emitted deltas cannot duplicate.
    """
    for attempt in range(2):
        kwargs = dict(request_kwargs)
        if attempt == 0:
            kwargs["stream_options"] = {"include_usage": True}
        produced_chunk = False
        stream_resp: Any = None
        try:
            stream_resp = await client.chat.completions.create(**kwargs)
            async for chunk in stream_resp:
                produced_chunk = True
                yield chunk
            return
        except Exception as exc:
            if attempt == 0 and not produced_chunk and _should_retry_without_stream_options(exc):
                await _close_stream_quietly(stream_resp)
                continue
            raise


def _default_approval_spec(
    tool_name: str,
    args: dict[str, Any],
    ws_root: Path,
) -> ToolApprovalSpec:
    if tool_name == "run_command":
        cmd_str = str(args.get("command") or "")
        return ToolApprovalSpec(
            title="确认执行命令",
            summary=cmd_str,
            risk_level="normal",
            details={"command": cmd_str, "cwd": str(ws_root)},
        )
    return ToolApprovalSpec(
        title=f"确认执行操作：{tool_name}",
        summary=json.dumps(args, ensure_ascii=False)[:240],
        risk_level="normal",
        details=dict(args),
    )


def _format_denial_output(tool_name: str, reason: str) -> str:
    clean_reason = (reason or "").strip()
    if tool_name == "run_command":
        base = "Command execution denied by user."
    else:
        base = f"Tool '{tool_name}' denied by user."
    if clean_reason:
        return f"{base} Reason: {clean_reason}"
    return base


def _did_mutate_workspace(status: str, output: str) -> bool:
    if status != "done" or not output:
        return False
    try:
        parsed_out = json.loads(output)
        return isinstance(parsed_out, dict) and parsed_out.get("workspace_mutated") is True
    except Exception:
        return False


async def run_tool_invocation_stream(
    *,
    db: HeronDB,
    session_id: str,
    module_type: str,
    workspace_id: str,
    ws_root: Path,
    tool_name: str,
    arguments: dict[str, Any],
    command_policy: str = "ask",
    ui_context: dict[str, Any] | None = None,
    turn_state: dict[str, Any] | None = None,
    message_id: str | None = None,
    tool_call: dict[str, Any] | None = None,
    approval_timeout_seconds: float | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Engine-agnostic tool pipeline: policy -> prepare -> approval -> re-check -> execute.

    Yields approval events (if approval is required) and finishes with a single
    internal ``{"type": "_invocation_result", "result": ToolInvocationResult}`` item.
    """
    enabled, policy = resolve_agent_tool_policy(
        db,
        module_type,
        tool_name,
        command_policy=command_policy,
    )
    if not enabled:
        msg = (
            "Command execution is disabled by policy."
            if tool_name == "run_command"
            else f"Tool '{tool_name}' is disabled by policy."
        )
        yield {
            "type": "_invocation_result",
            "result": ToolInvocationResult(output=msg, status="denied"),
        }
        return

    manifest = get_module(module_type)
    shared_turn_state = turn_state if turn_state is not None else {}
    ctx = AgentToolContext(
        db=db,
        workspace_id=workspace_id,
        ws_root=ws_root,
        session_id=session_id,
        truncate=lambda text: _truncate_tool_content(text, MAX_TOOL_OUTPUT_CHARS),
        ui_context=dict(ui_context or {}),
        turn_state=shared_turn_state,
    )

    plan = None
    if manifest is not None and manifest.agent.prepare_tool_call is not None:
        try:
            plan = await asyncio.to_thread(
                manifest.agent.prepare_tool_call,
                ctx,
                tool_name,
                dict(arguments),
                policy,
            )
        except Exception as exc:
            yield {
                "type": "_invocation_result",
                "result": ToolInvocationResult(
                    output=f"Tool prepare error ({type(exc).__name__}): {exc}",
                    status="error",
                ),
            }
            return
        if plan is not None and plan.action == "error":
            yield {
                "type": "_invocation_result",
                "result": ToolInvocationResult(
                    output=plan.error or f"Validation failed for tool '{tool_name}'.",
                    status="error",
                ),
            }
            return

    exec_args = (
        dict(plan.prepared_args)
        if (plan is not None and plan.prepared_args is not None)
        else dict(arguments)
    )
    basis = plan.basis if plan is not None else None
    needs_approval = (plan.action == "approve") if plan is not None else (policy == "ask")

    if needs_approval:
        spec = (
            plan.approval
            if (plan is not None and plan.approval is not None)
            else _default_approval_spec(tool_name, exec_args, ws_root)
        )
        approval_id = f"apr-{uuid.uuid4().hex[:8]}"
        tc_payload = dict(tool_call) if tool_call is not None else None
        if tc_payload is not None:
            tc_payload["status"] = "awaiting_approval"

        is_default_cmd = tool_name == "run_command" and (
            plan is None or plan.approval is None
        )
        cmd_str = str(exec_args.get("command") or "")
        approval_event: dict[str, Any] = {
            "type": "command_approval_required" if is_default_cmd else "tool_approval_required",
            "approval_id": approval_id,
            "tool_name": tool_name,
            "title": spec.title,
            "summary": spec.summary,
            "details": dict(spec.details or {}),
            "risk_level": spec.risk_level or "normal",
            "warnings": list(spec.warnings or []),
            "operations": list(spec.operations or []),
            "diffs": list(spec.diffs or []),
        }
        if message_id:
            approval_event["message_id"] = message_id
        if tc_payload is not None:
            approval_event["tool_call"] = tc_payload
        if is_default_cmd:
            approval_event["command"] = cmd_str
            approval_event["cwd"] = str(ws_root)

        if tool_call is not None:
            tool_call["status"] = "awaiting_approval"
        fut = _register_pending_approval(
            session_id,
            approval_id,
            approval_event,
            emit_event=False,
        )
        yield approval_event
        decision = await _await_pending_approval(
            session_id,
            approval_id,
            fut,
            timeout_seconds=approval_timeout_seconds,
        )
        if not decision.approved:
            yield {
                "type": "_invocation_result",
                "result": ToolInvocationResult(
                    output=_format_denial_output(tool_name, decision.reason),
                    status="denied",
                ),
            }
            return

        # Re-check policy after waiting: the user may have disabled the tool meanwhile.
        re_enabled, _ = resolve_agent_tool_policy(
            db,
            module_type,
            tool_name,
            command_policy=command_policy,
        )
        if not re_enabled:
            yield {
                "type": "_invocation_result",
                "result": ToolInvocationResult(
                    output=(
                        f"Tool '{tool_name}' was disabled while waiting for approval "
                        "and was not executed."
                    ),
                    status="denied",
                ),
            }
            return

    try:
        output = await asyncio.to_thread(
            execute_tool,
            tool_name,
            exec_args,
            db=db,
            module_type=module_type,
            workspace_id=workspace_id,
            ws_root=ws_root,
            session_id=session_id,
            ui_context=ctx.ui_context,
            turn_state=ctx.turn_state,
            basis=basis,
        )
        tc_status: Literal["done", "denied", "error"] = "done"
    except Exception as exc:
        output = f"Tool error ({type(exc).__name__}): {exc}"
        tc_status = "error"

    yield {
        "type": "_invocation_result",
        "result": ToolInvocationResult(
            output=output,
            status=tc_status,
            workspace_mutated=_did_mutate_workspace(tc_status, output),
        ),
    }


async def invoke_agent_tool(
    *,
    db: HeronDB,
    session_id: str,
    module_type: str,
    workspace_id: str,
    ws_root: Path,
    tool_name: str,
    arguments: dict[str, Any],
    command_policy: str = "ask",
    ui_context: dict[str, Any] | None = None,
    turn_state: dict[str, Any] | None = None,
    message_id: str | None = None,
    tool_call: dict[str, Any] | None = None,
    on_event: Callable[[dict[str, Any]], None] | None = None,
    approval_timeout_seconds: float | None = None,
) -> ToolInvocationResult:
    """Engine-agnostic helper for external/non-API engines (reused in PR 4b-3)."""
    from .agent_run_manager import agent_run_manager

    final_result = ToolInvocationResult(output="", status="error")
    async for ev in run_tool_invocation_stream(
        db=db,
        session_id=session_id,
        module_type=module_type,
        workspace_id=workspace_id,
        ws_root=ws_root,
        tool_name=tool_name,
        arguments=arguments,
        command_policy=command_policy,
        ui_context=ui_context,
        turn_state=turn_state,
        message_id=message_id,
        tool_call=tool_call,
        approval_timeout_seconds=approval_timeout_seconds,
    ):
        if ev.get("type") == "_invocation_result":
            final_result = ev["result"]
        else:
            emitted = agent_run_manager.emit_external_event(session_id, ev)
            if not emitted and on_event is not None:
                on_event(ev)
    if final_result.workspace_mutated:
        emitted = emit_workspace_mutated(
            session_id,
            module_type,
            workspace_id,
            tool_name=tool_name,
        )
        if not emitted and on_event is not None:
            mutated_ev: dict[str, Any] = {
                "type": "workspace_mutated",
                "module_type": module_type,
                "workspace_id": workspace_id,
            }
            if tool_name:
                mutated_ev["tool_name"] = tool_name
            on_event(mutated_ev)
    return final_result


async def _format_ui_context_text(
    *,
    db: HeronDB,
    module_type: str,
    workspace_id: str,
    ws_root: Path,
    session_id: str,
    ui_context: dict[str, Any] | None,
    turn_state: dict[str, Any],
) -> str:
    ctx_dict = dict(ui_context) if isinstance(ui_context, dict) else {}
    manifest = get_module(module_type)
    if manifest is not None and manifest.agent.format_ui_context is not None:
        ctx = AgentToolContext(
            db=db,
            workspace_id=workspace_id,
            ws_root=ws_root,
            session_id=session_id,
            truncate=lambda text: _truncate_tool_content(text, MAX_TOOL_OUTPUT_CHARS),
            ui_context=dict(ctx_dict),
            turn_state=turn_state,
        )
        try:
            formatted = await asyncio.to_thread(
                manifest.agent.format_ui_context, ctx, dict(ctx_dict)
            )
            return str(formatted or "").strip()
        except Exception:
            return ""
    if not ctx_dict:
        return ""
    return f"[UI Context] {json.dumps(ctx_dict, ensure_ascii=False)[:300]}"


format_ui_context_text = _format_ui_context_text


async def run_agent_turn_stream(
    db: HeronDB,
    session_id: str,
    user_message: str,
    model_profile_id: str,
    command_policy: str = "ask",
    preset_goal_id: str | None = None,
    ui_context: dict[str, Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Run a streaming multi-step tool-calling agent turn and persist messages to SQLite."""
    session = db.get_chat_session(session_id)
    if not session:
        yield {"type": "error", "error": "Chat session not found."}
        return
    if session.get("kind") == "pipeline_trace":
        yield {"type": "error", "error": "Pipeline trace sessions are read-only."}
        return

    profile_id = model_profile_id or session.get("model_profile_id") or ""
    profile = db.get_llm_profile(profile_id)
    if not profile:
        yield {
            "type": "error",
            "error": f"LLM profile '{profile_id}' not found. Select a valid model profile.",
        }
        return

    try:
        ws_root = resolve_workspace_root(db, session["module_type"], session["workspace_id"])
    except Exception as exc:
        yield {"type": "error", "error": str(exc)}
        return

    record_user_message(db, session, user_message)
    if session.get("model_profile_id") != profile["id"]:
        db.update_chat_session(session_id, model_profile_id=profile["id"])

    client = AsyncOpenAI(
        api_key=profile["api_key"],
        base_url=profile["base_url"],
        timeout=240.0,
    )

    effort = resolve_effort(profile, str(session.get("reasoning_effort") or ""))
    turn_state: dict[str, Any] = {}
    ui_context_text = await _format_ui_context_text(
        db=db,
        module_type=session["module_type"],
        workspace_id=session["workspace_id"],
        ws_root=ws_root,
        session_id=session_id,
        ui_context=ui_context,
        turn_state=turn_state,
    )

    hit_step_limit = True
    last_finish_reason: str | None = None
    max_steps = get_configured_max_steps(db, profile=profile)
    step = 0

    while max_steps == 0 or step < max_steps:
        step += 1
        tools = get_openai_tools(
            module_type=session["module_type"],
            db=db,
            command_policy=command_policy,
        )
        history = db.list_chat_messages(session_id)
        _, folder_agents_content = read_folder_agents_md_for_workspace(
            db, session["module_type"], session["workspace_id"]
        )
        outbound_messages = build_llm_messages(
            history,
            ws_root=ws_root,
            module_type=session["module_type"],
            workspace_id=session["workspace_id"],
            preset_goal_id=preset_goal_id,
            folder_agents_content=folder_agents_content,
            model=profile["model"],
            include_reasoning=needs_reasoning_history(profile, effort),
            ui_context_text=ui_context_text,
        )

        asst_msg = db.add_chat_message(session_id, role="assistant", status="streaming")
        msg_id = asst_msg["id"]
        yield {"type": "message_start", "message_id": msg_id}

        content_acc = ""
        reasoning_acc = ""
        tc_builders: dict[int, dict[str, Any]] = {}
        usage_acc: dict[str, int] = {}
        finish_reason: str | None = None
        think_parser = ThinkTagStreamParser()
        request_kwargs: dict[str, Any] = {
            "model": profile["model"],
            "messages": outbound_messages,
            "stream": True,
            **effort_kwargs(effort),
        }
        # Omit `tools` completely when empty to prevent HTTP 400 from compatible gateways.
        if tools:
            request_kwargs["tools"] = tools

        try:
            async for chunk in _stream_chat_completion(client, request_kwargs):
                chunk_usage = _extract_usage_from_chunk(chunk)
                if chunk_usage is not None:
                    normalized_usage = normalize_usage(chunk_usage)
                    if normalized_usage:
                        usage_acc.update(normalized_usage)

                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                choice0 = choices[0]
                chunk_fr = getattr(choice0, "finish_reason", None)
                if chunk_fr:
                    finish_reason = str(chunk_fr)
                delta = getattr(choice0, "delta", None)
                if delta is None:
                    continue

                r_delta = _extract_reasoning_delta(delta)
                if r_delta:
                    reasoning_acc += r_delta
                    yield {"type": "reasoning_delta", "message_id": msg_id, "delta": r_delta}

                c_delta = getattr(delta, "content", None) or ""
                if c_delta:
                    for kind, text in think_parser.feed(c_delta):
                        if kind == "reasoning":
                            reasoning_acc += text
                            yield {"type": "reasoning_delta", "message_id": msg_id, "delta": text}
                        else:
                            content_acc += text
                            yield {"type": "content_delta", "message_id": msg_id, "delta": text}

                delta_tcs = getattr(delta, "tool_calls", None) or []
                for dtc in delta_tcs:
                    idx = int(getattr(dtc, "index", 0) or 0)
                    builder = tc_builders.setdefault(
                        idx,
                        {"id": "", "name": "", "arguments_raw": ""},
                    )
                    if getattr(dtc, "id", None):
                        builder["id"] = dtc.id
                    fn = getattr(dtc, "function", None)
                    if fn:
                        if getattr(fn, "name", None):
                            builder["name"] += fn.name
                        if getattr(fn, "arguments", None):
                            builder["arguments_raw"] += fn.arguments

            for kind, text in think_parser.flush():
                if kind == "reasoning":
                    reasoning_acc += text
                    yield {"type": "reasoning_delta", "message_id": msg_id, "delta": text}
                else:
                    content_acc += text
                    yield {"type": "content_delta", "message_id": msg_id, "delta": text}
        except Exception as exc:
            err_str = f"{type(exc).__name__}: {exc}"
            db.update_chat_message(
                msg_id,
                content=content_acc,
                reasoning=reasoning_acc,
                status="error",
                error=err_str,
                usage=usage_acc or None,
            )
            yield {"type": "error", "message_id": msg_id, "error": err_str}
            return

        if finish_reason:
            last_finish_reason = finish_reason

        parsed_tool_calls: list[dict[str, Any]] = []
        tc_parse_errors: dict[str, str] = {}
        for idx in sorted(tc_builders.keys()):
            b = tc_builders[idx]
            tc_id = b["id"] or f"tc-{uuid.uuid4().hex[:8]}"
            try:
                args_obj = json.loads(b["arguments_raw"] or "{}")
                if not isinstance(args_obj, dict):
                    args_obj = {"value": args_obj}
            except json.JSONDecodeError as exc:
                args_obj = {"_raw": b["arguments_raw"]}
                tc_parse_errors[tc_id] = str(exc)
            parsed_tool_calls.append(
                {
                    "id": tc_id,
                    "name": b["name"],
                    "arguments": args_obj,
                    "status": "pending",
                }
            )

        if finish_reason == "length" and not parsed_tool_calls:
            trunc_notice = (
                "\n\n[提示：模型输出达到最大长度上限（finish_reason=length），回复可能已被截断。"
                "你可以发送“继续”让模型接着输出。]"
            )
            content_acc += trunc_notice
            yield {"type": "content_delta", "message_id": msg_id, "delta": trunc_notice}

        db.update_chat_message(
            msg_id,
            content=content_acc,
            reasoning=reasoning_acc,
            tool_calls=parsed_tool_calls,
            status="done",
            usage=usage_acc or None,
        )
        if usage_acc:
            yield {"type": "usage", "message_id": msg_id, "usage": dict(usage_acc)}

        if not parsed_tool_calls:
            hit_step_limit = False
            break

        for tc in parsed_tool_calls:
            tc["status"] = "running"
            yield {"type": "tool_call", "message_id": msg_id, "tool_call": dict(tc)}

            output = ""
            tc_status = "done"
            mutated = False

            parse_err = tc_parse_errors.get(tc["id"])
            if parse_err:
                tc_status = "error"
                if finish_reason == "length":
                    output = (
                        f"Tool call arguments for '{tc['name']}' were truncated because the model "
                        f"hit the output token limit (finish_reason='length'), producing invalid JSON ({parse_err}). "
                        "Split the operation into smaller steps or write large payloads/assets to workspace "
                        "files first via write_file (e.g., referencing them via assets[].workspace_source_path) "
                        "instead of inlining everything in one tool call."
                    )
                else:
                    output = (
                        f"Tool call arguments for '{tc['name']}' could not be parsed as valid JSON "
                        f"({parse_err}). Please retry with valid JSON arguments."
                    )
            else:
                async for ev in run_tool_invocation_stream(
                    db=db,
                    session_id=session_id,
                    module_type=session["module_type"],
                    workspace_id=session["workspace_id"],
                    ws_root=ws_root,
                    tool_name=tc["name"],
                    arguments=tc["arguments"],
                    command_policy=command_policy,
                    ui_context=ui_context,
                    turn_state=turn_state,
                    message_id=msg_id,
                    tool_call=dict(tc),
                ):
                    if ev.get("type") == "_invocation_result":
                        result = ev["result"]
                        output = result.output
                        tc_status = result.status
                        mutated = result.workspace_mutated
                    else:
                        if ev.get("type") in (
                            "command_approval_required",
                            "tool_approval_required",
                        ):
                            tc["status"] = "awaiting_approval"
                        yield ev

            tc["status"] = tc_status
            tc["output"] = output
            db.update_chat_message(msg_id, tool_calls=parsed_tool_calls)
            db.add_chat_message(
                session_id,
                role="tool",
                content=output,
                tool_call_id=tc["id"],
                tool_name=tc["name"],
                status=tc_status,
            )
            yield {"type": "tool_result", "message_id": msg_id, "tool_call": dict(tc)}
            if mutated:
                yield {
                    "type": "workspace_mutated",
                    "module_type": session["module_type"],
                    "workspace_id": session["workspace_id"],
                    "tool_name": tc["name"],
                }

    if hit_step_limit and max_steps > 0:
        limit_notice = (
            f"已达到单轮最大执行步数上限（{max_steps} 步），当前任务已暂停。"
            "你可以发送“继续”让 Agent 继续完成剩余步骤。"
        )
        limit_msg = db.add_chat_message(
            session_id,
            role="assistant",
            content=limit_notice,
            status="done",
        )
        yield {"type": "message_start", "message_id": limit_msg["id"]}
        yield {"type": "content_delta", "message_id": limit_msg["id"], "delta": limit_notice}

    final_session = db.get_chat_session(session_id)
    done_event: dict[str, Any] = {"type": "done", "session": final_session}
    if last_finish_reason:
        done_event["finish_reason"] = last_finish_reason
    if hit_step_limit and max_steps > 0:
        done_event["step_limit_reached"] = True
        done_event["max_steps"] = max_steps
    yield done_event
