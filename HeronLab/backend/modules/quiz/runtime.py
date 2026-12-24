"""Quiz & Anki (FSRS-5) runtime service and FastAPI sub-router for Memory Quiz."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend.core.db import get_db, utc_now

from .plugins import (
    get_question_type_plugin,
    list_question_type_plugins,
)
from .plugins.text_recall import TextRecallPlugin
from .repository import get_deck
from .scheduler import (
    FsrsCardState,
    format_utc_iso,
    fsrs5_next,
    parse_utc_iso,
    preview_fsrs5_ratings,
)
from .schema import (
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


def _row_to_review_card(row: Any) -> dict[str, Any]:
    return dict(row)


def _review_row_to_fsrs_state(row: dict[str, Any]) -> FsrsCardState:
    state_raw = str(row.get("state") or "new").strip()
    if state_raw not in ("new", "learning", "review", "relearning"):
        state_raw = "new"
    return FsrsCardState(
        state=state_raw,  # type: ignore[arg-type]
        stability=float(row.get("stability") or 0.0),
        difficulty=float(row.get("difficulty") or 0.0),
        reps=int(row.get("reps") or 0),
        lapses=int(row.get("lapses") or 0),
        last_review_at=str(row.get("last_review_at") or ""),
        due_at=str(row.get("due_at") or ""),
    )


def _is_due(due_at: str, now_dt: datetime) -> bool:
    due_dt = parse_utc_iso(due_at)
    if due_dt is None:
        return True
    return due_dt <= now_dt


# ---------------------------------------------------------------------------
# Deck stats & item queries
# ---------------------------------------------------------------------------


def get_deck_stats_map(
    db: "HeronDB", deck_ids: list[str], *, now: datetime | None = None
) -> dict[str, dict[str, Any]]:
    """Return aggregated item/review/attempt counts keyed by ``deck_id``."""
    now_dt = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    result: dict[str, dict[str, Any]] = {
        did: {
            "item_count": 0,
            "has_visual": False,
            "enrolled_count": 0,
            "active_review_count": 0,
            "due_count": 0,
            "retired_count": 0,
            "attempt_count": 0,
            "last_attempt_at": "",
        }
        for did in deck_ids
    }
    if not deck_ids:
        return result

    placeholders = ", ".join("?" for _ in deck_ids)
    with db.connect() as conn:
        for row in conn.execute(
            f"SELECT deck_id, COUNT(*) AS cnt FROM quiz_items WHERE deck_id IN ({placeholders}) GROUP BY deck_id",
            tuple(deck_ids),
        ).fetchall():
            did = str(row["deck_id"])
            if did in result:
                result[did]["item_count"] = int(row["cnt"])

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

        for row in conn.execute(
            f"SELECT deck_id, status, due_at FROM review_cards WHERE deck_id IN ({placeholders})",
            tuple(deck_ids),
        ).fetchall():
            did = str(row["deck_id"])
            if did not in result:
                continue
            entry = result[did]
            entry["enrolled_count"] += 1
            if str(row["status"]) == "retired":
                entry["retired_count"] += 1
            else:
                entry["active_review_count"] += 1
                if _is_due(str(row["due_at"] or ""), now_dt):
                    entry["due_count"] += 1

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
    """List all items of a deck enriched with optional review_card status."""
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
        review_rows = conn.execute(
            "SELECT * FROM review_cards WHERE deck_id = ?", (deck_id,)
        ).fetchall()

    review_by_item = {str(r["item_id"]): _row_to_review_card(r) for r in review_rows}
    items: list[dict[str, Any]] = []
    for row in item_rows:
        item = _row_to_item(row)
        item["review_card"] = review_by_item.get(item["id"])
        items.append(item)
    return items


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
        review_row = conn.execute(
            "SELECT * FROM review_cards WHERE item_id = ?", (item_id,)
        ).fetchone()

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
        "review_card": _row_to_review_card(review_row) if review_row else None,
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
# Anki / FSRS-5 review queue lifecycle
# ---------------------------------------------------------------------------


def enqueue_review_items(
    db: "HeronDB",
    deck_id: str,
    *,
    item_ids: list[str] | None = None,
    reactivate_retired: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Enroll a single item, subset of items, or the entire deck into FSRS-5 review_cards."""
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")

    now_dt = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_iso = format_utc_iso(now_dt)

    with db.connect() as conn:
        if item_ids is None:
            target_rows = conn.execute(
                "SELECT id FROM quiz_items WHERE deck_id = ? ORDER BY section_order ASC, item_order ASC",
                (deck_id,),
            ).fetchall()
            target_ids = [str(r["id"]) for r in target_rows]
        else:
            cleaned = [str(iid).strip() for iid in item_ids if str(iid).strip()]
            if not cleaned:
                raise QuizValidationError("item_ids must not be empty when provided")
            placeholders = ", ".join("?" for _ in cleaned)
            found_rows = conn.execute(
                f"SELECT id FROM quiz_items WHERE deck_id = ? AND id IN ({placeholders})",
                (deck_id, *cleaned),
            ).fetchall()
            found_set = {str(r["id"]) for r in found_rows}
            missing = [iid for iid in cleaned if iid not in found_set]
            if missing:
                raise QuizNotFoundError(
                    f"Quiz items not found in deck {deck_id}: {', '.join(missing[:5])}"
                )
            target_ids = list(dict.fromkeys(cleaned))

        if not target_ids:
            return {
                "deck_id": deck_id,
                "enrolled": 0,
                "existing": 0,
                "reactivated": 0,
                "review_cards": [],
            }

        placeholders = ", ".join("?" for _ in target_ids)
        existing_rows = conn.execute(
            f"SELECT * FROM review_cards WHERE item_id IN ({placeholders})",
            tuple(target_ids),
        ).fetchall()
        existing_map = {str(r["item_id"]): dict(r) for r in existing_rows}

        enrolled = 0
        existing_cnt = 0
        reactivated = 0

        for iid in target_ids:
            ex = existing_map.get(iid)
            if ex is None:
                rc_id = f"rc-{uuid.uuid4().hex[:10]}"
                conn.execute(
                    """
                    INSERT INTO review_cards (
                        id, item_id, deck_id, algorithm, state, status,
                        stability, difficulty, reps, lapses, last_review_at, due_at,
                        created_at, updated_at
                    )
                    VALUES (?, ?, ?, 'fsrs5', 'new', 'active', 0, 0, 0, 0, '', ?, ?, ?)
                    """,
                    (rc_id, iid, deck_id, now_iso, now_iso, now_iso),
                )
                enrolled += 1
            elif ex["status"] == "retired" and reactivate_retired:
                conn.execute(
                    "UPDATE review_cards SET status = 'active', updated_at = ? WHERE item_id = ?",
                    (now_iso, iid),
                )
                reactivated += 1
            else:
                existing_cnt += 1

        final_rows = conn.execute(
            f"SELECT * FROM review_cards WHERE item_id IN ({placeholders})",
            tuple(target_ids),
        ).fetchall()

    return {
        "deck_id": deck_id,
        "enrolled": enrolled,
        "existing": existing_cnt,
        "reactivated": reactivated,
        "review_cards": [_row_to_review_card(r) for r in final_rows],
    }


def get_review_queue(
    db: "HeronDB",
    deck_id: str,
    *,
    limit: int = 50,
    include_all: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Fetch due (and optionally all active + retired) review cards for a deck."""
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")

    now_dt = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    safe_limit = max(1, min(int(limit or 50), 500))

    with db.connect() as conn:
        total_items = int(
            conn.execute(
                "SELECT COUNT(*) AS cnt FROM quiz_items WHERE deck_id = ?", (deck_id,)
            ).fetchone()["cnt"]
        )
        rows = conn.execute(
            """
            SELECT
                rc.*,
                qi.section_title AS item_section_title,
                qi.section_order AS item_section_order,
                qi.item_order AS item_item_order,
                qi.prompt AS item_prompt,
                qi.answer_canonical AS item_answer_canonical,
                qi.aliases_json AS item_aliases_json,
                qi.payload_json AS item_payload_json,
                qi.asset_ref AS item_asset_ref,
                qi.card_id AS item_card_id
            FROM review_cards rc
            JOIN quiz_items qi ON qi.id = rc.item_id
            WHERE rc.deck_id = ?
            ORDER BY rc.due_at ASC, qi.section_order ASC, qi.item_order ASC
            """,
            (deck_id,),
        ).fetchall()

    due_cards: list[dict[str, Any]] = []
    upcoming_cards: list[dict[str, Any]] = []
    retired_cards: list[dict[str, Any]] = []
    new_count = 0
    active_count = 0
    due_count = 0

    for raw_row in rows:
        r = dict(raw_row)
        item_obj = {
            "id": r["item_id"],
            "deck_id": r["deck_id"],
            "section_title": r.pop("item_section_title", ""),
            "section_order": r.pop("item_section_order", 0),
            "item_order": r.pop("item_item_order", 0),
            "prompt": r.pop("item_prompt", ""),
            "answer_canonical": r.pop("item_answer_canonical", ""),
            "aliases": _loads_list(r.pop("item_aliases_json", "[]")),
            "payload": _loads_dict(r.pop("item_payload_json", "{}")),
            "asset_ref": r.pop("item_asset_ref", ""),
            "card_id": r.pop("item_card_id", ""),
        }
        item_obj["has_card"] = bool(str(item_obj["card_id"] or "").strip())

        is_retired = str(r["status"]) == "retired"
        card_state = _review_row_to_fsrs_state(r)
        is_card_due = (not is_retired) and _is_due(str(r["due_at"] or ""), now_dt)

        entry = {
            "review_card": r,
            "item": item_obj,
            "is_due": is_card_due,
            "rating_previews": (
                {}
                if is_retired
                else preview_fsrs5_ratings(card_state, now=now_dt)
            ),
        }

        if is_retired:
            retired_cards.append(entry)
        else:
            active_count += 1
            if r["state"] == "new":
                new_count += 1
            if is_card_due:
                due_count += 1
                if len(due_cards) < safe_limit:
                    due_cards.append(entry)
            elif include_all and len(upcoming_cards) < safe_limit:
                upcoming_cards.append(entry)

    return {
        "deck_id": deck_id,
        "stats": {
            "total_items": total_items,
            "enrolled_count": active_count + len(retired_cards),
            "active_count": active_count,
            "due_count": due_count,
            "new_count": new_count,
            "retired_count": len(retired_cards),
        },
        "due_cards": due_cards,
        "upcoming_cards": upcoming_cards if include_all else [],
        "retired_cards": retired_cards,
    }


def rate_review_item(
    db: "HeronDB",
    item_id: str,
    rating: int | str,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Apply an FSRS-5 rating (Again/Hard/Good/Easy) to a review_card."""
    now_dt = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_iso = format_utc_iso(now_dt)

    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM review_cards WHERE item_id = ?", (item_id,)
        ).fetchone()
        if row is None:
            raise QuizNotFoundError(
                f"Item {item_id!r} is not enrolled in Anki review queue"
            )
        rc = dict(row)
        if rc["status"] == "retired":
            raise QuizValidationError(
                f"Review card for item {item_id!r} is retired; restore it before rating"
            )

        try:
            sched = fsrs5_next(_review_row_to_fsrs_state(rc), rating, now=now_dt)
        except ValueError as exc:
            raise QuizValidationError(str(exc)) from exc

        conn.execute(
            """
            UPDATE review_cards
            SET algorithm = 'fsrs5',
                state = ?,
                stability = ?,
                difficulty = ?,
                reps = ?,
                lapses = ?,
                last_review_at = ?,
                due_at = ?,
                updated_at = ?
            WHERE item_id = ?
            """,
            (
                sched.state,
                sched.stability,
                sched.difficulty,
                sched.reps,
                sched.lapses,
                sched.last_review_at,
                sched.due_at,
                now_iso,
                item_id,
            ),
        )
        updated_row = conn.execute(
            "SELECT * FROM review_cards WHERE item_id = ?", (item_id,)
        ).fetchone()

    updated = _row_to_review_card(updated_row)
    return {
        "review_card": updated,
        "schedule": {
            "rating": sched.rating,
            "rating_name": sched.rating_name,
            "state": sched.state,
            "stability": sched.stability,
            "difficulty": sched.difficulty,
            "reps": sched.reps,
            "lapses": sched.lapses,
            "elapsed_days": sched.elapsed_days,
            "interval_days": sched.interval_days,
            "interval_label": sched.interval_label,
            "last_review_at": sched.last_review_at,
            "due_at": sched.due_at,
        },
        "rating_previews": preview_fsrs5_ratings(
            _review_row_to_fsrs_state(updated), now=now_dt
        ),
    }


def set_review_card_status(
    db: "HeronDB",
    item_id: str,
    status: Literal["active", "retired"],
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Retire a review card (removing from due queue while preserving history) or restore it."""
    if status not in ("active", "retired"):
        raise QuizValidationError(f"Unsupported review status: {status!r}")
    now_dt = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    now_iso = format_utc_iso(now_dt)

    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM review_cards WHERE item_id = ?", (item_id,)
        ).fetchone()
        if row is None:
            raise QuizNotFoundError(f"Review card not found for item: {item_id}")
        conn.execute(
            "UPDATE review_cards SET status = ?, updated_at = ? WHERE item_id = ?",
            (status, now_iso, item_id),
        )
        updated = conn.execute(
            "SELECT * FROM review_cards WHERE item_id = ?", (item_id,)
        ).fetchone()

    return _row_to_review_card(updated)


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


class EnqueueReviewsRequest(BaseModel):
    item_ids: list[str] | None = None
    reactivate_retired: bool = False


class RateReviewRequest(BaseModel):
    rating: int | str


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


@runtime_router.post("/decks/{deck_id}/reviews/enqueue")
def api_enqueue_reviews(
    deck_id: str, body: EnqueueReviewsRequest
) -> dict[str, Any]:
    try:
        return enqueue_review_items(
            get_db(),
            deck_id,
            item_ids=body.item_ids,
            reactivate_retired=body.reactivate_retired,
        )
    except QuizError as exc:
        _raise_http(exc)


@runtime_router.get("/decks/{deck_id}/reviews/queue")
def api_get_review_queue(
    deck_id: str,
    limit: int = Query(default=50, ge=1, le=500),
    include_all: bool = Query(default=False),
) -> dict[str, Any]:
    try:
        return get_review_queue(
            get_db(), deck_id, limit=limit, include_all=include_all
        )
    except QuizError as exc:
        _raise_http(exc)


@runtime_router.post("/reviews/{item_id}/rate")
def api_rate_review(item_id: str, body: RateReviewRequest) -> dict[str, Any]:
    try:
        return rate_review_item(get_db(), item_id, body.rating)
    except QuizError as exc:
        _raise_http(exc)


@runtime_router.post("/reviews/{item_id}/retire")
def api_retire_review(item_id: str) -> dict[str, Any]:
    try:
        return set_review_card_status(get_db(), item_id, "retired")
    except QuizError as exc:
        _raise_http(exc)


@runtime_router.post("/reviews/{item_id}/restore")
def api_restore_review(item_id: str) -> dict[str, Any]:
    try:
        return set_review_card_status(get_db(), item_id, "active")
    except QuizError as exc:
        _raise_http(exc)
