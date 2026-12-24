"""Standalone JSON-RPC 2.0 stdio MCP server for the question bank (see ``backend/core/mcp.py``)."""
from __future__ import annotations

import sys
from pathlib import Path

HERON_LAB_ROOT = Path(__file__).resolve().parents[1]
if str(HERON_LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(HERON_LAB_ROOT))

from backend.core.mcp import run_stdio_server  # noqa: E402
from backend.modules.past_papers.mcp_service import SERVER, handle  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(run_stdio_server(SERVER.name, handle))
