"""Draft staging lifecycle and ingestion/audit FastAPI sub-routers for Memory Quiz."""
from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from backend.core.db import get_db, utc_now

from . import sources
from .ingestion import ingest_payload, list_import_audits, validate_payload
from .schema import (
    IngestionResult,
    QuizConflictError,
    QuizError,
    QuizImportPayload,
    QuizIntegrityError,
    QuizNotFoundError,
    QuizValidationError,
)

if TYPE_CHECKING:
    from backend.core.db import HeronDB


# ---------------------------------------------------------------------------
# Draft service helpers
# ---------------------------------------------------------------------------


def _loads_json(raw: str | None, expected: type) -> Any:
    if not raw:
        return expected()
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, expected) else expected()
    except json.JSONDecodeError:
        return expected()


def _row_to_draft(row: Any) -> dict[str, Any]:
    item = dict(row)
    item["payload"] = _loads_json(item.pop("payload_json", "{}"), dict)
    item["warnings"] = _loads_json(item.pop("warnings_json", "[]"), list)
    return item


def list_drafts(
    db: "HeronDB",
    *,
    status: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """List quiz import drafts newest-first, optionally filtered by status."""
    safe_limit = max(1, min(int(limit or 50), 500))
    clean_status = (status or "").strip()
    with db.connect() as conn:
        if clean_status:
            rows = conn.execute(
                """
                SELECT * FROM quiz_drafts
                WHERE status = ?
                ORDER BY updated_at DESC, created_at DESC, rowid DESC
                LIMIT ?
                """,
                (clean_status, safe_limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM quiz_drafts
                ORDER BY updated_at DESC, created_at DESC, rowid DESC
                LIMIT ?
                """,
                (safe_limit,),
            ).fetchall()
    return [_row_to_draft(r) for r in rows]


def get_draft(db: "HeronDB", draft_id: str) -> dict[str, Any] | None:
    """Fetch a single quiz import draft by id."""
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM quiz_drafts WHERE id = ?", (draft_id,)
        ).fetchone()
    return _row_to_draft(row) if row else None


def update_draft(
    db: "HeronDB",
    draft_id: str,
    *,
    title: str | None = None,
    payload: QuizImportPayload | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Update a pending draft's title and/or validated payload."""
    existing = get_draft(db, draft_id)
    if existing is None:
        raise QuizNotFoundError(f"Quiz draft not found: {draft_id}")
    if existing["status"] != "pending":
        raise QuizValidationError(
            f"Cannot update draft {draft_id!r} in status {existing['status']!r}"
        )

    new_title = existing["title"]
    if title is not None:
        clean_title = str(title).strip()
        if not clean_title:
            raise QuizValidationError("Draft title must not be empty")
        new_title = clean_title

    new_source_type = existing["source_type"]
    new_payload_dict = existing["payload"]
    new_warnings = existing["warnings"]

    if payload is not None:
        validation = validate_payload(db, payload)
        if not validation.valid:
            msg = "; ".join(
                f"{i.path or 'payload'}: {i.message}" for i in validation.errors[:5]
            )
            if any(
                i.code
                in {
                    "INVALID_ASSET_REF",
                    "MISSING_ASSET",
                    "ASSET_TOO_LARGE",
                    "INVALID_ASSET_BASE64",
                    "ASSET_PATH_ESCAPE",
                    "MISSING_CARD_ID",
                }
                for i in validation.errors
            ):
                raise QuizIntegrityError(
                    f"Updated draft payload failed integrity checks: {msg}",
                    issues=validation.errors,
                )
            raise QuizValidationError(
                f"Updated draft payload failed validation: {msg}",
                issues=validation.errors,
            )
        parsed = (
            payload
            if isinstance(payload, QuizImportPayload)
            else QuizImportPayload.model_validate(payload)
        )
        new_payload_dict = parsed.model_dump(mode="json")
        new_source_type = parsed.deck.source_type
        new_warnings = [w.model_dump() for w in validation.warnings]
        if title is None:
            new_title = parsed.deck.title
    elif title is not None and isinstance(new_payload_dict, dict):
        deck_meta = new_payload_dict.get("deck")
        if isinstance(deck_meta, dict):
            new_payload_dict = {
                **new_payload_dict,
                "deck": {**deck_meta, "title": new_title},
            }

    now = utc_now()
    with db.connect() as conn:
        conn.execute(
            """
            UPDATE quiz_drafts
            SET source_type = ?, title = ?, payload_json = ?, warnings_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                new_source_type,
                new_title,
                json.dumps(new_payload_dict, ensure_ascii=False),
                json.dumps(new_warnings, ensure_ascii=False),
                now,
                draft_id,
            ),
        )
    updated = get_draft(db, draft_id)
    assert updated is not None
    return updated


def _pushed_through(db: "HeronDB", draft_id: str) -> str:
    """The MCP channel a draft came in by; empty for drafts made in the app."""
    with db.connect() as conn:
        row = conn.execute(
            """SELECT channel FROM quiz_import_audits
               WHERE result = 'drafted' AND channel LIKE 'mcp%'
                 AND json_extract(summary_json, '$.draft_id') = ?""",
            (draft_id,),
        ).fetchone()
    return row["channel"] if row else ""


def commit_draft(
    db: "HeronDB",
    draft_id: str,
    *,
    conflict_policy: str = "reject",
    channel: str = "api",
) -> IngestionResult:
    """Commit a pending draft through the unified ingestion gate."""
    draft = get_draft(db, draft_id)
    if draft is None:
        raise QuizNotFoundError(f"Quiz draft not found: {draft_id}")
    if draft["status"] != "pending":
        raise QuizValidationError(
            f"Cannot commit draft {draft_id!r} in status {draft['status']!r}"
        )

    result = ingest_payload(
        db,
        draft["payload"],
        mode="commit",
        conflict_policy=conflict_policy,
        channel=_pushed_through(db, draft_id) or channel,
    )
    now = utc_now()
    with db.connect() as conn:
        conn.execute(
            "UPDATE quiz_drafts SET status = 'committed', updated_at = ? WHERE id = ?",
            (now, draft_id),
        )
    result.draft_id = draft_id
    return result


def discard_draft(db: "HeronDB", draft_id: str) -> dict[str, Any]:
    """Mark a draft as discarded without deleting its audit record."""
    draft = get_draft(db, draft_id)
    if draft is None:
        raise QuizNotFoundError(f"Quiz draft not found: {draft_id}")
    if draft["status"] == "committed":
        raise QuizValidationError(
            f"Cannot discard already committed draft {draft_id!r}"
        )
    now = utc_now()
    with db.connect() as conn:
        conn.execute(
            "UPDATE quiz_drafts SET status = 'discarded', updated_at = ? WHERE id = ?",
            (now, draft_id),
        )
    updated = get_draft(db, draft_id)
    assert updated is not None
    return updated


# ---------------------------------------------------------------------------
# FastAPI sub-routers
# ---------------------------------------------------------------------------


def _raise_http_for_quiz_error(exc: QuizError) -> None:
    detail = {"code": exc.code, "message": str(exc), **exc.details}
    if isinstance(exc, QuizNotFoundError):
        raise HTTPException(status_code=404, detail=detail) from exc
    if isinstance(exc, QuizConflictError):
        raise HTTPException(status_code=409, detail=detail) from exc
    if isinstance(exc, (QuizValidationError, QuizIntegrityError)):
        raise HTTPException(status_code=422, detail=detail) from exc
    raise HTTPException(status_code=400, detail=detail) from exc


class DraftUpdateRequest(BaseModel):
    title: str | None = None
    payload: dict[str, Any] | None = None


class DraftCommitRequest(BaseModel):
    conflict_policy: str = "reject"
    channel: str = "api"


class IngestRequest(BaseModel):
    payload: dict[str, Any]
    mode: str = "draft"
    conflict_policy: str = "reject"
    channel: str = "api"
    tool_name: str = ""


drafts_router = APIRouter(prefix="/drafts", tags=["quiz-drafts"])
ingest_router = APIRouter(tags=["quiz-ingest"])


@drafts_router.get("")
def api_list_drafts(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    return {"drafts": list_drafts(get_db(), status=status, limit=limit)}


@drafts_router.get("/{draft_id}")
def api_get_draft(draft_id: str) -> dict[str, Any]:
    draft = get_draft(get_db(), draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail=f"Quiz draft not found: {draft_id}")
    return draft


@drafts_router.put("/{draft_id}")
def api_update_draft(draft_id: str, body: DraftUpdateRequest) -> dict[str, Any]:
    try:
        return update_draft(
            get_db(), draft_id, title=body.title, payload=body.payload
        )
    except QuizError as exc:
        _raise_http_for_quiz_error(exc)


@drafts_router.post("/{draft_id}/commit")
def api_commit_draft(draft_id: str, body: DraftCommitRequest) -> dict[str, Any]:
    try:
        return commit_draft(
            get_db(),
            draft_id,
            conflict_policy=body.conflict_policy,
            channel=body.channel,
        ).model_dump()
    except QuizError as exc:
        _raise_http_for_quiz_error(exc)


@drafts_router.delete("/{draft_id}")
def api_discard_draft(draft_id: str) -> dict[str, Any]:
    try:
        return discard_draft(get_db(), draft_id)
    except QuizError as exc:
        _raise_http_for_quiz_error(exc)


@ingest_router.post("/import/validate")
def api_validate_payload(body: dict[str, Any]) -> dict[str, Any]:
    raw_payload = (
        body["payload"]
        if "payload" in body and "deck" not in body
        else body
    )
    return validate_payload(get_db(), raw_payload).model_dump()


@ingest_router.post("/import/ingest")
def api_ingest_payload(body: IngestRequest) -> dict[str, Any]:
    db = get_db()
    sources.require_enabled_http(db, sources.JSON)
    try:
        return ingest_payload(
            db,
            body.payload,
            mode=body.mode,
            conflict_policy=body.conflict_policy,
            channel=body.channel,
            tool_name=body.tool_name,
        ).model_dump()
    except QuizError as exc:
        _raise_http_for_quiz_error(exc)


@ingest_router.get("/audits")
def api_list_audits(
    limit: int = Query(default=50, ge=1, le=500),
) -> dict[str, Any]:
    return {"audits": list_import_audits(get_db(), limit=limit)}
