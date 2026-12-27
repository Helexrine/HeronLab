"""Minimal MCP server plumbing (JSON-RPC 2.0) shared by the modules that let an outside AI push data.

A module supplies its tools and one function that runs them. Only tools it lists can be called.
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from typing import Any, Callable, TextIO

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from backend.core.config import HERON_ROOT, get_bootstrap_data_root
from backend.core.db import HeronDB

PROTOCOL_VERSION = "2024-11-05"

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


class McpToolError(Exception):
    """A tool refused the call; the caller gets the code, the message and the details."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.details = details or {}


@dataclass(frozen=True)
class McpServer:
    name: str
    version: str
    tools: Callable[[], list[dict[str, Any]]]


@dataclass(frozen=True)
class McpModule:
    """What a module declares (``ModuleManifest.mcp``) so that AI tools can start it with ``mcp <module id>``."""

    name: str  # in the settings of the AI tool
    server: McpServer
    handle: Callable[[HeronDB, Any], dict[str, Any] | None]


def _result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def error(req_id: Any, code: int, message: str, data: dict[str, Any] | None = None) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _tool_result(req_id: Any, data: dict[str, Any], *, is_error: bool) -> dict[str, Any]:
    return _result(req_id, {
        "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}],
        "structuredContent": data,
        "isError": is_error,
    })


def handle_jsonrpc(
    server: McpServer,
    request_obj: Any,
    call: Callable[[str, dict[str, Any]], dict[str, Any]],
    *,
    is_tool_enabled: Callable[[str], bool] | None = None,
) -> dict[str, Any] | None:
    """Answer one message; ``None`` for notifications, which get no answer."""
    if not isinstance(request_obj, dict):
        return error(None, INVALID_REQUEST, "Invalid Request: expected object")
    req_id = request_obj.get("id")
    if request_obj.get("jsonrpc") != "2.0":
        return error(req_id, INVALID_REQUEST, "Invalid Request: jsonrpc must be '2.0'")
    method = request_obj.get("method")
    if not isinstance(method, str) or not method.strip():
        return error(req_id, INVALID_REQUEST, "Invalid Request: method must be a string")
    method = method.strip()

    if method == "notifications/initialized" or ("id" not in request_obj and method.startswith("notifications/")):
        return None
    if method == "initialize":
        return _result(req_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": server.name, "version": server.version},
        })
    if method == "ping":
        return _result(req_id, {})

    def _visible_tools() -> list[dict[str, Any]]:
        raw_tools = server.tools()
        if is_tool_enabled is None:
            return raw_tools
        return [tool for tool in raw_tools if is_tool_enabled(str(tool.get("name") or ""))]

    if method == "tools/list":
        return _result(req_id, {"tools": _visible_tools()})
    if method != "tools/call":
        return error(req_id, METHOD_NOT_FOUND, f"Method not found: {method}")

    params = request_obj.get("params")
    if not isinstance(params, dict):
        return error(req_id, INVALID_PARAMS, "Invalid params: expected object")
    name = params.get("name")
    if not isinstance(name, str) or not name.strip():
        return error(req_id, INVALID_PARAMS, "Invalid params: tool 'name' must be a string")
    name = name.strip()
    all_names = [str(tool.get("name") or "") for tool in server.tools()]
    if name not in all_names:
        allowed = [str(tool.get("name") or "") for tool in _visible_tools()]
        return error(
            req_id, METHOD_NOT_FOUND, f"Tool '{name}' is not allowed or does not exist", {"allowed_tools": allowed}
        )
    if is_tool_enabled is not None and not is_tool_enabled(name):
        refusal = {
            "error": "TOOL_DISABLED",
            "message": f"Tool '{name}' is disabled.",
            "details": {"tool": name},
        }
        return _tool_result(req_id, refusal, is_error=True)
    arguments = params.get("arguments")
    if arguments is None:
        arguments = {}
    if not isinstance(arguments, dict):
        return error(req_id, INVALID_PARAMS, "Invalid params: 'arguments' must be an object")
    try:
        data = call(name, arguments)
    except McpToolError as exc:
        refusal = {"error": exc.code, "message": str(exc), "details": exc.details}
        return _tool_result(req_id, refusal, is_error=True)
    except ValueError as exc:
        refusal = {"error": "VALIDATION_ERROR", "message": str(exc), "details": {}}
        return _tool_result(req_id, refusal, is_error=True)
    except Exception as exc:
        return error(req_id, INTERNAL_ERROR, f"Internal error: {exc}")
    return _tool_result(req_id, data, is_error=False)


def handle_module_jsonrpc(
    db: HeronDB,
    module_id: str,
    server: McpServer,
    request_obj: Any,
    call: Callable[[str, dict[str, Any]], dict[str, Any]],
) -> dict[str, Any] | None:
    """Handle one JSON-RPC message while honoring ``mcp_tools.<module_id>`` overrides."""
    from .agent_tool_policy import is_mcp_tool_enabled

    return handle_jsonrpc(
        server,
        request_obj,
        call,
        is_tool_enabled=lambda tool_name: is_mcp_tool_enabled(db, module_id, tool_name),
    )


def http_router(
    prefix: str,
    tag: str,
    tools: Callable[[], list[dict[str, Any]]],
    handle: Callable[[Any], dict[str, Any] | None],
    *,
    module_id: str | None = None,
) -> APIRouter:
    """``GET <prefix>/tools`` lists the tools, ``POST <prefix>`` takes one message."""
    router = APIRouter(prefix=prefix, tags=[tag])

    @router.get("/tools")
    def list_tools() -> dict[str, Any]:
        raw_tools = tools()
        if module_id:
            from .agent_tool_policy import is_mcp_tool_enabled
            from .db import get_db

            db = get_db()
            raw_tools = [
                tool
                for tool in raw_tools
                if is_mcp_tool_enabled(db, module_id, str(tool.get("name") or ""))
            ]
        return {"tools": raw_tools}

    @router.post("")
    async def jsonrpc(request: Request) -> Response:
        try:
            body = await request.json()
        except Exception as exc:
            return JSONResponse(error(None, PARSE_ERROR, f"Parse error: {exc}"))
        response = handle(body)
        return Response(status_code=204) if response is None else JSONResponse(response)

    return router


# ---- the same messages over stdin and stdout, for clients that cannot follow the changing port ----
def open_db() -> HeronDB:
    """The user's database, found the same way the app finds it."""
    data_root = get_bootstrap_data_root()
    os.environ.setdefault("HERON_DATA_ROOT", str(data_root))
    db = HeronDB(db_path=data_root / "heron.db")
    with db.connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
    return db


def run_stdio_loop(
    name: str,
    handle: Callable[[Any], dict[str, Any] | None],
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """One JSON message per line until the input ends."""
    in_stream, out_stream, err_stream = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        request_obj: Any = None
        try:
            request_obj = json.loads(line)
            response = handle(request_obj)
        except json.JSONDecodeError as exc:
            response = error(None, PARSE_ERROR, f"Parse error: {exc}")
        except Exception as exc:
            err_stream.write(f"[{name}] unexpected error: {exc}\n")
            err_stream.flush()
            req_id = request_obj.get("id") if isinstance(request_obj, dict) else None
            response = error(req_id, INTERNAL_ERROR, f"Internal error: {exc}")
        if response is not None:
            try:
                out_stream.write(json.dumps(response, ensure_ascii=False) + "\n")
                out_stream.flush()
            except BrokenPipeError:
                return 0
    return 0


def run_stdio_server(name: str, handle: Callable[[HeronDB, Any], dict[str, Any] | None]) -> int:
    """Entry point of the stdio scripts; everything but the messages goes to stderr."""
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    try:
        db = open_db()
    except Exception as exc:
        print(f"[{name}] startup failed: {exc}", file=sys.stderr, flush=True)
        return 1
    print(f"[{name}] ready (db={db.db_path})", file=sys.stderr, flush=True)
    try:
        return run_stdio_loop(name, lambda message: handle(db, message))
    except KeyboardInterrupt:
        return 0


def _declared(module: str) -> McpModule:
    from .module_registry import get_module

    manifest = get_module(module)
    if manifest is None or manifest.mcp is None:
        raise LookupError(module)
    return manifest.mcp()


def run_module(module: str) -> int:
    """``heron-backend mcp <module id>``: what an AI tool starts."""
    try:
        declared = _declared(module)
    except LookupError:
        print(f"no MCP server for {module!r}", file=sys.stderr, flush=True)
        return 2
    return run_stdio_server(declared.server.name, declared.handle)


def client_config(module: str) -> dict[str, Any]:
    """The entry for the settings of an AI tool. It names the pointer to the data, so moving the data is fine."""
    declared = _declared(module)
    frozen = getattr(sys, "frozen", False)
    script = [] if frozen else [str(HERON_ROOT / "backend" / "sidecar_entry.py")]
    entry: dict[str, Any] = {"command": sys.executable, "args": [*script, "mcp", module]}
    if pointer := os.environ.get("HERON_POINTER_DIR", "").strip():
        entry["env"] = {"HERON_POINTER_DIR": pointer}
    return {"mcpServers": {declared.name: entry}}


config_router = APIRouter(prefix="/api/mcp-config", tags=["mcp"])


@config_router.get("/{module}")
def api_client_config(module: str) -> dict[str, Any]:
    try:
        return client_config(module)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="这个模块不接收外部 AI 的内容") from exc
