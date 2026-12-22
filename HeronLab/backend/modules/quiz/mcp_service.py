"""Controlled domain MCP service for Memory Quiz (strict 3-tool whitelist).

Security invariants:
- Only exposes the 3 tools defined in ``schema.MCP_WHITELIST_TOOLS``.
- Zero shell execution, zero arbitrary filesystem read/write, zero silent overwrite.
- Any tool name outside the whitelist is strictly rejected (``ValueError`` / JSON-RPC ``-32601``).
"""
from __future__ import annotations

import asyncio
import base64
import copy
import importlib
import json
import uuid
from pathlib import Path, PurePosixPath
from typing import Any

from backend.core.db import HeronDB, utc_now

from .schema import (
    CONFLICT_POLICIES,
    INGEST_MODES,
    MAX_INLINE_ASSET_BYTES,
    MCP_WHITELIST_TOOLS,
    QuizConflictError,
    QuizError,
    QuizIntegrityError,
    QuizItemInput,
    QuizNotFoundError,
    QuizValidationError,
    ValidationIssue,
    extract_deck_dimensions,
    format_asset_ref,
    validate_item_payload_for_type,
    validate_relative_asset_ref,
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

# Workspace-bound AgentDock-only tools (NEVER exposed on external stdio/http MCP channels).
AGENT_DOCK_QUIZ_TOOLS: tuple[str, ...] = (
    "quiz_get_current_deck",
    "quiz_backup_deck",
    "quiz_edit_deck",
    "quiz_restore_backup",
)
_AGENT_DOCK_TOOL_SET: frozenset[str] = frozenset(AGENT_DOCK_QUIZ_TOOLS)

_AGENT_DOCK_TOOL_SPECS: tuple[dict[str, Any], ...] = (
    {
        "name": "quiz_get_current_deck",
        "description": (
            "Read metadata, answer dimensions, paginated items, and available backup snapshots "
            "of the currently bound Memory Quiz deck (read-only). No deck_id needed."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "include_items": {
                    "type": "boolean",
                    "default": True,
                    "description": "Whether to include paginated quiz items (default true).",
                },
                "offset": {
                    "type": "integer",
                    "minimum": 0,
                    "default": 0,
                    "description": "0-based pagination offset for items (default 0).",
                },
                "limit": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 200,
                    "default": 100,
                    "description": "Maximum number of items to return (1-200, default 100).",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "quiz_backup_deck",
        "description": (
            "Create a timestamped JSON snapshot backup of the currently bound Memory Quiz deck "
            "in its backups/ directory."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "reason": {
                    "type": "string",
                    "default": "agent_manual",
                    "description": "Short reason label embedded in the backup filename and metadata.",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "quiz_edit_deck",
        "description": (
            "Apply a localized edit to the currently bound Memory Quiz deck (deck metadata patch, "
            "item upserts with partial payload merge preserving FSRS review history, or item deletions). "
            "Always prompts the user for approval first and automatically creates a 'pre_agent_edit' "
            "backup snapshot before writing."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "summary": {
                    "type": "string",
                    "description": "Concise human-readable summary of the planned edit (shown on the approval card).",
                },
                "deck_patch": {
                    "type": "object",
                    "description": (
                        "Optional deck metadata patch. Allowed fields: title, description, tags, meta "
                        "(meta keys are merged into existing deck.meta, e.g. meta.dimensions)."
                    ),
                    "properties": {
                        "title": {"type": "string"},
                        "description": {"type": "string"},
                        "tags": {"type": "array", "items": {"type": "string"}},
                        "meta": {"type": "object"},
                    },
                    "additionalProperties": False,
                },
                "items_upsert": {
                    "type": "array",
                    "description": (
                        "Optional list of items to update (when 'id' matches an existing item) or insert "
                        "(when 'id' is omitted). On update, 'payload' is partially merged into the existing "
                        "payload (including merging keys inside 'answer_dimensions')."
                    ),
                    "items": {
                        "type": "object",
                        "properties": {
                            "id": {"type": "string"},
                            "section_name": {"type": "string"},
                            "section_title": {"type": "string"},
                            "section_order": {"type": "integer"},
                            "item_order": {"type": "integer"},
                            "prompt": {"type": "string"},
                            "answer_canonical": {"type": "string"},
                            "aliases": {"type": "array", "items": {"type": "string"}},
                            "asset_ref": {"type": "string"},
                            "payload": {"type": "object"},
                            "card_id": {"type": "string"},
                        },
                    },
                },
                "items_delete_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Optional list of existing item IDs to delete from the current deck.",
                },
            },
            "required": ["summary"],
            "additionalProperties": False,
        },
    },
    {
        "name": "quiz_restore_backup",
        "description": (
            "Restore the currently bound Memory Quiz deck from a previously saved backup snapshot. "
            "Always prompts the user for approval first and automatically creates a 'pre_restore' "
            "safety snapshot before restoring."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "backup_filename": {
                    "type": "string",
                    "description": "Bare .json backup filename from quiz_get_current_deck().backups.",
                },
                "summary": {
                    "type": "string",
                    "default": "从备份快照恢复当前 Quiz",
                    "description": "Human-readable restore summary shown on the approval card.",
                },
            },
            "required": ["backup_filename"],
            "additionalProperties": False,
        },
    },
)


def get_quiz_mcp_tools() -> list[dict[str, Any]]:
    """Return MCP ``tools/list`` definitions for the strict 3-tool whitelist."""
    return [copy.deepcopy(spec) for spec in _TOOL_SPECS]


def get_quiz_openai_tools() -> list[dict[str, Any]]:
    """Return OpenAI function-calling tool schemas for the strict 3-tool MCP whitelist."""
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


def get_quiz_agent_dock_tools() -> list[dict[str, Any]]:
    """Return OpenAI function-calling schemas for the 4 workspace-bound AgentDock quiz tools."""
    return [
        {
            "type": "function",
            "function": {
                "name": spec["name"],
                "description": spec["description"],
                "parameters": copy.deepcopy(spec["inputSchema"]),
            },
        }
        for spec in _AGENT_DOCK_TOOL_SPECS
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


# ---------------------------------------------------------------------------
# Workspace-bound AgentDock-only Quiz Tools (N5)
# ---------------------------------------------------------------------------

_ALLOWED_DECK_PATCH_KEYS: frozenset[str] = frozenset({"title", "description", "tags", "meta"})


def _merge_item_payload(existing: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """Partially merge ``patch`` into ``existing`` item payload (preserving unrelated keys & dimensions)."""
    merged = copy.deepcopy(existing) if isinstance(existing, dict) else {}
    for key, value in patch.items():
        if (
            key == "answer_dimensions"
            and isinstance(value, dict)
            and isinstance(merged.get("answer_dimensions"), dict)
        ):
            dims = dict(merged["answer_dimensions"])
            for dim_key, dim_val in value.items():
                if dim_val is None:
                    dims.pop(dim_key, None)
                else:
                    dims[dim_key] = copy.deepcopy(dim_val)
            merged["answer_dimensions"] = dims
        elif value is None:
            merged.pop(key, None)
        else:
            merged[key] = copy.deepcopy(value)
    return merged


def _validate_agent_item(
    question_type: str, item_data: dict[str, Any], index: int
) -> tuple[QuizItemInput | None, list[dict[str, Any]]]:
    from pydantic import ValidationError

    try:
        item_input = QuizItemInput(**item_data)
    except ValidationError as exc:
        issues = [
            ValidationIssue(
                level="error",
                path=f"items_upsert[{index}]." + ".".join(str(p) for p in err.get("loc", ())),
                code="SCHEMA_ERROR",
                message=str(err.get("msg") or "Invalid item field"),
            ).model_dump()
            for err in exc.errors()
        ]
        return None, issues

    issues = validate_item_payload_for_type(question_type, item_input, index)
    errors = [i.model_dump() for i in issues if i.level == "error"]
    if errors:
        return None, errors
    return item_input, []


def _resolve_session_and_loop(
    *,
    session_id: str | None,
    module_type: str,
    workspace_id: str,
) -> tuple[str, asyncio.AbstractEventLoop | None]:
    from backend.core.agent_run_manager import agent_run_manager

    clean_sid = str(session_id or "").strip()
    if clean_sid:
        run = agent_run_manager.get_run(clean_sid)
        loop = (
            run.task.get_loop()
            if run is not None and run.task is not None and not run.task.done()
            else None
        )
        return clean_sid, loop

    # Without a session id, only fall back when the target is unambiguous: with two sessions
    # running on the same deck, guessing could show the approval card in the wrong one.
    candidates = [
        run
        for run in list(agent_run_manager._runs.values())
        if run.is_active()
        and run.module_type == module_type
        and run.workspace_id == workspace_id
    ]
    if len(candidates) == 1:
        run = candidates[0]
        loop = (
            run.task.get_loop()
            if run.task is not None and not run.task.done()
            else None
        )
        return run.session_id, loop

    return "", None


def _request_approval_sync(
    *,
    session_id: str | None,
    module_type: str,
    workspace_id: str,
    tool_name: str,
    title: str,
    summary: str,
    details: dict[str, Any],
) -> tuple[bool, str | None]:
    """Bridge synchronous worker-thread tool execution to async ``agent_harness.request_tool_approval``."""
    from backend.core import agent_harness

    resolved_sid, main_loop = _resolve_session_and_loop(
        session_id=session_id,
        module_type=module_type,
        workspace_id=workspace_id,
    )
    if not resolved_sid:
        return False, "NO_ACTIVE_SESSION"

    approval_id = f"apr-{uuid.uuid4().hex[:8]}"
    coro = agent_harness.request_tool_approval(
        session_id=resolved_sid,
        approval_id=approval_id,
        tool_name=tool_name,
        title=title,
        summary=summary,
        details=details,
    )

    if main_loop is not None and main_loop.is_running():
        fut = asyncio.run_coroutine_threadsafe(coro, main_loop)
        return bool(fut.result()), None

    return bool(asyncio.run(coro)), None


def _tool_quiz_get_current_deck(
    db: HeronDB, deck_id: str, args: dict[str, Any]
) -> dict[str, Any]:
    from .deck_backup import list_deck_backups
    from .repository import get_deck
    from .runtime import list_deck_items

    clean_deck_id = str(deck_id or "").strip()
    deck = get_deck(db, clean_deck_id) if clean_deck_id else None
    if deck is None:
        return {
            "ok": False,
            "error": "DECK_NOT_FOUND",
            "message": f"Current quiz deck not found: {clean_deck_id!r}",
        }

    include_items_raw = args.get("include_items", True)
    include_items = bool(include_items_raw) if include_items_raw is not None else True
    try:
        offset = max(0, int(args.get("offset", 0) or 0))
    except (TypeError, ValueError):
        offset = 0
    try:
        limit = max(1, min(int(args.get("limit", 100) or 100), 200))
    except (TypeError, ValueError):
        limit = 100

    all_items = list_deck_items(db, clean_deck_id)
    dimensions = extract_deck_dimensions(deck.get("meta"), all_items)
    backups = list_deck_backups(db, clean_deck_id)

    page_items: list[dict[str, Any]] = []
    if include_items:
        for item in all_items[offset : offset + limit]:
            page_items.append(
                {
                    "id": item["id"],
                    "section_name": item.get("section_title") or "",
                    "section_order": int(item.get("section_order") or 0),
                    "item_order": int(item.get("item_order") or 0),
                    "prompt": item.get("prompt") or "",
                    "answer_canonical": item.get("answer_canonical") or "",
                    "aliases": list(item.get("aliases") or []),
                    "asset_ref": item.get("asset_ref") or "",
                    "payload": dict(item.get("payload") or {}),
                    "card_id": item.get("card_id") or "",
                }
            )

    return {
        "ok": True,
        "deck": {
            "id": deck["id"],
            "slug": deck.get("slug") or "",
            "title": deck.get("title") or "",
            "description": deck.get("description") or "",
            "question_type": deck.get("question_type") or "text_recall",
            "source_type": deck.get("source_type") or "",
            "source_ref": deck.get("source_ref") or "",
            "version": int(deck.get("version") or 1),
            "status": deck.get("status") or "active",
            "tags": list(deck.get("tags") or []),
            "meta": dict(deck.get("meta") or {}),
            "dimensions": dimensions,
        },
        "total_items": len(all_items),
        "offset": offset,
        "limit": limit,
        "items": page_items,
        "backups": backups,
    }


def _tool_quiz_backup_deck(
    db: HeronDB, deck_id: str, args: dict[str, Any]
) -> dict[str, Any]:
    from .deck_backup import create_deck_backup

    clean_deck_id = str(deck_id or "").strip()
    if not clean_deck_id:
        return {
            "ok": False,
            "error": "DECK_NOT_FOUND",
            "message": "No quiz deck is bound to this workspace",
        }
    reason_raw = args.get("reason", "agent_manual")
    reason = str(reason_raw or "agent_manual").strip() or "agent_manual"
    try:
        backup = create_deck_backup(db, clean_deck_id, reason=reason)
    except QuizError as exc:
        return {"ok": False, "error": exc.code, "message": str(exc)}
    return {
        "ok": True,
        "deck_id": clean_deck_id,
        "backup": backup,
    }


def _tool_quiz_edit_deck(
    db: HeronDB,
    deck_id: str,
    args: dict[str, Any],
    *,
    session_id: str | None = None,
) -> dict[str, Any]:
    from .deck_backup import create_deck_backup
    from .repository import get_deck
    from .runtime import list_deck_items
    from .storage import resolve_deck_dir, write_deck_manifest

    clean_deck_id = str(deck_id or "").strip()
    deck = get_deck(db, clean_deck_id) if clean_deck_id else None
    if deck is None:
        return {
            "ok": False,
            "error": "DECK_NOT_FOUND",
            "message": f"Current quiz deck not found: {clean_deck_id!r}",
        }

    raw_summary = args.get("summary")
    if not isinstance(raw_summary, str) or not raw_summary.strip():
        return {
            "ok": False,
            "error": "VALIDATION_ERROR",
            "message": "Argument 'summary' must be a non-empty string",
        }
    clean_summary = raw_summary.strip()

    raw_deck_patch = args.get("deck_patch")
    if raw_deck_patch is not None and not isinstance(raw_deck_patch, dict):
        return {
            "ok": False,
            "error": "VALIDATION_ERROR",
            "message": "Argument 'deck_patch' must be a JSON object",
        }
    deck_patch: dict[str, Any] = dict(raw_deck_patch) if isinstance(raw_deck_patch, dict) else {}
    unknown_patch_keys = sorted(set(deck_patch.keys()) - _ALLOWED_DECK_PATCH_KEYS)
    if unknown_patch_keys:
        return {
            "ok": False,
            "error": "VALIDATION_ERROR",
            "message": f"Unsupported deck_patch fields: {unknown_patch_keys}; allowed: {sorted(_ALLOWED_DECK_PATCH_KEYS)}",
        }

    new_title = str(deck.get("title") or "")
    new_desc = str(deck.get("description") or "")
    new_tags = list(deck.get("tags") or [])
    new_meta = copy.deepcopy(deck.get("meta") if isinstance(deck.get("meta"), dict) else {})

    if "title" in deck_patch:
        if not isinstance(deck_patch["title"], str) or not deck_patch["title"].strip():
            return {
                "ok": False,
                "error": "VALIDATION_ERROR",
                "message": "deck_patch.title must be a non-empty string",
            }
        new_title = deck_patch["title"].strip()
    if "description" in deck_patch:
        if not isinstance(deck_patch["description"], str):
            return {
                "ok": False,
                "error": "VALIDATION_ERROR",
                "message": "deck_patch.description must be a string",
            }
        new_desc = deck_patch["description"].strip()
    if "tags" in deck_patch:
        raw_tags = deck_patch["tags"]
        if not isinstance(raw_tags, list) or not all(isinstance(t, str) for t in raw_tags):
            return {
                "ok": False,
                "error": "VALIDATION_ERROR",
                "message": "deck_patch.tags must be a list of strings",
            }
        new_tags = [t.strip() for t in raw_tags if t.strip()]
    if "meta" in deck_patch:
        raw_meta = deck_patch["meta"]
        if not isinstance(raw_meta, dict):
            return {
                "ok": False,
                "error": "VALIDATION_ERROR",
                "message": "deck_patch.meta must be a JSON object",
            }
        for mk, mv in raw_meta.items():
            if mv is None:
                new_meta.pop(mk, None)
            else:
                new_meta[mk] = copy.deepcopy(mv)

    raw_upsert = args.get("items_upsert")
    if raw_upsert is not None and not isinstance(raw_upsert, list):
        return {
            "ok": False,
            "error": "VALIDATION_ERROR",
            "message": "Argument 'items_upsert' must be a list",
        }
    items_upsert = list(raw_upsert) if isinstance(raw_upsert, list) else []

    raw_delete_ids = args.get("items_delete_ids")
    if raw_delete_ids is not None and not isinstance(raw_delete_ids, list):
        return {
            "ok": False,
            "error": "VALIDATION_ERROR",
            "message": "Argument 'items_delete_ids' must be a list of strings",
        }

    existing_items = list_deck_items(db, clean_deck_id)
    existing_by_id: dict[str, dict[str, Any]] = {str(it["id"]): it for it in existing_items}
    next_item_order = max((int(it.get("item_order") or 0) for it in existing_items), default=-1) + 1
    qtype = str(deck.get("question_type") or "text_recall")

    updates_plan: list[tuple[str, QuizItemInput, str]] = []
    inserts_plan: list[tuple[QuizItemInput, str]] = []
    seen_update_ids: set[str] = set()

    for idx, raw_entry in enumerate(items_upsert):
        if not isinstance(raw_entry, dict):
            return {
                "ok": False,
                "error": "VALIDATION_ERROR",
                "message": f"items_upsert[{idx}] must be a JSON object",
            }
        raw_id = raw_entry.get("id")
        clean_id = str(raw_id).strip() if isinstance(raw_id, str) and raw_id.strip() else ""
        if raw_id is not None and not isinstance(raw_id, str):
            return {
                "ok": False,
                "error": "VALIDATION_ERROR",
                "message": f"items_upsert[{idx}].id must be a string",
            }

        if clean_id:
            if clean_id not in existing_by_id:
                return {
                    "ok": False,
                    "error": "ITEM_NOT_FOUND",
                    "message": f"Item {clean_id!r} not found in current deck {clean_deck_id!r}",
                }
            if clean_id in seen_update_ids:
                return {
                    "ok": False,
                    "error": "VALIDATION_ERROR",
                    "message": f"Duplicate item id {clean_id!r} in items_upsert",
                }
            seen_update_ids.add(clean_id)
            cur = existing_by_id[clean_id]

            if "payload" in raw_entry and raw_entry["payload"] is not None:
                if not isinstance(raw_entry["payload"], dict):
                    return {
                        "ok": False,
                        "error": "VALIDATION_ERROR",
                        "message": f"items_upsert[{idx}].payload must be a JSON object",
                    }
                merged_payload = _merge_item_payload(cur.get("payload") or {}, raw_entry["payload"])
            else:
                merged_payload = copy.deepcopy(cur.get("payload") or {})

            sec_title = cur.get("section_title") or ""
            if "section_name" in raw_entry:
                sec_title = "" if raw_entry["section_name"] is None else str(raw_entry["section_name"])
            elif "section_title" in raw_entry:
                sec_title = "" if raw_entry["section_title"] is None else str(raw_entry["section_title"])

            candidate = {
                "id": clean_id,
                "section_title": sec_title,
                "section_order": (
                    cur.get("section_order", 0)
                    if raw_entry.get("section_order") is None
                    else raw_entry["section_order"]
                ),
                "item_order": (
                    cur.get("item_order", 0)
                    if raw_entry.get("item_order") is None
                    else raw_entry["item_order"]
                ),
                "prompt": (
                    cur.get("prompt", "")
                    if "prompt" not in raw_entry
                    else raw_entry["prompt"]
                ),
                "answer_canonical": (
                    cur.get("answer_canonical", "")
                    if "answer_canonical" not in raw_entry
                    else raw_entry["answer_canonical"]
                ),
                "aliases": (
                    cur.get("aliases", [])
                    if "aliases" not in raw_entry
                    else (raw_entry["aliases"] if raw_entry["aliases"] is not None else [])
                ),
                "payload": merged_payload,
                "asset_ref": (
                    cur.get("asset_ref", "")
                    if "asset_ref" not in raw_entry
                    else (raw_entry["asset_ref"] if raw_entry["asset_ref"] is not None else "")
                ),
                "card_id": (
                    cur.get("card_id", "")
                    if "card_id" not in raw_entry
                    else (raw_entry["card_id"] if raw_entry["card_id"] is not None else "")
                ),
            }
            validated, issues = _validate_agent_item(qtype, candidate, idx)
            if validated is None:
                return {
                    "ok": False,
                    "error": "VALIDATION_ERROR",
                    "message": issues[0]["message"] if issues else "Invalid item update",
                    "issues": issues,
                }
            final_asset_ref = validated.asset_ref
            if final_asset_ref:
                scope, rel = validate_relative_asset_ref(final_asset_ref)
                final_asset_ref = format_asset_ref(scope, rel)
            updates_plan.append((clean_id, validated, final_asset_ref))
        else:
            sec_title = ""
            if "section_name" in raw_entry and raw_entry["section_name"] is not None:
                sec_title = str(raw_entry["section_name"])
            elif "section_title" in raw_entry and raw_entry["section_title"] is not None:
                sec_title = str(raw_entry["section_title"])

            if raw_entry.get("item_order") is not None:
                resolved_order = raw_entry["item_order"]
            else:
                resolved_order = next_item_order
                next_item_order += 1

            raw_payload = raw_entry.get("payload")
            if raw_payload is not None and not isinstance(raw_payload, dict):
                return {
                    "ok": False,
                    "error": "VALIDATION_ERROR",
                    "message": f"items_upsert[{idx}].payload must be a JSON object",
                }
            candidate = {
                "id": None,
                "section_title": sec_title,
                "section_order": 0 if raw_entry.get("section_order") is None else raw_entry["section_order"],
                "item_order": resolved_order,
                "prompt": raw_entry.get("prompt", ""),
                "answer_canonical": raw_entry.get("answer_canonical", ""),
                "aliases": [] if raw_entry.get("aliases") is None else raw_entry["aliases"],
                "payload": dict(raw_payload) if isinstance(raw_payload, dict) else {},
                "asset_ref": "" if raw_entry.get("asset_ref") is None else raw_entry["asset_ref"],
                "card_id": "" if raw_entry.get("card_id") is None else raw_entry["card_id"],
            }
            validated, issues = _validate_agent_item(qtype, candidate, idx)
            if validated is None:
                return {
                    "ok": False,
                    "error": "VALIDATION_ERROR",
                    "message": issues[0]["message"] if issues else "Invalid new item",
                    "issues": issues,
                }
            final_asset_ref = validated.asset_ref
            if final_asset_ref:
                scope, rel = validate_relative_asset_ref(final_asset_ref)
                final_asset_ref = format_asset_ref(scope, rel)
            inserts_plan.append((validated, final_asset_ref))

    delete_ids: list[str] = []
    seen_delete_ids: set[str] = set()
    if isinstance(raw_delete_ids, list):
        for raw_del in raw_delete_ids:
            if not isinstance(raw_del, str) or not raw_del.strip():
                return {
                    "ok": False,
                    "error": "VALIDATION_ERROR",
                    "message": "items_delete_ids entries must be non-empty strings",
                }
            did = raw_del.strip()
            if did not in existing_by_id:
                return {
                    "ok": False,
                    "error": "ITEM_NOT_FOUND",
                    "message": f"Item to delete {did!r} not found in current deck {clean_deck_id!r}",
                }
            if did in seen_update_ids:
                return {
                    "ok": False,
                    "error": "VALIDATION_ERROR",
                    "message": f"Item {did!r} cannot be both updated and deleted in the same call",
                }
            if did not in seen_delete_ids:
                seen_delete_ids.add(did)
                delete_ids.append(did)

    if not deck_patch and not updates_plan and not inserts_plan and not delete_ids:
        return {
            "ok": False,
            "error": "EMPTY_EDIT",
            "message": "No changes specified in deck_patch, items_upsert, or items_delete_ids",
        }

    details = {
        "deck_id": clean_deck_id,
        "deck_title": deck.get("title") or "",
        "deck_patch_fields": sorted(deck_patch.keys()),
        "affected_items_count": len(updates_plan) + len(inserts_plan) + len(delete_ids),
        "updated_count": len(updates_plan),
        "inserted_count": len(inserts_plan),
        "deleted_count": len(delete_ids),
    }

    approved, approval_err = _request_approval_sync(
        session_id=session_id,
        module_type="quiz",
        workspace_id=clean_deck_id,
        tool_name="quiz_edit_deck",
        title="确认编辑当前 Quiz",
        summary=clean_summary,
        details=details,
    )
    if approval_err == "NO_ACTIVE_SESSION":
        return {
            "ok": False,
            "rejected": True,
            "error": "NO_ACTIVE_SESSION",
            "message": "无法发起用户审批：当前未绑定活跃 Agent 会话",
        }
    if not approved:
        return {
            "ok": False,
            "rejected": True,
            "message": "用户拒绝了本次 Quiz 编辑操作",
        }

    # Approved: ALWAYS create a pre_agent_edit safety backup first.
    backup_info = create_deck_backup(db, clean_deck_id, reason="pre_agent_edit")
    now = utc_now()
    updated_item_ids: list[str] = []
    inserted_item_ids: list[str] = []

    with db.connect() as conn:
        if deck_patch:
            conn.execute(
                """
                UPDATE quiz_decks
                SET title = ?,
                    description = ?,
                    tags_json = ?,
                    meta_json = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (
                    new_title,
                    new_desc,
                    json.dumps(new_tags, ensure_ascii=False),
                    json.dumps(new_meta, ensure_ascii=False),
                    now,
                    clean_deck_id,
                ),
            )
        else:
            conn.execute(
                "UPDATE quiz_decks SET updated_at = ? WHERE id = ?",
                (now, clean_deck_id),
            )

        for iid, validated, final_asset_ref in updates_plan:
            clean_aliases = [str(a).strip() for a in validated.aliases if str(a).strip()]
            conn.execute(
                """
                UPDATE quiz_items
                SET section_title = ?,
                    section_order = ?,
                    item_order = ?,
                    prompt = ?,
                    answer_canonical = ?,
                    aliases_json = ?,
                    payload_json = ?,
                    asset_ref = ?,
                    card_id = ?,
                    updated_at = ?
                WHERE id = ? AND deck_id = ?
                """,
                (
                    validated.section_title,
                    int(validated.section_order),
                    int(validated.item_order),
                    validated.prompt,
                    validated.answer_canonical,
                    json.dumps(clean_aliases, ensure_ascii=False),
                    json.dumps(validated.payload, ensure_ascii=False),
                    final_asset_ref,
                    validated.card_id,
                    now,
                    iid,
                    clean_deck_id,
                ),
            )
            updated_item_ids.append(iid)

        for validated, final_asset_ref in inserts_plan:
            new_id = f"item-{uuid.uuid4().hex[:10]}"
            clean_aliases = [str(a).strip() for a in validated.aliases if str(a).strip()]
            conn.execute(
                """
                INSERT INTO quiz_items (
                    id, deck_id, section_title, section_order, item_order,
                    prompt, answer_canonical, aliases_json, payload_json,
                    asset_ref, card_id, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    new_id,
                    clean_deck_id,
                    validated.section_title,
                    int(validated.section_order),
                    int(validated.item_order),
                    validated.prompt,
                    validated.answer_canonical,
                    json.dumps(clean_aliases, ensure_ascii=False),
                    json.dumps(validated.payload, ensure_ascii=False),
                    final_asset_ref,
                    validated.card_id,
                    now,
                    now,
                ),
            )
            inserted_item_ids.append(new_id)

        if delete_ids:
            ph = ", ".join("?" for _ in delete_ids)
            conn.execute(
                f"DELETE FROM review_cards WHERE item_id IN ({ph})",
                tuple(delete_ids),
            )
            conn.execute(
                f"DELETE FROM quiz_items WHERE deck_id = ? AND id IN ({ph})",
                (clean_deck_id, *delete_ids),
            )

    updated_deck = get_deck(db, clean_deck_id)
    deck_dir = resolve_deck_dir(db, clean_deck_id, create=True)
    if updated_deck is not None and deck_dir is not None:
        write_deck_manifest(deck_dir, updated_deck)

    return {
        "ok": True,
        "workspace_mutated": True,
        "deck_id": clean_deck_id,
        "backup": backup_info,
        "updated_count": len(updated_item_ids),
        "inserted_count": len(inserted_item_ids),
        "deleted_count": len(delete_ids),
        "updated_item_ids": updated_item_ids,
        "inserted_item_ids": inserted_item_ids,
        "deleted_item_ids": delete_ids,
    }


def _tool_quiz_restore_backup(
    db: HeronDB,
    deck_id: str,
    args: dict[str, Any],
    *,
    session_id: str | None = None,
) -> dict[str, Any]:
    from .deck_backup import (
        BACKUPS_DIRNAME,
        _validate_backup_filename,
        restore_deck_backup,
    )
    from .repository import get_deck
    from .storage import resolve_deck_dir

    clean_deck_id = str(deck_id or "").strip()
    deck = get_deck(db, clean_deck_id) if clean_deck_id else None
    if deck is None:
        return {
            "ok": False,
            "error": "DECK_NOT_FOUND",
            "message": f"Current quiz deck not found: {clean_deck_id!r}",
        }

    raw_filename = args.get("backup_filename")
    if not isinstance(raw_filename, str) or not raw_filename.strip():
        return {
            "ok": False,
            "error": "VALIDATION_ERROR",
            "message": "Argument 'backup_filename' must be a non-empty string",
        }
    try:
        safe_name = _validate_backup_filename(raw_filename)
    except QuizValidationError as exc:
        return {"ok": False, "error": exc.code, "message": str(exc)}

    deck_dir = resolve_deck_dir(db, clean_deck_id, create=False)
    if deck_dir is None:
        return {
            "ok": False,
            "error": "NOT_FOUND",
            "message": f"Backup not found: {safe_name}",
        }
    backups_dir = (deck_dir / BACKUPS_DIRNAME).resolve()
    target = (backups_dir / safe_name).resolve()
    if (
        not backups_dir.is_dir()
        or target.parent != backups_dir
        or not target.is_relative_to(backups_dir)
        or not target.is_file()
    ):
        return {
            "ok": False,
            "error": "NOT_FOUND",
            "message": f"Backup not found: {safe_name}",
        }

    raw_summary = args.get("summary")
    clean_summary = (
        raw_summary.strip()
        if isinstance(raw_summary, str) and raw_summary.strip()
        else "从备份快照恢复当前 Quiz"
    )
    details = {
        "deck_id": clean_deck_id,
        "deck_title": deck.get("title") or "",
        "backup_filename": safe_name,
    }

    approved, approval_err = _request_approval_sync(
        session_id=session_id,
        module_type="quiz",
        workspace_id=clean_deck_id,
        tool_name="quiz_restore_backup",
        title="确认从备份恢复当前 Quiz",
        summary=clean_summary,
        details=details,
    )
    if approval_err == "NO_ACTIVE_SESSION":
        return {
            "ok": False,
            "rejected": True,
            "error": "NO_ACTIVE_SESSION",
            "message": "无法发起用户审批：当前未绑定活跃 Agent 会话",
        }
    if not approved:
        return {
            "ok": False,
            "rejected": True,
            "message": "用户拒绝了本次 Quiz 备份恢复操作",
        }

    try:
        resumed = restore_deck_backup(db, clean_deck_id, safe_name)
    except QuizError as exc:
        return {"ok": False, "error": exc.code, "message": str(exc)}

    return {
        "ok": True,
        "workspace_mutated": True,
        **resumed,
    }


def execute_quiz_agent_dock_tool(
    db: HeronDB,
    tool_name: str,
    arguments: dict[str, Any] | None,
    *,
    deck_id: str,
    session_id: str | None = None,
) -> dict[str, Any]:
    """Execute one of the 4 workspace-bound AgentDock-only Memory Quiz tools."""
    clean_name = str(tool_name or "").strip()
    if clean_name not in _AGENT_DOCK_TOOL_SET:
        raise ValueError(
            f"Tool {clean_name!r} is not a workspace-bound AgentDock quiz tool; "
            f"expected one of {list(AGENT_DOCK_QUIZ_TOOLS)}"
        )

    args = {} if arguments is None else arguments
    if not isinstance(args, dict):
        return {
            "ok": False,
            "error": "INVALID_ARGUMENT",
            "message": "Tool arguments must be a JSON object",
        }

    if clean_name == "quiz_get_current_deck":
        return _tool_quiz_get_current_deck(db, deck_id, args)
    if clean_name == "quiz_backup_deck":
        return _tool_quiz_backup_deck(db, deck_id, args)
    if clean_name == "quiz_edit_deck":
        return _tool_quiz_edit_deck(db, deck_id, args, session_id=session_id)
    return _tool_quiz_restore_backup(db, deck_id, args, session_id=session_id)
