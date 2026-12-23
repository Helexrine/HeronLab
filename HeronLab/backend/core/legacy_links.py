"""What is left from the time when a syllabus was part of a textbook.

Older data binds a copy of a syllabus to a textbook workspace and takes its
first settings from the textbook's. The syllabus module reads that data through
here, so that it names no other module itself. Nothing new should use this.
"""
from __future__ import annotations

from typing import Any

from .db import HeronDB

FORMER_OWNER = "textbook"


def former_workspaces(db: HeronDB) -> list[dict[str, Any]]:
    """The workspaces a syllabus can be bound to."""
    return db.list_workspaces(module_type=FORMER_OWNER)


def former_workspace(db: HeronDB, workspace_id: str) -> dict[str, Any] | None:
    workspace = db.get_workspace(workspace_id)
    return workspace if workspace and workspace["module_type"] == FORMER_OWNER else None


def former_settings(db: HeronDB) -> dict[str, Any]:
    return db.get_tool_settings(FORMER_OWNER, {})
