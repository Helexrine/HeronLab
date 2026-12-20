"""Standalone JSON-RPC 2.0 stdio MCP server for Heron Memory Quiz.

Zero third-party MCP SDK dependency. Resolves ``HERON_DATA_ROOT`` automatically
via ``data_root_pointer.json`` / ``HERON_DATA_ROOT`` (unaffected by dynamic
Sidecar ports) and opens SQLite in WAL mode.

All protocol output goes strictly to stdout as single-line JSON messages;
all diagnostics go strictly to stderr.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import TextIO

HERON_LAB_ROOT = Path(__file__).resolve().parents[1]
if str(HERON_LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(HERON_LAB_ROOT))

from backend.core.config import get_bootstrap_data_root  # noqa: E402
from backend.core.db import HeronDB  # noqa: E402
from backend.modules.quiz.mcp_service import handle_mcp_jsonrpc  # noqa: E402


def open_quiz_db() -> HeronDB:
    """Resolve data root via pointer/env and open HeronDB in SQLite WAL mode."""
    data_root = get_bootstrap_data_root()
    os.environ.setdefault("HERON_DATA_ROOT", str(data_root))
    db = HeronDB(db_path=data_root / "heron.db")
    with db.connect() as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=5000;")
    return db


def _write_json_line(stream: TextIO, payload: dict[str, object]) -> None:
    stream.write(json.dumps(payload, ensure_ascii=False) + "\n")
    stream.flush()


def run_stdio_loop(
    db: HeronDB,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """Run the line-delimited JSON-RPC 2.0 stdio loop until EOF."""
    in_stream = sys.stdin if stdin is None else stdin
    out_stream = sys.stdout if stdout is None else stdout
    err_stream = sys.stderr if stderr is None else stderr

    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            request_obj = json.loads(line)
        except json.JSONDecodeError as exc:
            _write_json_line(
                out_stream,
                {
                    "jsonrpc": "2.0",
                    "id": None,
                    "error": {
                        "code": -32700,
                        "message": f"Parse error: {exc}",
                    },
                },
            )
            continue

        try:
            response = handle_mcp_jsonrpc(db, request_obj, channel="mcp_stdio")
        except Exception as exc:
            err_stream.write(f"[heron-quiz-mcp] unexpected error: {exc}\n")
            err_stream.flush()
            req_id = request_obj.get("id") if isinstance(request_obj, dict) else None
            _write_json_line(
                out_stream,
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {
                        "code": -32603,
                        "message": f"Internal error: {exc}",
                    },
                },
            )
            continue

        if response is not None:
            try:
                _write_json_line(out_stream, response)
            except BrokenPipeError:
                return 0

    return 0


def main() -> int:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    try:
        db = open_quiz_db()
    except Exception as exc:
        sys.stderr.write(f"[heron-quiz-mcp] startup failed: {exc}\n")
        sys.stderr.flush()
        return 1

    sys.stderr.write(f"[heron-quiz-mcp] ready (db={db.db_path})\n")
    sys.stderr.flush()
    try:
        return run_stdio_loop(db)
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
