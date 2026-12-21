"""Workspace-scoped multi-turn Agent Harness with streaming SSE, tool execution, and command approval."""
from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any, AsyncIterator

from openai import AsyncOpenAI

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

MAX_AGENT_STEPS = 12
MAX_HISTORY_TOOL_CHARS = 4000
APPROVAL_TIMEOUT_SECONDS = 180.0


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

PRESET_GOALS: list[dict[str, Any]] = [
    {
        "id": "tb-summary-md",
        "module_type": "textbook",
        "label_zh": "生成/精炼教材总结文档",
        "label_en": "Generate/Refine Summary MD",
        "prompt": "Inspect the textbook workspace files and write or refine `parsed/summary.md` with a clear structured summary of chapters and key concepts.",
        "target_hint": "parsed/summary.md",
    },
    {
        "id": "tb-coverage-gaps",
        "module_type": "textbook",
        "label_zh": "检查考纲覆盖缺口",
        "label_en": "Check Coverage Gaps MD",
        "prompt": "Inspect syllabus mapping and chapter files in this workspace, then write `parsed/coverage_gaps.md` listing uncovered or weakly covered syllabus points.",
        "target_hint": "parsed/coverage_gaps.md",
    },
    {
        "id": "syl-summary-md",
        "module_type": "syllabus",
        "label_zh": "生成/精炼考纲总结文档",
        "label_en": "Generate/Refine Syllabus Summary MD",
        "prompt": "Inspect the syllabus files in this workspace and write or refine `summary.md` with a concise structured overview of exam sections and key points.",
        "target_hint": "summary.md",
    },
    {
        "id": "syl-audit-points",
        "module_type": "syllabus",
        "label_zh": "核对考纲提取完整性",
        "label_en": "Audit Extracted Points MD",
        "prompt": "Compare `raw.md` and extracted syllabus files in this workspace, then write `audit_report.md` noting any missing or ambiguous points.",
        "target_hint": "audit_report.md",
    },
]

# approval_id -> (session_id, asyncio.Future[bool])
_pending_approvals: dict[str, tuple[str, asyncio.Future[bool]]] = {}


def list_preset_goals(module_type: str) -> list[dict[str, Any]]:
    return [dict(g) for g in PRESET_GOALS if g["module_type"] == module_type]


def get_preset_goal(preset_goal_id: str | None) -> dict[str, Any] | None:
    if not preset_goal_id:
        return None
    for g in PRESET_GOALS:
        if g["id"] == preset_goal_id:
            return dict(g)
    return None


def resolve_tool_approval(session_id: str, approval_id: str, approved: bool) -> bool:
    """Resolve a pending approval Future for any tool belonging to `session_id`."""
    entry = _pending_approvals.get(approval_id)
    if not entry:
        return False
    owner_session_id, fut = entry
    if owner_session_id != session_id:
        return False
    if not fut.done():
        fut.set_result(bool(approved))
    try:
        from .agent_run_manager import agent_run_manager

        agent_run_manager.clear_waiting_approval(session_id, approval_id)
    except Exception:
        pass
    return True


def resolve_command_approval(session_id: str, approval_id: str, approved: bool) -> bool:
    """Backward-compatible wrapper for command approval resolution."""
    return resolve_tool_approval(session_id, approval_id, approved)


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


async def request_tool_approval(
    session_id: str,
    approval_id: str,
    tool_name: str,
    title: str,
    summary: str,
    details: dict[str, Any] | None = None,
    *,
    timeout_seconds: float = APPROVAL_TIMEOUT_SECONDS,
    emit_event: bool = True,
    message_id: str | None = None,
    tool_call: dict[str, Any] | None = None,
) -> bool:
    """Generic approval gate for any tool. Blocks until user allows/denies or times out."""
    loop = asyncio.get_running_loop()
    fut: asyncio.Future[bool] = loop.create_future()
    _pending_approvals[approval_id] = (session_id, fut)
    safe_details = dict(details or {})

    approval_event: dict[str, Any] = {
        "type": "tool_approval_required",
        "approval_id": approval_id,
        "tool_name": tool_name,
        "title": title,
        "summary": summary,
        "details": safe_details,
    }
    if message_id:
        approval_event["message_id"] = message_id
    if tool_call is not None:
        approval_event["tool_call"] = dict(tool_call)

    try:
        from .agent_run_manager import agent_run_manager

        if emit_event:
            agent_run_manager.emit_external_event(session_id, approval_event)
        else:
            agent_run_manager.set_waiting_approval(
                session_id,
                {
                    "approval_id": approval_id,
                    "tool_name": tool_name,
                    "title": title,
                    "summary": summary,
                    "details": safe_details,
                    "message_id": message_id or "",
                    "tool_call": dict(tool_call) if tool_call is not None else None,
                },
            )
    except Exception:
        pass

    try:
        return bool(await asyncio.wait_for(fut, timeout=timeout_seconds))
    except asyncio.TimeoutError:
        return False
    finally:
        _pending_approvals.pop(approval_id, None)
        try:
            from .agent_run_manager import agent_run_manager

            agent_run_manager.clear_waiting_approval(session_id, approval_id)
        except Exception:
            pass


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


def _execute_agent_tool(
    name: str,
    args: dict[str, Any],
    *,
    db: HeronDB,
    module_type: str,
    workspace_id: str,
    ws_root: Path,
) -> str:
    """Execute a workspace tool, forwarding workspace_dir for quiz MCP tools in AgentDock."""
    if module_type == "quiz":
        from backend.modules.quiz.mcp_service import execute_quiz_mcp_tool
        from backend.modules.quiz.schema import MCP_WHITELIST_TOOLS

        if name in MCP_WHITELIST_TOOLS:
            result = execute_quiz_mcp_tool(
                db,
                name,
                args,
                channel="agent_dock",
                workspace_dir=ws_root,
            )
            return _truncate_tool_content(
                json.dumps(result, ensure_ascii=False, indent=2),
                limit=MAX_TOOL_OUTPUT_CHARS,
            )
    return execute_tool(
        name,
        args,
        db=db,
        module_type=module_type,
        workspace_id=workspace_id,
        ws_root=ws_root,
    )


def build_llm_messages(
    history_messages: list[dict[str, Any]],
    *,
    ws_root: Path,
    module_type: str,
    workspace_id: str,
    preset_goal_id: str | None = None,
    folder_agents_content: str = "",
) -> list[dict[str, Any]]:
    """Build outbound OpenAI messages strictly WITHOUT historical reasoning/CoT."""
    sys_parts = [
        f"You are Heron Workspace Agent operating strictly inside the '{module_type}' workspace '{workspace_id}' (root: {ws_root}).",
        "Use the provided workspace tools to inspect, search, edit, or create files. Never attempt to access paths outside the workspace.",
    ]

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

    messages: list[dict[str, Any]] = [{"role": "system", "content": "\n\n".join(sys_parts)}]

    for msg in history_messages:
        role = msg.get("role", "")
        if role == "user":
            messages.append({"role": "user", "content": str(msg.get("content") or "")})
        elif role == "assistant":
            # CRITICAL: NEVER include `reasoning` or `reasoning_content` in outbound messages!
            entry: dict[str, Any] = {
                "role": "assistant",
                "content": str(msg.get("content") or ""),
            }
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
            messages.append(
                {
                    "role": "tool",
                    "tool_call_id": str(msg.get("tool_call_id") or ""),
                    "content": _truncate_tool_content(str(msg.get("content") or "")),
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


async def run_agent_turn_stream(
    db: HeronDB,
    session_id: str,
    user_message: str,
    model_profile_id: str,
    command_policy: str = "ask",
    preset_goal_id: str | None = None,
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

    # Persist user message
    db.add_chat_message(session_id, role="user", content=user_message)

    # Auto-title new chat sessions
    if session.get("title", "").strip() in ("", "New Chat"):
        auto_title = user_message.strip().splitlines()[0][:42] if user_message.strip() else "New Chat"
        db.update_chat_session(session_id, title=auto_title, model_profile_id=profile["id"])
    elif session.get("model_profile_id") != profile["id"]:
        db.update_chat_session(session_id, model_profile_id=profile["id"])

    client = AsyncOpenAI(
        api_key=profile["api_key"],
        base_url=profile["base_url"],
        timeout=240.0,
    )
    tools = get_openai_tools(
        include_run_command=(command_policy != "disabled"),
        module_type=session["module_type"],
    )

    hit_step_limit = True
    last_finish_reason: str | None = None
    max_steps = get_configured_max_steps(db, profile=profile)
    step = 0

    while max_steps == 0 or step < max_steps:
        step += 1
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
        request_kwargs = {
            "model": profile["model"],
            "messages": outbound_messages,
            "tools": tools,
            "stream": True,
        }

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
            elif tc["name"] == "run_command":
                cmd_str = str(tc["arguments"].get("command") or "")
                if command_policy == "disabled":
                    output = "Command execution is disabled by policy."
                    tc_status = "denied"
                elif command_policy == "ask":
                    approval_id = f"apr-{uuid.uuid4().hex[:8]}"
                    tc["status"] = "awaiting_approval"
                    yield {
                        "type": "command_approval_required",
                        "message_id": msg_id,
                        "approval_id": approval_id,
                        "tool_name": "run_command",
                        "title": "确认执行命令",
                        "summary": cmd_str,
                        "details": {"command": cmd_str, "cwd": str(ws_root)},
                        "command": cmd_str,
                        "cwd": str(ws_root),
                        "tool_call": dict(tc),
                    }
                    approved = await request_tool_approval(
                        session_id=session_id,
                        approval_id=approval_id,
                        tool_name="run_command",
                        title="确认执行命令",
                        summary=cmd_str,
                        details={"command": cmd_str, "cwd": str(ws_root)},
                        timeout_seconds=APPROVAL_TIMEOUT_SECONDS,
                        emit_event=False,
                        message_id=msg_id,
                        tool_call=dict(tc),
                    )

                    if approved:
                        try:
                            output = await asyncio.to_thread(
                                _execute_agent_tool,
                                tc["name"],
                                tc["arguments"],
                                db=db,
                                module_type=session["module_type"],
                                workspace_id=session["workspace_id"],
                                ws_root=ws_root,
                            )
                        except Exception as exc:
                            output = f"Tool error ({type(exc).__name__}): {exc}"
                            tc_status = "error"
                    else:
                        output = "Command execution denied by user."
                        tc_status = "denied"
                else:
                    # command_policy == "auto"
                    try:
                        output = await asyncio.to_thread(
                            _execute_agent_tool,
                            tc["name"],
                            tc["arguments"],
                            db=db,
                            module_type=session["module_type"],
                            workspace_id=session["workspace_id"],
                            ws_root=ws_root,
                        )
                    except Exception as exc:
                        output = f"Tool error ({type(exc).__name__}): {exc}"
                        tc_status = "error"
            else:
                try:
                    output = await asyncio.to_thread(
                        _execute_agent_tool,
                        tc["name"],
                        tc["arguments"],
                        db=db,
                        module_type=session["module_type"],
                        workspace_id=session["workspace_id"],
                        ws_root=ws_root,
                    )
                except Exception as exc:
                    output = f"Tool error ({type(exc).__name__}): {exc}"
                    tc_status = "error"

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
            if tc_status == "done" and output:
                try:
                    parsed_out = json.loads(output)
                    if isinstance(parsed_out, dict) and parsed_out.get("workspace_mutated") is True:
                        yield {
                            "type": "workspace_mutated",
                            "module_type": session["module_type"],
                            "workspace_id": session["workspace_id"],
                            "tool_name": tc["name"],
                        }
                except Exception:
                    pass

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
