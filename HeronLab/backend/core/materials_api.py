"""``/api/materials``: one address for every source of material, found by module and kind."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict
from typing import Any, Iterator

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import materials
from .db import get_db

router = APIRouter(prefix="/api/materials", tags=["materials"])


class Units(BaseModel):
    keys: list[str] = Field(..., min_length=1)


class DoubtDecision(BaseModel):
    decision: str
    custom: str = ""


class PrepareSettings(BaseModel):
    model: str = ""
    prompt: str = ""


@contextmanager
def _http_errors() -> Iterator[None]:
    try:
        yield
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc.args[0]) if exc.args else "") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


def _supported(function: Any) -> Any:
    if function is None:
        raise LookupError("这种材料不支持这个操作。")
    return function


@router.get("/sources")
def api_sources() -> list[dict[str, Any]]:
    return materials.public_sources()


@router.get("/containers/{container_id}/pages/{page}/image")
def api_page_image(container_id: str, page: int, find: str = "") -> dict[str, Any]:
    db = get_db()
    with _http_errors():
        return _supported(materials.find_page_source(db, container_id).page_image)(db, container_id, page, find)


@router.get("/item-detail")
def api_item_detail(source_type: str, match_level: str, container: str, item: str) -> dict[str, Any]:
    with _http_errors():
        return materials.item_detail(get_db(), source_type, match_level, container, item)


@router.get("/{module}/{kind}/containers")
def api_containers(module: str, kind: str) -> dict[str, Any]:
    with _http_errors():
        return materials.list_containers(get_db(), module, kind)


@router.get("/{module}/{kind}/containers/{container_id}/units")
def api_units(module: str, kind: str, container_id: str) -> list[dict[str, Any]]:
    with _http_errors():
        return [asdict(u) for u in materials.require_source(module, kind).list_units(get_db(), container_id)]


@router.post("/{module}/{kind}/containers/{container_id}/prepare")
async def api_prepare(module: str, kind: str, container_id: str, payload: Units) -> dict[str, Any]:
    with _http_errors():
        source = materials.require_source(module, kind)
        return _supported(source.prepare)(get_db(), container_id, payload.keys)


@router.post("/{module}/{kind}/containers/{container_id}/units/{key}/doubts/{doubt_id}")
def api_decide_doubt(
    module: str, kind: str, container_id: str, key: str, doubt_id: str, payload: DoubtDecision
) -> dict[str, bool]:
    with _http_errors():
        decide = _supported(materials.require_source(module, kind).decide_doubt)
        decide(get_db(), container_id, key, doubt_id, payload.decision, payload.custom)
    return {"ok": True}


@router.get("/{module}/{kind}/settings")
def api_get_settings(module: str, kind: str) -> dict[str, str]:
    with _http_errors():
        return _supported(materials.require_source(module, kind).get_settings)(get_db())


@router.put("/{module}/{kind}/settings")
def api_save_settings(module: str, kind: str, payload: PrepareSettings) -> dict[str, str]:
    with _http_errors():
        _supported(materials.require_source(module, kind).save_settings)(get_db(), payload.model_dump())
    return api_get_settings(module, kind)
