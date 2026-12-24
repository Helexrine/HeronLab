"""Standalone JSON-RPC 2.0 stdio MCP server for Heron Memory Quiz (see ``backend/core/mcp.py``)."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import TextIO

HERON_LAB_ROOT = Path(__file__).resolve().parents[1]
if str(HERON_LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(HERON_LAB_ROOT))

from backend.core import mcp  # noqa: E402
from backend.core.db import HeronDB  # noqa: E402
from backend.modules.quiz.mcp_service import MCP_SERVER_NAME, handle_mcp_jsonrpc  # noqa: E402

open_quiz_db = mcp.open_db


def _handle(db: HeronDB, message: object) -> dict[str, object] | None:
    return handle_mcp_jsonrpc(db, message, channel="mcp_stdio")


def run_stdio_loop(
    db: HeronDB, *, stdin: TextIO | None = None, stdout: TextIO | None = None, stderr: TextIO | None = None
) -> int:
    return mcp.run_stdio_loop(
        MCP_SERVER_NAME, lambda message: _handle(db, message), stdin=stdin, stdout=stdout, stderr=stderr
    )


if __name__ == "__main__":
    raise SystemExit(mcp.run_stdio_server(MCP_SERVER_NAME, _handle))
