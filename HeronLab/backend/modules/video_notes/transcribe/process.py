"""Run external tools so that cancelling the job also ends the whole process tree."""
from __future__ import annotations

import asyncio
import re
import threading
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

from backend.core import process_tree


@dataclass
class ProcessResult:
    returncode: int
    stdout: str
    stderr_tail: str


async def run_process(
    cmd: Sequence[str | Path],
    env: dict[str, str],
    on_line: Callable[[str], None] | None = None,
) -> ProcessResult:
    """Run ``cmd``; ``on_line`` gets every output line (progress bars redraw with ``\\r``)."""
    loop = asyncio.get_running_loop()
    proc = process_tree.spawn(cmd, env)
    stdout: list[bytes] = []
    tail: deque[str] = deque(maxlen=30)

    def emit(raw: bytes) -> None:
        line = raw.decode("utf-8", "replace").strip()
        if line and on_line is not None:
            try:
                loop.call_soon_threadsafe(on_line, line)
            except RuntimeError:  # loop already closed on shutdown
                pass

    def pump(stream, is_stdout: bool) -> None:
        pending = b""
        while chunk := stream.read1(65536):
            if is_stdout:
                stdout.append(chunk)
            *lines, pending = re.split(rb"[\r\n]+", pending + chunk)
            for raw in lines:
                if not is_stdout and raw.strip():
                    tail.append(raw.decode("utf-8", "replace").strip())
                emit(raw)
        if pending:
            if not is_stdout:
                tail.append(pending.decode("utf-8", "replace").strip())
            emit(pending)

    threads = [
        threading.Thread(target=pump, args=(proc.stdout, True), daemon=True),
        threading.Thread(target=pump, args=(proc.stderr, False), daemon=True),
    ]
    for t in threads:
        t.start()

    def wait() -> int:
        code = proc.wait()
        for t in threads:
            t.join(timeout=10)
        return code

    try:
        code = await asyncio.to_thread(wait)
    except asyncio.CancelledError:
        # Blocking on purpose: files must be released before the caller cleans up.
        process_tree.kill_tree(proc)
        raise
    finally:
        process_tree.release(proc)
    return ProcessResult(code, b"".join(stdout).decode("utf-8", "replace"), "\n".join(tail))
