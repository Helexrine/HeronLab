"""Managed lifecycle for the local MinerU (mineru-kit) API server: auto-start, reuse, and cleanup on exit."""
from __future__ import annotations

import atexit
import json
import subprocess
import sys
import threading
import time
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any, Callable


def check_mineru_health(host: str, port: int, timeout_s: float = 3.0) -> dict[str, Any]:
    base = f"http://{host}:{port}"
    try:
        req = urllib.request.Request(f"{base}/v1/health", method="GET")
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:
            payload = json.loads(resp.read().decode("utf-8") or "{}")
        return {"online": True, "base_url": base, "detail": payload}
    except Exception as exc:
        return {"online": False, "base_url": base, "error": str(exc)}


class MineruProcessManager:
    """Tracks at most one Heron-managed mineru-kit process per (host, port)."""

    def __init__(self) -> None:
        self._procs: dict[tuple[str, int], subprocess.Popen[str]] = {}
        self._output: dict[tuple[str, int], deque[str]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(host: str, port: int) -> tuple[str, int]:
        return (host, int(port))

    def _pump(self, key: tuple[str, int], proc: subprocess.Popen[str]) -> None:
        buf = self._output.setdefault(key, deque(maxlen=100))
        stream = proc.stdout
        if stream is None:
            return
        for line in stream:
            buf.append(line.rstrip())

    def status(self, host: str, port: int) -> dict[str, Any]:
        key = self._key(host, port)
        health = check_mineru_health(host, port)
        proc = self._procs.get(key)
        managed = bool(proc and proc.poll() is None)
        return {
            **health,
            "managed": managed,
            "pid": proc.pid if managed and proc else None,
            "recent_output": list(self._output.get(key, []))[-15:],
        }

    def start(self, exe: str, host: str, port: int, tier: str = "standard") -> dict[str, Any]:
        key = self._key(host, port)
        with self._lock:
            if check_mineru_health(host, port).get("online"):
                return self.status(host, port)
            exe_path = Path(exe)
            if not exe or not exe_path.exists():
                raise FileNotFoundError(f"MinerU executable not found: {exe or '(empty)'}")
            existing = self._procs.get(key)
            if existing and existing.poll() is None:
                return self.status(host, port)
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
            proc = subprocess.Popen(
                [str(exe_path), "api-server", "--host", host, "--port", str(port), "--tier", tier],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=flags,
            )
            self._procs[key] = proc
            self._output[key] = deque(maxlen=100)
            threading.Thread(target=self._pump, args=(key, proc), daemon=True).start()
        return self.status(host, port)

    def ensure_running(
        self,
        exe: str,
        host: str,
        port: int,
        tier: str = "standard",
        on_progress: Callable[[str, float], None] | None = None,
        timeout_s: float = 120.0,
    ) -> None:
        """Block until the service is healthy, starting it if needed. Raises with captured output on failure."""
        notify = on_progress or (lambda _m, _p: None)
        if check_mineru_health(host, port).get("online"):
            notify("MinerU service is online.", 1.0)
            return
        notify("MinerU is offline, starting the local service...", 0.0)
        self.start(exe, host, port, tier)
        key = self._key(host, port)
        t0 = time.time()
        while time.time() - t0 < timeout_s:
            if check_mineru_health(host, port, timeout_s=2.0).get("online"):
                notify("MinerU service is ready.", 1.0)
                return
            proc = self._procs.get(key)
            if proc and proc.poll() is not None:
                tail = " | ".join(list(self._output.get(key, []))[-6:])
                raise RuntimeError(f"MinerU exited during startup (code {proc.returncode}): {tail}")
            elapsed = time.time() - t0
            notify(f"Waiting for MinerU to become ready ({int(elapsed)}s)...", min(0.95, elapsed / timeout_s))
            time.sleep(1.5)
        raise TimeoutError(f"MinerU did not become ready within {int(timeout_s)}s at http://{host}:{port}")

    def stop(self, host: str, port: int) -> bool:
        key = self._key(host, port)
        with self._lock:
            proc = self._procs.pop(key, None)
        if not proc or proc.poll() is not None:
            return False
        self._kill_tree(proc)
        return True

    def stop_all(self) -> None:
        with self._lock:
            procs = list(self._procs.values())
            self._procs.clear()
        for proc in procs:
            if proc.poll() is None:
                self._kill_tree(proc)

    @staticmethod
    def _kill_tree(proc: subprocess.Popen[str]) -> None:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        else:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()


mineru_manager = MineruProcessManager()
atexit.register(mineru_manager.stop_all)
