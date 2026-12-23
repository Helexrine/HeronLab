"""Question bank manifest. Heavy code is imported inside the functions, as in the other modules."""
from __future__ import annotations

from typing import TYPE_CHECKING

from backend.core.module_registry import ModuleManifest

if TYPE_CHECKING:
    from fastapi import APIRouter


def _routers() -> list["APIRouter"]:
    from .router import router

    return [router]


MANIFEST = ModuleManifest(
    id="past_papers",
    name="Question Bank",
    description="Edexcel 9MA0 past papers cut into questions with their mark schemes.",
    role="source",
    api_prefix="/api/modules/past_papers",
    supports_workspaces=False,
    supports_agent_dock=False,
    supports_directory_sidebar=False,
    uses=("jobs", "ocr", "text_check"),
    get_routers=_routers,
)
