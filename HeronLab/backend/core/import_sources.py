"""Import sources: which ways of bringing content in a module offers, and which the user has switched off.

A module declares its sources in ``ModuleManifest.import_sources`` and calls ``require_enabled``
before it takes in anything new. Switching a source off hides it and refuses new content; what
was imported stays, and a job that is already running finishes.
See ``agents_documents/frameworks/import_sources.md``.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Callable

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .db import HeronDB, get_db


@dataclass(frozen=True)
class SourceUsage:
    count: int
    last_used: str


@dataclass(frozen=True)
class ImportSources:
    """What a module declares. Names and panels of the sources belong to its page."""

    list_ids: Callable[[], list[str]]
    # What came in through each source so far; those never used may be left out.
    usage: Callable[[HeronDB], dict[str, SourceUsage]]


class SourceDisabledError(Exception):
    """The user has switched this source off; the message is shown to them."""

    def __init__(self) -> None:
        super().__init__("这个来源已停用，可以在「管理来源」里重新启用")


def _key(module: str) -> str:
    return f"import_sources.{module}"


def _disabled(db: HeronDB, module: str) -> set[str]:
    try:
        return set(json.loads(db.get_global_settings().get(_key(module)) or "[]"))
    except (ValueError, TypeError):
        return set()


def require_enabled(db: HeronDB, module: str, source: str) -> None:
    if source in _disabled(db, module):
        raise SourceDisabledError()


def _declared(module: str) -> ImportSources:
    from .module_registry import get_module

    manifest = get_module(module)
    if manifest is None or manifest.import_sources is None:
        raise LookupError(module)
    return manifest.import_sources


def list_sources(db: HeronDB, module: str) -> list[dict[str, Any]]:
    declared, off = _declared(module), _disabled(db, module)
    usage = declared.usage(db)
    never = SourceUsage(0, "")
    return [
        {
            "id": source,
            "enabled": source not in off,
            "count": usage.get(source, never).count,
            "last_used": usage.get(source, never).last_used,
        }
        for source in declared.list_ids()
    ]


def set_enabled(db: HeronDB, module: str, source: str, enabled: bool) -> None:
    if source not in _declared(module).list_ids():
        raise LookupError(source)
    off = _disabled(db, module)
    off = off - {source} if enabled else off | {source}
    db.set_global_setting(_key(module), json.dumps(sorted(off)))


router = APIRouter(prefix="/api/import-sources", tags=["import-sources"])


class SourceSwitch(BaseModel):
    enabled: bool


@router.get("/{module}")
def api_list(module: str) -> dict[str, Any]:
    try:
        return {"sources": list_sources(get_db(), module)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="这个模块没有导入来源") from exc


@router.put("/{module}/{source}")
def api_switch(module: str, source: str, payload: SourceSwitch) -> dict[str, Any]:
    try:
        set_enabled(get_db(), module, source, payload.enabled)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="没有这个来源") from exc
    return api_list(module)
