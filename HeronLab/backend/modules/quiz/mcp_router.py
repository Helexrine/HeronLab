"""FastAPI HTTP router for the controlled Memory Quiz MCP server."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from backend.core.db import get_db

from .mcp_service import get_quiz_mcp_tools, handle_mcp_jsonrpc

router = APIRouter(prefix="/api/mcp/quiz", tags=["quiz-mcp"])


@router.get("/tools")
def api_list_quiz_mcp_tools() -> dict[str, Any]:
    """Return the strict 3-tool Memory Quiz MCP whitelist schemas."""
    return {"tools": get_quiz_mcp_tools()}


@router.post("")
async def api_quiz_mcp_jsonrpc(request: Request) -> Response:
    """Handle a JSON-RPC 2.0 MCP request over HTTP."""
    try:
        body = await request.json()
    except Exception as exc:
        return JSONResponse(
            status_code=200,
            content={
                "jsonrpc": "2.0",
                "id": None,
                "error": {
                    "code": -32700,
                    "message": f"Parse error: {exc}",
                },
            },
        )

    response = handle_mcp_jsonrpc(get_db(), body, channel="mcp_http")
    if response is None:
        return Response(status_code=204)
    return JSONResponse(status_code=200, content=response)
