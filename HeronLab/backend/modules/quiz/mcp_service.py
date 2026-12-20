"""Controlled domain MCP service for Memory Quiz (strict 3-tool whitelist).

Security invariants:
- Only exposes the 3 tools defined in ``schema.MCP_WHITELIST_TOOLS``.
- Zero shell execution, zero arbitrary filesystem read/write, zero silent overwrite.
- Any tool name outside the whitelist is strictly rejected (``ValueError`` / JSON-RPC ``-32601``).
"""
from __future__ import annotations

import copy
import importlib
import json
from typing import Any

from backend.core.db import HeronDB

from .schema import (
    CONFLICT_POLICIES,
    INGEST_MODES,
    MCP_WHITELIST_TOOLS,
    QuizConflictError,
    QuizError,
    QuizIntegrityError,
    QuizNotFoundError,
    QuizValidationError,
    ValidationIssue,
)

MCP_PROTOCOL_VERSION = "2024-11-05"
MCP_SERVER_NAME = "heron-quiz-mcp"
MCP_SERVER_VERSION = "1.0.0"

_JSONRPC_PARSE_ERROR = -32700
_JSONRPC_INVALID_REQUEST = -32600
_JSONRPC_METHOD_NOT_FOUND = -32601
_JSONRPC_INVALID_PARAMS = -32602
_JSONRPC_INTERNAL_ERROR = -32603

_ALLOWED_TOOL_SET: frozenset[str] = frozenset(MCP_WHITELIST_TOOLS)

_TOOL_SPECS: tuple[dict[str, Any], ...] = (
    {
        "name": "quiz_validate_payload",
        "description": (
            "Validate a QuizImportPayload (v1) without writing to the database. "
            "Checks schema, question-type item payloads, asset path safety, and card references."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "payload": {
                    "type": "object",
                    "description": (
                        "QuizImportPayload v1 object containing deck, items, "
                        "and optional cards, assets, and source_meta."
                    ),
                },
            },
            "required": ["payload"],
            "additionalProperties": False,
        },
    },
    {
        "name": "quiz_upsert_deck",
        "description": (
            "Stage a QuizImportPayload (v1) as a draft or commit it to the Memory Quiz "
            "database using an explicit conflict policy. Never silently overwrites existing decks."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "payload": {
                    "type": "object",
                    "description": "QuizImportPayload v1 object to stage or commit.",
                },
                "mode": {
                    "type": "string",
                    "enum": list(INGEST_MODES),
                    "default": "draft",
                    "description": (
                        "Write mode: 'draft' saves to quiz_drafts for review; "
                        "'commit' writes deck and items transactionally."
                    ),
                },
                "conflict_policy": {
                    "type": "string",
                    "enum": ["reject", "create_new", "new_version"],
                    "default": "reject",
                    "description": (
                        "Conflict resolution when a deck slug already exists on commit. "
                        "Defaults to 'reject' to forbid silent overwrite."
                    ),
                },
            },
            "required": ["payload"],
            "additionalProperties": False,
        },
    },
    {
        "name": "quiz_card_upsert",
        "description": (
            "Create or update a private knowledge side card (word, country, or generic) "
            "and its normalized disambiguation aliases."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "card": {
                    "type": "object",
                    "description": (
                        "QuizCardInput object containing canonical_name and optional id, "
                        "card_type, disambiguation_hint, aliases, structured, and body_md."
                    ),
                },
            },
            "required": ["card"],
            "additionalProperties": False,
        },
    },
)

if tuple(spec["name"] for spec in _TOOL_SPECS) != MCP_WHITELIST_TOOLS:
    raise RuntimeError("MCP tool specifications drifted from schema.MCP_WHITELIST_TOOLS")


def get_quiz_mcp_tools() -> list[dict[str, Any]]:
    """Return MCP ``tools/list`` definitions for the strict 3-tool whitelist."""
    return [copy.deepcopy(spec) for spec in _TOOL_SPECS]


def get_quiz_openai_tools() -> list[dict[str, Any]]:
    """Return OpenAI function-calling tool schemas for AgentDock injection."""
    return [
        {
            "type": "function",
            "function": {
                "name": spec["name"],
                "description": spec["description"],
                "parameters": copy.deepcopy(spec["inputSchema"]),
            },
        }
        for spec in _TOOL_SPECS
    ]


def _to_jsonable(value: Any) -> Any:
    """Convert Pydantic models and nested containers into plain JSON-serializable values."""
    if hasattr(value, "model_dump") and callable(value.model_dump):
        return value.model_dump()
    if isinstance(value, dict):
        return {str(k): _to_jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_to_jsonable(item) for item in value]
    return value


def _require_dict_arg(arguments: dict[str, Any], key: str) -> dict[str, Any]:
    val = arguments.get(key)
    if not isinstance(val, dict):
        raise QuizValidationError(
            f"Argument '{key}' must be a JSON object",
            issues=[
                ValidationIssue(
                    level="error",
                    path=key,
                    code="INVALID_ARGUMENT",
                    message=f"Argument '{key}' must be a JSON object",
                )
            ],
        )
    return val


def _best_effort_record_card_audit(
    db: HeronDB,
    *,
    channel: str,
    card_input: dict[str, Any],
    result_data: Any,
) -> None:
    try:
        ingestion = importlib.import_module("backend.modules.quiz.ingestion")
        recorder = getattr(ingestion, "record_import_audit", None)
        if not callable(recorder):
            return
        card_id = ""
        card_type = ""
        canonical_name = ""
        if isinstance(result_data, dict):
            card_id = str(result_data.get("id") or "")
            card_type = str(result_data.get("card_type") or "")
            canonical_name = str(result_data.get("canonical_name") or "")
        summary = {
            "card_id": card_id,
            "card_type": card_type or str(card_input.get("card_type") or ""),
            "canonical_name": canonical_name or str(card_input.get("canonical_name") or ""),
        }
        recorder(
            db,
            channel=channel,
            tool_name="quiz_card_upsert",
            source_ref=card_id or summary["canonical_name"],
            conflict_policy="",
            deck_id="",
            result="ok",
            summary=summary,
        )
    except Exception:
        # Audit recording for card upserts is strictly best-effort.
        return


def execute_quiz_mcp_tool(
    db: HeronDB,
    tool_name: str,
    arguments: dict[str, Any],
    *,
    channel: str = "mcp_http",
) -> dict[str, Any]:
    """Execute one of the 3 whitelisted Memory Quiz MCP tools."""
    clean_name = str(tool_name or "").strip()
    if clean_name not in _ALLOWED_TOOL_SET:
        raise ValueError(
            f"Tool {clean_name!r} is not allowed; whitelist is {list(MCP_WHITELIST_TOOLS)}"
        )

    args = {} if arguments is None else arguments
    if not isinstance(args, dict):
        raise QuizValidationError(
            "Tool arguments must be a JSON object",
            issues=[
                ValidationIssue(
                    level="error",
                    path="arguments",
                    code="INVALID_ARGUMENT",
                    message="Tool arguments must be a JSON object",
                )
            ],
        )

    if clean_name == "quiz_validate_payload":
        payload = _require_dict_arg(args, "payload")
        ingestion = importlib.import_module("backend.modules.quiz.ingestion")
        raw_result = ingestion.validate_payload(db, payload)
        data = _to_jsonable(raw_result)
        return data if isinstance(data, dict) else {"result": data}

    if clean_name == "quiz_upsert_deck":
        payload = _require_dict_arg(args, "payload")
        mode_raw = args.get("mode", "draft")
        mode = "draft" if mode_raw is None else str(mode_raw).strip()
        if mode not in INGEST_MODES:
            raise QuizValidationError(
                f"Invalid mode {mode!r}; expected one of {INGEST_MODES}",
                issues=[
                    ValidationIssue(
                        level="error",
                        path="mode",
                        code="INVALID_ARGUMENT",
                        message=f"mode must be one of {list(INGEST_MODES)}",
                    )
                ],
            )
        policy_raw = args.get("conflict_policy", "reject")
        conflict_policy = "reject" if policy_raw is None else str(policy_raw).strip()
        if conflict_policy not in CONFLICT_POLICIES:
            raise QuizValidationError(
                f"Invalid conflict_policy {conflict_policy!r}; expected one of {CONFLICT_POLICIES}",
                issues=[
                    ValidationIssue(
                        level="error",
                        path="conflict_policy",
                        code="INVALID_ARGUMENT",
                        message=f"conflict_policy must be one of {list(CONFLICT_POLICIES)}",
                    )
                ],
            )
        ingestion = importlib.import_module("backend.modules.quiz.ingestion")
        raw_result = ingestion.ingest_payload(
            db,
            payload,
            mode=mode,
            conflict_policy=conflict_policy,
            channel=channel,
            tool_name="quiz_upsert_deck",
        )
        data = _to_jsonable(raw_result)
        return data if isinstance(data, dict) else {"result": data}

    # clean_name == "quiz_card_upsert"
    card = _require_dict_arg(args, "card")
    cards = importlib.import_module("backend.modules.quiz.cards")
    raw_result = cards.upsert_card(db, card)
    data = _to_jsonable(raw_result)
    _best_effort_record_card_audit(db, channel=channel, card_input=card, result_data=data)
    return data if isinstance(data, dict) else {"result": data}


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(
    req_id: Any, code: int, message: str, *, data: dict[str, Any] | None = None
) -> dict[str, Any]:
    err: dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        err["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": err}


def _mcp_tool_error_result(code: str, message: str, details: dict[str, Any]) -> dict[str, Any]:
    error_payload = {
        "error": code,
        "message": message,
        "details": details,
    }
    return {
        "content": [
            {
                "type": "text",
                "text": json.dumps(error_payload, ensure_ascii=False),
            }
        ],
        "structuredContent": error_payload,
        "isError": True,
    }


def handle_mcp_jsonrpc(
    db: HeronDB,
    request_obj: dict[str, Any],
    *,
    channel: str = "mcp_http",
) -> dict[str, Any] | None:
    """Handle a single JSON-RPC 2.0 MCP message.

    Returns ``None`` for notifications such as ``notifications/initialized``.
    """
    if not isinstance(request_obj, dict):
        return _jsonrpc_error(None, _JSONRPC_INVALID_REQUEST, "Invalid Request: expected object")

    req_id = request_obj.get("id")
    is_notification = "id" not in request_obj
    if request_obj.get("jsonrpc") != "2.0":
        return _jsonrpc_error(req_id, _JSONRPC_INVALID_REQUEST, "Invalid Request: jsonrpc must be '2.0'")

    method = request_obj.get("method")
    if not isinstance(method, str) or not method.strip():
        return _jsonrpc_error(req_id, _JSONRPC_INVALID_REQUEST, "Invalid Request: method must be a string")

    method = method.strip()
    params = request_obj.get("params")

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        return _jsonrpc_result(
            req_id,
            {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {
                    "name": MCP_SERVER_NAME,
                    "version": MCP_SERVER_VERSION,
                },
            },
        )

    if method == "ping":
        return _jsonrpc_result(req_id, {})

    if method == "tools/list":
        return _jsonrpc_result(req_id, {"tools": get_quiz_mcp_tools()})

    if method == "tools/call":
        if not isinstance(params, dict):
            return _jsonrpc_error(
                req_id, _JSONRPC_INVALID_PARAMS, "Invalid params: expected object"
            )
        tool_name = params.get("name")
        if not isinstance(tool_name, str) or not tool_name.strip():
            return _jsonrpc_error(
                req_id, _JSONRPC_INVALID_PARAMS, "Invalid params: tool 'name' must be a string"
            )
        tool_name = tool_name.strip()
        if tool_name not in _ALLOWED_TOOL_SET:
            return _jsonrpc_error(
                req_id,
                _JSONRPC_METHOD_NOT_FOUND,
                f"Tool '{tool_name}' is not allowed or does not exist",
                data={"allowed_tools": list(MCP_WHITELIST_TOOLS)},
            )
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return _jsonrpc_error(
                req_id,
                _JSONRPC_INVALID_PARAMS,
                "Invalid params: 'arguments' must be an object",
            )
        try:
            data = execute_quiz_mcp_tool(db, tool_name, arguments, channel=channel)
        except (QuizConflictError, QuizValidationError, QuizIntegrityError, QuizNotFoundError, QuizError) as exc:
            return _jsonrpc_result(
                req_id,
                _mcp_tool_error_result(exc.code, str(exc), exc.details),
            )
        except ValueError as exc:
            return _jsonrpc_result(
                req_id,
                _mcp_tool_error_result("VALIDATION_ERROR", str(exc), {}),
            )
        except Exception as exc:
            return _jsonrpc_error(req_id, _JSONRPC_INTERNAL_ERROR, f"Internal error: {exc}")

        return _jsonrpc_result(
            req_id,
            {
                "content": [
                    {
                        "type": "text",
                        "text": json.dumps(data, ensure_ascii=False),
                    }
                ],
                "structuredContent": data,
                "isError": False,
            },
        )

    if is_notification and method.startswith("notifications/"):
        return None

    return _jsonrpc_error(req_id, _JSONRPC_METHOD_NOT_FOUND, f"Method not found: {method}")
