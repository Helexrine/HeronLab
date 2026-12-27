"""FastAPI HTTP router for the controlled Memory Quiz MCP server."""
from __future__ import annotations

from backend.core.db import get_db
from backend.core.mcp import http_router

from .mcp_service import get_quiz_mcp_tools, handle_mcp_jsonrpc

router = http_router(
    "/api/mcp/quiz", "quiz-mcp", get_quiz_mcp_tools,
    lambda body: handle_mcp_jsonrpc(get_db(), body, channel="mcp_http"),
    module_id="quiz",
)
