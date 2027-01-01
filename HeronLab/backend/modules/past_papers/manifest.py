"""Question bank manifest. Heavy code is imported inside the functions, as in the other modules."""
from __future__ import annotations

from typing import TYPE_CHECKING

from backend.core.import_sources import ImportSources, SourceUsage
from backend.core.mcp import McpModule
from backend.core.module_registry import ModuleManifest
from backend.modules.past_papers.tables import TABLES

if TYPE_CHECKING:
    from fastapi import APIRouter

    from backend.core.db import HeronDB


def _routers() -> list["APIRouter"]:
    from .router import mcp_router, router

    return [router, mcp_router]


def _prepare_data(db: "HeronDB") -> None:
    from . import importers, removal, store

    store.ensure_collections(db, importers.collections())
    removal.purge(db)


def _source_ids() -> list[str]:
    """Each subject of a website is a source of its own, named by its collection."""
    from . import importers, ingestion

    return [*(collection.id for collection in importers.collections()), *ingestion.OWN_SOURCES]


def _source_usage(db: "HeronDB") -> dict[str, SourceUsage]:
    from . import ingestion, store

    return store.usage_by_source(db, ingestion.OWN_SOURCES)


def _mcp() -> McpModule:
    from . import mcp_service

    return McpModule("heron-questions", mcp_service.SERVER, mcp_service.handle)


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
    uses=("directory", "jobs", "ocr", "review", "text_check", "import_sources"),
    mcp=_mcp,
    import_sources=ImportSources(list_ids=_source_ids, usage=_source_usage),
    tables=TABLES,
    get_routers=_routers,
    prepare_data=_prepare_data,
)
