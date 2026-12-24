"""Question bank manifest. Heavy code is imported inside the functions, as in the other modules."""
from __future__ import annotations

from typing import TYPE_CHECKING

from backend.core.import_sources import ImportSources, SourceUsage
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


def _source_ids() -> list[str]:
    """Each subject of a website is a source of its own, named by its collection."""
    from . import importers, mcp_service

    return [*(collection.id for collection in importers.collections()), mcp_service.SOURCE_TYPE]


def _source_usage(db: "HeronDB") -> dict[str, SourceUsage]:
    from . import mcp_service, store

    return store.usage_by_source(db, pushed=mcp_service.SOURCE_TYPE)


MANIFEST = ModuleManifest(
    id="past_papers",
    name="Question Bank",
    description="Past papers and other questions with their mark schemes or answers.",
    role="source",
    api_prefix="/api/modules/past_papers",
    supports_workspaces=False,
    supports_agent_dock=False,
    supports_directory_sidebar=True,
    has_module_settings=True,
    uses=("directory", "jobs", "ocr", "text_check", "import_sources"),
    import_sources=ImportSources(list_ids=_source_ids, usage=_source_usage),
    get_routers=_routers,
    prepare_data=_prepare_data,
)
