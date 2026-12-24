"""One PaddleOCR-VL worker for the whole app, so the model is loaded only once.

The worker stays for a few idle minutes after a run and is then ended, which
frees the graphics memory. It is also ended when a run fails or is cancelled,
and on app exit (through ``process_tree``).
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any, Callable

from backend.core import jobs, process_tree

IDLE_SECONDS = 300
_STDERR_KEPT = 4000


class _Worker:
    def __init__(self, python: Path, script: Path, root: str, out_dir: Path):
        self.key = (str(python), str(script), root)
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        cmd = [python, script, "--root", root, "--output", out_dir, "--parent", str(os.getpid())]
        self.proc = process_tree.spawn(cmd, env, stdin=subprocess.PIPE)
        self.errors = b""
        self.drain = threading.Thread(target=self._drain, daemon=True)
        self.drain.start()

    def _drain(self) -> None:
        # An unread error pipe would fill up and stall a long-lived worker.
        try:
            while chunk := self.proc.stderr.read1(4096):
                self.errors = (self.errors + chunk)[-_STDERR_KEPT:]
        except (OSError, ValueError):
            pass

    def alive(self) -> bool:
        return self.proc.poll() is None

    def recognize(self, src_path: Path, out_dir: Path, on_page: Callable[[int, int], None]) -> None:
        request = {"input": str(src_path), "output": str(out_dir)}
        tail: list[str] = []
        try:
            self.proc.stdin.write((json.dumps(request) + "\n").encode("ascii"))
            self.proc.stdin.flush()
            for raw in iter(self.proc.stdout.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("HERON "):
                    if line:
                        tail[:] = (tail + [line])[-5:]
                    continue
                data = json.loads(line[6:])
                if data.get("stage") == "page":
                    on_page(data["current"], data["total"])
                elif data.get("stage") == "done":
                    return
        except (OSError, ValueError):
            pass
        self.proc.wait()
        self.drain.join(5)
        detail = self.errors.decode("utf-8", "replace").strip() or "\n".join(tail)
        raise RuntimeError(f"PaddleOCR-VL failed ({self.proc.returncode}): {detail[-600:]}")

    def stop(self) -> None:
        process_tree.kill_tree(self.proc)
        process_tree.release(self.proc)
        try:
            self.proc.stdin.close()
        except OSError:
            pass


class PaddleService:
    def __init__(self) -> None:
        self._busy = threading.Lock()
        self._worker: _Worker | None = None
        self._timer: threading.Timer | None = None

    async def recognize(
        self,
        python: Path,
        script: Path,
        root: str,
        src_path: Path,
        out_dir: Path,
        say: Callable[[str], None],
        on_page: Callable[[int, int], None],
    ) -> None:
        """Recognize ``src_path`` into ``out_dir``, one run at a time."""
        if not self._busy.acquire(blocking=False):
            say("Waiting for another recognition to finish...")
            with jobs.waiting("ocr"):
                while not self._busy.acquire(blocking=False):
                    await asyncio.sleep(0.2)
        finished = False
        try:
            self._cancel_timer()
            worker = self._worker
            if worker is None or not worker.alive() or worker.key != (str(python), str(script), root):
                self._stop()
                say("Loading the model...")
                worker = self._worker = _Worker(python, script, root, out_dir)
            await asyncio.to_thread(worker.recognize, src_path, out_dir, on_page)
            finished = True
        finally:
            if finished:
                self._timer = threading.Timer(IDLE_SECONDS, self._expire)
                self._timer.daemon = True
                self._timer.start()
            else:
                self._stop()
            self._busy.release()

    def _cancel_timer(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def _stop(self) -> None:
        worker, self._worker = self._worker, None
        if worker is not None:
            worker.stop()

    def _expire(self) -> None:
        if not self._busy.acquire(blocking=False):
            return
        try:
            # A run that started and finished meanwhile has set its own timer.
            if self._timer is threading.current_thread():
                self._timer = None
                self._stop()
        finally:
            self._busy.release()

    def shutdown(self) -> None:
        """End the worker now; a running recognition fails."""
        self._cancel_timer()
        self._stop()

    @property
    def process(self) -> Any:
        return self._worker.proc if self._worker else None


paddle_service = PaddleService()
