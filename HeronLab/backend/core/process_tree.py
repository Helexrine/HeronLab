"""Start external tools so that the whole process tree can be ended, also on app exit."""
from __future__ import annotations

import atexit
import os
import signal
import subprocess
import sys
import threading
from pathlib import Path
from typing import Sequence

_live: set[subprocess.Popen[bytes]] = set()
_live_lock = threading.Lock()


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
def kill_all() -> None:
    with _live_lock:
        procs = list(_live)
    for proc in procs:
        kill_tree(proc)


def release(proc: subprocess.Popen[bytes]) -> None:
    """Stop tracking a process that has ended."""
    with _live_lock:
        _live.discard(proc)


def spawn(
    cmd: Sequence[str | Path],
    env: dict[str, str],
    *,
    cwd: str | Path | None = None,
    stdin: int = subprocess.DEVNULL,
) -> subprocess.Popen[bytes]:
    """Start ``cmd`` without a console window; pair every call with :func:`release`."""
    argv = [str(c) for c in cmd]
    # Explicit handles: the windowed app has no console handles for children to inherit.
    common = {
        "stdin": stdin,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.PIPE,
        "env": env,
        "cwd": cwd,
    }
    if sys.platform != "win32":
        proc = subprocess.Popen(argv, start_new_session=True, **common)
    else:
        proc = _spawn_windows(argv, common)
    with _live_lock:
        _live.add(proc)
    return proc


def _spawn_windows(argv: list[str], common: dict) -> subprocess.Popen[bytes]:
    # A PyInstaller one-file app makes children search its own DLLs first, which can
    # shadow the ones the external tool needs.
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
