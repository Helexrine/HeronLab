"""Question bank manifest. Heavy code is imported inside the functions, as in the other modules."""
from __future__ import annotations

from typing import TYPE_CHECKING

from backend.core.module_registry import ModuleManifest

if TYPE_CHECKING:
    from fastapi import APIRouter

    from backend.core.db import HeronDB


def _routers() -> list["APIRouter"]:
    from .router import mcp_router, router

    return [router, mcp_router]


def _prepare_data(db: "HeronDB") -> None:
    from . import importers, store

    store.ensure_collections(db, importers.collections())


MANIFEST = ModuleManifest(
    id="past_papers",
    name="Question Bank",
    description="Past papers and other questions with their mark schemes or answers.",
    role="source",
    api_prefix="/api/modules/past_papers",
    supports_workspaces=False,
    supports_agent_dock=False,
    supports_directory_sidebar=True,
    uses=("directory", "jobs", "ocr", "text_check"),
    get_routers=_routers,
    prepare_data=_prepare_data,
)
