"""What a module tells the framework about itself. Only the first block is required.

A real module lives in ``backend/modules/<id>/`` and is listed in ``backend/modules/builtin.py``.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from backend.core.module_registry import (
    AgentToolContext,
    ModuleAgentCapability,
    ModuleAttention,
    ModuleManifest,
)

from .materials import NOTES

if TYPE_CHECKING:
    from fastapi import APIRouter

    from backend.core.db import HeronDB


def _routers() -> list["APIRouter"]:
    # Imported here so that reading the manifest stays cheap and free of import cycles.
    from .router import router

    return [router]


def _attention(_db: "HeronDB") -> ModuleAttention:
    return ModuleAttention(count=3, remind=True)


def _agent_summary(_db: "HeronDB", workspace_id: str) -> dict[str, Any]:
    return {"title": f"example {workspace_id}"}


def _agent_tools() -> list[dict[str, Any]]:
    return [{"type": "function", "function": {"name": "example_echo"}}]


def _execute_agent_tool(ctx: AgentToolContext, name: str, args: dict[str, Any]) -> str | None:
    return f"{ctx.workspace_id}:{args['x']}" if name == "example_echo" else None


MANIFEST = ModuleManifest(
    id="example",
    name="Example",
    description="Counts words in the background.",
    role="tool",
    api_prefix="/api/modules/example",
    uses=("jobs", "text_check", "materials"),
    supports_workspaces=False,
    supports_agent_dock=False,
    supports_directory_sidebar=False,
    get_routers=_routers,
    # Optional: material that other modules can map.
    materials=(NOTES,),
    # Optional: a badge and reminder bar, and what the module offers to the Agent.
    get_attention=_attention,
    agent=ModuleAgentCapability(
        build_summary=_agent_summary,
        preset_goals=[{"id": "example-goal", "prompt": "p"}],
        list_tools=_agent_tools,
        execute_tool=_execute_agent_tool,
    ),
)
