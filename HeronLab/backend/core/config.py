"""Core path resolution and directory initialization for Heron."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path


def _resolve_default_data_root() -> Path:
    """Resolve default data root for both source runs and PyInstaller frozen sidecar."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "heron_data"
    return Path(__file__).resolve().parents[2] / "heron_data"


HERON_ROOT = (
    Path(sys.executable).resolve().parent
    if getattr(sys, "frozen", False)
    else Path(__file__).resolve().parents[2]
)
DEFAULT_DATA_ROOT = _resolve_default_data_root()


def get_pointer_file_path() -> Path:
    """Resolve path to data_root_pointer.json (overridable via HERON_POINTER_DIR)."""
    pointer_dir = os.environ.get("HERON_POINTER_DIR", "").strip()
    if pointer_dir:
        return Path(pointer_dir) / "data_root_pointer.json"
    return _resolve_default_data_root().parent / "data_root_pointer.json"


def read_pointer_data_root() -> Path | None:
    """Read persisted data_root from pointer file if present and valid."""
    p = get_pointer_file_path()
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        raw = str(data.get("data_root") or "").strip()
        return Path(raw) if raw else None
    except Exception:
        return None


def write_pointer_data_root(root: Path) -> None:
    """Persist active data_root to pointer file for next startup."""
    p = get_pointer_file_path()
    os.makedirs(p.parent, exist_ok=True)
    p.write_text(
        json.dumps({"data_root": str(root)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def is_disk_root(path: Path) -> bool:
    """Return True if path is a filesystem root (e.g. C:\\, D:/, /, or \\\\server\\share\\)."""
    raw = str(path).strip()
    if (
        raw == "/"
        or re.fullmatch(r"[A-Za-z]:[/\\]*", raw)
        or re.fullmatch(r"(?:\\\\|//)[^/\\]+[/\\]+[^/\\]+[/\\]*", raw)
    ):
        return True
    try:
        resolved = path.resolve(strict=False)
    except Exception:
        resolved = Path(os.path.abspath(str(path)))
    if resolved.parent == resolved or len(resolved.parts) <= 1:
        return True
    # Also check raw anchor match (e.g., UNC root without trailing slash)
    if str(resolved) == resolved.anchor:
        return True
    return False


def get_bootstrap_data_root() -> Path:
    """Resolve initial data root from env, pointer file, or default workspace location."""
    env_root = os.environ.get("HERON_DATA_ROOT", "").strip()
    if env_root:
        root = Path(env_root)
    else:
        root = read_pointer_data_root()
        if root is None:
            # As the desktop app does it (``resolve_data_root`` in ``src-tauri/src/lib.rs``).
            pointer_dir = os.environ.get("HERON_POINTER_DIR", "").strip()
            root = Path(pointer_dir) / "heron_data" if pointer_dir else _resolve_default_data_root()
    ensure_data_root_layout(root)
    return root


def ensure_data_root_layout(root: Path) -> None:
    """Ensure Heron mother workspace and preset directories exist."""
    for rel in (
        "",
        "workspaces",
        "workspaces/textbook",
        "workspaces/syllabus",
        "workspaces/quiz",
        "workspaces/knowledge",
        "workspaces/past_papers",
        "workspaces/video_notes",
        "workspaces/external",
        "assets",
        "assets/quiz",
        "assets/knowledge",
        "presets",
        "presets/textbook",
        "folders",
    ):
        target = root / rel if rel else root
        os.makedirs(target, exist_ok=True)
