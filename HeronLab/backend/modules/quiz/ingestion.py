"""Unified ingestion gate and audit log for Memory Quiz (M3-2 / ADR-008).

This module is the single write entry point for ``QuizImportPayload`` v1.
All producers (JSON package, JetPunk, wordbook OCR, controlled MCP) must pass
through :func:`validate_payload` / :func:`ingest_payload`.

Strict boundaries:
- Never imports from ``importers/*`` or other business modules.
- Never silently overwrites an existing deck.
- Commits SQLite writes and filesystem artifacts atomically with rollback on
  any database or disk error.
"""
from __future__ import annotations

import base64
import binascii
import json
import shutil
import sqlite3
import uuid
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError as PydanticValidationError

from backend.core.db import utc_now

from .repository import ensure_unique_slug
from .schema import (
    FLAG_REASONS,
    CONFLICT_POLICIES,
    INGEST_MODES,
    MAX_INLINE_ASSET_BYTES,
    IngestionResult,
    QuizAssetInput,
    QuizCardInput,
    QuizConflictError,
    QuizImportPayload,
    QuizIntegrityError,
    QuizValidationError,
    ValidationIssue,
    ValidationResult,
    format_asset_ref,
    normalize_alias,
    validate_item_payload_for_type,
    validate_relative_asset_ref,
)
from .storage import (
    quiz_shared_assets_root,
    quiz_workspaces_root,
    loses_letters,
    plain_slug,
    slugify_deck,
    write_deck_manifest,
)

from .flash_state import set_flag

if TYPE_CHECKING:
    from backend.core.db import HeronDB

_INTEGRITY_ERROR_CODES = frozenset(
    {
        "INVALID_ASSET_REF",
        "MISSING_ASSET",
        "ASSET_TOO_LARGE",
        "INVALID_ASSET_BASE64",
        "ASSET_PATH_ESCAPE",
        "MISSING_CARD_ID",
    }
)


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _loads_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def _format_pydantic_path(loc: tuple[Any, ...]) -> str:
    parts: list[str] = []
    for segment in loc:
        if isinstance(segment, int):
            if parts:
                parts[-1] = f"{parts[-1]}[{segment}]"
            else:
                parts.append(f"[{segment}]")
        else:
            parts.append(str(segment))
    return ".".join(parts)


def _is_asset_ref_error(path: str, message: str) -> bool:
    if path.endswith(".asset_ref") or path == "asset_ref":
        return True
    if path.startswith("assets[") and path.endswith(".ref"):
        return True
    lowered = message.lower()
    return any(
        token in lowered
        for token in (
            "asset reference",
            "illegal path segment",
            "forward slashes",
            "null byte",
            "external urls",
            "relative path",
        )
    )


def _parse_payload(
    payload_raw: QuizImportPayload | dict[str, Any],
) -> tuple[QuizImportPayload | None, list[ValidationIssue]]:
    if isinstance(payload_raw, QuizImportPayload):
        return payload_raw, []
    if not isinstance(payload_raw, dict):
        return None, [
            ValidationIssue(
                level="error",
                path="",
                code="INVALID_PAYLOAD_TYPE",
                message="Payload must be a JSON object or QuizImportPayload instance",
            )
        ]
    try:
        return QuizImportPayload.model_validate(payload_raw), []
    except PydanticValidationError as exc:
        issues: list[ValidationIssue] = []
        for err in exc.errors():
            path = _format_pydantic_path(err.get("loc", ()))
            msg = str(err.get("msg") or "Invalid value")
            code = (
                "INVALID_ASSET_REF"
                if _is_asset_ref_error(path, msg)
                else "SCHEMA_VALIDATION_ERROR"
            )
            issues.append(
                ValidationIssue(
                    level="error",
                    path=path,
                    code=code,
                    message=msg,
                )
            )
        return None, issues


def _raise_for_issues(issues: list[ValidationIssue]) -> None:
    if not issues:
        return
    summary_msg = "; ".join(f"{i.path or 'payload'}: {i.message}" for i in issues[:5])
    if any(i.code in _INTEGRITY_ERROR_CODES for i in issues):
        raise QuizIntegrityError(
            f"Quiz payload failed integrity checks: {summary_msg}",
            issues=issues,
        )
    raise QuizValidationError(
        f"Quiz payload failed validation: {summary_msg}",
        issues=issues,
    )


def _decode_asset_bytes(
    asset: QuizAssetInput, index: int
) -> tuple[bytes | None, list[ValidationIssue]]:
    issues: list[ValidationIssue] = []
    raw_bytes: bytes | None = None
    if asset.content_base64 is not None:
        try:
            raw_bytes = base64.b64decode(asset.content_base64, validate=True)
        except (ValueError, binascii.Error) as exc:
            issues.append(
                ValidationIssue(
                    level="error",
                    path=f"assets[{index}].content_base64",
                    code="INVALID_ASSET_BASE64",
                    message=f"Invalid base64 payload for asset {asset.ref!r}: {exc}",
                )
            )
            return None, issues
    elif asset.content_text is not None:
        raw_bytes = asset.content_text.encode("utf-8")

    if raw_bytes is not None and len(raw_bytes) > MAX_INLINE_ASSET_BYTES:
        issues.append(
            ValidationIssue(
                level="error",
                path=f"assets[{index}]",
                code="ASSET_TOO_LARGE",
                message=(
                    f"Inline asset {asset.ref!r} is {len(raw_bytes)} bytes, "
                    f"exceeding limit {MAX_INLINE_ASSET_BYTES} bytes"
                ),
            )
        )
        return None, issues
    return raw_bytes, issues


def _resolve_contained_path(base_root: Path, rel_path: str, *, asset_ref: str) -> Path:
    base_resolved = base_root.resolve()
    target = (base_resolved / PurePosixPath(rel_path)).resolve()
    if target == base_resolved or not target.is_relative_to(base_resolved):
        raise QuizIntegrityError(
            f"Asset path escapes target root: {asset_ref!r}",
            issues=[
                ValidationIssue(
                    level="error",
                    path="assets",
                    code="ASSET_PATH_ESCAPE",
                    message=f"Resolved asset path escapes allowed root: {asset_ref!r}",
                )
            ],
        )
    return target


def _shared_asset_exists(db: "HeronDB", rel_path: str, *, asset_ref: str) -> bool:
    shared_root = quiz_shared_assets_root(db)
    try:
        target = _resolve_contained_path(shared_root, rel_path, asset_ref=asset_ref)
    except QuizIntegrityError:
        return False
    return target.is_file()


def _load_existing_card_ids(conn: sqlite3.Connection, card_ids: set[str]) -> set[str]:
    if not card_ids:
        return set()
    placeholders = ", ".join("?" for _ in card_ids)
    rows = conn.execute(
        f"SELECT id FROM quiz_cards WHERE id IN ({placeholders})",
        tuple(card_ids),
    ).fetchall()
    return {str(r["id"]) for r in rows}


def _find_card_id_by_identity(
    conn: sqlite3.Connection,
    *,
    card_type: str,
    canonical_name: str,
    disambiguation_hint: str,
) -> str | None:
    row = conn.execute(
        """
        SELECT id FROM quiz_cards
        WHERE card_type = ? AND canonical_name = ? AND disambiguation_hint = ?
        LIMIT 1
        """,
        (card_type, canonical_name, disambiguation_hint),
    ).fetchone()
    return str(row["id"]) if row else None


def _upsert_card_tx(
    conn: sqlite3.Connection, card: QuizCardInput, now: str
) -> str:
    explicit_id = (card.id or "").strip()
    existing_id: str | None = None

    if explicit_id:
        row = conn.execute(
            "SELECT id FROM quiz_cards WHERE id = ?", (explicit_id,)
        ).fetchone()
        existing_id = str(row["id"]) if row else None
        card_id = explicit_id
    else:
        existing_id = _find_card_id_by_identity(
            conn,
            card_type=card.card_type,
            canonical_name=card.canonical_name,
            disambiguation_hint=card.disambiguation_hint,
        )
        card_id = existing_id or f"card-{uuid.uuid4().hex[:12]}"

    structured_json = json.dumps(card.structured or {}, ensure_ascii=False)
    if existing_id is not None:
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
                structured_json,
                card.body_md,
                now,
                card_id,
            ),
        )
    else:
        conn.execute(
            """
            INSERT INTO quiz_cards (
                id, card_type, canonical_name, disambiguation_hint,
                structured_json, body_md, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                card_id,
                card.card_type,
                card.canonical_name,
                card.disambiguation_hint,
                structured_json,
                card.body_md,
                now,
                now,
            ),
        )

    conn.execute("DELETE FROM quiz_card_aliases WHERE card_id = ?", (card_id,))
    for alias_raw, alias_norm, priority in card.normalized_aliases():
        conn.execute(
            """
            INSERT OR REPLACE INTO quiz_card_aliases (
                alias_norm, card_id, alias_raw, card_type, priority, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (alias_norm, card_id, alias_raw, card.card_type, priority, now),
        )
    return card_id


def _filter_alias_candidates(
    candidates: list[dict[str, Any]],
    *,
    card_type: str = "",
    disambiguation_hint: str = "",
) -> list[dict[str, Any]]:
    filtered = list(candidates)
    clean_type = (card_type or "").strip()
    if clean_type:
        filtered = [c for c in filtered if c.get("card_type") == clean_type]

    clean_hint = normalize_alias(disambiguation_hint)
    if len(filtered) > 1 and clean_hint:
        exact = [
            c
            for c in filtered
            if normalize_alias(str(c.get("disambiguation_hint") or "")) == clean_hint
        ]
        if exact:
            filtered = exact
        else:
            substr = [
                c
                for c in filtered
                if clean_hint in normalize_alias(str(c.get("disambiguation_hint") or ""))
            ]
            if substr:
                filtered = substr
    return filtered


def _query_alias_candidates_db(
    conn: sqlite3.Connection, alias_norm: str
) -> list[dict[str, Any]]:
    if not alias_norm:
        return []
    rows = conn.execute(
        """
        SELECT c.id, c.card_type, c.canonical_name, c.disambiguation_hint,
               MAX(a.priority) AS priority
        FROM quiz_card_aliases a
        JOIN quiz_cards c ON c.id = a.card_id
        WHERE a.alias_norm = ?
        GROUP BY c.id
        ORDER BY priority DESC, c.canonical_name ASC, c.id ASC
        """,
        (alias_norm,),
    ).fetchall()
    return [dict(r) for r in rows]


def _resolve_alias_with_payload(
    conn: sqlite3.Connection,
    alias_raw: str,
    *,
    card_type: str = "",
    disambiguation_hint: str = "",
    payload_cards: list[QuizCardInput] | None = None,
) -> tuple[str | None, bool, list[dict[str, Any]]]:
    """Resolve an alias against ``quiz_card_aliases`` plus optional in-payload cards.

    Returns ``(matched_card_id, ambiguous, candidates)``.
    """
    alias_norm = normalize_alias(alias_raw)
    if not alias_norm:
        return None, False, []

    merged: dict[str, dict[str, Any]] = {}
    for row in _query_alias_candidates_db(conn, alias_norm):
        merged[str(row["id"])] = row

    for idx, card in enumerate(payload_cards or ()):
        norms = {norm for _raw, norm, _prio in card.normalized_aliases()}
        if alias_norm not in norms:
            continue
        explicit_id = (card.id or "").strip()
        if explicit_id:
            key = explicit_id
        else:
            existing_id = _find_card_id_by_identity(
                conn,
                card_type=card.card_type,
                canonical_name=card.canonical_name,
                disambiguation_hint=card.disambiguation_hint,
            )
            key = existing_id or f"payload-card-{idx}"
        merged[key] = {
            "id": key,
            "card_type": card.card_type,
            "canonical_name": card.canonical_name,
            "disambiguation_hint": card.disambiguation_hint,
        }

    candidates = _filter_alias_candidates(
        list(merged.values()),
        card_type=card_type,
        disambiguation_hint=disambiguation_hint,
    )
    if len(candidates) == 1:
        return str(candidates[0]["id"]), False, candidates
    if len(candidates) > 1:
        return None, True, candidates
    return None, False, []


def _item_lookup_term(item: Any) -> str:
    card_ref = str(item.card_ref or "").strip()
    if card_ref:
        return card_ref
    if str(item.card_type or "").strip():
        return str(item.answer_canonical or "").strip()
    return ""


def _find_conflicting_decks(
    conn: sqlite3.Connection,
    *,
    base_slug: str,
    source_type: str,
    source_ref: str,
    title: str,
    named: str,
) -> list[dict[str, Any]]:
    """Decks that are this one already: same folder name, origin or (see below) title.

    ``named`` is what the slug was made from. When it cannot be spelt in a folder name the deck
    may also be one saved under the old, letter-less name, which only its title tells apart.
    """
    clauses, values = ["slug = ?"], [base_slug]
    clean_source_type = (source_type or "").strip()
    clean_source_ref = (source_ref or "").strip()
    if clean_source_type and clean_source_ref:
        clauses.append("(source_type = ? AND source_ref = ?)")
        values += [clean_source_type, clean_source_ref]
    if loses_letters(named):
        old = plain_slug(named)
        clauses.append("(TRIM(title) = ? AND (slug = ? OR slug LIKE ?))")
        values += [(title or "").strip(), old, f"{old}-%"]
    rows = conn.execute(
        f"SELECT * FROM quiz_decks WHERE {' OR '.join(clauses)} "
        "ORDER BY version DESC, created_at DESC",
        values,
    ).fetchall()
    return [dict(r) for r in rows]


def _allocate_next_version_slug(
    db: "HeronDB",
    conn: sqlite3.Connection,
    base_slug: str,
    conflicts: list[dict[str, Any]],
) -> tuple[str, int]:
    max_ver = max(int(r.get("version") or 1) for r in conflicts)
    # Also consider existing "<base_slug>-v<N>" rows even when source_ref is empty.
    prefix = f"{base_slug}-v"
    rows = conn.execute(
        "SELECT slug, version FROM quiz_decks WHERE slug LIKE ?",
        (f"{prefix}%",),
    ).fetchall()
    for row in rows:
        slug_val = str(row["slug"])
        suffix = slug_val[len(prefix) :]
        if suffix.isdigit():
            max_ver = max(max_ver, int(suffix), int(row["version"] or 1))
    next_version = max_ver + 1
    root = quiz_workspaces_root(db)
    while True:
        candidate = f"{base_slug}-v{next_version}"
        exists_db = (
            conn.execute(
                "SELECT 1 FROM quiz_decks WHERE slug = ?", (candidate,)
            ).fetchone()
            is not None
        )
        if not exists_db and not (root / candidate).exists():
            return candidate, next_version
        next_version += 1


def _safe_extract_source_ref(payload_raw: QuizImportPayload | dict[str, Any]) -> str:
    if isinstance(payload_raw, QuizImportPayload):
        return payload_raw.deck.source_ref
    if isinstance(payload_raw, dict):
        deck = payload_raw.get("deck")
        if isinstance(deck, dict):
            return str(deck.get("source_ref") or "").strip()
    return ""


def _record_audit_best_effort(
    db: "HeronDB",
    *,
    channel: str,
    tool_name: str = "",
    source_ref: str = "",
    conflict_policy: str = "",
    deck_id: str = "",
    result: str,
    summary: dict[str, Any] | None = None,
) -> str:
    try:
        return record_import_audit(
            db,
            channel=channel,
            tool_name=tool_name,
            source_ref=source_ref,
            conflict_policy=conflict_policy,
            deck_id=deck_id,
            result=result,
            summary=summary,
        )
    except Exception:
        return ""


def _cleanup_written_artifacts(
    *,
    created_deck_dir: bool,
    deck_dir: Path | None,
    created_files: list[Path],
    created_dirs: list[Path],
    overwritten_backups: list[tuple[Path, bytes]],
) -> None:
    if created_deck_dir and deck_dir is not None and deck_dir.exists():
        shutil.rmtree(deck_dir, ignore_errors=True)
    for target, old_bytes in reversed(overwritten_backups):
        try:
            target.write_bytes(old_bytes)
        except OSError:
            pass
    for path in reversed(created_files):
        if created_deck_dir and deck_dir is not None and path.is_relative_to(deck_dir):
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    for directory in reversed(created_dirs):
        if created_deck_dir and deck_dir is not None and (
            directory == deck_dir or directory.is_relative_to(deck_dir)
        ):
            continue
        try:
            directory.rmdir()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Public Audit API
# ---------------------------------------------------------------------------


def record_import_audit(
    db: "HeronDB",
    *,
    channel: str,
    tool_name: str = "",
    source_ref: str = "",
    conflict_policy: str = "",
    deck_id: str = "",
    result: str,
    summary: dict[str, Any] | None = None,
) -> str:
    """Append an audit log row to ``quiz_import_audits`` and return its id."""
    audit_id = f"audit-{uuid.uuid4().hex[:12]}"
    now = utc_now()
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO quiz_import_audits (
                id, channel, tool_name, source_ref, conflict_policy,
                deck_id, result, summary_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                audit_id,
                str(channel or "api").strip() or "api",
                str(tool_name or "").strip(),
                str(source_ref or "").strip(),
                str(conflict_policy or "").strip(),
                str(deck_id or "").strip(),
                str(result or "").strip(),
                json.dumps(summary or {}, ensure_ascii=False),
                now,
            ),
        )
    return audit_id


def list_import_audits(db: "HeronDB", *, limit: int = 50) -> list[dict[str, Any]]:
    """List recent import audit records newest-first."""
    safe_limit = max(1, min(int(limit or 50), 500))
    with db.connect() as conn:
        rows = conn.execute(
            """
            SELECT * FROM quiz_import_audits
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?
            """,
            (safe_limit,),
        ).fetchall()
    result: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["summary"] = _loads_dict(item.pop("summary_json", "{}"))
        result.append(item)
    return result


# ---------------------------------------------------------------------------
# Public Validation & Ingestion Gate
# ---------------------------------------------------------------------------


def validate_payload(
    db: "HeronDB",
    payload_raw: QuizImportPayload | dict[str, Any],
) -> ValidationResult:
    """Validate a ``QuizImportPayload`` v1 without writing to DB or disk."""
    payload, parse_issues = _parse_payload(payload_raw)
    if payload is None:
        return ValidationResult(
            valid=False,
            errors=parse_issues,
            warnings=[],
            summary={"error_count": len(parse_issues), "warning_count": 0},
        )

    errors: list[ValidationIssue] = []
    warnings: list[ValidationIssue] = []

    declared_assets: set[str] = set()
    for a_idx, asset in enumerate(payload.assets):
        try:
            scope, rel = validate_relative_asset_ref(asset.ref)
            canonical = format_asset_ref(asset.scope or scope, rel)
            declared_assets.add(canonical)
        except ValueError as exc:
            errors.append(
                ValidationIssue(
                    level="error",
                    path=f"assets[{a_idx}].ref",
                    code="INVALID_ASSET_REF",
                    message=str(exc),
                )
            )
            continue
        _raw_bytes, asset_issues = _decode_asset_bytes(asset, a_idx)
        for issue in asset_issues:
            (errors if issue.level == "error" else warnings).append(issue)

    payload_card_ids = {
        (c.id or "").strip() for c in payload.cards if (c.id or "").strip()
    }
    explicit_item_card_ids = {
        (it.card_id or "").strip() for it in payload.items if (it.card_id or "").strip()
    }

    for i_idx, item in enumerate(payload.items):
        flag = (item.payload or {}).get("flash_flag")
        if flag is None:
            continue
        reasons = flag.get("reasons", []) if isinstance(flag, dict) else None
        if not isinstance(reasons, list) or any(r not in FLAG_REASONS for r in reasons):
            errors.append(
                ValidationIssue(
                    level="error",
                    path=f"items[{i_idx}].payload.flash_flag",
                    code="INVALID_FLAG",
                    message=f"flash_flag must be {{reasons, note}} with reasons from {list(FLAG_REASONS)}",
                )
            )

    # So must the page crops an item shows on its back.
    for i_idx, item in enumerate(payload.items):
        crops = (item.payload or {}).get("explanation_images")
        if crops is None:
            continue
        path = f"items[{i_idx}].payload.explanation_images"
        if not isinstance(crops, list):
            errors.append(
                ValidationIssue(
                    level="error",
                    path=path,
                    code="INVALID_ASSET_REF",
                    message="explanation_images must be a list of asset references",
                )
            )
            continue
        for j, raw in enumerate(crops):
            try:
                scope, rel = validate_relative_asset_ref(raw if isinstance(raw, str) else "")
            except ValueError as exc:
                errors.append(
                    ValidationIssue(
                        level="error", path=f"{path}[{j}]", code="INVALID_ASSET_REF", message=str(exc)
                    )
                )
                continue
            ref = format_asset_ref(scope, rel)
            if ref not in declared_assets and not (
                scope == "shared" and _shared_asset_exists(db, rel, asset_ref=ref)
            ):
                errors.append(
                    ValidationIssue(
                        level="error",
                        path=f"{path}[{j}]",
                        code="MISSING_ASSET",
                        message=f"Explanation picture {ref!r} is missing from payload.assets",
                    )
                )

    # Card pictures must come with the package (or already be shared on disk).
    for c_idx, card in enumerate(payload.cards):
        images = card.structured.get("images")
        for i_idx, image in enumerate(images if isinstance(images, list) else []):
            path = f"cards[{c_idx}].structured.images[{i_idx}].ref"
            try:
                scope, rel = validate_relative_asset_ref(str((image or {}).get("ref") or ""))
            except (ValueError, AttributeError) as exc:
                errors.append(
                    ValidationIssue(level="error", path=path, code="INVALID_ASSET_REF", message=str(exc))
                )
                continue
            ref = format_asset_ref(scope, rel)
            if ref not in declared_assets and not (
                scope == "shared" and _shared_asset_exists(db, rel, asset_ref=ref)
            ):
                errors.append(
                    ValidationIssue(
                        level="error",
                        path=path,
                        code="MISSING_ASSET",
                        message=f"Card picture {ref!r} is missing from payload.assets",
                    )
                )

    with db.connect() as conn:
        existing_card_ids = _load_existing_card_ids(conn, explicit_item_card_ids)
        for idx, item in enumerate(payload.items):
            for issue in validate_item_payload_for_type(
                payload.deck.question_type, item, idx
            ):
                (errors if issue.level == "error" else warnings).append(issue)

            if item.asset_ref:
                try:
                    scope, rel = validate_relative_asset_ref(item.asset_ref)
                    canonical_ref = format_asset_ref(scope, rel)
                except ValueError as exc:
                    errors.append(
                        ValidationIssue(
                            level="error",
                            path=f"items[{idx}].asset_ref",
                            code="INVALID_ASSET_REF",
                            message=str(exc),
                        )
                    )
                else:
                    if scope == "chem":
                        continue
                    in_payload = canonical_ref in declared_assets
                    on_shared_disk = scope == "shared" and _shared_asset_exists(
                        db, rel, asset_ref=canonical_ref
                    )
                    if not (in_payload or on_shared_disk):
                        errors.append(
                            ValidationIssue(
                                level="error",
                                path=f"items[{idx}].asset_ref",
                                code="MISSING_ASSET",
                                message=(
                                    f"Referenced asset {canonical_ref!r} is missing from "
                                    "payload.assets"
                                    + (
                                        " and shared quiz assets directory"
                                        if scope == "shared"
                                        else ""
                                    )
                                ),
                            )
                        )

            explicit_card_id = (item.card_id or "").strip()
            if explicit_card_id:
                if (
                    explicit_card_id not in existing_card_ids
                    and explicit_card_id not in payload_card_ids
                ):
                    errors.append(
                        ValidationIssue(
                            level="error",
                            path=f"items[{idx}].card_id",
                            code="MISSING_CARD_ID",
                            message=(
                                f"Referenced card_id {explicit_card_id!r} does not exist "
                                "in quiz_cards or payload.cards"
                            ),
                        )
                    )
            else:
                lookup_term = _item_lookup_term(item)
                if lookup_term:
                    _matched, ambiguous, candidates = _resolve_alias_with_payload(
                        conn,
                        lookup_term,
                        card_type=item.card_type,
                        disambiguation_hint=item.disambiguation_hint,
                        payload_cards=payload.cards,
                    )
                    if ambiguous:
                        path = (
                            f"items[{idx}].card_ref"
                            if (item.card_ref or "").strip()
                            else f"items[{idx}].answer_canonical"
                        )
                        cand_names = ", ".join(
                            f"{c.get('canonical_name')} ({c.get('disambiguation_hint') or c.get('card_type')})"
                            for c in candidates[:5]
                        )
                        warnings.append(
                            ValidationIssue(
                                level="warning",
                                path=path,
                                code="AMBIGUOUS_CARD_ALIAS",
                                message=(
                                    f"Alias {lookup_term!r} matches {len(candidates)} cards "
                                    f"without disambiguation: {cand_names}"
                                ),
                            )
                        )

    return ValidationResult(
        valid=len(errors) == 0,
        errors=errors,
        warnings=warnings,
        summary={
            "title": payload.deck.title,
            "slug": slugify_deck(payload.deck.slug or payload.deck.title),
            "question_type": payload.deck.question_type,
            "item_count": len(payload.items),
            "card_count": len(payload.cards),
            "asset_count": len(payload.assets),
            "error_count": len(errors),
            "warning_count": len(warnings),
        },
    )


def ingest_payload(
    db: "HeronDB",
    payload_raw: QuizImportPayload | dict[str, Any],
    *,
    mode: str = "draft",
    conflict_policy: str = "reject",
    channel: str = "api",
    tool_name: str = "",
) -> IngestionResult:
    """Single write gate for drafting or committing a ``QuizImportPayload`` v1."""
    clean_mode = str(mode or "").strip()
    if clean_mode not in INGEST_MODES:
        raise QuizValidationError(
            f"Unsupported ingestion mode {clean_mode!r}; expected one of {INGEST_MODES}"
        )
    clean_policy = str(conflict_policy or "").strip()
    if clean_policy not in CONFLICT_POLICIES:
        raise QuizValidationError(
            f"Unsupported conflict_policy {clean_policy!r}; expected one of {CONFLICT_POLICIES}"
        )

    source_ref_hint = _safe_extract_source_ref(payload_raw)
    validation = validate_payload(db, payload_raw)
    if not validation.valid:
        _record_audit_best_effort(
            db,
            channel=channel,
            tool_name=tool_name,
            source_ref=source_ref_hint,
            conflict_policy=clean_policy,
            result="failed",
            summary={
                "mode": clean_mode,
                "reason": "validation_failed",
                "error_count": len(validation.errors),
                "warning_count": len(validation.warnings),
            },
        )
        _raise_for_issues(validation.errors)

    payload = (
        payload_raw
        if isinstance(payload_raw, QuizImportPayload)
        else QuizImportPayload.model_validate(payload_raw)
    )

    if clean_mode == "draft":
        draft_id = f"draft-{uuid.uuid4().hex[:12]}"
        now = utc_now()
        with db.connect() as conn:
            conn.execute(
                """
                INSERT INTO quiz_drafts (
                    id, source_type, title, payload_json, warnings_json,
                    status, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)
                """,
                (
                    draft_id,
                    payload.deck.source_type,
                    payload.deck.title,
                    json.dumps(payload.model_dump(mode="json"), ensure_ascii=False),
                    json.dumps(
                        [w.model_dump() for w in validation.warnings],
                        ensure_ascii=False,
                    ),
                    now,
                    now,
                ),
            )
        audit_id = record_import_audit(
            db,
            channel=channel,
            tool_name=tool_name,
            source_ref=payload.deck.source_ref,
            conflict_policy=clean_policy,
            result="drafted",
            summary={
                "draft_id": draft_id,
                "title": payload.deck.title,
                "item_count": len(payload.items),
                "card_count": len(payload.cards),
                "warning_count": len(validation.warnings),
            },
        )
        return IngestionResult(
            mode="draft",
            status="pending",
            draft_id=draft_id,
            audit_id=audit_id,
            slug=slugify_deck(payload.deck.slug or payload.deck.title),
            version=int(payload.deck.version or 1),
            warnings=validation.warnings,
        )

    # Pre-decode inline assets before opening DB write transaction.
    assets_to_write: list[tuple[str, str, bytes]] = []
    for a_idx, asset in enumerate(payload.assets):
        scope, rel = validate_relative_asset_ref(asset.ref)
        final_scope = asset.scope or scope
        raw_bytes, asset_issues = _decode_asset_bytes(asset, a_idx)
        if asset_issues:
            _record_audit_best_effort(
                db,
                channel=channel,
                tool_name=tool_name,
                source_ref=payload.deck.source_ref,
                conflict_policy=clean_policy,
                result="failed",
                summary={"mode": "commit", "reason": "asset_decode_failed"},
            )
            _raise_for_issues(asset_issues)
        if raw_bytes is not None:
            assets_to_write.append((final_scope, rel, raw_bytes))

    base_slug = slugify_deck(payload.deck.slug or payload.deck.title)
    now = utc_now()

    deck_id = f"deck-{uuid.uuid4().hex[:8]}"
    final_slug = base_slug
    final_version = int(payload.deck.version or 1)
    deck_dir: Path | None = None
    created_deck_dir = False
    created_files: list[Path] = []
    created_dirs: list[Path] = []
    overwritten_backups: list[tuple[Path, bytes]] = []
    cards_upserted = 0
    cards_linked = 0
    items_imported = 0

    # Opens its own connection, so it must run before the write transaction: a large
    # deck spills SQLite's cache, which locks out every other reader.
    shared_root = quiz_shared_assets_root(db)

    try:
        with db.connect() as conn:
            conflicts = _find_conflicting_decks(
                conn,
                base_slug=base_slug,
                source_type=payload.deck.source_type,
                source_ref=payload.deck.source_ref,
                title=payload.deck.title,
                named=payload.deck.slug or payload.deck.title,
            )
            if conflicts:
                primary = conflicts[0]
                if clean_policy == "reject":
                    conflict_err = QuizConflictError(
                        f"Deck conflict detected for slug={base_slug!r} "
                        f"(existing deck_id={primary['id']!r}); refusing silent overwrite",
                        existing_deck_id=str(primary["id"]),
                        slug=base_slug,
                        conflict_policy="reject",
                        existing_title=str(primary["title"]),
                    )
                    # Record rejected audit after exiting this read-only transaction.
                    raise conflict_err
                if clean_policy == "create_new":
                    final_slug = ensure_unique_slug(db, base_slug)
                    final_version = 1
                else:  # new_version
                    final_slug, final_version = _allocate_next_version_slug(
                        db, conn, base_slug, conflicts
                    )

            deck_dir = quiz_workspaces_root(db) / final_slug
            tags_list = [str(t).strip() for t in payload.deck.tags if str(t).strip()]
            meta_dict = dict(payload.deck.meta or {})
            deck_row = {
                "id": deck_id,
                "slug": final_slug,
                "title": payload.deck.title,
                "description": (payload.deck.description or "").strip(),
                "question_type": payload.deck.question_type,
                "source_type": payload.deck.source_type,
                "source_ref": (payload.deck.source_ref or "").strip(),
                "version": final_version,
                "workspace_path": str(deck_dir),
                "tags": tags_list,
                "status": "active",
                "meta": meta_dict,
            }

            conn.execute(
                """
                INSERT INTO quiz_decks (
                    id, slug, title, description, question_type, source_type,
                    source_ref, version, workspace_path, tags_json, status,
                    meta_json, folder_id, sort_order, created_at, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'active', ?, '', 0, ?, ?)
                """,
                (
                    deck_id,
                    final_slug,
                    deck_row["title"],
                    deck_row["description"],
                    deck_row["question_type"],
                    deck_row["source_type"],
                    deck_row["source_ref"],
                    final_version,
                    str(deck_dir),
                    json.dumps(tags_list, ensure_ascii=False),
                    json.dumps(meta_dict, ensure_ascii=False),
                    now,
                    now,
                ),
            )

            for card in payload.cards:
                _upsert_card_tx(conn, card, now)
                cards_upserted += 1

            used_item_ids: set[str] = set()
            for item in payload.items:
                explicit_item_id = (item.id or "").strip()
                if explicit_item_id and explicit_item_id not in used_item_ids:
                    exists = conn.execute(
                        "SELECT 1 FROM quiz_items WHERE id = ?", (explicit_item_id,)
                    ).fetchone()
                    item_id = (
                        f"item-{uuid.uuid4().hex[:12]}"
                        if (exists is not None or bool(conflicts))
                        else explicit_item_id
                    )
                else:
                    item_id = f"item-{uuid.uuid4().hex[:12]}"
                used_item_ids.add(item_id)

                resolved_card_id = ""
                if (item.card_id or "").strip():
                    resolved_card_id = item.card_id.strip()
                    cards_linked += 1
                else:
                    lookup_term = _item_lookup_term(item)
                    if lookup_term:
                        matched, ambiguous, _cands = _resolve_alias_with_payload(
                            conn,
                            lookup_term,
                            card_type=item.card_type,
                            disambiguation_hint=item.disambiguation_hint,
                            payload_cards=None,
                        )
                        if matched and not ambiguous:
                            resolved_card_id = matched
                            cards_linked += 1

                item_payload = dict(item.payload or {})
                flag = item_payload.pop("flash_flag", None)
                if flag is not None:
                    set_flag(
                        conn, deck_id, item_id, list(flag.get("reasons") or []), str(flag.get("note") or "")
                    )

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
                        item_id,
                        deck_id,
                        (item.section_title or "").strip(),
                        int(item.section_order),
                        int(item.item_order),
                        item.prompt,
                        item.answer_canonical,
                        json.dumps(list(item.aliases or []), ensure_ascii=False),
                        json.dumps(item_payload, ensure_ascii=False),
                        item.asset_ref or "",
                        resolved_card_id,
                        now,
                        now,
                    ),
                )
                items_imported += 1

            # Filesystem writes happen inside the transaction context so any
            # OS/IO error rolls back SQLite automatically.
            if not deck_dir.exists():
                deck_dir.mkdir(parents=True, exist_ok=True)
                created_deck_dir = True
            assets_dir = deck_dir / "assets"
            if not assets_dir.exists():
                assets_dir.mkdir(parents=True, exist_ok=True)
                created_dirs.append(assets_dir)

            manifest_path = write_deck_manifest(deck_dir, deck_row)
            created_files.append(manifest_path)

            for scope, rel, raw_bytes in assets_to_write:
                root = shared_root if scope == "shared" else assets_dir
                target = _resolve_contained_path(
                    root, rel, asset_ref=format_asset_ref(scope, rel)
                )
                # Track newly created intermediate directories for clean rollback.
                to_create: list[Path] = []
                cur = target.parent
                while not cur.exists():
                    to_create.append(cur)
                    if cur == root.resolve():
                        break
                    cur = cur.parent
                for directory in reversed(to_create):
                    directory.mkdir(parents=True, exist_ok=True)
                    created_dirs.append(directory)

                if target.exists():
                    overwritten_backups.append((target, target.read_bytes()))
                else:
                    created_files.append(target)
                target.write_bytes(raw_bytes)

    except QuizConflictError as exc:
        _record_audit_best_effort(
            db,
            channel=channel,
            tool_name=tool_name,
            source_ref=payload.deck.source_ref,
            conflict_policy=clean_policy,
            deck_id=exc.existing_deck_id,
            result="rejected",
            summary={
                "slug": base_slug,
                "existing_deck_id": exc.existing_deck_id,
                "reason": "deck_conflict",
            },
        )
        raise
    except Exception as exc:
        _cleanup_written_artifacts(
            created_deck_dir=created_deck_dir,
            deck_dir=deck_dir,
            created_files=created_files,
            created_dirs=created_dirs,
            overwritten_backups=overwritten_backups,
        )
        _record_audit_best_effort(
            db,
            channel=channel,
            tool_name=tool_name,
            source_ref=payload.deck.source_ref,
            conflict_policy=clean_policy,
            result="failed",
            summary={
                "mode": "commit",
                "slug": final_slug,
                "error_type": type(exc).__name__,
                "error": str(exc)[:300],
            },
        )
        raise

    audit_id = record_import_audit(
        db,
        channel=channel,
        tool_name=tool_name,
        source_ref=payload.deck.source_ref,
        conflict_policy=clean_policy,
        deck_id=deck_id,
        result="committed",
        summary={
            "slug": final_slug,
            "version": final_version,
            "items_imported": items_imported,
            "cards_upserted": cards_upserted,
            "cards_linked": cards_linked,
            "warning_count": len(validation.warnings),
        },
    )
    return IngestionResult(
        mode="commit",
        status="committed",
        deck_id=deck_id,
        slug=final_slug,
        version=final_version,
        audit_id=audit_id,
        items_imported=items_imported,
        cards_upserted=cards_upserted,
        cards_linked=cards_linked,
        warnings=validation.warnings,
    )
