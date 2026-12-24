"""Knowledge graph manifest. Heavy code is imported inside the functions, as in the other modules."""
from __future__ import annotations

from typing import TYPE_CHECKING

from backend.core.materials import MappingTarget
from backend.core.module_registry import ModuleManifest, ReviewItem, ReviewSource

if TYPE_CHECKING:
    from fastapi import APIRouter

    from backend.core.db import HeronDB


def _review_items(db: "HeronDB", item_ids: list[str]) -> dict[str, ReviewItem]:
    from .store import describe_for_review

    return describe_for_review(db, item_ids)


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
    uses=("jobs", "map", "review", "text_check", "materials", "mapping_review"),
    supports_workspaces=False,
    supports_agent_dock=False,
    supports_directory_sidebar=False,
    has_module_settings=False,
    togglable=True,
    mapping_target=MappingTarget("kg_entry", ("text_item",)),
    review=ReviewSource(mode="recall", describe=_review_items),
    get_routers=_routers,
)
