"""Knowledge graph API: cards, their branches and Markdown bodies."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Any, Iterator, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.db import get_db

from . import branch_review
from . import store as knowledge_store
from . import text_search
from .runs import material_of
from .sample import SAMPLE_CARDS

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


class CardBody(BaseModel):
    body: str


class CardNames(BaseModel):
    title: str
    aliases: list[str] = []


class Placement(BaseModel):
    """An existing card, or a title for one; an existing branch, or a title for one."""

    owner_id: str
    card_id: str = ""
    title: str = ""
    branch_id: str = ""
    branch_title: str = ""
    kind: Literal["child", "related"] = "child"
    from_branch_id: str = ""


class NewCard(BaseModel):
    title: str


class BranchTitle(BaseModel):
    title: str


class NodePosition(BaseModel):
    node_key: str = Field(min_length=1)
    dx: float = Field(allow_inf_nan=False)
    dy: float = Field(allow_inf_nan=False)
    side: Literal["right", "left", "down", "up"]


class MergeTarget(BaseModel):
    into: str


class RestoreCard(BaseModel):
    undo_token: str


class ReviewChange(BaseModel):
    action: Literal["add", "pause"]


class ReviewCards(BaseModel):
    card_ids: list[str]


@contextmanager
def _http_errors() -> Iterator[None]:
    try:
        yield
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (knowledge_store.NameTakenError, knowledge_store.RestoreBlockedError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/graph")
def get_graph() -> dict[str, Any]:
    return knowledge_store.get_graph(get_db())


@router.get("/cards/{card_id}")
def get_card(card_id: str) -> dict[str, Any]:
    card = knowledge_store.get_card(get_db(), card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="Card not found")
    return card


@router.post("/cards/{card_id}/review")
def set_review(card_id: str, payload: ReviewChange) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.set_review(get_db(), card_id, payload.action)
    return get_graph()


@router.post("/branches/{branch_id}/review")
def add_branch_to_review(branch_id: str) -> dict[str, Any]:
    with _http_errors():
        result = branch_review.add(get_db(), branch_id)
    return {**result, "graph": get_graph()}


@router.post("/review/pause")
def pause_reviews(payload: ReviewCards) -> dict[str, Any]:
    """Takes back a batch that was just added."""
    branch_review.pause(get_db(), payload.card_ids)
    return get_graph()


@router.get("/search")
def search_texts(q: str) -> list[dict[str, Any]]:
    return text_search.search_texts(get_db(), q)


@router.get("/cards/{card_id}/body")
def get_card_body(card_id: str) -> dict[str, str]:
    body = knowledge_store.get_card_body(get_db(), card_id)
    if body is None:
        raise HTTPException(status_code=404, detail="Card not found")
    return {"body": body}


@router.put("/cards/{card_id}/body")
def save_card_body(card_id: str, payload: CardBody) -> dict[str, str]:
    if not knowledge_store.save_card_body(get_db(), card_id, payload.body):
        raise HTTPException(status_code=404, detail="Card not found")
    return {"body": payload.body}


@router.get("/material-changes")
def get_material_changes() -> dict[str, dict[str, int]]:
    """The cards whose text is behind their material."""
    db = get_db()
    material_of(db).keep_all_sources()
    return material_of(db).changes()


@router.get("/cards/{card_id}/material")
def get_material(card_id: str) -> dict[str, Any]:
    """Every item confirmed for a card, and what its text has made of it."""
    db = get_db()
    if knowledge_store.get_card_body(db, card_id) is None:
        raise HTTPException(status_code=404, detail="Card not found")
    state = material_of(db).card(card_id)
    shown = ("id", "workspace_id", "book", "short", "kind", "page", "text", "state")
    return {**state, "items": [{k: i[k] for k in shown} for i in state["items"]]}


@router.post("/cards/{card_id}/material/settle")
def settle_material(card_id: str) -> dict[str, Any]:
    """The text needs no update for what has changed up to now."""
    with _http_errors():
        material_of(get_db()).settle(card_id)
    return get_material(card_id)


@router.get("/cards/{card_id}/versions")
def list_versions(card_id: str) -> list[dict[str, Any]]:
    with _http_errors():
        versions = knowledge_store.list_versions(get_db(), card_id)
    return [{k: v[k] for k in ("id", "body", "kind", "created_at")} for v in versions]


@router.post("/cards/{card_id}/versions/{version_id}/restore")
def restore_version(card_id: str, version_id: str) -> dict[str, str]:
    db = get_db()
    with _http_errors():
        before = material_of(db).text(card_id).sources
        return {"body": knowledge_store.restore_version(db, card_id, version_id, before=before)}


# Every change answers with the new graph, so that the page never shows a stale one.


@router.post("/cards")
def create_card(payload: NewCard) -> dict[str, Any]:
    with _http_errors():
        card_id = knowledge_store.create_card(get_db(), payload.title)
    return {"card_id": card_id, **get_graph()}


@router.patch("/cards/{card_id}")
def rename_card(card_id: str, payload: CardNames) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.rename_card(get_db(), card_id, payload.title, payload.aliases)
    return get_graph()


@router.delete("/cards/{card_id}")
def delete_card(card_id: str) -> dict[str, Any]:
    with _http_errors():
        token = knowledge_store.delete_card(get_db(), card_id)
    return {**get_graph(), "undo_token": token}


@router.post("/cards/restore")
def restore_card(payload: RestoreCard) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.restore_card(get_db(), payload.undo_token)
    return get_graph()


@router.post("/cards/{card_id}/merge")
def merge_card(card_id: str, payload: MergeTarget) -> dict[str, Any]:
    db = get_db()
    material = material_of(db)
    for card in (card_id, payload.into):
        material.keep_sources(card, always=True)
    with _http_errors():
        knowledge_store.merge_cards(db, card_id, payload.into)
    return get_graph()


@router.post("/placements")
def place_card(payload: Placement) -> dict[str, Any]:
    with _http_errors():
        card_id = knowledge_store.place_card(get_db(), **payload.model_dump())
    return {"card_id": card_id, **get_graph()}


@router.patch("/branches/{branch_id}")
def rename_branch(branch_id: str, payload: BranchTitle) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.rename_branch(get_db(), branch_id, payload.title)
    return get_graph()


@router.delete("/branches/{branch_id}")
def delete_branch(branch_id: str) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.delete_branch(get_db(), branch_id)
    return get_graph()


@router.delete("/branches/{branch_id}/cards/{card_id}")
def remove_from_branch(branch_id: str, card_id: str) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.remove_from_branch(get_db(), branch_id, card_id)
    return get_graph()


@router.put("/cards/{card_id}/positions")
def save_position(card_id: str, payload: NodePosition) -> dict[str, bool]:
    with _http_errors():
        knowledge_store.save_position(get_db(), card_id, **payload.model_dump())
    return {"saved": True}


@router.delete("/cards/{card_id}/positions")
def reset_positions(card_id: str) -> dict[str, Any]:
    knowledge_store.reset_positions(get_db(), card_id)
    return get_graph()


@router.post("/sample")
def add_sample() -> dict[str, int]:
    return {
        "created": knowledge_store.add_missing_cards(get_db(), SAMPLE_CARDS, origin="sample")
    }


@router.delete("/sample")
def remove_sample() -> dict[str, int]:
    return {"deleted": knowledge_store.delete_cards_by_origin(get_db(), "sample")}
