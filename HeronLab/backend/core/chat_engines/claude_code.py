"""Answer chats with the user's own, unmodified Claude Code, limited to reading the workspace.

Claude Code signs in and stores its credentials itself; HeronLab only starts the
official program and reads its output.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import deque
from dataclasses import dataclass, field, replace
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncIterator

from .. import process_tree
from ..agent_harness import build_workspace_rules, format_ui_context_text, record_user_message
from ..agent_mcp_bridge import (
    MCP_BRIDGE_PATH,
    MCP_SERVER_NAME,
    MCP_TOOL_PREFIX,
    MCP_TOOL_TIMEOUT_MS,
    get_claude_code_mcp_tools,
    get_server_base_url,
    mcp_bridge_registry,
)
from ..agent_tools import (
    MAX_TOOL_OUTPUT_CHARS,
    read_folder_agents_md_for_workspace,
    resolve_workspace_root,
)
from .base import EngineSettings, EngineStatus, EngineTurn

# The oldest version these options were checked against.
MIN_VERSION = (2, 1, 355)
READ_TOOLS = "Read,Glob,Grep"
# Aliases, so that each keeps meaning the current version of that model.
MODELS = ("opus", "sonnet", "haiku", "fable")
# The current version of every model above has all of these; for one that lacks a level,
# Claude Code uses the next lower one.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
STATUS_TTL_SECONDS = 60.0

_NPM_EXE = Path("node_modules", "@anthropic-ai", "claude-code", "bin", "claude.exe")
_BASE_RULES = [
    "You are answering inside HeronLab, a local study toolbox. The current directory is the "
    "user's '{module_type}' workspace '{workspace_id}'.",
    "This chat is read-only: you can read and search files in this workspace, but cannot edit "
    "files, run commands, or open anything outside it. When a change is needed, put the "
    "proposed content in your reply.",
]
_MCP_BASE_RULES = [
    "You are answering inside HeronLab, a local study toolbox. The current directory is the "
    "user's '{module_type}' workspace '{workspace_id}'.",
    "Direct filesystem access is read-only (Read, Glob, Grep inside this workspace); you "
    "cannot edit files directly, run shell commands, or open paths outside this workspace. "
    "To inspect or modify structured module data, use the HeronLab MCP tools provided in "
    "this session (changes follow HeronLab's tool policy and user approval flow).",
]


def _strip_mcp_prefix(name: str) -> str:
    if name.startswith(MCP_TOOL_PREFIX):
        return name[len(MCP_TOOL_PREFIX) :]
    return name


class ClaudeCodeError(Exception):
    """A problem the user can read and act on."""


def config_dir() -> Path:
    """HeronLab's own Claude Code profile, separate from the one the terminal uses."""
    return Path.home() / ".claude-heronlab"


def find_executable() -> Path | None:
    """Locate the real program; the npm ``.cmd`` shim would re-parse arguments and hide the PID."""
    home = Path.home()
    windows = sys.platform == "win32"
    candidates = [shutil.which("claude"), home / ".local" / "bin" / ("claude.exe" if windows else "claude")]
    if windows and os.environ.get("APPDATA"):
        candidates.append(Path(os.environ["APPDATA"]) / "npm" / "claude.cmd")
    for candidate in candidates:
        if not candidate:
            continue
        path = Path(candidate)
        if windows and path.suffix.lower() != ".exe":
            path = path.parent / _NPM_EXE
        if path.is_file():
            return path
    return None


def build_env(with_mcp: bool = False) -> dict[str, str]:
    """Drop inherited Claude settings, which could redirect requests to another account."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.upper().startswith(("CLAUDE", "ANTHROPIC"))
        or key.upper() == "CLAUDE_CODE_GIT_BASH_PATH"
    }
    env["CLAUDE_CONFIG_DIR"] = str(config_dir())
    if with_mcp:
        env["CLAUDE_CODE_MCP_TOOL_IDLE_TIMEOUT"] = "0"
        env["MCP_TOOL_TIMEOUT"] = str(MCP_TOOL_TIMEOUT_MS)
        env["MCP_DISCOVERY_CACHE"] = "0"
        env["MCP_CONNECTION_NONBLOCKING"] = "0"
    return env


def build_command(
    executable: Path,
    rules_file: Path,
    resume_id: str,
    model: str = "",
    effort: str = "",
    *,
    mcp_config_file: Path | None = None,
    allowed_mcp_tools: tuple[str, ...] = (),
) -> list[str | Path]:
    cmd: list[str | Path] = [
        executable,
        "-p",
        "--restricted",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--tools",
        READ_TOOLS,
        "--permission-mode",
        "dontAsk",
        "--append-system-prompt-file",
        rules_file,
        # Otherwise a resumed chat keeps the Agents.md it started with.
        "--system-prompt-snapshot",
        "off",
        "--output-format",
        "stream-json",
        "--verbose",
        "--include-partial-messages",
    ]
    if mcp_config_file is not None and allowed_mcp_tools:
        cmd += [
            "--mcp-config",
            mcp_config_file,
            "--allowedTools",
            ",".join(f"{MCP_TOOL_PREFIX}{name}" for name in allowed_mcp_tools),
        ]
    if model:
        cmd += ["--model", model]
    if effort:
        cmd += ["--effort", effort]
    if resume_id:
        cmd += ["--resume", resume_id]
    return cmd


def _run_quick(executable: Path, *args: str) -> str:
    """Run a local query such as ``--version`` and return stdout, whatever the exit code."""
    proc = process_tree.spawn([executable, *args], build_env())
    try:
        out, _ = proc.communicate(timeout=20)
        return out.decode("utf-8", "replace")
    finally:
        process_tree.kill_tree(proc)
        process_tree.release(proc)


def _parse_version(text: str) -> tuple[int, ...]:
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", text)
    return tuple(int(part) for part in match.groups()) if match else ()


def _dotted(version: tuple[int, ...]) -> str:
    return ".".join(map(str, version))


def _usage_from(raw: dict[str, Any]) -> dict[str, int]:
    """Anthropic counts cached input separately; HeronLab's prompt total includes it."""
    fresh = int(raw.get("input_tokens") or 0) + int(raw.get("cache_creation_input_tokens") or 0)
    hit = int(raw.get("cache_read_input_tokens") or 0)
    output = int(raw.get("output_tokens") or 0)
    return {
        "prompt_tokens": fresh + hit,
        "completion_tokens": output,
        "total_tokens": fresh + hit + output,
        "cache_hit_tokens": hit,
        "cache_miss_tokens": fresh,
    }


def _tool_output(content: Any) -> str:
    if isinstance(content, list):
        content = "\n".join(
            str(block.get("text") or "") if block.get("type") == "text" else f"[{block.get('type')}]"
            for block in content
            if isinstance(block, dict)
        )
    text = str(content or "")
    if len(text) > MAX_TOOL_OUTPUT_CHARS:
        return text[:MAX_TOOL_OUTPUT_CHARS] + f"\n... [truncated {len(text) - MAX_TOOL_OUTPUT_CHARS} chars]"
    return text


@dataclass
class _Message:
    """One stored assistant message, which is one model reply within the turn."""

    id: str
    content: str = ""
    reasoning: str = ""
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    raw_usage: dict[str, Any] = field(default_factory=dict)

    @property
    def empty(self) -> bool:
        return not (self.content or self.reasoning or self.tool_calls)


class _Translator:
    """Turn Claude Code's stream-json events into HeronLab events and stored messages."""

    def __init__(self, turn: EngineTurn) -> None:
        self.db = turn.db
        self.session_id = turn.session["id"]
        self.engine_session_id = str(turn.session.get("engine_session_id") or "")
        self.engine_model = str(turn.session.get("engine_model") or "")
        self.replied = False
        self.error = ""
        self._init: dict[str, Any] = {}
        self._notice = ""
        self._auth_failed = False
        self._limit_reset: float | None = None
        self._limited = False
        self._streamed: set[str] = set()
        self._denied: set[str] = set()
        self._claimed_calls: set[str] = set()
        self._live_call_event: asyncio.Event | None = None
        self._calls: dict[str, tuple[_Message, dict[str, Any]]] = {}
        self.message = self._add_message()

    def notify_live_calls(self) -> None:
        if self._live_call_event is not None:
            self._live_call_event.set()

    def mark_denied(self, call_id: str) -> None:
        if call_id:
            self._denied.add(call_id)

    def _find_and_claim(
        self, tool_name: str, arguments: dict[str, Any]
    ) -> tuple[str, dict[str, Any]] | None:
        fallback: tuple[_Message, dict[str, Any]] | None = None
        for message, call in self._calls.values():
            if call["id"] in self._claimed_calls or call["status"] != "running":
                continue
            if call["name"] != tool_name:
                continue
            if call.get("arguments") == arguments:
                self._claimed_calls.add(call["id"])
                return message.id, call
            if fallback is None:
                fallback = (message, call)
        if fallback is not None:
            message, call = fallback
            self._claimed_calls.add(call["id"])
            return message.id, call
        return None

    async def claim_live_call(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        timeout: float = 0.35,
    ) -> tuple[str | None, dict[str, Any] | None]:
        found = self._find_and_claim(tool_name, arguments)
        if found is not None:
            return found
        deadline = time.monotonic() + max(0.0, timeout)
        if self._live_call_event is None:
            self._live_call_event = asyncio.Event()
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None, None
            self._live_call_event.clear()
            found = self._find_and_claim(tool_name, arguments)
            if found is not None:
                return found
            try:
                await asyncio.wait_for(self._live_call_event.wait(), timeout=remaining)
            except asyncio.TimeoutError:
                found = self._find_and_claim(tool_name, arguments)
                return found if found is not None else (None, None)

    def _add_message(self) -> _Message:
        row = self.db.add_chat_message(self.session_id, role="assistant", status="streaming")
        return _Message(id=row["id"])

    def start_event(self) -> dict[str, Any]:
        return {"type": "message_start", "message_id": self.message.id}

    def save(self, message: _Message, status: str = "done", error: str = "") -> None:
        self.db.update_chat_message(
            message.id,
            content=message.content,
            reasoning=message.reasoning,
            tool_calls=message.tool_calls,
            status=status,
            error=error,
            usage=_usage_from(message.raw_usage) if message.raw_usage else None,
        )

    def close(self) -> None:
        """Store what arrived, also when the turn was cancelled halfway."""
        for message, call in self._calls.values():
            if call["status"] in ("running", "awaiting_approval"):
                call["status"] = "error"
                self.save(message)
        self.save(self.message, status="error" if self.error else "done", error=self.error)

    def feed(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        if event.get("parent_tool_use_id"):
            return []
        kind = event.get("type")
        if kind == "stream_event":
            return self._on_stream(event.get("event") or {})
        if kind == "assistant":
            return self._on_assistant(event)
        if kind == "user":
            return self._on_tool_results(event.get("message") or {})
        if kind == "result":
            return self._on_result(event)
        if kind == "system":
            if event.get("subtype") == "init":
                self._init = event
            elif event.get("subtype") == "permission_denied":
                self._denied.add(str(event.get("tool_use_id") or ""))
        elif kind == "rate_limit_event":
            info = event.get("rate_limit_info") or {}
            self._limited = info.get("status") == "rejected"
            self._limit_reset = info.get("resetsAt")
        return []

    def _begin_reply(self, model: str) -> list[dict[str, Any]]:
        """Called when the model starts a reply, so the conversation exists and can be resumed."""
        self.replied = True
        session_id = str(self._init.get("session_id") or self.engine_session_id)
        if (session_id, model) != (self.engine_session_id, self.engine_model):
            self.engine_session_id, self.engine_model = session_id, model
            self.db.update_chat_session(
                self.session_id, engine_session_id=session_id, engine_model=model
            )
        if self.message.empty:
            return []
        self.save(self.message)
        self.message = self._add_message()
        return [self.start_event()]

    def _delta(self, kind: str, text: str) -> list[dict[str, Any]]:
        if not text:
            return []
        if kind == "content_delta":
            self.message.content += text
        else:
            self.message.reasoning += text
        return [{"type": kind, "message_id": self.message.id, "delta": text}]

    def _on_stream(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        kind = event.get("type")
        if kind == "message_start":
            api_message = event.get("message") or {}
            self._streamed.add(str(api_message.get("id") or ""))
            events = self._begin_reply(str(api_message.get("model") or ""))
            self.message.raw_usage = dict(api_message.get("usage") or {})
            return events
        if kind == "content_block_delta":
            delta = event.get("delta") or {}
            if delta.get("type") == "text_delta":
                return self._delta("content_delta", str(delta.get("text") or ""))
            if delta.get("type") == "thinking_delta":
                return self._delta("reasoning_delta", str(delta.get("thinking") or ""))
        elif kind == "message_delta":
            usage = event.get("usage") or {}
            self.message.raw_usage.update({k: v for k, v in usage.items() if v is not None})
        elif kind == "message_stop":
            self.save(self.message)
            return self._usage_event()
        return []

    def _usage_event(self) -> list[dict[str, Any]]:
        if not self.message.raw_usage:
            return []
        usage = _usage_from(self.message.raw_usage)
        return [{"type": "usage", "message_id": self.message.id, "usage": usage}]

    def _on_assistant(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        api_message = event.get("message") or {}
        blocks = [b for b in api_message.get("content") or [] if isinstance(b, dict)]
        if api_message.get("model") == "<synthetic>":
            # Written by Claude Code itself, usually to explain a failed request.
            self._notice = "\n".join(str(b.get("text") or "") for b in blocks).strip()
            self._auth_failed = event.get("error") == "authentication_failed"
            return []
        events: list[dict[str, Any]] = []
        message_id = str(api_message.get("id") or "")
        streamed = message_id in self._streamed
        if not streamed:
            # Claude Code falls back to whole replies when streaming fails.
            self._streamed.add(message_id)
            events += self._begin_reply(str(api_message.get("model") or ""))
            self.message.raw_usage = dict(api_message.get("usage") or {})
        for block in blocks:
            if block.get("type") == "tool_use":
                call = {
                    "id": str(block.get("id") or ""),
                    "name": _strip_mcp_prefix(str(block.get("name") or "")),
                    "arguments": block.get("input") or {},
                    "status": "running",
                }
                self.message.tool_calls.append(call)
                self._calls[call["id"]] = (self.message, call)
                events.append(
                    {"type": "tool_call", "message_id": self.message.id, "tool_call": dict(call)}
                )
            elif not streamed and block.get("type") == "text":
                events += self._delta("content_delta", str(block.get("text") or ""))
            elif not streamed and block.get("type") == "thinking":
                events += self._delta("reasoning_delta", str(block.get("thinking") or ""))
        if not streamed:
            events += self._usage_event()
        return events

    def _on_tool_results(self, api_message: dict[str, Any]) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        content = api_message.get("content")
        for block in content if isinstance(content, list) else []:
            if not isinstance(block, dict) or block.get("type") != "tool_result":
                continue
            found = self._calls.get(str(block.get("tool_use_id") or ""))
            if not found:
                continue
            message, call = found
            if call["id"] in self._denied:
                call["status"] = "denied"
            elif block.get("is_error"):
                call["status"] = "error"
            else:
                call["status"] = "done"
            call["output"] = _tool_output(block.get("content"))
            self.db.update_chat_message(message.id, tool_calls=message.tool_calls)
            self.db.add_chat_message(
                self.session_id,
                role="tool",
                content=call["output"],
                tool_call_id=call["id"],
                tool_name=call["name"],
                status=call["status"],
            )
            events.append({"type": "tool_result", "message_id": message.id, "tool_call": dict(call)})
        return events

    def _on_result(self, event: dict[str, Any]) -> list[dict[str, Any]]:
        text = str(event.get("result") or "").strip()
        if event.get("is_error") or event.get("subtype") != "success":
            details = [str(e) for e in event.get("errors") or []]
            self.fail("\n".join(details) or self._notice or text, event)
            return []
        if not self.replied:
            return self._delta("content_delta", text or self._notice)
        return []

    def fail(self, detail: str, result: dict[str, Any] | None = None) -> None:
        if (result or {}).get("startup_failure_reason") == "resume_target_not_found":
            self.db.update_chat_session(self.session_id, engine_session_id="")
            self.error = (
                "找不到这个会话在 Claude Code 里的记录，可能已被清理，或工作区被移动过。"
                "再次发送会重新开始，Claude 看不到之前的内容。"
            )
        elif self._auth_failed or "Not logged in" in detail:
            self.error = "Claude Code 尚未登录。登录方法见“设置 → 模型 → 大模型”。"
        elif self._limited:
            reset = (
                f"，{datetime.fromtimestamp(self._limit_reset):%m-%d %H:%M} 恢复"
                if self._limit_reset
                else ""
            )
            self.error = f"Claude 订阅额度已用完{reset}。"
        else:
            self.error = f"Claude Code 出错：{detail or '没有返回结果'}"


class ClaudeCodeEngine:
    id = "claude_code"
    name = "Claude Code"
    models = MODELS
    efforts = EFFORTS

    def __init__(self) -> None:
        self._status: tuple[float, EngineStatus] | None = None
        self._versions: dict[tuple[str, int], tuple[int, ...]] = {}

    # ---- status ----
    def _version(self, executable: Path) -> tuple[int, ...]:
        key = (str(executable), executable.stat().st_mtime_ns)
        if key not in self._versions:
            version = _parse_version(_run_quick(executable, "--version"))
            if not version:
                return ()
            self._versions[key] = version
        return self._versions[key]

    def describe(self) -> EngineStatus:
        if self._status:
            return self._status[1]
        return EngineStatus(
            id=self.id,
            name=self.name,
            state="checking",
            read_only=True,
            min_version=_dotted(MIN_VERSION),
            config_dir=str(config_dir()),
            models=MODELS,
            efforts=EFFORTS,
        )

    def probe(self, refresh: bool = False) -> EngineStatus:
        now = time.monotonic()
        if not refresh and self._status and now - self._status[0] < STATUS_TTL_SECONDS:
            return self._status[1]
        base = replace(self.describe(), state="ready", version="", account="")
        try:
            status = self._probe(base)
        except (OSError, ValueError, subprocess.SubprocessError):
            status = replace(base, state="error")
        self._status = (now, status)
        return status

    def _probe(self, base: EngineStatus) -> EngineStatus:
        executable = find_executable()
        if executable is None:
            return replace(base, state="not_installed")
        version = self._version(executable)
        if not version:
            return replace(base, state="error")
        base = replace(base, version=_dotted(version))
        if version < MIN_VERSION:
            return replace(base, state="outdated")
        auth = json.loads(_run_quick(executable, "auth", "status"))
        if not auth.get("loggedIn"):
            return replace(base, state="signed_out")
        return replace(base, account=str(auth.get("subscriptionType") or auth.get("authMethod") or ""))

    def require_executable(self) -> Path:
        executable = find_executable()
        if executable is None:
            raise ClaudeCodeError("没有找到 Claude Code。安装后请重启 HeronLab。")
        version = self._version(executable)
        if version < MIN_VERSION:
            raise ClaudeCodeError(
                f"Claude Code 版本过旧（{_dotted(version) or '未知'}），需要 {_dotted(MIN_VERSION)} 或更新。"
            )
        return executable

    # ---- chat ----
    async def run_turn(self, turn: EngineTurn) -> AsyncIterator[dict[str, Any]]:
        db, session = turn.db, turn.session
        record_user_message(db, session, turn.user_message)
        translator = _Translator(turn)
        try:
            yield translator.start_event()
            try:
                async for kind, payload in self._stream(turn, translator=translator):
                    if kind == "side":
                        yield payload
                        continue
                    for out in translator.feed(payload):
                        yield out
                    translator.notify_live_calls()
            except (ClaudeCodeError, OSError, subprocess.SubprocessError) as exc:
                translator.error = str(exc)
            if translator.error:
                yield {
                    "type": "error",
                    "message_id": translator.message.id,
                    "error": translator.error,
                }
        finally:
            translator.close()
        yield {"type": "done", "session": db.get_chat_session(session["id"])}

    async def _stream(
        self,
        turn: EngineTurn,
        *,
        translator: _Translator | None = None,
    ) -> AsyncIterator[tuple[str, Any]]:
        """Run Claude Code once and yield ``("cc", event)`` or fallback ``("side", event)``."""
        db, session = turn.db, turn.session
        settings = EngineSettings.load(db, self.id)
        if not settings.enabled:
            raise ClaudeCodeError("Claude Code 已在“设置 → 模型”中停用。")
        executable = await asyncio.to_thread(self.require_executable)
        module_type, workspace_id = session["module_type"], session["workspace_id"]
        try:
            ws_root = resolve_workspace_root(db, module_type, workspace_id)
        except ValueError as exc:
            raise ClaudeCodeError(str(exc)) from exc

        turn_state: dict[str, Any] = {}
        ui_context_text = await format_ui_context_text(
            db=db,
            module_type=module_type,
            workspace_id=workspace_id,
            ws_root=ws_root,
            session_id=session["id"],
            ui_context=turn.ui_context,
            turn_state=turn_state,
        )
        mcp_tools = get_claude_code_mcp_tools(
            db,
            module_type,
            command_policy=turn.command_policy,
        )
        base_rules = _MCP_BASE_RULES if mcp_tools else _BASE_RULES
        _, folder_rules = read_folder_agents_md_for_workspace(db, module_type, workspace_id)
        rules = build_workspace_rules(
            [r.format(module_type=module_type, workspace_id=workspace_id) for r in base_rules],
            ws_root=ws_root,
            preset_goal_id=turn.preset_goal_id,
            folder_agents_content=folder_rules,
        )
        # Transient ui_context is appended only to this turn's prompt, not persisted or in rules.
        prompt = turn.user_message
        if ui_context_text:
            prompt = f"{prompt}\n\n{ui_context_text}" if prompt else ui_context_text
        # A leading "/" would run a Claude Code command instead of reaching the model.
        if prompt.lstrip().startswith("/"):
            prompt = f"\n{prompt.lstrip()}"

        loop = asyncio.get_running_loop()
        event_queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

        def enqueue_side_event(ev: dict[str, Any]) -> None:
            try:
                loop.call_soon_threadsafe(event_queue.put_nowait, ("side", ev))
            except RuntimeError:
                pass

        fd, rules_name = tempfile.mkstemp(prefix="heron-rules-", suffix=".md")
        mcp_config_name: str | None = None
        binding_token: str | None = None
        proc: subprocess.Popen[bytes] | None = None
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(rules)

            mcp_config_file: Path | None = None
            allowed_mcp_tools: tuple[str, ...] = ()
            if mcp_tools:
                base_url = get_server_base_url() or turn.server_base_url
                if not base_url:
                    raise ClaudeCodeError(
                        "当前运行环境未监听本机端口，无法为 Claude Code 挂载 HeronLab 工具。"
                    )
                allowed_mcp_tools = tuple(t["name"] for t in mcp_tools)
                binding = mcp_bridge_registry.register(
                    db=db,
                    session_id=session["id"],
                    module_type=module_type,
                    workspace_id=workspace_id,
                    ws_root=ws_root,
                    allowed_tool_names=frozenset(allowed_mcp_tools),
                    command_policy=turn.command_policy,
                    ui_context=turn.ui_context,
                    turn_state=turn_state,
                    translator=translator,
                    on_event=enqueue_side_event,
                )
                binding_token = binding.token
                mcp_fd, mcp_config_name = tempfile.mkstemp(prefix="heron-mcp-", suffix=".json")
                mcp_payload = {
                    "mcpServers": {
                        MCP_SERVER_NAME: {
                            "type": "http",
                            "url": f"{base_url}{MCP_BRIDGE_PATH}",
                            "headers": {"Authorization": f"Bearer {binding.token}"},
                            "timeout": MCP_TOOL_TIMEOUT_MS,
                            "alwaysLoad": True,
                            "discoveryCache": False,
                        }
                    }
                }
                with os.fdopen(mcp_fd, "w", encoding="utf-8") as fh:
                    json.dump(mcp_payload, fh, ensure_ascii=False)
                mcp_config_file = Path(mcp_config_name)

            cmd = build_command(
                executable,
                Path(rules_name),
                str(session.get("engine_session_id") or ""),
                settings.model,
                next((e for e in (session.get("reasoning_effort"), settings.effort) if e in EFFORTS), ""),
                mcp_config_file=mcp_config_file,
                allowed_mcp_tools=allowed_mcp_tools,
            )
            proc = process_tree.spawn(
                cmd,
                build_env(with_mcp=bool(mcp_tools)),
                cwd=ws_root,
                stdin=subprocess.PIPE,
            )
            stderr_tail: deque[str] = deque(maxlen=20)
            async for kind, item in _pipe_events(proc, prompt, stderr_tail, event_queue):
                if kind == "side":
                    yield ("side", item)
                    continue
                try:
                    event = json.loads(item)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, dict):
                    yield ("cc", event)
                    if event.get("type") == "result":
                        # Let it finish saving the conversation before it is stopped below.
                        try:
                            await asyncio.to_thread(proc.wait, 10)
                        except subprocess.TimeoutExpired:
                            pass
                        return
            raise ClaudeCodeError(
                "Claude Code 意外退出：" + ("\n".join(stderr_tail) or "没有返回结果")
            )
        finally:
            if proc is not None:
                process_tree.kill_tree(proc)
                process_tree.release(proc)
            if binding_token is not None:
                mcp_bridge_registry.revoke(binding_token)
            Path(rules_name).unlink(missing_ok=True)
            if mcp_config_name is not None:
                Path(mcp_config_name).unlink(missing_ok=True)


async def _pipe_events(
    proc: subprocess.Popen[bytes],
    prompt: str,
    stderr_tail: deque[str],
    queue: asyncio.Queue[tuple[str, Any]],
) -> AsyncIterator[tuple[str, Any]]:
    """Send the prompt and yield stdout lines interleaved with fallback side events.

    Threads rather than asyncio subprocesses, which some Windows event loops lack.
    """
    loop = asyncio.get_running_loop()

    def put(kind: str, item: Any) -> None:
        try:
            loop.call_soon_threadsafe(queue.put_nowait, (kind, item))
        except RuntimeError:  # loop already closed on shutdown
            pass

    def write_prompt() -> None:
        try:
            with proc.stdin as stdin:
                stdin.write(prompt.encode("utf-8"))
        except OSError:  # it exited early; stdout or stderr says why
            pass

    def read_stdout() -> None:
        for line in proc.stdout:
            put("line", line)
        err_thread.join(timeout=5)
        put("eof", None)

    def read_stderr() -> None:
        for line in proc.stderr:
            if text := line.decode("utf-8", "replace").strip():
                stderr_tail.append(text)

    err_thread = threading.Thread(target=read_stderr, daemon=True)
    err_thread.start()
    for target in (write_prompt, read_stdout):
        threading.Thread(target=target, daemon=True).start()
    while True:
        kind, item = await queue.get()
        if kind == "eof":
            break
        yield kind, item
