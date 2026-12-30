"""Private knowledge cards, alias disambiguation, and on-demand JSON/Markdown I/O for Memory Quiz.

Completely decoupled from M4 knowledge graph and from any importer plugins.
All cards use UUID-style primary keys (``card-<12 hex>``) and are never keyed by name alone.
"""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterator

import yaml
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, ValidationError

from backend.core.db import HeronDB, get_db, utc_now

from .schema import (
    SCHEMA_VERSION,
    AliasResolutionResult,
    QuizCardInput,
    QuizConflictError,
    QuizNotFoundError,
    QuizValidationError,
    ValidationIssue,
    format_asset_ref,
    normalize_alias,
    validate_relative_asset_ref,
    CARD_IMAGE_KINDS,
)

CARDS_EXPORT_FORMAT = "heron_quiz_cards"
_MD_CARD_BOUNDARY = "<!-- heron-card-boundary -->"
_ISO2_RE = re.compile(r"^[A-Za-z]{2}$")
_ISO3_RE = re.compile(r"^[A-Za-z]{3}$")
_YEAR_RE = re.compile(r"^\d{4}$")
_YEAR_MONTH_RE = re.compile(r"^\d{4}-(?:0[1-9]|1[0-2])$")
_DATE_OR_DT_PREFIX_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$")


# ---------------------------------------------------------------------------
# Structured Schema Helpers & Validation
# ---------------------------------------------------------------------------


class WordSense(BaseModel):
    pos: str = ""
    meaning: str
    examples: list[str] = Field(default_factory=list)
    synonyms: list[str] = Field(default_factory=list)
    antonyms: list[str] = Field(default_factory=list)


class CountryFact(BaseModel):
    label: str = ""
    value: Any = ""
    as_of: str
    source: str = ""


def _validate_str_list(value: Any, path: str, issues: list[ValidationIssue]) -> list[str]:
    if value is None:
        return []
    if not isinstance(value, list):
        issues.append(
            ValidationIssue(
                level="error",
                path=path,
                code="INVALID_FIELD_TYPE",
                message=f"{path} must be a list of strings",
            )
        )
        return []
    out: list[str] = []
    for idx, item in enumerate(value):
        if not isinstance(item, str):
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"{path}[{idx}]",
                    code="INVALID_FIELD_TYPE",
                    message=f"{path}[{idx}] must be a string",
                )
            )
            continue
        cleaned = item.strip()
        if cleaned:
            out.append(cleaned)
    return out


def _validate_as_of(value: Any, path: str, issues: list[ValidationIssue]) -> str:
    if not isinstance(value, str) or not value.strip():
        issues.append(
            ValidationIssue(
                level="error",
                path=path,
                code="MISSING_AS_OF",
                message=f"{path} must be a non-empty ISO date/timestamp string",
            )
        )
        return ""
    raw = value.strip()
    if _YEAR_RE.match(raw) or _YEAR_MONTH_RE.match(raw):
        return raw
    if _DATE_OR_DT_PREFIX_RE.match(raw):
        iso_candidate = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
        try:
            datetime.fromisoformat(iso_candidate)
            return raw
        except ValueError:
            pass
    issues.append(
        ValidationIssue(
            level="error",
            path=path,
            code="INVALID_AS_OF",
            message=f"{path} must be a valid ISO date/timestamp (got {raw!r})",
        )
    )
    return raw


def _validate_word_structured(structured: dict[str, Any]) -> dict[str, Any]:
    issues: list[ValidationIssue] = []
    result = dict(structured)

    if "senses" in structured and structured["senses"] is not None:
        raw_senses = structured["senses"]
        if not isinstance(raw_senses, list):
            issues.append(
                ValidationIssue(
                    level="error",
                    path="structured.senses",
                    code="INVALID_FIELD_TYPE",
                    message="structured.senses must be a list",
                )
            )
        else:
            normalized_senses: list[dict[str, Any]] = []
            for idx, sense in enumerate(raw_senses):
                spath = f"structured.senses[{idx}]"
                if not isinstance(sense, dict):
                    issues.append(
                        ValidationIssue(
                            level="error",
                            path=spath,
                            code="INVALID_FIELD_TYPE",
                            message=f"{spath} must be an object",
                        )
                    )
                    continue
                pos = sense.get("pos", "")
                if pos is None:
                    pos = ""
                elif not isinstance(pos, str):
                    issues.append(
                        ValidationIssue(
                            level="error",
                            path=f"{spath}.pos",
                            code="INVALID_FIELD_TYPE",
                            message=f"{spath}.pos must be a string",
                        )
                    )
                    pos = ""
                meaning = sense.get("meaning")
                if not isinstance(meaning, str) or not meaning.strip():
                    issues.append(
                        ValidationIssue(
                            level="error",
                            path=f"{spath}.meaning",
                            code="MISSING_MEANING",
                            message=f"{spath}.meaning must be a non-empty string",
                        )
                    )
                    meaning_clean = ""
                else:
                    meaning_clean = meaning.strip()

                examples = _validate_str_list(sense.get("examples"), f"{spath}.examples", issues)
                synonyms = _validate_str_list(sense.get("synonyms"), f"{spath}.synonyms", issues)
                antonyms = _validate_str_list(sense.get("antonyms"), f"{spath}.antonyms", issues)

                sense_out = dict(sense)
                sense_out["pos"] = pos.strip()
                sense_out["meaning"] = meaning_clean
                sense_out["examples"] = examples
                sense_out["synonyms"] = synonyms
                sense_out["antonyms"] = antonyms
                normalized_senses.append(sense_out)
            result["senses"] = normalized_senses

    if issues:
        raise QuizValidationError("Invalid word card structured payload", issues=issues)
    return result


def _validate_country_structured(structured: dict[str, Any]) -> dict[str, Any]:
    issues: list[ValidationIssue] = []
    result = dict(structured)

    if "iso2" in structured and structured["iso2"] not in (None, ""):
        raw_iso2 = structured["iso2"]
        if not isinstance(raw_iso2, str) or not _ISO2_RE.match(raw_iso2.strip()):
            issues.append(
                ValidationIssue(
                    level="error",
                    path="structured.iso2",
                    code="INVALID_ISO2",
                    message=f"structured.iso2 must be a 2-letter code (got {raw_iso2!r})",
                )
            )
        else:
            result["iso2"] = raw_iso2.strip().upper()

    if "iso3" in structured and structured["iso3"] not in (None, ""):
        raw_iso3 = structured["iso3"]
        if not isinstance(raw_iso3, str) or not _ISO3_RE.match(raw_iso3.strip()):
            issues.append(
                ValidationIssue(
                    level="error",
                    path="structured.iso3",
                    code="INVALID_ISO3",
                    message=f"structured.iso3 must be a 3-letter code (got {raw_iso3!r})",
                )
            )
        else:
            result["iso3"] = raw_iso3.strip().upper()

    if "flag_asset_ref" in structured and structured["flag_asset_ref"] not in (None, ""):
        raw_ref = structured["flag_asset_ref"]
        if not isinstance(raw_ref, str):
            issues.append(
                ValidationIssue(
                    level="error",
                    path="structured.flag_asset_ref",
                    code="INVALID_ASSET_REF",
                    message="structured.flag_asset_ref must be a string",
                )
            )
        else:
            try:
                scope, rel = validate_relative_asset_ref(raw_ref)
                result["flag_asset_ref"] = format_asset_ref(scope, rel)
            except ValueError as exc:
                issues.append(
                    ValidationIssue(
                        level="error",
                        path="structured.flag_asset_ref",
                        code="INVALID_ASSET_REF",
                        message=str(exc),
                    )
                )

    if "facts" in structured and structured["facts"] is not None:
        raw_facts = structured["facts"]
        if not isinstance(raw_facts, list):
            issues.append(
                ValidationIssue(
                    level="error",
                    path="structured.facts",
                    code="INVALID_FIELD_TYPE",
                    message="structured.facts must be a list",
                )
            )
        else:
            normalized_facts: list[dict[str, Any]] = []
            for idx, fact in enumerate(raw_facts):
                fpath = f"structured.facts[{idx}]"
                if not isinstance(fact, dict):
                    issues.append(
                        ValidationIssue(
                            level="error",
                            path=fpath,
                            code="INVALID_FIELD_TYPE",
                            message=f"{fpath} must be an object",
                        )
                    )
                    continue
                as_of_clean = _validate_as_of(fact.get("as_of"), f"{fpath}.as_of", issues)
                fact_out = dict(fact)
                fact_out["as_of"] = as_of_clean
                normalized_facts.append(fact_out)
            result["facts"] = normalized_facts

    if issues:
        raise QuizValidationError("Invalid country card structured payload", issues=issues)
    return result


def validate_card_structured(card_type: str, structured: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalize a card's ``structured`` payload according to ``card_type``."""
    if not isinstance(structured, dict):
        raise QuizValidationError(
            "Card structured payload must be an object",
            issues=[
                ValidationIssue(
                    level="error",
                    path="structured",
                    code="INVALID_FIELD_TYPE",
                    message="structured must be a JSON object",
                )
            ],
        )
    if card_type == "word":
        result = _validate_word_structured(structured)
    elif card_type == "country":
        result = _validate_country_structured(structured)
    else:
        result = dict(structured)
    if result.get("images") is not None:
        result["images"] = _validate_card_images(result["images"])
    return result


def _validate_card_images(images: Any) -> list[dict[str, Any]]:
    """``structured.images``: local pictures shown on the card, never web addresses."""
    issues: list[ValidationIssue] = []
    out: list[dict[str, Any]] = []
    if not isinstance(images, list):
        issues.append(
            ValidationIssue(
                level="error",
                path="structured.images",
                code="INVALID_FIELD_TYPE",
                message="structured.images must be a list",
            )
        )
        images = []
    for idx, image in enumerate(images):
        path = f"structured.images[{idx}]"
        try:
            if not isinstance(image, dict) or not isinstance(image.get("ref"), str):
                raise ValueError(f"{path} must be an object with a 'ref' string")
            scope, rel = validate_relative_asset_ref(image["ref"])
            if scope == "chem":
                raise ValueError(f"{path}.ref must be a picture file")
            kind = str(image.get("kind") or "other")
            if kind not in CARD_IMAGE_KINDS:
                raise ValueError(f"{path}.kind must be one of {list(CARD_IMAGE_KINDS)}")
        except ValueError as exc:
            issues.append(
                ValidationIssue(level="error", path=path, code="INVALID_ASSET_REF", message=str(exc))
            )
            continue
        out.append(dict(image, ref=format_asset_ref(scope, rel), kind=kind))
    if issues:
        raise QuizValidationError("Invalid card images", issues=issues)
    return out


# ---------------------------------------------------------------------------
# Internal DB Helpers
# ---------------------------------------------------------------------------


def _new_card_id() -> str:
    return f"card-{uuid.uuid4().hex[:12]}"


@contextmanager
def _use_conn(db: HeronDB, conn: sqlite3.Connection | None) -> Iterator[sqlite3.Connection]:
    if conn is not None:
        yield conn
    else:
        with db.connect() as managed:
            yield managed


def _pydantic_issues(exc: ValidationError, prefix: str = "") -> list[ValidationIssue]:
    issues: list[ValidationIssue] = []
    for err in exc.errors():
        loc = ".".join(str(p) for p in err.get("loc", ()))
        path = f"{prefix}.{loc}" if prefix and loc else (loc or prefix)
        issues.append(
            ValidationIssue(
                level="error",
                path=path,
                code="VALIDATION_ERROR",
                message=str(err.get("msg", "Invalid value")),
            )
        )
    return issues


def _coerce_card_input(payload: QuizCardInput | dict[str, Any]) -> QuizCardInput:
    if isinstance(payload, QuizCardInput):
        card = payload.model_copy(deep=True)
    elif isinstance(payload, dict):
        try:
            card = QuizCardInput.model_validate(payload)
        except ValidationError as exc:
            raise QuizValidationError(
                "Invalid quiz card payload", issues=_pydantic_issues(exc)
            ) from exc
    else:
        raise QuizValidationError(
            "Card payload must be a QuizCardInput or dict",
            issues=[
                ValidationIssue(
                    level="error",
                    path="",
                    code="INVALID_FIELD_TYPE",
                    message=f"Expected dict or QuizCardInput, got {type(payload).__name__}",
                )
            ],
        )

    if card.id is not None:
        cleaned_id = card.id.strip()
        card.id = cleaned_id or None
    card.disambiguation_hint = str(card.disambiguation_hint or "").strip()
    card.body_md = str(card.body_md or "")
    card.structured = validate_card_structured(card.card_type, card.structured)
    return card


def _parse_structured_json(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if not raw or not isinstance(raw, str):
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def _sync_card_aliases(
    conn: sqlite3.Connection, card_id: str, card: QuizCardInput, now: str
) -> None:
    conn.execute("DELETE FROM quiz_card_aliases WHERE card_id = ?", (card_id,))
    tuples = card.normalized_aliases()
    for alias_raw, alias_norm, priority in tuples:
        conn.execute(
            """
            INSERT INTO quiz_card_aliases (alias_norm, card_id, alias_raw, card_type, priority, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (alias_norm, card_id, alias_raw, card.card_type, int(priority), now),
        )


def _hydrate_cards(
    conn: sqlite3.Connection, rows: list[sqlite3.Row]
) -> list[dict[str, Any]]:
    if not rows:
        return []
    card_ids = [r["id"] for r in rows]
    placeholders = ",".join("?" for _ in card_ids)
    alias_rows = conn.execute(
        f"""
        SELECT card_id, alias_raw, alias_norm, priority
        FROM quiz_card_aliases
        WHERE card_id IN ({placeholders})
        ORDER BY priority DESC, alias_norm ASC
        """,
        card_ids,
    ).fetchall()
    aliases_by_card: dict[str, list[dict[str, Any]]] = {cid: [] for cid in card_ids}
    for ar in alias_rows:
        aliases_by_card[ar["card_id"]].append(
            {
                "alias": ar["alias_raw"],
                "alias_raw": ar["alias_raw"],
                "alias_norm": ar["alias_norm"],
                "priority": ar["priority"],
            }
        )

    out: list[dict[str, Any]] = []
    for row in rows:
        entries = aliases_by_card.get(row["id"], [])
        out.append(
            {
                "id": row["id"],
                "card_type": row["card_type"],
                "canonical_name": row["canonical_name"],
                "disambiguation_hint": row["disambiguation_hint"],
                "structured": _parse_structured_json(row["structured_json"]),
                "body_md": row["body_md"],
                "aliases": [e["alias_raw"] for e in entries],
                "alias_entries": entries,
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
            }
        )
    return out


def _fetch_card(conn: sqlite3.Connection, card_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM quiz_cards WHERE id = ?", (card_id,)).fetchone()
    if row is None:
        return None
    return _hydrate_cards(conn, [row])[0]


def _insert_card_row(
    conn: sqlite3.Connection, card_id: str, card: QuizCardInput, now: str
) -> None:
    conn.execute(
        """
        INSERT INTO quiz_cards
            (id, card_type, canonical_name, disambiguation_hint, structured_json, body_md, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            card_id,
            card.card_type,
            card.canonical_name,
            card.disambiguation_hint,
            json.dumps(card.structured, ensure_ascii=False),
            card.body_md,
            now,
            now,
        ),
    )
    _sync_card_aliases(conn, card_id, card, now)


def _update_card_row(
    conn: sqlite3.Connection, card_id: str, card: QuizCardInput, now: str
) -> None:
    conn.execute(
        """
        UPDATE quiz_cards
        SET card_type = ?, canonical_name = ?, disambiguation_hint = ?,
            structured_json = ?, body_md = ?, updated_at = ?
        WHERE id = ?
        """,
        (
            card.card_type,
            card.canonical_name,
            card.disambiguation_hint,
            json.dumps(card.structured, ensure_ascii=False),
            card.body_md,
            now,
            card_id,
        ),
    )
    _sync_card_aliases(conn, card_id, card, now)


def _upsert_card_in_conn(
    conn: sqlite3.Connection, card: QuizCardInput
) -> tuple[dict[str, Any], bool]:
    """Upsert validated card inside an open connection. Returns ``(card_dict, created)``."""
    now = utc_now()
    if card.id is not None:
        existing = conn.execute("SELECT id FROM quiz_cards WHERE id = ?", (card.id,)).fetchone()
        if existing is not None:
            _update_card_row(conn, card.id, card, now)
            return _fetch_card(conn, card.id) or {}, False
        _insert_card_row(conn, card.id, card, now)
        return _fetch_card(conn, card.id) or {}, True

    existing = conn.execute(
        """
        SELECT id FROM quiz_cards
        WHERE card_type = ? AND canonical_name = ? AND disambiguation_hint = ?
        ORDER BY created_at ASC, id ASC
        LIMIT 1
        """,
        (card.card_type, card.canonical_name, card.disambiguation_hint),
    ).fetchone()
    if existing is not None:
        card_id = str(existing["id"])
        _update_card_row(conn, card_id, card, now)
        return _fetch_card(conn, card_id) or {}, False

    new_id = _new_card_id()
    _insert_card_row(conn, new_id, card, now)
    return _fetch_card(conn, new_id) or {}, True


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# ---------------------------------------------------------------------------
# Public CRUD & Upsert API
# ---------------------------------------------------------------------------


def create_card(
    db: HeronDB,
    payload: QuizCardInput | dict[str, Any],
    *,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Create a new private knowledge card with a UUID primary key."""
    card = _coerce_card_input(payload)
    card_id = card.id or _new_card_id()
    now = utc_now()
    with _use_conn(db, conn) as c:
        existing = c.execute("SELECT id FROM quiz_cards WHERE id = ?", (card_id,)).fetchone()
        if existing is not None:
            raise QuizConflictError(
                f"Card with id {card_id!r} already exists",
                slug=card_id,
                conflict_policy="reject",
            )
        _insert_card_row(c, card_id, card, now)
        return _fetch_card(c, card_id) or {}


def get_card(
    db: HeronDB,
    card_id: str,
    *,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any] | None:
    """Fetch a single private knowledge card by id, or ``None`` if absent."""
    clean_id = str(card_id or "").strip()
    if not clean_id:
        return None
    with _use_conn(db, conn) as c:
        return _fetch_card(c, clean_id)


def update_card(
    db: HeronDB,
    card_id: str,
    payload: QuizCardInput | dict[str, Any],
    *,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Replace an existing private knowledge card's fields and re-sync its aliases."""
    clean_id = str(card_id or "").strip()
    if not clean_id:
        raise QuizNotFoundError("Card id must not be empty")
    card = _coerce_card_input(payload)
    now = utc_now()
    with _use_conn(db, conn) as c:
        existing = c.execute("SELECT id FROM quiz_cards WHERE id = ?", (clean_id,)).fetchone()
        if existing is None:
            raise QuizNotFoundError(f"Card not found: {clean_id}")
        _update_card_row(c, clean_id, card, now)
        return _fetch_card(c, clean_id) or {}


def delete_card(db: HeronDB, card_id: str) -> bool:
    """Delete a private knowledge card and all of its alias entries."""
    clean_id = str(card_id or "").strip()
    if not clean_id:
        return False
    with db.connect() as conn:
        conn.execute("DELETE FROM quiz_card_aliases WHERE card_id = ?", (clean_id,))
        cur = conn.execute("DELETE FROM quiz_cards WHERE id = ?", (clean_id,))
        return cur.rowcount > 0


def list_cards(
    db: HeronDB,
    *,
    card_type: str | None = None,
    query: str | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    """List private knowledge cards with optional type and text/alias filtering."""
    clauses: list[str] = []
    params: list[Any] = []

    if card_type is not None and str(card_type).strip():
        clauses.append("c.card_type = ?")
        params.append(str(card_type).strip())

    if query is not None and str(query).strip():
        raw_q = str(query).strip()
        like_raw = f"%{_escape_like(raw_q)}%"
        norm_q = normalize_alias(raw_q)
        like_norm = f"%{_escape_like(norm_q)}%" if norm_q else like_raw
        clauses.append(
            """
            (
                c.canonical_name LIKE ? ESCAPE '\\'
                OR c.disambiguation_hint LIKE ? ESCAPE '\\'
                OR c.body_md LIKE ? ESCAPE '\\'
                OR EXISTS (
                    SELECT 1 FROM quiz_card_aliases a
                    WHERE a.card_id = c.id
                      AND (
                          a.alias_raw LIKE ? ESCAPE '\\'
                          OR a.alias_norm LIKE ? ESCAPE '\\'
                      )
                )
            )
            """
        )
        params.extend([like_raw, like_raw, like_raw, like_raw, like_norm])

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    safe_limit = max(0, int(limit))
    safe_offset = max(0, int(offset))

    with db.connect() as conn:
        rows = conn.execute(
            f"""
            SELECT c.*
            FROM quiz_cards c
            {where_sql}
            ORDER BY c.updated_at DESC, c.canonical_name ASC, c.id ASC
            LIMIT ? OFFSET ?
            """,
            (*params, safe_limit, safe_offset),
        ).fetchall()
        return _hydrate_cards(conn, rows)


def upsert_card(
    db: HeronDB,
    payload: QuizCardInput | dict[str, Any],
    *,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Insert or update a card by explicit ``id`` or exact ``(card_type, canonical_name, disambiguation_hint)``."""
    card = _coerce_card_input(payload)
    with _use_conn(db, conn) as c:
        result, _ = _upsert_card_in_conn(c, card)
        return result


# ---------------------------------------------------------------------------
# Alias Disambiguation
# ---------------------------------------------------------------------------


def resolve_card_by_alias(
    db: HeronDB,
    alias: str,
    *,
    card_type: str | None = None,
    disambiguation_hint: str | None = None,
    conn: sqlite3.Connection | None = None,
) -> AliasResolutionResult:
    """Resolve an alias to a unique card or report ambiguity with candidates."""
    alias_raw = str(alias or "")
    alias_norm = normalize_alias(alias_raw)
    if not alias_norm:
        return AliasResolutionResult(
            alias_raw=alias_raw,
            alias_norm="",
            matched_card_id=None,
            ambiguous=False,
            candidates=[],
        )

    clean_type = str(card_type or "").strip() or None
    clean_hint = str(disambiguation_hint or "").strip() or None

    sql = """
        SELECT c.id AS card_id,
               c.card_type,
               c.canonical_name,
               c.disambiguation_hint,
               a.alias_raw,
               a.alias_norm,
               a.priority
        FROM quiz_card_aliases a
        JOIN quiz_cards c ON c.id = a.card_id
        WHERE a.alias_norm = ?
    """
    params: list[Any] = [alias_norm]
    if clean_type is not None:
        sql += " AND c.card_type = ?"
        params.append(clean_type)
    sql += " ORDER BY a.priority DESC, c.canonical_name ASC, c.id ASC"

    with _use_conn(db, conn) as c:
        rows = c.execute(sql, params).fetchall()

    candidates = [
        {
            "card_id": r["card_id"],
            "card_type": r["card_type"],
            "canonical_name": r["canonical_name"],
            "disambiguation_hint": r["disambiguation_hint"],
            "alias_raw": r["alias_raw"],
            "alias_norm": r["alias_norm"],
            "priority": r["priority"],
        }
        for r in rows
    ]

    if not candidates:
        return AliasResolutionResult(
            alias_raw=alias_raw,
            alias_norm=alias_norm,
            matched_card_id=None,
            ambiguous=False,
            candidates=[],
        )

    if clean_hint is not None:
        hint_norm = normalize_alias(clean_hint)
        exact = [
            cand for cand in candidates if normalize_alias(cand["disambiguation_hint"]) == hint_norm
        ]
        if len(exact) == 1:
            return AliasResolutionResult(
                alias_raw=alias_raw,
                alias_norm=alias_norm,
                matched_card_id=exact[0]["card_id"],
                ambiguous=False,
                candidates=exact,
            )
        if len(exact) > 1:
            return AliasResolutionResult(
                alias_raw=alias_raw,
                alias_norm=alias_norm,
                matched_card_id=None,
                ambiguous=True,
                candidates=exact,
            )

        if hint_norm:
            partial = [
                cand
                for cand in candidates
                if hint_norm in normalize_alias(cand["disambiguation_hint"])
            ]
            if len(partial) == 1:
                return AliasResolutionResult(
                    alias_raw=alias_raw,
                    alias_norm=alias_norm,
                    matched_card_id=partial[0]["card_id"],
                    ambiguous=False,
                    candidates=partial,
                )
            if len(partial) > 1:
                return AliasResolutionResult(
                    alias_raw=alias_raw,
                    alias_norm=alias_norm,
                    matched_card_id=None,
                    ambiguous=True,
                    candidates=partial,
                )

        # Provided disambiguation_hint did not match any candidate.
        return AliasResolutionResult(
            alias_raw=alias_raw,
            alias_norm=alias_norm,
            matched_card_id=None,
            ambiguous=len(candidates) > 1,
            candidates=candidates,
        )

    if len(candidates) == 1:
        return AliasResolutionResult(
            alias_raw=alias_raw,
            alias_norm=alias_norm,
            matched_card_id=candidates[0]["card_id"],
            ambiguous=False,
            candidates=candidates,
        )

    return AliasResolutionResult(
        alias_raw=alias_raw,
        alias_norm=alias_norm,
        matched_card_id=None,
        ambiguous=True,
        candidates=candidates,
    )


# ---------------------------------------------------------------------------
# On-Demand JSON & Markdown Export / Import
# ---------------------------------------------------------------------------


def _select_cards_for_export(
    db: HeronDB,
    *,
    card_type: str | None = None,
    card_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    clean_type = str(card_type or "").strip() or None
    if card_ids is not None:
        ids = [str(cid).strip() for cid in card_ids if str(cid).strip()]
        if not ids:
            return []
        placeholders = ",".join("?" for _ in ids)
        sql = f"SELECT * FROM quiz_cards WHERE id IN ({placeholders})"
        params: list[Any] = list(ids)
        if clean_type is not None:
            sql += " AND card_type = ?"
            params.append(clean_type)
        sql += " ORDER BY card_type ASC, canonical_name ASC, disambiguation_hint ASC, id ASC"
        with db.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return _hydrate_cards(conn, rows)

    sql = "SELECT * FROM quiz_cards"
    params = []
    if clean_type is not None:
        sql += " WHERE card_type = ?"
        params.append(clean_type)
    sql += " ORDER BY card_type ASC, canonical_name ASC, disambiguation_hint ASC, id ASC"
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
        return _hydrate_cards(conn, rows)


def _serialize_card_for_export(card: dict[str, Any]) -> dict[str, Any]:
    canon_norm = normalize_alias(card["canonical_name"])
    export_aliases: list[str | dict[str, Any]] = []
    for entry in card.get("alias_entries", []):
        raw = str(entry["alias_raw"])
        norm = str(entry["alias_norm"])
        prio = int(entry["priority"])
        if norm == canon_norm and raw == card["canonical_name"] and prio == 100:
            continue
        if prio == 0:
            export_aliases.append(raw)
        else:
            export_aliases.append({"alias": raw, "priority": prio})

    return {
        "id": card["id"],
        "card_type": card["card_type"],
        "canonical_name": card["canonical_name"],
        "disambiguation_hint": card["disambiguation_hint"],
        "aliases": export_aliases,
        "structured": card.get("structured", {}),
        "body_md": card.get("body_md", ""),
    }


def export_cards_json(
    db: HeronDB,
    *,
    card_type: str | None = None,
    card_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Export matching private knowledge cards as a structured JSON-ready dict."""
    cards = [
        _serialize_card_for_export(c)
        for c in _select_cards_for_export(db, card_type=card_type, card_ids=card_ids)
    ]
    return {
        "format": CARDS_EXPORT_FORMAT,
        "schema_version": SCHEMA_VERSION,
        "exported_at": utc_now(),
        "count": len(cards),
        "cards": cards,
    }


def _import_validated_cards(db: HeronDB, cards: list[QuizCardInput]) -> dict[str, Any]:
    created = 0
    updated = 0
    results: list[dict[str, Any]] = []
    with db.connect() as conn:
        for card in cards:
            saved, was_created = _upsert_card_in_conn(conn, card)
            if was_created:
                created += 1
            else:
                updated += 1
            results.append(saved)
    return {
        "total": len(results),
        "created": created,
        "updated": updated,
        "card_ids": [c["id"] for c in results],
        "cards": results,
    }


def import_cards_json(db: HeronDB, data: dict[str, Any] | list[dict[str, Any]]) -> dict[str, Any]:
    """Validate and transactionally upsert cards from exported JSON dict or card list."""
    if isinstance(data, list):
        raw_cards = data
    elif isinstance(data, dict) and isinstance(data.get("cards"), list):
        raw_cards = data["cards"]
    else:
        raise QuizValidationError(
            "JSON import data must be a list of cards or an object with a 'cards' list",
            issues=[
                ValidationIssue(
                    level="error",
                    path="",
                    code="INVALID_IMPORT_FORMAT",
                    message="Expected a list of card objects or {'cards': [...]}",
                )
            ],
        )

    validated: list[QuizCardInput] = []
    all_issues: list[ValidationIssue] = []
    for idx, entry in enumerate(raw_cards):
        try:
            validated.append(_coerce_card_input(entry))
        except QuizValidationError as exc:
            for issue in exc.issues:
                path = f"cards[{idx}].{issue.path}" if issue.path else f"cards[{idx}]"
                all_issues.append(
                    ValidationIssue(
                        level=issue.level,
                        path=path,
                        code=issue.code,
                        message=issue.message,
                    )
                )
    if all_issues:
        raise QuizValidationError("One or more cards failed validation", issues=all_issues)

    return _import_validated_cards(db, validated)


def _format_card_markdown(card_export: dict[str, Any]) -> str:
    frontmatter = {
        "id": card_export["id"],
        "card_type": card_export["card_type"],
        "canonical_name": card_export["canonical_name"],
        "disambiguation_hint": card_export["disambiguation_hint"],
        "aliases": card_export["aliases"],
        "structured": card_export["structured"],
    }
    yaml_text = yaml.safe_dump(
        frontmatter,
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    )
    body = str(card_export.get("body_md", "") or "")
    if body:
        return f"---\n{yaml_text}---\n\n{body}"
    return f"---\n{yaml_text}---"


def export_cards_markdown(
    db: HeronDB,
    *,
    card_type: str | None = None,
    card_ids: list[str] | None = None,
) -> str:
    """Export matching private knowledge cards as multi-card Markdown with YAML frontmatter."""
    exported = [
        _serialize_card_for_export(c)
        for c in _select_cards_for_export(db, card_type=card_type, card_ids=card_ids)
    ]
    if not exported:
        return ""
    blocks = [_format_card_markdown(c) for c in exported]
    separator = f"\n\n{_MD_CARD_BOUNDARY}\n\n"
    return separator.join(blocks) + "\n"


def _parse_single_md_card(block: str, index: int) -> tuple[dict[str, Any], list[ValidationIssue]]:
    normalized = block.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    start = 0
    while start < len(lines) and not lines[start].strip():
        start += 1
    if start >= len(lines) or lines[start].strip() != "---":
        return {}, [
            ValidationIssue(
                level="error",
                path=f"cards[{index}]",
                code="INVALID_FRONTMATTER",
                message="Markdown card block must begin with YAML frontmatter delimiter '---'",
            )
        ]

    close_idx = -1
    for i in range(start + 1, len(lines)):
        if lines[i].strip() == "---":
            close_idx = i
            break
    if close_idx == -1:
        return {}, [
            ValidationIssue(
                level="error",
                path=f"cards[{index}]",
                code="INVALID_FRONTMATTER",
                message="Markdown card frontmatter is missing closing '---'",
            )
        ]

    yaml_src = "\n".join(lines[start + 1 : close_idx])
    try:
        meta = yaml.safe_load(yaml_src)
    except yaml.YAMLError as exc:
        return {}, [
            ValidationIssue(
                level="error",
                path=f"cards[{index}]",
                code="INVALID_YAML",
                message=f"Failed to parse YAML frontmatter: {exc}",
            )
        ]
    if not isinstance(meta, dict):
        return {}, [
            ValidationIssue(
                level="error",
                path=f"cards[{index}]",
                code="INVALID_FRONTMATTER",
                message="YAML frontmatter must be a mapping",
            )
        ]

    body_lines = lines[close_idx + 1 :]
    if body_lines and body_lines[0] == "":
        body_lines = body_lines[1:]
    body_md = "\n".join(body_lines)

    payload = dict(meta)
    payload["body_md"] = body_md
    return payload, []


def _split_markdown_card_blocks(md_text: str) -> list[str]:
    normalized = md_text.replace("\r\n", "\n").replace("\r", "\n")
    if _MD_CARD_BOUNDARY in normalized:
        raw_parts = normalized.split(_MD_CARD_BOUNDARY)
        blocks: list[str] = []
        for idx, part in enumerate(raw_parts):
            trimmed = part
            if idx > 0 and trimmed.startswith("\n\n"):
                trimmed = trimmed[2:]
            if idx < len(raw_parts) - 1 and trimmed.endswith("\n\n"):
                trimmed = trimmed[:-2]
            elif idx == len(raw_parts) - 1 and trimmed.endswith("\n"):
                trimmed = trimmed[:-1]
            if trimmed.strip():
                blocks.append(trimmed)
        return blocks

    # Fallback: support hand-authored multi-card Markdown without HTML boundary comments.
    lines = normalized.split("\n")
    starts: list[int] = []
    i = 0
    while i < len(lines):
        if lines[i].strip() == "---":
            j = i + 1
            while j < len(lines) and lines[j].strip() != "---":
                j += 1
            if j < len(lines):
                candidate_yaml = "\n".join(lines[i + 1 : j])
                try:
                    parsed = yaml.safe_load(candidate_yaml)
                except yaml.YAMLError:
                    parsed = None
                if isinstance(parsed, dict) and "canonical_name" in parsed:
                    starts.append(i)
                    i = j + 1
                    continue
        i += 1

    if not starts:
        return [normalized] if normalized.strip() else []

    blocks = []
    for k, start_line in enumerate(starts):
        end_line = starts[k + 1] if k + 1 < len(starts) else len(lines)
        block_lines = lines[start_line:end_line]
        while block_lines and not block_lines[-1].strip():
            block_lines.pop()
        blocks.append("\n".join(block_lines))
    return blocks


def import_cards_markdown(db: HeronDB, md_text: str) -> dict[str, Any]:
    """Validate and transactionally upsert cards from multi-card YAML-frontmatter Markdown."""
    if not isinstance(md_text, str):
        raise QuizValidationError(
            "Markdown import input must be a string",
            issues=[
                ValidationIssue(
                    level="error",
                    path="",
                    code="INVALID_IMPORT_FORMAT",
                    message="Expected Markdown string",
                )
            ],
        )
    if not md_text.strip():
        return {"total": 0, "created": 0, "updated": 0, "card_ids": [], "cards": []}

    blocks = _split_markdown_card_blocks(md_text)
    validated: list[QuizCardInput] = []
    all_issues: list[ValidationIssue] = []

    for idx, block in enumerate(blocks):
        raw_card, parse_issues = _parse_single_md_card(block, idx)
        if parse_issues:
            all_issues.extend(parse_issues)
            continue
        try:
            validated.append(_coerce_card_input(raw_card))
        except QuizValidationError as exc:
            for issue in exc.issues:
                path = f"cards[{idx}].{issue.path}" if issue.path else f"cards[{idx}]"
                all_issues.append(
                    ValidationIssue(
                        level=issue.level,
                        path=path,
                        code=issue.code,
                        message=issue.message,
                    )
                )

    if all_issues:
        raise QuizValidationError("One or more Markdown cards failed validation", issues=all_issues)

    return _import_validated_cards(db, validated)


# ---------------------------------------------------------------------------
# FastAPI Sub-Router (static routes registered BEFORE /{card_id})
# ---------------------------------------------------------------------------

cards_router = APIRouter(prefix="/cards", tags=["quiz-cards"])


def _raise_http_for_quiz_error(exc: Exception) -> None:
    if isinstance(exc, QuizNotFoundError):
        raise HTTPException(status_code=404, detail={"code": exc.code, "message": str(exc)}) from exc
    if isinstance(exc, QuizConflictError):
        raise HTTPException(
            status_code=409,
            detail={"code": exc.code, "message": str(exc), **exc.details},
        ) from exc
    if isinstance(exc, QuizValidationError):
        raise HTTPException(
            status_code=422,
            detail={"code": exc.code, "message": str(exc), **exc.details},
        ) from exc
    raise exc


@cards_router.get("")
def api_list_cards(
    card_type: str | None = Query(default=None),
    query: str | None = Query(default=None),
    limit: int = Query(default=100, ge=0, le=1000),
    offset: int = Query(default=0, ge=0),
) -> list[dict[str, Any]]:
    return list_cards(get_db(), card_type=card_type, query=query, limit=limit, offset=offset)


@cards_router.post("")
def api_create_card(payload: QuizCardInput) -> dict[str, Any]:
    try:
        return create_card(get_db(), payload)
    except (QuizValidationError, QuizConflictError, QuizNotFoundError) as exc:
        _raise_http_for_quiz_error(exc)
        raise


@cards_router.get("/resolve")
def api_resolve_card(
    alias: str = Query(...),
    card_type: str | None = Query(default=None),
    disambiguation_hint: str | None = Query(default=None),
) -> dict[str, Any]:
    res = resolve_card_by_alias(
        get_db(),
        alias,
        card_type=card_type,
        disambiguation_hint=disambiguation_hint,
    )
    return res.model_dump()


@cards_router.get("/export")
def api_export_cards(
    format: str = Query(default="json"),
    card_type: str | None = Query(default=None),
    card_ids: str | None = Query(default=None),
) -> Any:
    ids: list[str] | None = None
    if card_ids is not None and card_ids.strip():
        ids = [cid.strip() for cid in card_ids.split(",") if cid.strip()]

    fmt = format.strip().lower()
    if fmt == "json":
        return export_cards_json(get_db(), card_type=card_type, card_ids=ids)
    if fmt in ("md", "markdown"):
        md = export_cards_markdown(get_db(), card_type=card_type, card_ids=ids)
        return PlainTextResponse(content=md, media_type="text/markdown; charset=utf-8")
    raise HTTPException(
        status_code=422,
        detail={
            "code": "INVALID_EXPORT_FORMAT",
            "message": f"Unsupported export format {format!r}; expected 'json' or 'markdown'",
        },
    )


@cards_router.post("/import")
async def api_import_cards(request: Request) -> dict[str, Any]:
    db = get_db()
    content_type = (request.headers.get("content-type") or "").lower()
    try:
        if "markdown" in content_type or content_type.startswith("text/plain"):
            raw_bytes = await request.body()
            return import_cards_markdown(db, raw_bytes.decode("utf-8"))

        body = await request.json()
        if isinstance(body, dict) and str(body.get("format", "")).strip().lower() in (
            "md",
            "markdown",
        ):
            md_content = body.get("content", "")
            return import_cards_markdown(db, md_content)
        if isinstance(body, dict) and isinstance(body.get("markdown"), str) and "cards" not in body:
            return import_cards_markdown(db, body["markdown"])
        return import_cards_json(db, body)
    except UnicodeDecodeError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_ENCODING", "message": "Import body must be valid UTF-8"},
        ) from exc
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=422,
            detail={"code": "INVALID_JSON", "message": f"Malformed JSON body: {exc}"},
        ) from exc
    except (QuizValidationError, QuizConflictError, QuizNotFoundError) as exc:
        _raise_http_for_quiz_error(exc)
        raise


@cards_router.get("/{card_id}")
def api_get_card(card_id: str) -> dict[str, Any]:
    card = get_card(get_db(), card_id)
    if card is None:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": f"Card not found: {card_id}"}
        )
    return card


@cards_router.put("/{card_id}")
def api_update_card(card_id: str, payload: QuizCardInput) -> dict[str, Any]:
    try:
        return update_card(get_db(), card_id, payload)
    except (QuizValidationError, QuizConflictError, QuizNotFoundError) as exc:
        _raise_http_for_quiz_error(exc)
        raise


@cards_router.delete("/{card_id}")
def api_delete_card(card_id: str) -> dict[str, Any]:
    deleted = delete_card(get_db(), card_id)
    if not deleted:
        raise HTTPException(
            status_code=404, detail={"code": "NOT_FOUND", "message": f"Card not found: {card_id}"}
        )
    return {"ok": True, "id": card_id}
