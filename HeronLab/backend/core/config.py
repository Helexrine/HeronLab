"""Core path resolution and directory initialization for Heron."""
from __future__ import annotations

import os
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


def get_bootstrap_data_root() -> Path:
    """Resolve initial data root from env or default workspace location."""
    env_root = os.environ.get("HERON_DATA_ROOT", "").strip()
    root = Path(env_root) if env_root else _resolve_default_data_root()
    ensure_data_root_layout(root)
    return root


def ensure_data_root_layout(root: Path) -> None:
    """Ensure Heron mother workspace and preset directories exist."""
    for rel in (
        "",
        "workspaces",
        "workspaces/textbook",
        "workspaces/past_papers",
        "workspaces/video_notes",
        "workspaces/external",
        "presets",
        "presets/textbook",
        "syllabi",
    ):
        target = root / rel if rel else root
        os.makedirs(target, exist_ok=True)
