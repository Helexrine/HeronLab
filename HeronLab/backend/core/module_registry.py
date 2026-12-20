"""Built-in module contract registry (ADR-005).

Each module declares its UI/API capabilities and optional workspace + archive
resolvers. Resolvers are lazily dispatched so legacy module code can be moved
or refactored without introducing import cycles.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Literal

if TYPE_CHECKING:
    from .db import HeronDB


@dataclass
class ModuleManifest:
    id: str
    name: str
    description: str
    role: Literal["framework", "source", "target", "tool"]
    api_prefix: str
    status: str = "active"
    supports_workspaces: bool = True
    supports_agent_dock: bool = True
    supports_directory_sidebar: bool = True
    has_module_settings: bool = False
    togglable: bool = True
    list_workspaces: Callable[["HeronDB"], list[dict[str, Any]]] | None = None
    resolve_workspace_dir: Callable[["HeronDB", str, bool], Path | None] | None = None
    get_archive_root: Callable[["HeronDB"], Path] | None = None

    def to_public_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "role": self.role,
            "api_prefix": self.api_prefix,
            "status": self.status,
            "supports_workspaces": self.supports_workspaces,
            "supports_agent_dock": self.supports_agent_dock,
            "supports_directory_sidebar": self.supports_directory_sidebar,
            "has_module_settings": self.has_module_settings,
            "togglable": self.togglable,
        }


_MODULES: dict[str, ModuleManifest] = {}


def register_module(manifest: ModuleManifest) -> ModuleManifest:
    _MODULES[manifest.id] = manifest
    return manifest


def get_module(module_id: str) -> ModuleManifest | None:
    return _MODULES.get(module_id)


def list_modules() -> list[ModuleManifest]:
    return list(_MODULES.values())


def list_public_modules() -> list[dict[str, Any]]:
    return [m.to_public_dict() for m in _MODULES.values()]


def list_workspace_modules() -> list[ModuleManifest]:
    return [m for m in _MODULES.values() if m.supports_workspaces]


def resolve_module_workspace_dir(
    db: "HeronDB", module_type: str, workspace_id: str, create: bool = False
) -> Path | None:
    manifest = _MODULES.get(module_type)
    if manifest is None or manifest.resolve_workspace_dir is None:
        return None
    return manifest.resolve_workspace_dir(db, workspace_id, create)


# ---- Built-in module resolvers ----
def _textbook_list_workspaces(db: "HeronDB") -> list[dict[str, Any]]:
    return db.list_workspaces(module_type="textbook")


def _textbook_resolve_workspace_dir(
    db: "HeronDB", workspace_id: str, create: bool = False
) -> Path | None:
    ws = db.get_workspace(workspace_id)
    if not ws:
        return None
    root = Path(ws["workspace_path"])
    if create:
        os.makedirs(root, exist_ok=True)
        return root
    return root if root.is_dir() else None


def _textbook_archive_root(db: "HeronDB") -> Path:
    return db.get_data_root() / "workspaces" / "textbook" / "ARCHIVED"


def _syllabus_list_workspaces(db: "HeronDB") -> list[dict[str, Any]]:
    return db.list_syllabi()


def _syllabus_resolve_workspace_dir(
    db: "HeronDB", syllabus_id: str, create: bool = False
) -> Path | None:
    if not db.get_syllabus(syllabus_id):
        return None
    from backend.modules.textbook.syllabus_library import find_syllabus_dir, syllabus_dir

    if create:
        return syllabus_dir(syllabus_id, db)
    return find_syllabus_dir(syllabus_id, db)


def _syllabus_archive_root(db: "HeronDB") -> Path:
    return db.get_data_root() / "workspaces" / "syllabus" / "ARCHIVED"


def _register_builtin_modules() -> None:
    register_module(
        ModuleManifest(
            id="textbook",
            name="Textbook Deconstruction",
            description=(
                "Syllabus & textbook digitization, on-demand chapter sub-agent refinement, "
                "and progressive syllabus mapping."
            ),
            role="source",
            api_prefix="/api/modules/textbook",
            supports_workspaces=True,
            supports_agent_dock=True,
            supports_directory_sidebar=True,
            has_module_settings=True,
            togglable=True,
            list_workspaces=_textbook_list_workspaces,
            resolve_workspace_dir=_textbook_resolve_workspace_dir,
            get_archive_root=_textbook_archive_root,
        )
    )
    register_module(
        ModuleManifest(
            id="syllabus",
            name="Syllabus Library",
            description=(
                "Global syllabus library with digitization, TOC extraction, and cross-book coverage."
            ),
            role="target",
            api_prefix="/api/modules/textbook",
            supports_workspaces=True,
            supports_agent_dock=True,
            supports_directory_sidebar=True,
            has_module_settings=True,
            togglable=True,
            list_workspaces=_syllabus_list_workspaces,
            resolve_workspace_dir=_syllabus_resolve_workspace_dir,
            get_archive_root=_syllabus_archive_root,
        )
    )
    register_module(
        ModuleManifest(
            id="sessions",
            name="Session Manager",
            description="Cross-workspace chat sessions and folder/workspace Agents.md editor.",
            role="framework",
            api_prefix="/api/agent",
            supports_workspaces=False,
            supports_agent_dock=False,
            supports_directory_sidebar=False,
            has_module_settings=False,
            togglable=False,
        )
    )
    register_module(
        ModuleManifest(
            id="modules",
            name="Module Manager",
            description="Built-in module registry, archive restore, and module lifecycle management.",
            role="framework",
            api_prefix="/api/modules-manager",
            supports_workspaces=False,
            supports_agent_dock=False,
            supports_directory_sidebar=False,
            has_module_settings=False,
            togglable=False,
        )
    )


_register_builtin_modules()
