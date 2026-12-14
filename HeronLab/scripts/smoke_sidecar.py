"""Deterministic smoke test for the PyInstaller heron-backend sidecar."""
from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SIDECAR = ROOT / "src-tauri" / "binaries" / "heron-backend-x86_64-pc-windows-msvc.exe"
DATA_ROOT = ROOT / "tests" / ".test_tmp" / "sidecar_smoke"
PORT = 18790


def main() -> int:
    DATA_ROOT.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, HERON_DATA_ROOT=str(DATA_ROOT))
    proc = subprocess.Popen(
        [str(SIDECAR), "--host", "127.0.0.1", "--port", str(PORT)],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    try:
        deadline = time.time() + 20.0
        last_err: Exception | None = None
        while time.time() < deadline:
            if proc.poll() is not None:
                print(f"Sidecar exited early with code {proc.returncode}")
                return 1
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/api/health", timeout=2) as resp:
                    body = resp.read().decode("utf-8")
                    print(f"HEALTH_OK ({resp.status}): {body}")
                    return 0
            except Exception as exc:
                last_err = exc
                time.sleep(0.5)
        print(f"Timed out waiting for sidecar: {last_err}")
        return 1
    finally:
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


if __name__ == "__main__":
    sys.exit(main())
