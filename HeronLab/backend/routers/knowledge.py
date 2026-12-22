"""Knowledge graph API: cards, their branches and Markdown bodies."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.core import knowledge_store
from backend.core.db import get_db
from backend.core.knowledge_sample import SAMPLE_CARDS

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


class CardBody(BaseModel):
    body: str


@router.get("/graph")
def get_graph() -> dict[str, Any]:
    return knowledge_store.get_graph(get_db())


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


@router.post("/sample")
def add_sample() -> dict[str, int]:
    return {
        "created": knowledge_store.add_missing_cards(get_db(), SAMPLE_CARDS, origin="sample")
    }


@router.delete("/sample")
def remove_sample() -> dict[str, int]:
    return {"deleted": knowledge_store.delete_cards_by_origin(get_db(), "sample")}
