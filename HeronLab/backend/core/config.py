"""Core path resolution and directory initialization for Heron."""
from __future__ import annotations

import os
from pathlib import Path

HERON_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_ROOT = HERON_ROOT / "heron_data"


def get_bootstrap_data_root() -> Path:
    """Resolve initial data root from env or default workspace location."""
    env_root = os.environ.get("HERON_DATA_ROOT", "").strip()
    root = Path(env_root) if env_root else DEFAULT_DATA_ROOT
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
    ):
        target = root / rel if rel else root
        os.makedirs(target, exist_ok=True)
