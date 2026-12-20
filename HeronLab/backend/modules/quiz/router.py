"""FastAPI router for Memory Quiz module (M3-1~M3-5 consumer core + importers)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend.core.db import get_db

from . import plugins as _plugins  # noqa: F401 - register built-in QuestionTypePlugins
from .cards import cards_router
from .deck_editor import deck_editor_router
from .drafts import drafts_router, ingest_router
from .importers.jetpunk import jetpunk_router
from .importers.json_package import export_deck_as_payload
from .importers.wordbook_ocr import wordbook_router
from .repository import (
    archive_deck,
    count_deck_items,
    create_deck,
    get_deck,
    list_decks,
)
from .runtime import get_deck_stats_map, runtime_router
from .schema import QuizNotFoundError
from .storage import resolve_deck_dir

router = APIRouter(prefix="/api/modules/quiz", tags=["quiz"])
router.include_router(cards_router)
router.include_router(drafts_router)
router.include_router(ingest_router)
router.include_router(runtime_router)
router.include_router(deck_editor_router)
router.include_router(jetpunk_router)
router.include_router(wordbook_router)


class CreateDeckPayload(BaseModel):
    title: str
    description: str = ""
    question_type: str = "text_recall"
    source_type: str = "manual"
    source_ref: str = ""
    tags: list[str] = Field(default_factory=list)
    slug: str | None = None


@router.get("/decks")
def api_list_decks() -> list[dict[str, Any]]:
    db = get_db()
    decks = list_decks(db)
    stats_map = get_deck_stats_map(db, [d["id"] for d in decks])
    for deck in decks:
        stats = stats_map.get(deck["id"], {})
        deck["item_count"] = stats.get("item_count", 0)
        deck["enrolled_count"] = stats.get("enrolled_count", 0)
        deck["active_review_count"] = stats.get("active_review_count", 0)
        deck["due_count"] = stats.get("due_count", 0)
        deck["retired_count"] = stats.get("retired_count", 0)
        deck["attempt_count"] = stats.get("attempt_count", 0)
        deck["last_attempt_at"] = stats.get("last_attempt_at", "")
    return decks


@router.post("/decks")
def api_create_deck(payload: CreateDeckPayload) -> dict[str, Any]:
    db = get_db()
    try:
        deck = create_deck(
            db,
            title=payload.title,
            description=payload.description,
            question_type=payload.question_type,
            source_type=payload.source_type,
            source_ref=payload.source_ref,
            tags=payload.tags,
            slug=payload.slug,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    deck["item_count"] = 0
    deck["enrolled_count"] = 0
    deck["active_review_count"] = 0
    deck["due_count"] = 0
    deck["retired_count"] = 0
    deck["attempt_count"] = 0
    deck["last_attempt_at"] = ""
    return deck


@router.get("/decks/{deck_id}")
def api_get_deck(deck_id: str) -> dict[str, Any]:
    db = get_db()
    deck = get_deck(db, deck_id)
    if deck is None:
        raise HTTPException(status_code=404, detail="Quiz deck not found")
    # Read-only probe: never creates directories on disk.
    deck_dir = resolve_deck_dir(db, deck_id, create=False)
    stats = get_deck_stats_map(db, [deck_id]).get(deck_id, {})
    deck["workspace_exists"] = deck_dir is not None
    deck["item_count"] = stats.get("item_count", count_deck_items(db, deck_id))
    deck["enrolled_count"] = stats.get("enrolled_count", 0)
    deck["active_review_count"] = stats.get("active_review_count", 0)
    deck["due_count"] = stats.get("due_count", 0)
    deck["retired_count"] = stats.get("retired_count", 0)
    deck["attempt_count"] = stats.get("attempt_count", 0)
    deck["last_attempt_at"] = stats.get("last_attempt_at", "")
    return deck


@router.get("/decks/{deck_id}/export")
def api_export_deck(
    deck_id: str, include_cards: bool = Query(default=True)
) -> dict[str, Any]:
    db = get_db()
    try:
        return export_deck_as_payload(db, deck_id, include_cards=include_cards)
    except QuizNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/decks/{deck_id}")
def api_delete_deck(deck_id: str) -> dict[str, Any]:
    db = get_db()
    try:
        return archive_deck(db, deck_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500, detail=f"Failed to archive quiz deck: {exc}"
        ) from exc
