"""FastAPI router for Memory Quiz module (M3-1~M3-5 consumer core + importers)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from backend.core.db import get_db

from . import plugins as _plugins  # noqa: F401 - register built-in QuestionTypePlugins
from .cards import cards_router
from .deck_editor import deck_editor_router
from .drafts import drafts_router, ingest_router
from .importers.jetpunk import jetpunk_router
from .importers.json_package import export_deck_as_payload
from .importers.wordbook_ocr import wordbook_router
from .repository import (
    DuplicateDeckTitleError,
    archive_deck,
    batch_archive_decks,
    count_deck_items,
    create_deck,
    get_deck,
    list_decks,
    move_decks_to_folder,
    update_deck,
)
from .runtime import get_deck_dimensions, get_deck_stats_map, runtime_router
from .schema import QuizNotFoundError
from .storage import resolve_deck_dir

VALID_VISUAL_PLAY_MODES = (
    "sequential_card",
    "visual_grid_match",
    "visual_grid_recall",
)

# A deck may also default to filling in the whole list, which is for text only.
VALID_DECK_PLAY_MODES = (*VALID_VISUAL_PLAY_MODES, "list_fill")

VALID_ANKI_VIEWS = ("card", "list")

DEFAULT_QUIZ_SETTINGS: dict[str, Any] = {
    "default_shuffle": True,
    "auto_advance_on_locate_correct": True,
    "default_visual_play_mode": "sequential_card",
    "sequential_max_retries": 3,
    "allow_fuzzy_spelling": True,
    "anki_reminder_enabled": True,
    "anki_default_view": "card",
}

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
    meta: dict[str, Any] = Field(default_factory=dict)
    slug: str | None = None
    folder_id: str = ""


class UpdateDeckPayload(BaseModel):
    title: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    meta: dict[str, Any] | None = None


class MoveDecksPayload(BaseModel):
    deck_ids: list[str] = Field(default_factory=list)
    folder_id: str = ""


class BatchArchiveDecksPayload(BaseModel):
    deck_ids: list[str] = Field(default_factory=list)


class QuizSettingsUpdate(BaseModel):
    default_shuffle: bool | None = None
    auto_advance_on_locate_correct: bool | None = None
    default_visual_play_mode: str | None = None
    sequential_max_retries: int | None = None
    allow_fuzzy_spelling: bool | None = None
    anki_reminder_enabled: bool | None = None
    anki_default_view: str | None = None

    @field_validator(
        "default_shuffle",
        "auto_advance_on_locate_correct",
        "allow_fuzzy_spelling",
        "anki_reminder_enabled",
        mode="before",
    )
    @classmethod
    def _validate_strict_bool(cls, value: Any) -> Any:
        if value is not None and not isinstance(value, bool):
            raise ValueError("Quiz setting value must be a boolean")
        return value

    @field_validator("default_visual_play_mode", mode="before")
    @classmethod
    def _validate_play_mode(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str) or value not in VALID_VISUAL_PLAY_MODES:
            raise ValueError(
                f"default_visual_play_mode must be one of {VALID_VISUAL_PLAY_MODES}"
            )
        return value

    @field_validator("anki_default_view", mode="before")
    @classmethod
    def _validate_anki_view(cls, value: Any) -> Any:
        if value is None:
            return None
        if not isinstance(value, str) or value not in VALID_ANKI_VIEWS:
            raise ValueError(f"anki_default_view must be one of {VALID_ANKI_VIEWS}")
        return value

    @field_validator("sequential_max_retries", mode="before")
    @classmethod
    def _validate_max_retries(cls, value: Any) -> Any:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError("sequential_max_retries must be an integer between 0 and 20")
        if value < 0 or value > 20:
            raise ValueError("sequential_max_retries must be between 0 and 20")
        return value


def _load_quiz_settings() -> dict[str, Any]:
    db = get_db()
    raw = db.get_tool_settings("quiz", DEFAULT_QUIZ_SETTINGS)
    raw_mode = raw.get("default_visual_play_mode", "sequential_card")
    play_mode = (
        raw_mode if isinstance(raw_mode, str) and raw_mode in VALID_VISUAL_PLAY_MODES else "sequential_card"
    )
    raw_anki_view = raw.get("anki_default_view", "card")
    anki_view = (
        raw_anki_view if isinstance(raw_anki_view, str) and raw_anki_view in VALID_ANKI_VIEWS else "card"
    )
    raw_retries = raw.get("sequential_max_retries", 3)
    try:
        retries = max(0, min(20, int(raw_retries)))
    except Exception:
        retries = 3
    return {
        "default_shuffle": bool(raw.get("default_shuffle", True)),
        "auto_advance_on_locate_correct": bool(
            raw.get("auto_advance_on_locate_correct", True)
        ),
        "default_visual_play_mode": play_mode,
        "sequential_max_retries": retries,
        "allow_fuzzy_spelling": bool(raw.get("allow_fuzzy_spelling", True)),
        "anki_reminder_enabled": bool(raw.get("anki_reminder_enabled", True)),
        "anki_default_view": anki_view,
    }


@router.get("/settings")
def api_get_quiz_settings() -> dict[str, Any]:
    return _load_quiz_settings()


@router.put("/settings")
def api_update_quiz_settings(payload: QuizSettingsUpdate) -> dict[str, Any]:
    db = get_db()
    current = _load_quiz_settings()
    for key in (
        "default_shuffle",
        "auto_advance_on_locate_correct",
        "allow_fuzzy_spelling",
        "anki_reminder_enabled",
    ):
        if key in payload.model_fields_set:
            val = getattr(payload, key)
            if val is not None:
                current[key] = bool(val)
    if "default_visual_play_mode" in payload.model_fields_set:
        if payload.default_visual_play_mode is not None:
            current["default_visual_play_mode"] = payload.default_visual_play_mode
    if "anki_default_view" in payload.model_fields_set:
        if payload.anki_default_view is not None:
            current["anki_default_view"] = payload.anki_default_view
    if "sequential_max_retries" in payload.model_fields_set:
        if payload.sequential_max_retries is not None:
            current["sequential_max_retries"] = int(payload.sequential_max_retries)
    db.save_tool_settings("quiz", current)
    return _load_quiz_settings()


@router.get("/decks")
def api_list_decks() -> list[dict[str, Any]]:
    db = get_db()
    decks = list_decks(db)
    stats_map = get_deck_stats_map(db, [d["id"] for d in decks])
    for deck in decks:
        stats = stats_map.get(deck["id"], {})
        deck["item_count"] = stats.get("item_count", 0)
        deck["has_visual"] = stats.get("has_visual", False)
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
            meta=payload.meta,
            slug=payload.slug,
            folder_id=payload.folder_id,
        )
    except DuplicateDeckTitleError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    deck["item_count"] = 0
    deck["has_visual"] = False
    deck["enrolled_count"] = 0
    deck["active_review_count"] = 0
    deck["due_count"] = 0
    deck["retired_count"] = 0
    deck["attempt_count"] = 0
    deck["last_attempt_at"] = ""
    return deck


@router.post("/decks/move")
def api_move_decks(payload: MoveDecksPayload) -> dict[str, Any]:
    db = get_db()
    try:
        return move_decks_to_folder(db, payload.deck_ids, payload.folder_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/decks/batch-archive")
def api_batch_archive_decks(payload: BatchArchiveDecksPayload) -> dict[str, Any]:
    db = get_db()
    return batch_archive_decks(db, payload.deck_ids)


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
    deck["has_visual"] = stats.get("has_visual", False)
    deck["enrolled_count"] = stats.get("enrolled_count", 0)
    deck["active_review_count"] = stats.get("active_review_count", 0)
    deck["due_count"] = stats.get("due_count", 0)
    deck["retired_count"] = stats.get("retired_count", 0)
    deck["attempt_count"] = stats.get("attempt_count", 0)
    deck["last_attempt_at"] = stats.get("last_attempt_at", "")
    deck["dimensions"] = get_deck_dimensions(db, deck_id, deck_meta=deck.get("meta"))
    return deck


@router.patch("/decks/{deck_id}")
def api_update_deck(deck_id: str, payload: UpdateDeckPayload) -> dict[str, Any]:
    db = get_db()
    if payload.meta and "default_play_mode" in payload.meta:
        pm = payload.meta.get("default_play_mode")
        if pm is not None and pm != "" and pm not in VALID_DECK_PLAY_MODES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid default_play_mode: {pm}",
            )
    try:
        deck = update_deck(
            db,
            deck_id,
            title=payload.title,
            description=payload.description,
            tags=payload.tags,
            meta=payload.meta,
        )
    except DuplicateDeckTitleError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    stats = get_deck_stats_map(db, [deck_id]).get(deck_id, {})
    deck["item_count"] = stats.get("item_count", count_deck_items(db, deck_id))
    deck["has_visual"] = stats.get("has_visual", False)
    deck["enrolled_count"] = stats.get("enrolled_count", 0)
    deck["active_review_count"] = stats.get("active_review_count", 0)
    deck["due_count"] = stats.get("due_count", 0)
    deck["retired_count"] = stats.get("retired_count", 0)
    deck["attempt_count"] = stats.get("attempt_count", 0)
    deck["last_attempt_at"] = stats.get("last_attempt_at", "")
    deck["dimensions"] = get_deck_dimensions(db, deck_id, deck_meta=deck.get("meta"))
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


class ReadLocalJsonRequest(BaseModel):
    path: str = Field(..., min_length=1)


_MAX_LOCAL_JSON_BYTES = 10 * 1024 * 1024


@router.post("/importers/json/read-local")
def api_read_local_json(body: ReadLocalJsonRequest) -> dict[str, Any]:
    raw_path = body.path.strip()
    if not raw_path or "\x00" in raw_path:
        raise HTTPException(status_code=400, detail="Invalid local file path")
    target = Path(raw_path)
    if target.suffix.lower() != ".json":
        raise HTTPException(status_code=400, detail="Only .json files are supported")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail=f"Local JSON file not found: {raw_path}")
    try:
        size = target.stat().st_size
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"Failed to inspect file: {exc}") from exc
    if size > _MAX_LOCAL_JSON_BYTES:
        raise HTTPException(status_code=413, detail="JSON file exceeds 10 MiB limit")
    try:
        content = target.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail=f"Failed to read UTF-8 JSON file: {exc}") from exc
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid JSON syntax: {exc}") from exc
    if not isinstance(parsed, dict):
        raise HTTPException(status_code=400, detail="JSON root must be an object")
    return {
        "path": str(target.resolve()),
        "content": content,
        "payload": parsed,
    }
