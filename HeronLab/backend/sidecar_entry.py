"""PyInstaller sidecar entrypoint for HeronLab FastAPI backend."""
from __future__ import annotations

import argparse
import multiprocessing
import os
import sys

import uvicorn

from backend.main import app


def main() -> None:
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser(description="HeronLab backend sidecar server")
    parser.add_argument("--host", default=os.environ.get("HERON_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("HERON_PORT", "8787")))
    args = parser.parse_args()

    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level="info",
        access_log=False,
    )


if __name__ == "__main__":
    sys.exit(main() or 0)
