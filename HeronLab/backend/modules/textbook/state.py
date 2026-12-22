"""state.json of textbook workspaces (single source of truth for step/chapter status)."""
from __future__ import annotations

from backend.core.workspace_state import default_state, file_sha256, load_state, save_state

__all__ = ["default_state", "file_sha256", "load_state", "save_state"]
