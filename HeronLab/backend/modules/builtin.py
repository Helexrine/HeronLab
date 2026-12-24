"""The business modules shipped with this build, in display order."""
from __future__ import annotations

from importlib import import_module
from importlib.util import find_spec

from backend.core.module_registry import ModuleManifest

BUILTIN_MODULE_IDS = ("textbook", "video_notes", "syllabus", "quiz", "past_papers", "review", "knowledge")


def _is_present(module_id: str) -> bool:
    package = f"backend.modules.{module_id}"
    try:
        return find_spec(f"{package}.manifest") is not None
    except ModuleNotFoundError as exc:
        if exc.name == package:
            return False
        raise


def load_builtin_manifests() -> list[ModuleManifest]:
    """Manifests of the modules present in this build; a module left out is skipped."""
    return [
        import_module(f"backend.modules.{module_id}.manifest").MANIFEST
        for module_id in BUILTIN_MODULE_IDS
        if _is_present(module_id)
    ]
