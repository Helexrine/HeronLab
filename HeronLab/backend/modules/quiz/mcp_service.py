"""Controlled domain MCP service for Memory Quiz (strict 3-tool whitelist).

Security invariants:
- Only exposes the 3 tools defined in ``schema.MCP_WHITELIST_TOOLS``.
- Zero shell execution, zero arbitrary filesystem read/write, zero silent overwrite.
- Any tool name outside the whitelist is strictly rejected (``ValueError`` / JSON-RPC ``-32601``).
"""
from __future__ import annotations

import base64
import copy
import importlib
import json
from pathlib import Path, PurePosixPath
from typing import Any

from backend.core.db import HeronDB

from .schema import (
    CONFLICT_POLICIES,
    INGEST_MODES,
    MAX_INLINE_ASSET_BYTES,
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

ALLOWED_WORKSPACE_ASSET_EXTS: frozenset[str] = frozenset(
    {".svg", ".png", ".jpg", ".jpeg", ".webp", ".gif"}
)
_WORKSPACE_ASSET_MIME_MAP: dict[str, str] = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
MAX_WORKSPACE_ASSET_BYTES: int = min(MAX_INLINE_ASSET_BYTES, 5 * 1024 * 1024)

_QUIZ_PAYLOAD_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "description": (
        "QuizImportPayload v1 object containing deck, items, and optional cards, assets, "
        "and source_meta. External URLs (http://, https://, data:) are strictly forbidden; "
        "all media must be local relative refs ('assets/<rel>' for deck-scoped or 'shared:<rel>' "
        "for module-shared assets)."
    ),
    "properties": {
        "schema_version": {"type": "integer", "enum": [1], "default": 1},
        "deck": {
            "type": "object",
            "description": "Deck metadata (title required; optional slug, description, question_type, source_type, source_ref, tags, meta).",
            "properties": {
                "title": {"type": "string"},
                "slug": {"type": "string"},
                "description": {"type": "string"},
                "question_type": {
                    "type": "string",
                    "enum": ["text_recall", "svg_map_click"],
                    "default": "text_recall",
                },
                "source_type": {"type": "string"},
                "source_ref": {"type": "string"},
                "version": {"type": "integer", "minimum": 1},
                "tags": {"type": "array", "items": {"type": "string"}},
                "meta": {"type": "object"},
            },
            "required": ["title"],
        },
        "items": {
            "type": "array",
            "minItems": 1,
            "description": "Quiz items. Attach an image/SVG to an item via 'asset_ref' ('assets/<rel>' or 'shared:<rel>').",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "section_title": {"type": "string"},
                    "section_order": {"type": "integer"},
                    "item_order": {"type": "integer"},
                    "prompt": {"type": "string"},
                    "answer_canonical": {"type": "string"},
                    "aliases": {"type": "array", "items": {"type": "string"}},
                    "payload": {"type": "object"},
                    "asset_ref": {
                        "type": "string",
                        "description": (
                            "Optional local asset reference: 'assets/<rel>' (deck-exclusive, must be "
                            "declared in payload.assets) or 'shared:<rel>' (module shared asset). "
                            "External URLs and '..' path traversal are forbidden."
                        ),
                    },
                    "card_id": {"type": "string"},
                    "card_ref": {"type": "string"},
                    "card_type": {"type": "string", "enum": ["", "word", "country", "generic"]},
                    "disambiguation_hint": {"type": "string"},
                },
                "required": ["prompt", "answer_canonical"],
            },
        },
        "assets": {
            "type": "array",
            "description": (
                "Local assets to write with the deck. Each asset provides 'ref' ('assets/<rel>' or "
                "'shared:<rel>') and exactly ONE content source: 'content_text' (UTF-8, ideal for small inline SVG), "
                "'content_base64' (base64 binary for PNG/JPG/WebP/GIF), or 'workspace_source_path' "
                "(AgentDock only: relative path to a file already written inside the current workspace, "
                "e.g. via write_file; preferred when attaching multiple SVGs/images to avoid JSON truncation)."
            ),
            "items": {
                "type": "object",
                "properties": {
                    "ref": {
                        "type": "string",
                        "description": "Target local asset ref: 'assets/<rel>' or 'shared:<rel>'. Forward slashes only; no '..' or URLs.",
                    },
                    "scope": {"type": "string", "enum": ["deck", "shared"]},
                    "content_text": {
                        "type": "string",
                        "description": "UTF-8 inline text content (e.g. inline SVG markup).",
                    },
                    "content_base64": {
                        "type": "string",
                        "description": "Base64-encoded binary content (e.g. PNG/JPG/WebP/GIF).",
                    },
                    "workspace_source_path": {
                        "type": "string",
                        "description": (
                            "AgentDock workspace-bound channel only: relative POSIX path inside the current "
                            "workspace (allowed extensions: .svg, .png, .jpg, .jpeg, .webp, .gif; max 5 MiB; "
                            "no absolute paths, no '..', no symlink escape). Backend reads the file and writes "
                            "it into the target deck's assets/ directory."
                        ),
                    },
                    "mime_type": {
                        "type": "string",
                        "description": "Optional MIME type such as 'image/svg+xml' or 'image/png'.",
                    },
                },
                "required": ["ref"],
            },
        },
        "cards": {
            "type": "array",
            "description": "Optional private knowledge side cards to upsert alongside the deck.",
            "items": {"type": "object"},
        },
        "source_meta": {"type": "object"},
    },
    "required": ["deck", "items"],
}

_TOOL_SPECS: tuple[dict[str, Any], ...] = (
    {
        "name": "quiz_validate_payload",
        "description": (
            "Validate a QuizImportPayload (v1) without writing to the database. "
            "Checks schema, question-type item payloads, local asset refs ('assets/<rel>' / 'shared:<rel>'), "
            "optional workspace_source_path files (AgentDock only), and card references. "
            "External URLs and path traversal are strictly rejected."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "payload": copy.deepcopy(_QUIZ_PAYLOAD_JSON_SCHEMA),
            },
            "required": ["payload"],
            "additionalProperties": False,
        },
    },
    {
        "name": "quiz_upsert_deck",
        "description": (
            "Stage a QuizImportPayload (v1) as a draft or commit it to the Memory Quiz "
            "database using an explicit conflict policy. Never silently overwrites existing decks. "
            "Supports attaching images/SVGs via items[].asset_ref ('assets/<rel>' or 'shared:<rel>') "
            "and assets[] ('content_text' for inline SVG, 'content_base64' for raster images, or "
            "'workspace_source_path' in AgentDock to import files written to the workspace without "
            "bloating tool-call JSON). External URLs are forbidden."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "payload": copy.deepcopy(_QUIZ_PAYLOAD_JSON_SCHEMA),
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


def _validate_workspace_source_relpath(raw_path: Any) -> str:
    """Validate a workspace-relative POSIX file path; strictly rejects traversal, URLs, and absolute paths."""
    if not isinstance(raw_path, str):
        raise ValueError("workspace_source_path must be a string")
    raw = raw_path.strip()
    if not raw:
        raise ValueError("workspace_source_path must not be empty")
    if "\x00" in raw:
        raise ValueError("workspace_source_path contains null byte")
    if "\\" in raw:
        raise ValueError(f"workspace_source_path must use forward slashes only: {raw!r}")
    if "://" in raw:
        raise ValueError(f"External URLs are not allowed in workspace_source_path: {raw!r}")
    if raw.startswith("/") or Path(raw).is_absolute():
        raise ValueError(f"Absolute paths are not allowed in workspace_source_path: {raw!r}")
    posix = PurePosixPath(raw)
    parts = posix.parts
    if not parts:
        raise ValueError(f"workspace_source_path has no path segments: {raw!r}")
    for seg in parts:
        if seg in ("", ".", "..") or ":" in seg:
            raise ValueError(f"Illegal path segment {seg!r} in workspace_source_path: {raw!r}")
    return "/".join(parts)


def _resolve_workspace_assets(
    payload: dict[str, Any],
    *,
    workspace_dir: Path | str | None,
) -> tuple[dict[str, Any], list[ValidationIssue]]:
    """Resolve optional ``assets[].workspace_source_path`` entries into inline content.

    Strictly enforces:
    - Only permitted when ``workspace_dir`` is explicitly provided (workspace-bound AgentDock).
    - Relative POSIX path only; blocks absolute paths, ``..``, drive letters, URLs, and symlink escape.
    - Whitelisted image/SVG extensions only (``.svg/.png/.jpg/.jpeg/.webp/.gif``) and size cap.
    - Mutually exclusive with ``content_text`` and ``content_base64``.
    """
    raw_assets = payload.get("assets")
    if not isinstance(raw_assets, list):
        return payload, []
    has_ws_source = any(
        isinstance(item, dict) and item.get("workspace_source_path") is not None
        for item in raw_assets
    )
    if not has_ws_source:
        return payload, []

    ws_resolved = Path(workspace_dir).resolve() if workspace_dir is not None else None
    issues: list[ValidationIssue] = []
    materialized_assets: list[Any] = []

    for idx, asset in enumerate(raw_assets):
        if not isinstance(asset, dict) or asset.get("workspace_source_path") is None:
            materialized_assets.append(asset)
            continue

        clean_asset = {k: v for k, v in asset.items() if k != "workspace_source_path"}
        raw_source = asset.get("workspace_source_path")

        if clean_asset.get("content_text") is not None or clean_asset.get("content_base64") is not None:
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"assets[{idx}]",
                    code="INVALID_ASSET_SOURCE",
                    message="Provide at most one of content_text, content_base64, or workspace_source_path",
                )
            )
            materialized_assets.append(clean_asset)
            continue

        if ws_resolved is None:
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"assets[{idx}].workspace_source_path",
                    code="WORKSPACE_ASSET_NOT_ALLOWED",
                    message="workspace_source_path is only supported in workspace-bound AgentDock calls",
                )
            )
            materialized_assets.append(clean_asset)
            continue

        try:
            clean_rel = _validate_workspace_source_relpath(raw_source)
        except ValueError as exc:
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"assets[{idx}].workspace_source_path",
                    code="ASSET_PATH_ESCAPE",
                    message=str(exc),
                )
            )
            materialized_assets.append(clean_asset)
            continue

        candidate = ws_resolved / PurePosixPath(clean_rel)
        try:
            resolved = candidate.resolve()
        except OSError as exc:
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"assets[{idx}].workspace_source_path",
                    code="ASSET_PATH_ESCAPE",
                    message=f"Could not resolve workspace asset path {raw_source!r}: {exc}",
                )
            )
            materialized_assets.append(clean_asset)
            continue

        if resolved == ws_resolved or not resolved.is_relative_to(ws_resolved):
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"assets[{idx}].workspace_source_path",
                    code="ASSET_PATH_ESCAPE",
                    message=f"Workspace asset path escapes workspace root: {raw_source!r}",
                )
            )
            materialized_assets.append(clean_asset)
            continue

        if not resolved.is_file():
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"assets[{idx}].workspace_source_path",
                    code="MISSING_ASSET",
                    message=f"Workspace asset file not found: {clean_rel!r}",
                )
            )
            materialized_assets.append(clean_asset)
            continue

        ext = resolved.suffix.lower()
        if ext not in ALLOWED_WORKSPACE_ASSET_EXTS:
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"assets[{idx}].workspace_source_path",
                    code="INVALID_ASSET_TYPE",
                    message=(
                        f"Unsupported workspace asset extension {ext!r} for {clean_rel!r}; "
                        f"allowed: {sorted(ALLOWED_WORKSPACE_ASSET_EXTS)}"
                    ),
                )
            )
            materialized_assets.append(clean_asset)
            continue

        try:
            size = resolved.stat().st_size
        except OSError as exc:
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"assets[{idx}].workspace_source_path",
                    code="MISSING_ASSET",
                    message=f"Unable to read workspace asset {clean_rel!r}: {exc}",
                )
            )
            materialized_assets.append(clean_asset)
            continue

        if size > MAX_WORKSPACE_ASSET_BYTES:
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"assets[{idx}].workspace_source_path",
                    code="ASSET_TOO_LARGE",
                    message=(
                        f"Workspace asset {clean_rel!r} is {size} bytes, "
                        f"exceeding limit {MAX_WORKSPACE_ASSET_BYTES} bytes"
                    ),
                )
            )
            materialized_assets.append(clean_asset)
            continue

        try:
            raw_bytes = resolved.read_bytes()
        except OSError as exc:
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"assets[{idx}].workspace_source_path",
                    code="MISSING_ASSET",
                    message=f"Unable to read workspace asset {clean_rel!r}: {exc}",
                )
            )
            materialized_assets.append(clean_asset)
            continue

        if ext == ".svg":
            try:
                clean_asset["content_text"] = raw_bytes.decode("utf-8")
            except UnicodeDecodeError:
                clean_asset["content_base64"] = base64.b64encode(raw_bytes).decode("ascii")
        else:
            clean_asset["content_base64"] = base64.b64encode(raw_bytes).decode("ascii")

        if not str(clean_asset.get("mime_type") or "").strip():
            clean_asset["mime_type"] = _WORKSPACE_ASSET_MIME_MAP[ext]

        materialized_assets.append(clean_asset)

    new_payload = dict(payload)
    new_payload["assets"] = materialized_assets
    return new_payload, issues


def execute_quiz_mcp_tool(
    db: HeronDB,
    tool_name: str,
    arguments: dict[str, Any],
    *,
    channel: str = "mcp_http",
    workspace_dir: Path | str | None = None,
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
        resolved_payload, ws_issues = _resolve_workspace_assets(
            payload, workspace_dir=workspace_dir
        )
        ingestion = importlib.import_module("backend.modules.quiz.ingestion")
        raw_result = ingestion.validate_payload(db, resolved_payload)
        data = _to_jsonable(raw_result)
        if not isinstance(data, dict):
            data = {"result": data}
        if ws_issues:
            existing_errors = list(data.get("errors") or [])
            merged_errors = [i.model_dump() for i in ws_issues] + existing_errors
            data["errors"] = merged_errors
            data["valid"] = False
            summary = dict(data.get("summary") or {})
            summary["error_count"] = len(merged_errors)
            data["summary"] = summary
        return data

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
        resolved_payload, ws_issues = _resolve_workspace_assets(
            payload, workspace_dir=workspace_dir
        )
        if ws_issues:
            summary_msg = "; ".join(f"{i.path or 'assets'}: {i.message}" for i in ws_issues[:5])
            try:
                ingestion = importlib.import_module("backend.modules.quiz.ingestion")
                recorder = getattr(ingestion, "record_import_audit", None)
                if callable(recorder):
                    deck_obj = payload.get("deck") if isinstance(payload.get("deck"), dict) else {}
                    recorder(
                        db,
                        channel=channel,
                        tool_name="quiz_upsert_deck",
                        source_ref=str(deck_obj.get("source_ref") or ""),
                        conflict_policy=conflict_policy,
                        deck_id="",
                        result="failed",
                        summary={
                            "mode": mode,
                            "reason": "workspace_asset_failed",
                            "error_count": len(ws_issues),
                        },
                    )
            except Exception:
                pass
            raise QuizIntegrityError(
                f"Quiz payload failed workspace asset integrity checks: {summary_msg}",
                issues=ws_issues,
            )
        ingestion = importlib.import_module("backend.modules.quiz.ingestion")
        raw_result = ingestion.ingest_payload(
            db,
            resolved_payload,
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
    workspace_dir: Path | str | None = None,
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
            data = execute_quiz_mcp_tool(
                db,
                tool_name,
                arguments,
                channel=channel,
                workspace_dir=workspace_dir,
            )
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
