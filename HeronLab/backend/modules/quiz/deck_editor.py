"""Local deck item editor, free-type matcher, and read-only asset server for Memory Quiz.

Strictly consumer-side: never imports from ``backend.modules.quiz.importers``.
Read-only asset routes obey DATA_SCHEMA.md invariant 2 (never create directories).
"""
from __future__ import annotations

import json
import mimetypes
import uuid
from collections import OrderedDict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError

from backend.core import review
from backend.core.db import get_db, utc_now

from .plugins import get_question_type_plugin
from .plugins.svg_map_click import (
    SvgMapClickPlugin,
    extract_item_region_ids,
    match_free_type_input,
)
from .plugins.text_recall import TextRecallPlugin
from .repository import get_deck
from .runtime import list_deck_items
from .review_items import REVIEW_ID
from .schema import (
    QuizError,
    QuizItemInput,
    QuizNotFoundError,
    QuizValidationError,
    ValidationIssue,
    format_asset_ref,
    validate_item_payload_for_type,
    validate_relative_asset_ref,
)
from .storage import quiz_shared_assets_root, resolve_deck_dir

if TYPE_CHECKING:
    from backend.core.db import HeronDB

_SAFE_MEDIA_TYPES: dict[str, str] = {
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".md": "text/markdown; charset=utf-8",
    ".markdown": "text/markdown; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".json": "application/json",
}


def _loads_list(raw: str | None) -> list[Any]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def _loads_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _row_to_item(row: Any, schedule: dict[str, Any] | None = None) -> dict[str, Any]:
    d = dict(row)
    d["aliases"] = _loads_list(d.pop("aliases_json", "[]"))
    d["payload"] = _loads_dict(d.pop("payload_json", "{}"))
    d["has_card"] = bool(str(d.get("card_id") or "").strip())
    d["review"] = schedule
    return d


def _validate_item_for_deck(
    question_type: str, item_data: dict[str, Any]
) -> QuizItemInput:
    try:
        item_input = QuizItemInput(**item_data)
    except ValidationError as exc:
        issues = [
            ValidationIssue(
                level="error",
                path=".".join(str(p) for p in err.get("loc", ())),
                code="SCHEMA_ERROR",
                message=str(err.get("msg") or "Invalid item field"),
            )
            for err in exc.errors()
        ]
        raise QuizValidationError("Invalid quiz item fields", issues=issues) from exc

    issues = validate_item_payload_for_type(question_type, item_input, 0)
    errors = [i for i in issues if i.level == "error"]
    if errors:
        raise QuizValidationError(errors[0].message, issues=issues)
    return item_input


def _guess_media_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in _SAFE_MEDIA_TYPES:
        return _SAFE_MEDIA_TYPES[ext]
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


def _resolve_safe_asset_file(
    base_dir: Path,
    asset_path: str,
    *,
    allowed_scope: str,
) -> Path:
    raw = str(asset_path or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Asset path must not be empty")

    # Guard explicitly against explicit cross-scope prefixes on the wrong route.
    if allowed_scope == "deck" and (
        raw.startswith("shared:") or raw.startswith("shared/")
    ):
        raise HTTPException(
            status_code=400,
            detail="Shared assets must be accessed via /shared-assets/",
        )
    if allowed_scope == "shared" and (
        raw.startswith("deck:") or raw.startswith("assets/")
    ):
        raise HTTPException(
            status_code=400,
            detail="Deck assets must be accessed via /decks/{deck_id}/assets/",
        )

    try:
        scope, rel = validate_relative_asset_ref(raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if allowed_scope == "deck" and scope != "deck":
        raise HTTPException(status_code=400, detail="Invalid asset scope for deck route")

    if not base_dir.is_dir():
        raise HTTPException(status_code=404, detail="Asset directory not found")

    base_resolved = base_dir.resolve()
    target = (base_resolved / rel).resolve()
    if not target.is_relative_to(base_resolved):
        raise HTTPException(status_code=400, detail="Asset path traversal rejected")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="Asset not found")
    return target


# ---------------------------------------------------------------------------
# Service functions
# ---------------------------------------------------------------------------


def create_deck_item(
    db: "HeronDB",
    deck_id: str,
    *,
    prompt: str,
    answer_canonical: str,
    aliases: list[str] | None = None,
    payload: dict[str, Any] | None = None,
    section_title: str = "",
    section_order: int = 0,
    item_order: int | None = None,
    asset_ref: str = "",
    card_id: str = "",
    item_id: str | None = None,
) -> dict[str, Any]:
    """Create a new quiz item locally inside an existing deck."""
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")

    with db.connect() as conn:
        if item_order is None:
            row = conn.execute(
                "SELECT COALESCE(MAX(item_order), -1) AS max_ord FROM quiz_items WHERE deck_id = ?",
                (deck_id,),
            ).fetchone()
            resolved_order = int(row["max_ord"]) + 1 if row else 0
        else:
            resolved_order = int(item_order)

    candidate = {
        "id": (item_id or "").strip() or None,
        "section_title": section_title,
        "section_order": section_order,
        "item_order": resolved_order,
        "prompt": prompt,
        "answer_canonical": answer_canonical,
        "aliases": list(aliases or []),
        "payload": dict(payload) if isinstance(payload, dict) else {},
        "asset_ref": asset_ref,
        "card_id": card_id,
    }
    validated = _validate_item_for_deck(deck["question_type"], candidate)

    final_id = validated.id or f"item-{uuid.uuid4().hex[:10]}"
    now = utc_now()
    clean_aliases = [str(a).strip() for a in validated.aliases if str(a).strip()]

    with db.connect() as conn:
        existing = conn.execute(
            "SELECT id FROM quiz_items WHERE id = ?", (final_id,)
        ).fetchone()
        if existing is not None:
            raise QuizValidationError(f"Quiz item id already exists: {final_id}")

        conn.execute(
            """
            INSERT INTO quiz_items (
                id, deck_id, section_title, section_order, item_order,
                prompt, answer_canonical, aliases_json, payload_json,
                asset_ref, card_id, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                final_id,
                deck_id,
                validated.section_title,
                int(validated.section_order),
                int(validated.item_order),
                validated.prompt,
                validated.answer_canonical,
                json.dumps(clean_aliases, ensure_ascii=False),
                json.dumps(validated.payload, ensure_ascii=False),
                validated.asset_ref,
                validated.card_id,
                now,
                now,
            ),
        )
        conn.execute(
            "UPDATE quiz_decks SET updated_at = ? WHERE id = ?", (now, deck_id)
        )
        row = conn.execute(
            "SELECT * FROM quiz_items WHERE id = ? AND deck_id = ?",
            (final_id, deck_id),
        ).fetchone()

    return _row_to_item(row, None)


def update_deck_item(
    db: "HeronDB",
    deck_id: str,
    item_id: str,
    updates: dict[str, Any],
) -> dict[str, Any]:
    """Edit fields on an existing quiz item locally after plugin payload validation."""
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")

    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM quiz_items WHERE id = ? AND deck_id = ?",
            (item_id, deck_id),
        ).fetchone()
        if row is None:
            raise QuizNotFoundError(f"Quiz item not found: {item_id}")
        current = _row_to_item(row, None)

    merged = {
        "id": item_id,
        "section_title": updates.get("section_title", current["section_title"]),
        "section_order": updates.get("section_order", current["section_order"]),
        "item_order": updates.get("item_order", current["item_order"]),
        "prompt": updates.get("prompt", current["prompt"]),
        "answer_canonical": updates.get("answer_canonical", current["answer_canonical"]),
        "aliases": updates.get("aliases", current["aliases"]),
        "payload": updates.get("payload", current["payload"]),
        "asset_ref": updates.get("asset_ref", current["asset_ref"]),
        "card_id": updates.get("card_id", current["card_id"]),
    }

    # Normalize explicit None values for optional fields to safe defaults
    if merged["section_title"] is None:
        merged["section_title"] = ""
    if merged["aliases"] is None:
        merged["aliases"] = []
    if merged["payload"] is None:
        merged["payload"] = {}
    if merged["asset_ref"] is None:
        merged["asset_ref"] = ""
    if merged["card_id"] is None:
        merged["card_id"] = ""

    validated = _validate_item_for_deck(deck["question_type"], merged)
    now = utc_now()
    clean_aliases = [str(a).strip() for a in validated.aliases if str(a).strip()]

    # Ensure asset_ref stays canonical even if caller passed deck: or assets/
    final_asset_ref = validated.asset_ref
    if final_asset_ref:
        scope, rel = validate_relative_asset_ref(final_asset_ref)
        final_asset_ref = format_asset_ref(scope, rel)

    with db.connect() as conn:
        conn.execute(
            """
            UPDATE quiz_items
            SET section_title = ?,
                section_order = ?,
                item_order = ?,
                prompt = ?,
                answer_canonical = ?,
                aliases_json = ?,
                payload_json = ?,
                asset_ref = ?,
                card_id = ?,
                updated_at = ?
            WHERE id = ? AND deck_id = ?
            """,
            (
                validated.section_title,
                int(validated.section_order),
                int(validated.item_order),
                validated.prompt,
                validated.answer_canonical,
                json.dumps(clean_aliases, ensure_ascii=False),
                json.dumps(validated.payload, ensure_ascii=False),
                final_asset_ref,
                validated.card_id,
                now,
                item_id,
                deck_id,
            ),
        )
        conn.execute(
            "UPDATE quiz_decks SET updated_at = ? WHERE id = ?", (now, deck_id)
        )
        updated_row = conn.execute(
            "SELECT * FROM quiz_items WHERE id = ? AND deck_id = ?",
            (item_id, deck_id),
        ).fetchone()
        schedule = review.statuses(db, REVIEW_ID, [item_id], conn=conn).get(item_id)

    return _row_to_item(updated_row, schedule)


# Just-deleted rows, kept in memory so that the delete can be undone.
_DELETED_ITEMS: "OrderedDict[str, dict[str, Any]]" = OrderedDict()
_DELETED_ITEMS_LIMIT = 500


def delete_deck_item(
    db: "HeronDB", deck_id: str, item_id: str
) -> dict[str, Any]:
    """Delete a quiz item and its review schedule.

    The returned ``undo_token`` brings both back through ``restore_deck_item``
    for as long as the app keeps running.
    """
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")

    now = utc_now()
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM quiz_items WHERE id = ? AND deck_id = ?",
            (item_id, deck_id),
        ).fetchone()
        if row is None:
            raise QuizNotFoundError(f"Quiz item not found: {item_id}")
        schedule = review.snapshot(db, REVIEW_ID, [item_id], conn=conn)
        review.remove(db, REVIEW_ID, [item_id], conn=conn)
        flash = conn.execute("SELECT * FROM quiz_flash_state WHERE id = ?", (item_id,)).fetchone()
        conn.execute("DELETE FROM quiz_flash_state WHERE id = ?", (item_id,))
        conn.execute(
            "DELETE FROM quiz_items WHERE id = ? AND deck_id = ?",
            (item_id, deck_id),
        )
        conn.execute(
            "UPDATE quiz_decks SET updated_at = ? WHERE id = ?", (now, deck_id)
        )

    token = uuid.uuid4().hex
    _DELETED_ITEMS[token] = {
        "deck_id": deck_id,
        "item": dict(row),
        "review": schedule,
        "flash": dict(flash) if flash is not None else None,
    }
    while len(_DELETED_ITEMS) > _DELETED_ITEMS_LIMIT:
        _DELETED_ITEMS.popitem(last=False)

    return {"deleted": True, "item_id": item_id, "deck_id": deck_id, "undo_token": token}


def restore_deck_item(db: "HeronDB", deck_id: str, undo_token: str) -> dict[str, Any]:
    """Put back a deleted item together with its review schedule."""
    saved = _DELETED_ITEMS.get(undo_token)
    if saved is None or saved["deck_id"] != deck_id or get_deck(db, deck_id) is None:
        raise QuizNotFoundError("Nothing left to undo for this item")

    item = saved["item"]
    with db.connect() as conn:
        if conn.execute(
            "SELECT 1 FROM quiz_items WHERE id = ?", (item["id"],)
        ).fetchone():
            raise QuizValidationError(f"Quiz item id already exists: {item['id']}")
        conn.execute(
            f"INSERT INTO quiz_items ({', '.join(item)}) "
            f"VALUES ({', '.join('?' for _ in item)})",
            tuple(item.values()),
        )
        review.restore(db, saved["review"], conn=conn)
        flash = saved.get("flash")
        if flash:
            conn.execute(
                f"INSERT OR REPLACE INTO quiz_flash_state ({', '.join(flash)}) "
                f"VALUES ({', '.join('?' for _ in flash)})",
                tuple(flash.values()),
            )
        conn.execute(
            "UPDATE quiz_decks SET updated_at = ? WHERE id = ?", (utc_now(), deck_id)
        )
    del _DELETED_ITEMS[undo_token]
    return {"restored": True, "item_id": item["id"], "deck_id": deck_id}


def match_deck_input(
    db: "HeronDB",
    deck_id: str,
    user_input: str,
    answered_item_ids: list[str] | None = None,
    *,
    dimension_key: str | None = None,
    exact_only: bool = False,
) -> dict[str, Any]:
    """Match free-typed input against unanswered items in a deck.

    For text decks ``matches`` lists every item the input answers, and
    ``has_longer`` says another open answer starts with the input, so the
    caller should not clear the box yet. ``exact_only`` is for matching while
    the player is still typing: no typo tolerance.
    """
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")

    items = list_deck_items(db, deck_id)
    answered_set = {str(i).strip() for i in (answered_item_ids or []) if str(i).strip()}
    qtype = str(deck["question_type"] or "")

    no_match = {
        "matched": False,
        "item_id": "",
        "answer_canonical": "",
        "region_ids": [],
        "card_id": "",
        "match_type": "none",
        "similarity": 0.0,
    }

    plugin = None
    try:
        plugin = get_question_type_plugin(qtype)
    except KeyError:
        if qtype == "svg_map_click":
            plugin = SvgMapClickPlugin()
        else:
            raise QuizValidationError(
                f"No QuestionTypePlugin registered for question_type={qtype!r}"
            )

    if isinstance(plugin, SvgMapClickPlugin):
        hit = match_free_type_input(plugin, user_input, items, answered_set)
        return hit if hit is not None else no_match

    # Generic fallback for other question types (e.g., text_recall)
    raw = str(user_input or "").strip()
    if not raw:
        return {**no_match, "matches": [], "has_longer": False}
    quiz_cfg = db.get_tool_settings("quiz", {"allow_fuzzy_spelling": True})
    allow_fuzzy = not exact_only and bool(quiz_cfg.get("allow_fuzzy_spelling", True))
    exact: list[dict[str, Any]] = []
    fuzzy: list[dict[str, Any]] = []
    has_longer = False
    for item in items:
        iid = str(item.get("id") or "")
        if iid in answered_set:
            continue
        payload = item.get("payload") if isinstance(item.get("payload"), dict) else {}
        aliases = item.get("aliases") if isinstance(item.get("aliases"), list) else []
        answers: dict[str, Any] = {
            "answer_canonical": str(item.get("answer_canonical") or ""),
            "aliases": [str(a) for a in aliases],
            "payload": payload,
        }
        if isinstance(plugin, TextRecallPlugin):
            res = plugin.check_answer(
                raw, dimension_key=dimension_key, allow_fuzzy=allow_fuzzy, **answers
            )
            canonical, accepted = plugin.accepted_answers(
                dimension_key=dimension_key, **answers
            )
        else:
            res = plugin.check_answer(raw, **answers)
            canonical, accepted = answers["answer_canonical"], answers["aliases"]
        if not res.correct:
            typed = plugin.normalize_answer(raw, payload=payload)
            has_longer = has_longer or (
                bool(typed)
                and any(
                    plugin.normalize_answer(a, payload=payload).startswith(typed)
                    for a in (canonical, *accepted)
                )
            )
            continue
        candidate = {
            "matched": True,
            "item_id": iid,
            "answer_canonical": canonical,
            "region_ids": extract_item_region_ids(payload),
            "card_id": str(item.get("card_id") or ""),
            "match_type": res.match_type,
            "similarity": res.similarity,
        }
        if res.match_type in ("exact", "alias"):
            exact.append(candidate)
        elif not exact_only:
            fuzzy.append(candidate)

    # A typo only counts when nothing matches exactly, and then for one item.
    matches = exact or sorted(fuzzy, key=lambda c: -c["similarity"])[:1]
    best = next((c for c in matches if c["match_type"] == "exact"), None)
    best = best or (matches[0] if matches else no_match)
    return {**best, "matches": matches, "has_longer": has_longer}


# ---------------------------------------------------------------------------
# FastAPI sub-router (mounted under /api/modules/quiz)
# ---------------------------------------------------------------------------


def _raise_http(exc: QuizError) -> None:
    detail = {"code": exc.code, "message": str(exc), **exc.details}
    if isinstance(exc, QuizNotFoundError):
        raise HTTPException(status_code=404, detail=detail) from exc
    if isinstance(exc, QuizValidationError):
        raise HTTPException(status_code=422, detail=detail) from exc
    raise HTTPException(status_code=400, detail=detail) from exc


class CreateItemRequest(BaseModel):
    id: str | None = None
    prompt: str
    answer_canonical: str
    aliases: list[str] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)
    section_title: str = ""
    section_order: int = 0
    item_order: int | None = None
    asset_ref: str = ""
    card_id: str = ""


class UpdateItemRequest(BaseModel):
    prompt: str | None = None
    answer_canonical: str | None = None
    aliases: list[str] | None = None
    payload: dict[str, Any] | None = None
    section_title: str | None = None
    section_order: int | None = None
    item_order: int | None = None
    asset_ref: str | None = None
    card_id: str | None = None


class MatchInputRequest(BaseModel):
    user_input: str
    answered_item_ids: list[str] = Field(default_factory=list)
    dimension_key: str | None = None
    exact_only: bool = False


class RestoreItemRequest(BaseModel):
    undo_token: str


deck_editor_router = APIRouter(tags=["quiz-deck-editor"])


@deck_editor_router.patch("/decks/{deck_id}/items/{item_id}")
def api_update_deck_item(
    deck_id: str, item_id: str, body: UpdateItemRequest
) -> dict[str, Any]:
    updates = {k: getattr(body, k) for k in body.model_fields_set}
    try:
        return update_deck_item(get_db(), deck_id, item_id, updates)
    except QuizError as exc:
        _raise_http(exc)


@deck_editor_router.post("/decks/{deck_id}/items")
def api_create_deck_item(deck_id: str, body: CreateItemRequest) -> dict[str, Any]:
    try:
        return create_deck_item(
            get_db(),
            deck_id,
            prompt=body.prompt,
            answer_canonical=body.answer_canonical,
            aliases=body.aliases,
            payload=body.payload,
            section_title=body.section_title,
            section_order=body.section_order,
            item_order=body.item_order,
            asset_ref=body.asset_ref,
            card_id=body.card_id,
            item_id=body.id,
        )
    except QuizError as exc:
        _raise_http(exc)


@deck_editor_router.delete("/decks/{deck_id}/items/{item_id}")
def api_delete_deck_item(deck_id: str, item_id: str) -> dict[str, Any]:
    try:
        return delete_deck_item(get_db(), deck_id, item_id)
    except QuizError as exc:
        _raise_http(exc)


@deck_editor_router.post("/decks/{deck_id}/items/restore")
def api_restore_deck_item(deck_id: str, body: RestoreItemRequest) -> dict[str, Any]:
    try:
        return restore_deck_item(get_db(), deck_id, body.undo_token)
    except QuizError as exc:
        _raise_http(exc)


@deck_editor_router.post("/decks/{deck_id}/match-input")
def api_match_deck_input(deck_id: str, body: MatchInputRequest) -> dict[str, Any]:
    try:
        return match_deck_input(
            get_db(),
            deck_id,
            body.user_input,
            body.answered_item_ids,
            dimension_key=body.dimension_key,
            exact_only=body.exact_only,
        )
    except QuizError as exc:
        _raise_http(exc)


@deck_editor_router.get("/decks/{deck_id}/assets/{asset_path:path}")
def api_get_deck_asset(deck_id: str, asset_path: str) -> FileResponse:
    db = get_db()
    deck_dir = resolve_deck_dir(db, deck_id, create=False)
    if deck_dir is None:
        # Still validate traversal so callers get 400 rather than leaking existence.
        _resolve_safe_asset_file(Path("__missing__"), asset_path, allowed_scope="deck")
        raise HTTPException(status_code=404, detail="Deck workspace not found")
    target = _resolve_safe_asset_file(
        deck_dir / "assets", asset_path, allowed_scope="deck"
    )
    return FileResponse(
        path=str(target),
        media_type=_guess_media_type(target),
        headers={"X-Content-Type-Options": "nosniff"},
    )


@deck_editor_router.get("/shared-assets/{asset_path:path}")
def api_get_shared_asset(asset_path: str) -> FileResponse:
    db = get_db()
    shared_root = quiz_shared_assets_root(db)
    target = _resolve_safe_asset_file(
        shared_root, asset_path, allowed_scope="shared"
    )
    return FileResponse(
        path=str(target),
        media_type=_guess_media_type(target),
        headers={"X-Content-Type-Options": "nosniff"},
    )
