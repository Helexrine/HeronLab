"""Review API. Which modules are switched on is known to the page, so it passes them."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend.core import review
from backend.core.db import get_db

from . import service

router = APIRouter(prefix="/api/modules/review", tags=["review"])


class Item(BaseModel):
    module_id: str
    item_id: str


class Rating(Item):
    rating: int
    # The number of earlier ratings the page showed; guards against a double submit.
    reps: int
    # Shared by the ratings of one press, so that one undo takes them all back.
    batch: str = ""


class Undo(BaseModel):
    modules: list[str]
    # Set while only one group is being reviewed: ``module`` and ``group`` name it.
    module: str = ""
    group: str | None = None


class Batch(BaseModel):
    action: Literal["pause", "resume", "remove", "due_today"]
    items: list[Item]


@contextmanager
def _http_errors() -> Iterator[None]:
    try:
        yield
    except review.ReviewNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except review.ReviewConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except review.ReviewError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/settings")
def get_settings() -> service.Settings:
    return service.get_settings(get_db())


@router.put("/settings")
def save_settings(settings: service.Settings) -> service.Settings:
    return service.save_settings(get_db(), settings)


@router.get("/overview")
def get_overview(modules: list[str] = Query(default=[])) -> dict[str, Any]:
    return service.overview(get_db(), modules)


@router.get("/queue")
def get_queue(
    modules: list[str] = Query(default=[]), module: str = "", group: str | None = None
) -> dict[str, Any]:
    return service.queue(get_db(), modules, module_id=module, group_id=group)


@router.post("/rate")
def rate(body: Rating) -> dict[str, bool]:
    db = get_db()
    with _http_errors():
        review.rate(
            db, body.module_id, body.item_id, body.rating,
            service.options(service.get_settings(db)), reps=body.reps, batch=body.batch,
        )
    return {"rated": True}


@router.post("/undo")
def undo(body: Undo) -> dict[str, Any]:
    db = get_db()
    modules = [m for m in body.modules if not body.module or m == body.module]
    undone = review.undo_last(
        db, modules, service.options(service.get_settings(db)), group_id=body.group
    )
    if not undone:
        raise HTTPException(status_code=404, detail="Nothing to undo today")
    # The title, for the page to name an item that is not among the ones it shows.
    item = review.describe(db, review.sources(modules), undone[:1]).get(undone[0])
    return {
        "items": [{"module_id": m, "item_id": i} for m, i in undone],
        "title": item.title if item else "",
    }


@router.post("/pause")
def pause(body: Item) -> dict[str, bool]:
    return {"changed": bool(review.pause(get_db(), body.module_id, [body.item_id]))}


@router.post("/resume")
def resume(body: Item) -> dict[str, bool]:
    return {"changed": bool(review.resume(get_db(), body.module_id, [body.item_id]))}


@router.get("/items")
def get_items(modules: list[str] = Query(default=[])) -> dict[str, Any]:
    return {"items": service.items(get_db(), modules)}


@router.post("/batch")
def batch(body: Batch) -> dict[str, Any]:
    return service.batch(get_db(), body.action, [(i.module_id, i.item_id) for i in body.items])


@router.post("/batch/undo")
def undo_batch(body: service.Undo) -> dict[str, bool]:
    service.undo_batch(get_db(), body)
    return {"undone": True}
