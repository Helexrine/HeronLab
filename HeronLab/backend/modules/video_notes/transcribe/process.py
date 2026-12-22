"""Run external tools so that cancelling the job also ends the whole process tree."""
from __future__ import annotations

import asyncio
import atexit
import os
import re
import signal
import subprocess
import sys
import threading
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Sequence

_live: set[subprocess.Popen[bytes]] = set()
_live_lock = threading.Lock()


@dataclass
class ProcessResult:
    returncode: int
    stdout: str
    stderr_tail: str


def kill_tree(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()


@atexit.register
def _kill_all() -> None:
    with _live_lock:
        procs = list(_live)
    for proc in procs:
        kill_tree(proc)


def _spawn(cmd: Sequence[str | Path], env: dict[str, str]) -> subprocess.Popen[bytes]:
    argv = [str(c) for c in cmd]
    # Explicit handles: the windowed app has no console handles for children to inherit.
    common = {
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "env": env,
    }
    if sys.platform != "win32":
        return subprocess.Popen(argv, start_new_session=True, **common)
    # A PyInstaller one-file app makes children search its own DLLs first, which can
    # shadow the ones Whisper's Python needs.
    bundle_dir = getattr(sys, "_MEIPASS", None)
    kernel32 = None
    if bundle_dir:
        import ctypes

        kernel32 = ctypes.windll.kernel32
        kernel32.SetDllDirectoryW(None)
    try:
        return subprocess.Popen(argv, creationflags=subprocess.CREATE_NO_WINDOW, **common)
    finally:
        if kernel32 is not None:
            kernel32.SetDllDirectoryW(ctypes.c_wchar_p(bundle_dir))


async def run_process(
    cmd: Sequence[str | Path],
    env: dict[str, str],
    on_line: Callable[[str], None] | None = None,
) -> ProcessResult:
    """Run ``cmd``; ``on_line`` gets every output line (progress bars redraw with ``\\r``)."""
    loop = asyncio.get_running_loop()
    proc = _spawn(cmd, env)
    with _live_lock:
        _live.add(proc)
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
        kill_tree(proc)
        raise
    finally:
        with _live_lock:
            _live.discard(proc)
    return ProcessResult(code, b"".join(stdout).decode("utf-8", "replace"), "\n".join(tail))
