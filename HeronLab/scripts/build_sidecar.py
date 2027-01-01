"""Build the FastAPI backend as a standalone Windows PyInstaller sidecar for Tauri.

``HERON_EXTERNAL_MODULES=video_notes`` leaves modules out, to be installed on their own
(``scripts/build_module.py``); build the frontend with the same value.
"""
from __future__ import annotations

import ast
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


def module_requirements() -> list[str]:
    """What the modules import apart from our own code.

    PyInstaller only finds what the code in this build needs. A module that is left out, or an
    updated one, must find the same libraries, so they are all named.
    """
    found: set[str] = set()
    for path in (HERON_LAB_ROOT / "backend" / "modules").rglob("*.py"):
        if path == ASR_WORKER:  # runs in another Python
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Import):
                found.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                found.add(node.module)
    return sorted(name for name in found if name.split(".")[0] not in {"backend", "__future__"})


def main() -> None:
    external = [name for name in os.environ.get("HERON_EXTERNAL_MODULES", "").split(",") if name]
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
        *(arg for name in module_requirements() for arg in ("--hidden-import", name)),
        *(arg for name in external for arg in ("--exclude-module", f"backend.modules.{name}")),
        # Likewise run by the PaddleOCR-VL Python.
        "--add-data",
        f"{PADDLE_WORKER}{os.pathsep}backend/core",
    ]
    if "video_notes" not in external:
        # Run by the external Whisper Python, so it has to exist as a real file.
        cmd += ["--add-data", f"{ASR_WORKER}{os.pathsep}backend/modules/video_notes/transcribe"]
    cmd.append(str(ENTRY_SCRIPT))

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
