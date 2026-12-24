"""Review module manifest. Heavy code is imported inside the functions, as in the other modules."""
from __future__ import annotations

from typing import TYPE_CHECKING

from backend.core.module_registry import ModuleAttention, ModuleManifest

if TYPE_CHECKING:
    from fastapi import APIRouter

    from backend.core.db import HeronDB


def _attention(db: "HeronDB") -> ModuleAttention:
    from .service import attention

    return attention(db)


def _routers() -> list["APIRouter"]:
    from .router import router

    return [router]


MANIFEST = ModuleManifest(
    id="review",
    name="Review",
    description="Daily spaced repetition over what other modules put up for review.",
    role="tool",
    api_prefix="/api/modules/review",
    uses=("review",),
    supports_workspaces=False,
    supports_agent_dock=False,
    supports_directory_sidebar=False,
    has_module_settings=False,
    togglable=True,
    get_attention=_attention,
    get_routers=_routers,
)
