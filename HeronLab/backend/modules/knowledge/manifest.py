"""Knowledge graph manifest. Heavy code is imported inside the functions, as in the other modules."""
from __future__ import annotations

from typing import TYPE_CHECKING

from backend.core.materials import MappingTarget
from backend.core.module_registry import ModuleManifest

if TYPE_CHECKING:
    from fastapi import APIRouter


def _routers() -> list["APIRouter"]:
    from .mapping_router import router as mapping_router
    from .router import router

    return [router, mapping_router]


MANIFEST = ModuleManifest(
    id="knowledge",
    name="Knowledge Graph",
    description="Shared knowledge cards browsed as a zoomable map.",
    role="target",
    api_prefix="/api/knowledge",
    uses=("jobs", "text_check", "materials", "mapping_review", "map"),
    supports_workspaces=False,
    supports_agent_dock=False,
    supports_directory_sidebar=False,
    has_module_settings=False,
    togglable=True,
    mapping_target=MappingTarget("kg_entry", ("text_item",)),
    get_routers=_routers,
)
