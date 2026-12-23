"""Build the FastAPI backend as a standalone Windows PyInstaller sidecar for Tauri."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

HERON_LAB_ROOT = Path(__file__).resolve().parents[1]
ENTRY_SCRIPT = HERON_LAB_ROOT / "backend" / "sidecar_entry.py"
ASR_WORKER = (
    HERON_LAB_ROOT / "backend" / "modules" / "video_notes" / "transcribe" / "asr_worker.py"
)
PADDLE_WORKER = HERON_LAB_ROOT / "backend" / "core" / "paddle_vl_worker.py"
BINARIES_DIR = HERON_LAB_ROOT / "src-tauri" / "binaries"
TARGET_TRIPLE = "x86_64-pc-windows-msvc"
OUTPUT_NAME = f"heron-backend-{TARGET_TRIPLE}"


def main() -> None:
    BINARIES_DIR.mkdir(parents=True, exist_ok=True)
    dist_dir = HERON_LAB_ROOT / "build" / "sidecar_dist"
    work_dir = HERON_LAB_ROOT / "build" / "sidecar_work"
    spec_dir = HERON_LAB_ROOT / "build" / "sidecar_spec"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        OUTPUT_NAME,
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(work_dir),
        "--specpath",
        str(spec_dir),
        "--paths",
        str(HERON_LAB_ROOT),
        "--hidden-import",
        "uvicorn.logging",
        "--hidden-import",
        "uvicorn.loops",
        "--hidden-import",
        "uvicorn.loops.auto",
        "--hidden-import",
        "uvicorn.protocols",
        "--hidden-import",
        "uvicorn.protocols.http",
        "--hidden-import",
        "uvicorn.protocols.http.auto",
        "--hidden-import",
        "uvicorn.protocols.websockets",
        "--hidden-import",
        "uvicorn.protocols.websockets.auto",
        "--hidden-import",
        "uvicorn.lifespan",
        "--hidden-import",
        "uvicorn.lifespan.on",
        "--hidden-import",
        "multipart",
        "--hidden-import",
        "python_multipart",
        "--collect-submodules",
        "backend",
        # Run by the external Whisper Python, so it has to exist as a real file.
        "--add-data",
        f"{ASR_WORKER}{os.pathsep}backend/modules/video_notes/transcribe",
        # Likewise run by the PaddleOCR-VL Python.
        "--add-data",
        f"{PADDLE_WORKER}{os.pathsep}backend/core",
        str(ENTRY_SCRIPT),
    ]

    print("[HeronLab] Building PyInstaller sidecar:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(HERON_LAB_ROOT), check=True)

    built_exe = dist_dir / f"{OUTPUT_NAME}.exe"
    if not built_exe.is_file():
        raise FileNotFoundError(f"Expected sidecar binary not found: {built_exe}")

    dest_exe = BINARIES_DIR / f"{OUTPUT_NAME}.exe"
    shutil.copy2(built_exe, dest_exe)
    size_mb = dest_exe.stat().st_size / (1024 * 1024)
    print(f"[HeronLab] Sidecar ready: {dest_exe} ({size_mb:.1f} MB)")


if __name__ == "__main__":
    main()
