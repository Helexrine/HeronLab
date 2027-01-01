"""PyInstaller sidecar entrypoint for HeronLab FastAPI backend.

``heron-backend mcp <module id>`` instead serves one module to an AI tool over stdin and stdout.
``heron-backend module install <file> | remove <id> | list`` manages installed modules.
"""
from __future__ import annotations

import argparse
import multiprocessing
import os
import sys
from pathlib import Path

if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def serve() -> None:
    import uvicorn

    from backend.main import app

    parser = argparse.ArgumentParser(description="HeronLab backend sidecar server")
    parser.add_argument("--host", default=os.environ.get("HERON_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("HERON_PORT", "8787")))
    args = parser.parse_args()

    from backend.core.agent_mcp_bridge import set_server_base_url

    set_server_base_url(args.host, args.port)

    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level="info",
        access_log=False,
    )


def main() -> int:
    multiprocessing.freeze_support()
    if len(sys.argv) == 3 and sys.argv[1] == "mcp":
        from backend.core.mcp import run_module

        return run_module(sys.argv[2])
    if len(sys.argv) > 1 and sys.argv[1] == "module":
        from backend.core.installed_modules import run_command

        return run_command(sys.argv[2:])
    serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
