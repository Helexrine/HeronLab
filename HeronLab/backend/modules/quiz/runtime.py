"""Memory Quiz runtime: items, answer checking, attempts, and joining review."""
from __future__ import annotations

import json
import uuid
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend.core import review
from backend.core.db import get_db, utc_now

from .plugins import (
    get_question_type_plugin,
    list_question_type_plugins,
)
from .name_match import AMBIGUOUS, RIGHT, Reaction, judge, parse
from .plugins.text_recall import TextRecallPlugin
from .repository import get_deck
from .review_items import REVIEW_ID
from .schema import (
    is_flash_only,
    QuizError,
    QuizNotFoundError,
    QuizValidationError,
    extract_deck_dimensions,
)

if TYPE_CHECKING:
    from backend.core.db import HeronDB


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


def _row_to_item(row: Any) -> dict[str, Any]:
    d = dict(row)
    d["aliases"] = _loads_list(d.pop("aliases_json", "[]"))
    d["payload"] = _loads_dict(d.pop("payload_json", "{}"))
    d["has_card"] = bool(str(d.get("card_id") or "").strip())
    return d


# ---------------------------------------------------------------------------
# Deck stats & item queries
# ---------------------------------------------------------------------------


def get_deck_stats_map(
    db: "HeronDB", deck_ids: list[str]
) -> dict[str, dict[str, Any]]:
    """Return aggregated item/review/attempt counts keyed by ``deck_id``."""
    result: dict[str, dict[str, Any]] = {
        did: {
            "item_count": 0,
            "has_visual": False,
            "review_count": 0,
            "paused_count": 0,
            "attempt_count": 0,
            "last_attempt_at": "",
        }
        for did in deck_ids
    }
    if not deck_ids:
        return result

    placeholders = ", ".join("?" for _ in deck_ids)
    with db.connect() as conn:
        deck_of: dict[str, str] = {}
        for row in conn.execute(
            f"SELECT id, deck_id FROM quiz_items WHERE deck_id IN ({placeholders})",
            tuple(deck_ids),
        ).fetchall():
            did = str(row["deck_id"])
            if did in result:
                result[did]["item_count"] += 1
                deck_of[str(row["id"])] = did

        # Decks with a picture or structure on any item are shown as picture quizzes.
        for row in conn.execute(
            f"""
            SELECT DISTINCT deck_id FROM quiz_items
            WHERE deck_id IN ({placeholders})
              AND (
                TRIM(asset_ref) != ''
                OR CASE WHEN json_valid(payload_json) THEN
                     COALESCE(json_extract(payload_json, '$.chem'), '') != ''
                     OR COALESCE(json_extract(payload_json, '$.smiles'), '') != ''
                   ELSE 0 END
              )
            """,
            tuple(deck_ids),
        ).fetchall():
            did = str(row["deck_id"])
            if did in result:
                result[did]["has_visual"] = True

        for item_id, row in review.statuses(db, REVIEW_ID, deck_of, conn=conn).items():
            key = "paused_count" if row["status"] == "paused" else "review_count"
            result[deck_of[item_id]][key] += 1

        for row in conn.execute(
            f"""
            SELECT deck_id, COUNT(*) AS cnt, MAX(created_at) AS last_at
            FROM quiz_attempts
            WHERE deck_id IN ({placeholders})
            GROUP BY deck_id
            """,
            tuple(deck_ids),
        ).fetchall():
            did = str(row["deck_id"])
            if did in result:
                result[did]["attempt_count"] = int(row["cnt"])
                result[did]["last_attempt_at"] = str(row["last_at"] or "")

    return result


def list_deck_items(db: "HeronDB", deck_id: str) -> list[dict[str, Any]]:
    """List all items of a deck, each with its review schedule or ``None``."""
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")

    with db.connect() as conn:
        item_rows = conn.execute(
            """
            SELECT * FROM quiz_items
            WHERE deck_id = ?
            ORDER BY section_order ASC, item_order ASC, created_at ASC
            """,
            (deck_id,),
        ).fetchall()
        schedules = review.statuses(db, REVIEW_ID, [r["id"] for r in item_rows], conn=conn)

    items: list[dict[str, Any]] = []
    for row in item_rows:
        item = _row_to_item(row)
        item["review"] = schedules.get(item["id"])
        items.append(item)
    return items


def get_item_with_deck(db: "HeronDB", item_id: str) -> dict[str, Any]:
    """One item with its deck, for showing it outside the deck's own page."""
    with db.connect() as conn:
        row = conn.execute("SELECT * FROM quiz_items WHERE id = ?", (item_id,)).fetchone()
    deck = get_deck(db, str(row["deck_id"])) if row else None
    if row is None or deck is None:
        raise QuizNotFoundError(f"Quiz item not found: {item_id}")
    item = _row_to_item(row)
    item["review"] = review.statuses(db, REVIEW_ID, [item_id]).get(item_id)
    return {
        "item": item,
        "deck": deck,
        "dimensions": get_deck_dimensions(db, deck["id"], deck_meta=deck.get("meta") or {}),
    }


def get_deck_dimensions(
    db: "HeronDB",
    deck_id: str,
    *,
    deck_meta: dict[str, Any] | None = None,
) -> list[dict[str, str]]:
    """Derive available answer dimensions for a deck without touching the filesystem."""
    meta = deck_meta
    if meta is None:
        deck = get_deck(db, deck_id)
        if deck is None:
            raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")
        meta = deck.get("meta") if isinstance(deck.get("meta"), dict) else {}

    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT payload_json FROM quiz_items
            WHERE deck_id = ?
            ORDER BY section_order ASC, item_order ASC, created_at ASC
            """,
            (deck_id,),
        ).fetchall()

    pseudo_items = [{"payload": _loads_dict(r["payload_json"])} for r in rows]
    return extract_deck_dimensions(meta, pseudo_items)


# ---------------------------------------------------------------------------
# Normal Quiz runtime (answer checking & attempts)
# ---------------------------------------------------------------------------


def _deck_reactions(
    db: "HeronDB", deck_id: str, answer: str
) -> tuple[Reaction, list[Reaction]]:
    """The reaction called ``answer`` and every other one in the deck, by all their names."""
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT answer_canonical, aliases_json FROM quiz_items WHERE deck_id = ?",
            (deck_id,),
        ).fetchall()
    names: dict[str, set[str]] = {}
    for row in rows:
        canonical = str(row["answer_canonical"])
        key = parse(canonical)[0].full
        names.setdefault(key, {canonical}).update(
            str(a) for a in json.loads(row["aliases_json"] or "[]")
        )
    target = names.pop(parse(answer)[0].full)
    return Reaction(sorted(target)), [Reaction(sorted(n)) for n in names.values()]


def check_item_answer(
    db: "HeronDB",
    deck_id: str,
    item_id: str,
    user_input: str,
    *,
    dimension_key: str | None = None,
) -> dict[str, Any]:
    """Evaluate a user's answer for a single quiz item using its QuestionTypePlugin."""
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
        schedule = review.statuses(db, REVIEW_ID, [item_id], conn=conn).get(item_id)

    item = _row_to_item(row)
    try:
        plugin = get_question_type_plugin(deck["question_type"])
    except KeyError as exc:
        raise QuizValidationError(str(exc)) from exc

    clean_dim_key = str(dimension_key or "").strip() or None
    quiz_cfg = db.get_tool_settings("quiz", {"allow_fuzzy_spelling": True})
    allow_fuzzy = bool(quiz_cfg.get("allow_fuzzy_spelling", True))
    if isinstance(plugin, TextRecallPlugin):
        check = plugin.check_answer(
            user_input,
            answer_canonical=item["answer_canonical"],
            aliases=item["aliases"],
            payload=item["payload"],
            dimension_key=clean_dim_key,
            allow_fuzzy=allow_fuzzy,
        )
        if not clean_dim_key and deck["meta"].get("name_answers") is True:
            target, others = _deck_reactions(db, deck_id, item["answer_canonical"])
            verdict = judge(user_input, target, others, typo=allow_fuzzy)
            check = check.model_copy(
                update={
                    "correct": verdict == RIGHT,
                    "match_type": {RIGHT: "alias", AMBIGUOUS: "ambiguous"}.get(verdict, "none"),
                    "feedback": "",
                }
            )
    else:
        check = plugin.check_answer(
            user_input,
            answer_canonical=item["answer_canonical"],
            aliases=item["aliases"],
            payload=item["payload"],
        )

    effective_aliases = item["aliases"]
    if clean_dim_key:
        dims = item["payload"].get("answer_dimensions")
        if isinstance(dims, dict) and isinstance(dims.get(clean_dim_key), dict):
            dim_spec = dims[clean_dim_key]
            if str(dim_spec.get("answer") or "").strip():
                raw_dim_aliases = dim_spec.get("aliases")
                effective_aliases = (
                    [str(a) for a in raw_dim_aliases]
                    if isinstance(raw_dim_aliases, list)
                    else []
                )

    return {
        **check.model_dump(),
        "item_id": item["id"],
        "deck_id": deck_id,
        "dimension_key": clean_dim_key,
        "aliases": effective_aliases,
        "card_id": item["card_id"],
        "has_card": item["has_card"],
        "explanation": str(item["payload"].get("explanation") or ""),
        "review": schedule,
    }


def record_quiz_attempt(
    db: "HeronDB",
    deck_id: str,
    *,
    mode: str = "quiz",
    score: float,
    total: int,
    duration_sec: float = 0.0,
    detail: dict[str, Any] | None = None,
) -> dict[str, Any]:
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")
    if total < 0:
        raise QuizValidationError("total must be >= 0")

    attempt_id = f"att-{uuid.uuid4().hex[:10]}"
    now = utc_now()
    detail_dict = dict(detail) if isinstance(detail, dict) else {}
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO quiz_attempts (id, deck_id, mode, score, total, duration_sec, detail_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                attempt_id,
                deck_id,
                (mode or "quiz").strip() or "quiz",
                float(score),
                int(total),
                max(0.0, float(duration_sec)),
                json.dumps(detail_dict, ensure_ascii=False),
                now,
            ),
        )
    return {
        "id": attempt_id,
        "deck_id": deck_id,
        "mode": (mode or "quiz").strip() or "quiz",
        "score": float(score),
        "total": int(total),
        "duration_sec": max(0.0, float(duration_sec)),
        "detail": detail_dict,
        "created_at": now,
    }


def list_quiz_attempts(
    db: "HeronDB", deck_id: str, *, limit: int = 20
) -> list[dict[str, Any]]:
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")
    safe_limit = max(1, min(int(limit or 20), 200))
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM quiz_attempts
            WHERE deck_id = ?
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?
            """,
            (deck_id, safe_limit),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        d = dict(row)
        d["detail"] = _loads_dict(d.pop("detail_json", "{}"))
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# Review membership
# ---------------------------------------------------------------------------


def change_review(
    db: "HeronDB",
    action: Literal["add", "pause", "resume"],
    *,
    deck_ids: list[str] | None = None,
    item_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Join, pause or resume whole decks and single items.

    ``changed`` lists the items whose state differs afterwards, so that the page
    can offer to take exactly those back.
    """
    wanted = [str(i).strip() for i in item_ids or [] if str(i).strip()]
    decks = [str(d).strip() for d in deck_ids or [] if str(d).strip()]
    if not wanted and not decks:
        raise QuizValidationError("deck_ids or item_ids is required")
    for deck_id in decks:
        if get_deck(db, deck_id) is None:
            raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")

    with db.connect() as conn:
        missing = [
            i for i in wanted
            if conn.execute("SELECT 1 FROM quiz_items WHERE id = ?", (i,)).fetchone() is None
        ]
        if missing:
            raise QuizNotFoundError(f"Quiz items not found: {', '.join(missing[:5])}")
        for deck_id in decks:
            wanted += [
                str(r["id"])
                for r in conn.execute(
                    "SELECT id FROM quiz_items WHERE deck_id = ?"
                    " ORDER BY section_order ASC, item_order ASC, created_at ASC",
                    (deck_id,),
                )
            ]
        wanted = list(dict.fromkeys(wanted))
        if action == "add":
            # A review shows the chapter beside the prompt, which would give a flash card away.
            hidden = {
                str(r["id"])
                for r in conn.execute("SELECT id, meta_json FROM quiz_decks")
                if is_flash_only(json.loads(r["meta_json"] or "{}"))
            }
            if hidden:
                skip = {
                    str(r["id"])
                    for r in conn.execute(
                        f"SELECT id FROM quiz_items WHERE deck_id IN ({', '.join('?' for _ in hidden)})",
                        tuple(hidden),
                    )
                }
                wanted = [i for i in wanted if i not in skip]
        before = review.statuses(db, REVIEW_ID, wanted, conn=conn)
        if action == "add":
            counts = review.add(db, REVIEW_ID, wanted, conn=conn)
            changed = [i for i in wanted if (before.get(i) or {}).get("status") != "active"]
        else:
            switch = review.pause if action == "pause" else review.resume
            changed = switch(db, REVIEW_ID, wanted, conn=conn)
            counts = {}
    return {"action": action, "changed": changed, **counts}


# ---------------------------------------------------------------------------
# FastAPI sub-router
# ---------------------------------------------------------------------------


def _raise_http(exc: QuizError) -> None:
    detail = {"code": exc.code, "message": str(exc), **exc.details}
    if isinstance(exc, QuizNotFoundError):
        raise HTTPException(status_code=404, detail=detail) from exc
    if isinstance(exc, QuizValidationError):
        raise HTTPException(status_code=422, detail=detail) from exc
    raise HTTPException(status_code=400, detail=detail) from exc


class CheckAnswerRequest(BaseModel):
    item_id: str
    user_input: str
    dimension_key: str | None = None


class CreateAttemptRequest(BaseModel):
    mode: str = "quiz"
    score: float
    total: int
    duration_sec: float = 0.0
    detail: dict[str, Any] = Field(default_factory=dict)


class ReviewChangeRequest(BaseModel):
    action: Literal["add", "pause", "resume"]
    deck_ids: list[str] = Field(default_factory=list)
    item_ids: list[str] = Field(default_factory=list)


runtime_router = APIRouter(tags=["quiz-runtime"])


@runtime_router.get("/plugins")
def api_list_plugins() -> dict[str, Any]:
    return {"plugins": list_question_type_plugins()}


@runtime_router.get("/decks/{deck_id}/items")
def api_list_deck_items(deck_id: str) -> dict[str, Any]:
    try:
        db = get_db()
        deck = get_deck(db, deck_id)
        if deck is None:
            raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")
        items = list_deck_items(db, deck_id)
        dimensions = extract_deck_dimensions(deck.get("meta"), items)
        return {"deck_id": deck_id, "items": items, "dimensions": dimensions}
    except QuizError as exc:
        _raise_http(exc)


@runtime_router.post("/decks/{deck_id}/check-answer")
def api_check_answer(deck_id: str, body: CheckAnswerRequest) -> dict[str, Any]:
    try:
        return check_item_answer(
            get_db(),
            deck_id,
            body.item_id,
            body.user_input,
            dimension_key=body.dimension_key,
        )
    except QuizError as exc:
        _raise_http(exc)


@runtime_router.post("/decks/{deck_id}/attempts")
def api_create_attempt(deck_id: str, body: CreateAttemptRequest) -> dict[str, Any]:
    try:
        return record_quiz_attempt(
            get_db(),
            deck_id,
            mode=body.mode,
            score=body.score,
            total=body.total,
            duration_sec=body.duration_sec,
            detail=body.detail,
        )
    except QuizError as exc:
        _raise_http(exc)


@runtime_router.get("/decks/{deck_id}/attempts")
def api_list_attempts(
    deck_id: str, limit: int = Query(default=20, ge=1, le=200)
) -> dict[str, Any]:
    try:
        return {"attempts": list_quiz_attempts(get_db(), deck_id, limit=limit)}
    except QuizError as exc:
        _raise_http(exc)


@runtime_router.get("/items/{item_id}")
def api_get_item(item_id: str) -> dict[str, Any]:
    try:
        return get_item_with_deck(get_db(), item_id)
    except QuizError as exc:
        _raise_http(exc)


@runtime_router.post("/review")
def api_change_review(body: ReviewChangeRequest) -> dict[str, Any]:
    try:
        return change_review(
            get_db(), body.action, deck_ids=body.deck_ids, item_ids=body.item_ids
        )
    except QuizError as exc:
        _raise_http(exc)
