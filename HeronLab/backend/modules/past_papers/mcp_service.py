"""MCP tools that let an outside AI hand in questions. They only add: nothing can be read, changed or deleted."""
from __future__ import annotations

import json
from typing import Any

from backend.core import import_sources
from backend.core.db import HeronDB
from backend.core.mcp import McpServer, McpToolError, handle_jsonrpc

from . import ingestion, store
from .payload import QuestionSetPayload

SOURCE_TYPE = "mcp"


def tools() -> list[dict[str, Any]]:
    schema = {
        "type": "object",
        "properties": {"payload": QuestionSetPayload.model_json_schema(ref_template="#/properties/payload/$defs/{model}")},
        "required": ["payload"],
        "additionalProperties": False,
    }
    return [
        {
            "name": "question_validate",
            "description": "Check a set of questions without storing it. Lists every problem and everything that "
                           "does not add up, such as missing numbers or marks.",
            "inputSchema": schema,
        },
        {
            "name": "question_add_set",
            "description": "Store a set of questions, e.g. one paper or one chapter. Refused if the set is already "
                           "there. Copy the questions as printed; leave out marks or answers the source does not have.",
            "inputSchema": schema,
        },
    ]


def file_instructions() -> str:
    """The same format as a file, for an AI that cannot reach the tools."""
    schema = json.dumps(QuestionSetPayload.model_json_schema(), ensure_ascii=False)
    return (
        "Write the questions I give you as one JSON file that matches the JSON schema below. Copy the questions "
        "as printed, with formulas as $LaTeX$; leave out marks, years or answers the source does not have. "
        "Leave out the questions' pictures unless you can embed them as base64 assets. "
        "Answer with the JSON only.\n\n" + schema
    )


def call_tool(db: HeronDB, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    raw = arguments.get("payload")
    try:
        if name == "question_validate":
            payload, _ = ingestion.parse(raw)
            exists = store.get_paper(db, payload.set_id) is not None
            ingestion.self_check(payload)
            return {"valid": True, "already_stored": exists, **ingestion.summary(payload)}
        import_sources.require_enabled(db, "past_papers", SOURCE_TYPE)
        return ingestion.ingest_pushed(db, raw, SOURCE_TYPE)
    except import_sources.SourceDisabledError as exc:
        raise McpToolError(
            "SOURCE_DISABLED", "The user has switched off questions from outside AIs. Nothing was stored."
        ) from exc
    except ingestion.PayloadError as exc:
        raise McpToolError("VALIDATION_ERROR", str(exc), {"issues": exc.issues}) from exc
    except ingestion.DuplicateSetError as exc:
        raise McpToolError("ALREADY_STORED", f"The set {exc} is already stored and was not changed.") from exc


SERVER = McpServer("heron-questions-mcp", "1.0.0", tools)


def handle(db: HeronDB, message: Any) -> dict[str, Any] | None:
    from backend.core.mcp import handle_module_jsonrpc

    return handle_module_jsonrpc(
        db, "past_papers", SERVER, message, lambda name, arguments: call_tool(db, name, arguments)
    )
