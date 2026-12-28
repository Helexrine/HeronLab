"""Ephemeral run-scoped loopback HTTP MCP bridge for external chat engines.

Binds a one-time Bearer token to ``(session_id, module_type, workspace_id, ws_root)``
for the duration of a single engine turn, forwarding enabled non-file HeronLab tools
through the unified ``invoke_agent_tool`` policy, approval, and guardrail pipeline.
"""
from __future__ import annotations

import asyncio
import hmac
import ipaddress
import json
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse, StreamingResponse

from .agent_harness import invoke_agent_tool
from .agent_tool_policy import (
    SHARED_FILE_TOOL_SPECS,
    get_module_agent_tool_specs,
)
from .agent_tools import get_openai_tools
from .db import HeronDB
from .module_registry import get_module

MCP_SERVER_NAME = "heron"
MCP_TOOL_PREFIX = f"mcp__{MCP_SERVER_NAME}__"
MCP_BRIDGE_PATH = "/api/agent/mcp"
MCP_TOOL_TIMEOUT_MS = 86_400_000
DEFAULT_TOKEN_TTL_SECONDS: float = 86_400.0
DEFAULT_SSE_KEEPALIVE_SECONDS: float = 20.0
DEFAULT_APPROVAL_TIMEOUT_SECONDS: float | None = None

SHARED_FILE_TOOL_NAMES: frozenset[str] = frozenset(spec.name for spec in SHARED_FILE_TOOL_SPECS)

_server_base_url: str = ""


def format_loopback_base_url(host: str | None, port: int | None) -> str:
    """Return a canonical ``http://<loopback>:<port>`` URL, or ``""`` if not loopback."""
    if not port:
        return ""
    try:
        port_num = int(port)
    except (TypeError, ValueError):
        return ""
    if port_num <= 0 or port_num > 65535:
        return ""
    raw = (host or "").strip().lower().strip("[]")
    if raw in ("", "0.0.0.0", "::", "localhost"):
        return f"http://127.0.0.1:{port_num}"
    if raw == "::1":
        return f"http://[::1]:{port_num}"
    try:
        addr = ipaddress.ip_address(raw)
    except ValueError:
        return ""
    if not addr.is_loopback:
        return ""
    if addr.version == 6:
        return f"http://[{raw}]:{port_num}"
    return f"http://{raw}:{port_num}"


def set_server_base_url(host: str | None, port: int | None) -> str:
    """Record the sidecar server's loopback base URL for ephemeral MCP configs."""
    global _server_base_url
    _server_base_url = format_loopback_base_url(host, port)
    return _server_base_url


def get_server_base_url() -> str:
    return _server_base_url


def get_claude_code_mcp_tools(
    db: HeronDB,
    module_type: str,
    *,
    command_policy: str = "ask",
) -> list[dict[str, Any]]:
    """Return enabled non-file HeronLab tools formatted as MCP tool definitions."""
    raw_tools = get_openai_tools(
        module_type=module_type,
        db=db,
        command_policy=command_policy,
    )
    mcp_tools: list[dict[str, Any]] = []
    for entry in raw_tools:
        fn = entry.get("function") if isinstance(entry, dict) else None
        if not isinstance(fn, dict):
            continue
        name = str(fn.get("name") or "").strip()
        if not name or name in SHARED_FILE_TOOL_NAMES:
            continue
        params = fn.get("parameters")
        schema = (
            dict(params)
            if isinstance(params, dict)
            else {"type": "object", "properties": {}}
        )
        schema.setdefault("type", "object")
        if schema.get("type") == "object" and "properties" not in schema:
            schema["properties"] = {}
        mcp_tools.append(
            {
                "name": name,
                "description": str(fn.get("description") or ""),
                "inputSchema": schema,
            }
        )
    return mcp_tools


@dataclass
class McpBridgeBinding:
    """In-memory scope bound to a single turn's ephemeral Bearer token."""

    token: str
    session_id: str
    module_type: str
    workspace_id: str
    ws_root: Path
    db: HeronDB
    command_policy: str = "ask"
    ui_context: dict[str, Any] | None = None
    turn_state: dict[str, Any] = field(default_factory=dict)
    allowed_tool_names: frozenset[str] = field(default_factory=frozenset)
    created_at: float = field(default_factory=time.monotonic)
    expires_at: float | None = None
    revoked: bool = False
    translator: Any | None = None
    on_event: Callable[[dict[str, Any]], None] | None = None
    active_tasks: set[asyncio.Task[Any]] = field(default_factory=set)

    def is_expired(self) -> bool:
        return self.expires_at is not None and time.monotonic() >= self.expires_at

    def is_active(self) -> bool:
        return not self.revoked and not self.is_expired()

    def cancel_active_tasks(self) -> None:
        for task in list(self.active_tasks):
            if not task.done():
                task.cancel()


class McpBridgeRegistry:
    """Registry of active run-scoped MCP bridge tokens."""

    def __init__(self) -> None:
        self._by_token: dict[str, McpBridgeBinding] = {}
        self._session_tokens: dict[str, set[str]] = {}

    def register(
        self,
        *,
        db: HeronDB,
        session_id: str,
        module_type: str,
        workspace_id: str,
        ws_root: Path,
        allowed_tool_names: frozenset[str],
        command_policy: str = "ask",
        ui_context: dict[str, Any] | None = None,
        turn_state: dict[str, Any] | None = None,
        translator: Any | None = None,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        ttl_seconds: float | None = None,
    ) -> McpBridgeBinding:
        token = secrets.token_urlsafe(32)
        ttl = DEFAULT_TOKEN_TTL_SECONDS if ttl_seconds is None else ttl_seconds
        now = time.monotonic()
        if ttl is None:
            expires_at = None
        elif ttl <= 0:
            expires_at = now
        else:
            expires_at = now + ttl
        binding = McpBridgeBinding(
            token=token,
            session_id=session_id,
            module_type=module_type,
            workspace_id=workspace_id,
            ws_root=ws_root,
            db=db,
            command_policy=command_policy,
            ui_context=dict(ui_context) if isinstance(ui_context, dict) else None,
            turn_state=turn_state if turn_state is not None else {},
            allowed_tool_names=frozenset(allowed_tool_names),
            created_at=now,
            expires_at=expires_at,
            translator=translator,
            on_event=on_event,
        )
        self._by_token[token] = binding
        self._session_tokens.setdefault(session_id, set()).add(token)
        return binding

    def authenticate(self, token: str) -> tuple[McpBridgeBinding | None, str]:
        if not token:
            return None, "Missing or invalid MCP bridge token"
        matched_key: str | None = None
        for key in list(self._by_token):
            if hmac.compare_digest(key, token):
                matched_key = key
                break
        if matched_key is None:
            return None, "Missing or invalid MCP bridge token"
        binding = self._by_token.get(matched_key)
        if binding is None:
            return None, "Missing or invalid MCP bridge token"
        if binding.revoked:
            self.revoke(matched_key)
            return None, "MCP bridge token revoked"
        if binding.is_expired():
            self.revoke(matched_key)
            return None, "MCP bridge token expired"
        return binding, ""

    def revoke(self, token: str) -> bool:
        binding = self._by_token.pop(token, None)
        if binding is None:
            return False
        binding.revoked = True
        tokens = self._session_tokens.get(binding.session_id)
        if tokens is not None:
            tokens.discard(token)
            if not tokens:
                self._session_tokens.pop(binding.session_id, None)
        binding.cancel_active_tasks()
        return True

    def revoke_session(self, session_id: str) -> int:
        tokens = list(self._session_tokens.pop(session_id, ()))
        count = 0
        for token in tokens:
            if self.revoke(token):
                count += 1
        return count

    def reset_for_tests(self) -> None:
        for token in list(self._by_token):
            self.revoke(token)
        self._by_token.clear()
        self._session_tokens.clear()


mcp_bridge_registry = McpBridgeRegistry()

router = APIRouter(prefix="/api/agent", tags=["agent-mcp"])


def _extract_bearer(request: Request) -> str:
    auth = request.headers.get("authorization", "")
    parts = auth.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return ""
    return parts[1].strip()


def _require_binding(request: Request) -> McpBridgeBinding:
    binding, reason = mcp_bridge_registry.authenticate(_extract_bearer(request))
    if binding is None:
        raise HTTPException(status_code=401, detail=reason)
    return binding


def _rpc_error(rpc_id: Any, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": rpc_id,
        "error": {"code": code, "message": message},
    }


def _rpc_result(rpc_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": rpc_id,
        "result": result,
    }


def _tool_result_rpc(rpc_id: Any, text: str, *, is_error: bool) -> dict[str, Any]:
    return _rpc_result(
        rpc_id,
        {
            "content": [{"type": "text", "text": text}],
            "isError": is_error,
        },
    )


def _tool_error_rpc(rpc_id: Any, message: str) -> dict[str, Any]:
    return _tool_result_rpc(rpc_id, message, is_error=True)


@router.get("/mcp")
async def mcp_bridge_get(request: Request) -> Response:
    _require_binding(request)
    return Response(status_code=405, headers={"Allow": "POST, DELETE"})


@router.delete("/mcp")
async def mcp_bridge_delete(request: Request) -> Response:
    _require_binding(request)
    return Response(status_code=204)


@router.post("/mcp")
async def mcp_bridge_post(request: Request) -> Response:
    binding = _require_binding(request)
    raw = await request.body()
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return JSONResponse(_rpc_error(None, -32700, "Parse error"))
    if not isinstance(body, dict):
        return JSONResponse(_rpc_error(None, -32600, "Invalid Request"))

    rpc_id = body.get("id")
    method = str(body.get("method") or "")
    params = body.get("params")

    if "id" not in body or method.startswith("notifications/"):
        return Response(status_code=202)

    if method == "initialize":
        req_ver = str((params or {}).get("protocolVersion") or "") if isinstance(params, dict) else ""
        protocol_version = "2024-11-05" if req_ver == "2024-11-05" else "2025-03-26"
        return JSONResponse(
            _rpc_result(
                rpc_id,
                {
                    "protocolVersion": protocol_version,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "heron-agent-mcp", "version": "1.0.0"},
                },
            )
        )

    if method == "ping":
        return JSONResponse(_rpc_result(rpc_id, {}))

    if method == "tools/list":
        tools = [
            tool
            for tool in get_claude_code_mcp_tools(
                binding.db,
                binding.module_type,
                command_policy=binding.command_policy,
            )
            if tool["name"] in binding.allowed_tool_names
        ]
        return JSONResponse(_rpc_result(rpc_id, {"tools": tools}))

    if method != "tools/call":
        return JSONResponse(_rpc_error(rpc_id, -32601, f"Method not found: {method}"))

    if not isinstance(params, dict):
        return JSONResponse(_rpc_error(rpc_id, -32602, "Invalid params"))
    tool_name = str(params.get("name") or "").strip()
    arguments = params.get("arguments")
    if arguments is None:
        arguments = {}
    if not tool_name or not isinstance(arguments, dict):
        return JSONResponse(_rpc_error(rpc_id, -32602, "Invalid params"))

    async def _run_tool_call() -> dict[str, Any]:
        if not binding.is_active():
            return _tool_error_rpc(rpc_id, "MCP bridge session is no longer active.")
        if tool_name in SHARED_FILE_TOOL_NAMES:
            return _tool_error_rpc(
                rpc_id,
                f"Tool '{tool_name}' is not permitted via the HeronLab MCP bridge.",
            )

        message_id: str | None = None
        tool_call: dict[str, Any] | None = None
        if binding.translator is not None and hasattr(binding.translator, "claim_live_call"):
            try:
                message_id, tool_call = await binding.translator.claim_live_call(
                    tool_name,
                    arguments,
                    timeout=0.35,
                )
            except asyncio.CancelledError:
                cur = asyncio.current_task()
                if binding.revoked or cur is None or cur.cancelling() == 0:
                    return _tool_error_rpc(rpc_id, "Tool execution cancelled.")
                raise

        if tool_name not in binding.allowed_tool_names:
            manifest = get_module(binding.module_type)
            known_names = (
                {spec.name for spec in get_module_agent_tool_specs(manifest)}
                if manifest is not None
                else set()
            )
            if tool_name in known_names:
                msg = f"Tool '{tool_name}' is disabled by policy."
            else:
                msg = f"Tool '{tool_name}' is not available in module '{binding.module_type}'."
            if tool_call is not None and binding.translator is not None:
                binding.translator.mark_denied(str(tool_call.get("id") or ""))
            return _tool_error_rpc(rpc_id, msg)

        try:
            result = await invoke_agent_tool(
                db=binding.db,
                session_id=binding.session_id,
                module_type=binding.module_type,
                workspace_id=binding.workspace_id,
                ws_root=binding.ws_root,
                tool_name=tool_name,
                arguments=arguments,
                command_policy=binding.command_policy,
                ui_context=binding.ui_context,
                turn_state=binding.turn_state,
                message_id=message_id,
                tool_call=tool_call,
                on_event=binding.on_event,
                approval_timeout_seconds=DEFAULT_APPROVAL_TIMEOUT_SECONDS,
            )
        except asyncio.CancelledError:
            cur = asyncio.current_task()
            if binding.revoked or cur is None or cur.cancelling() == 0:
                return _tool_error_rpc(rpc_id, "Tool execution cancelled.")
            raise

        if (
            result.status == "denied"
            and tool_call is not None
            and binding.translator is not None
        ):
            binding.translator.mark_denied(str(tool_call.get("id") or ""))

        return _tool_result_rpc(
            rpc_id,
            result.output,
            is_error=(result.status != "done"),
        )

    accept = (request.headers.get("accept") or "").lower()
    if "text/event-stream" in accept:

        async def _sse_stream():
            task = asyncio.create_task(_run_tool_call())
            binding.active_tasks.add(task)
            try:
                yield ": connected\n\n"
                while not task.done():
                    wait_s = max(0.01, float(DEFAULT_SSE_KEEPALIVE_SECONDS))
                    done, _ = await asyncio.wait({task}, timeout=wait_s)
                    if not done:
                        yield ": keepalive\n\n"
                if task.cancelled():
                    payload = _tool_error_rpc(rpc_id, "Tool execution cancelled.")
                else:
                    payload = task.result()
                yield f"event: message\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
            finally:
                binding.active_tasks.discard(task)
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)

        return StreamingResponse(
            _sse_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    task = asyncio.create_task(_run_tool_call())
    binding.active_tasks.add(task)
    try:
        payload = await task
    except asyncio.CancelledError:
        cur = asyncio.current_task()
        if binding.revoked or cur is None or cur.cancelling() == 0:
            payload = _tool_error_rpc(rpc_id, "Tool execution cancelled.")
        else:
            raise
    finally:
        binding.active_tasks.discard(task)
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    return JSONResponse(payload)
