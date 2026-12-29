"""Shared cross-module knowledge mapping repository (ADR-007).

All reads and writes to the ``knowledge_mappings`` table MUST go through this module
so that material modules (textbook, future past_papers) and target modules (syllabus,
future knowledge graph) share one authoritative mapping contract without direct SQL.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any, Iterable

from .db import HeronDB, utc_now

VALID_SOURCE_TYPES: frozenset[str] = frozenset({"textbook_toc", "textbook_kp", "question_part"})
VALID_TARGET_TYPES: frozenset[str] = frozenset({"syllabus_point", "kg_entry"})
VALID_MATCH_LEVELS: frozenset[str] = frozenset({"coarse", "refined", "direct"})
VALID_ROLES: frozenset[str] = frozenset({"primary", "secondary", "example", "prerequisite"})
VALID_STATUSES: frozenset[str] = frozenset({"suggested", "confirmed", "stale", "rejected"})

_STATUS_PRIORITY: dict[str, int] = {
    "rejected": 0,
    "stale": 1,
    "suggested": 2,
    "confirmed": 3,
}


# ``evidence`` says who confirmed a mapping. Without the mark it was the user, as in all rows from
# before there was one. ``no_auto`` stays on a pair the user had rejected or taken back.
AUTO = "auto"


def is_auto(row: dict[str, Any]) -> bool:
    """Whether a mapping was confirmed by the rule, not by the user."""
    return row["status"] == "confirmed" and row["evidence"].get("confirmed_by") == AUTO


def after_decision(row: dict[str, Any], status: str) -> dict[str, Any]:
    """The evidence of a mapping once the user has given it this status."""
    evidence = {k: v for k, v in row["evidence"].items() if k != "confirmed_by"}
    if status == "suggested" and row["status"] in ("confirmed", "rejected"):
        evidence["no_auto"] = True
    return evidence


def _merge_evidence(
    old: dict[str, Any], old_is_auto: bool, new: dict[str, Any], status: str, kept: bool
) -> tuple[dict[str, Any], str]:
    """What replaces the evidence of a row. The user's word outlives every later proposal."""
    if old.get("no_auto"):
        new["no_auto"] = True
    if kept and not old_is_auto:
        new.pop("confirmed_by", None)
    if new.get("no_auto") and new.pop("confirmed_by", None) and status == "confirmed":
        status = "suggested"
    return new, status


def _parse_evidence(raw: Any) -> dict[str, Any]:
    if raw is None or raw == "":
        return {}
    if isinstance(raw, dict):
        return dict(raw)
    if isinstance(raw, str):
        try:
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
        except (json.JSONDecodeError, TypeError):
            return {}
    return {}


def _serialize_evidence(item: dict[str, Any]) -> str:
    if "evidence" in item and item["evidence"] is not None:
        ev = _parse_evidence(item["evidence"])
    elif "evidence_json" in item and item["evidence_json"] is not None:
        ev = _parse_evidence(item["evidence_json"])
    else:
        ev = {}
    return json.dumps(ev, ensure_ascii=False)


def _mapping_row(row: sqlite3.Row) -> dict[str, Any]:
    data = dict(row)
    data["evidence"] = _parse_evidence(data.pop("evidence_json", "{}"))
    return data


def _require_non_empty(value: Any, field: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise ValueError(f"{field} is required and cannot be empty")
    return text


def _source_types() -> frozenset[str]:
    """The known types and those of any module that offers material."""
    from .materials import list_sources

    return VALID_SOURCE_TYPES | {source.mapping_source_type for _, source in list_sources()}


def _target_types() -> frozenset[str]:
    from .module_registry import list_modules

    return VALID_TARGET_TYPES | {m.mapping_target.target_type for m in list_modules() if m.mapping_target}


def _validate_enum(value: Any, allowed: frozenset[str], field: str) -> str:
    text = str(value or "").strip()
    if text not in allowed:
        raise ValueError(f"Invalid {field}: {text!r}. Expected one of {sorted(allowed)}")
    return text


def _chapter_sort_key(ch_no: str) -> tuple[int, int, str]:
    text = str(ch_no or "").strip()
    if text.isdigit():
        return (0, int(text), text)
    return (1, 0, text.casefold())


def get_mapping(db: HeronDB, mapping_id: str) -> dict[str, Any] | None:
    """Return a single mapping by ID, or None if not found."""
    mid = str(mapping_id or "").strip()
    if not mid:
        return None
    with db.connect() as conn:
        row = conn.execute(
            "SELECT * FROM knowledge_mappings WHERE id = ?",
            (mid,),
        ).fetchone()
    return _mapping_row(row) if row else None


def upsert_mappings(
    db: HeronDB,
    items: Iterable[dict[str, Any]],
    *,
    preserve_rejected: bool = True,
    preserve_confirmed: bool = True,
) -> dict[str, Any]:
    """Insert or update mapping records atomically using natural key (source_type, source_id, target_type, target_id).

    Conflict rules on existing rows:
    - If ``preserve_rejected`` is True and the existing row is ``rejected``, status remains ``rejected``
      (rejected mappings never auto-revive on re-mapping).
    - Else if ``preserve_confirmed`` is True and the user ``confirmed`` the existing row with the same
      ``source_version``, status remains ``confirmed``. What was confirmed automatically is written anew.
    - Otherwise the incoming ``status`` (default ``suggested``) is applied.
    """
    normalized: list[dict[str, Any]] = []
    for raw in items:
        source_type = _validate_enum(raw.get("source_type"), _source_types(), "source_type")
        source_workspace_id = _require_non_empty(raw.get("source_workspace_id"), "source_workspace_id")
        source_id = _require_non_empty(raw.get("source_id"), "source_id")
        source_version = str(raw.get("source_version") or "").strip()
        source_chapter_no = str(raw.get("source_chapter_no") if raw.get("source_chapter_no") is not None else "").strip()
        target_type = _validate_enum(raw.get("target_type"), _target_types(), "target_type")
        target_scope_id = str(raw.get("target_scope_id") or "").strip()
        target_id = _require_non_empty(raw.get("target_id"), "target_id")
        match_level = _validate_enum(raw.get("match_level"), VALID_MATCH_LEVELS, "match_level")
        role = _validate_enum(raw.get("role") or "primary", VALID_ROLES, "role")
        status = _validate_enum(raw.get("status") or "suggested", VALID_STATUSES, "status")
        evidence_json = _serialize_evidence(raw)
        explicit_id = str(raw.get("id") or "").strip()
        normalized.append(
            {
                "id": explicit_id,
                "source_type": source_type,
                "source_workspace_id": source_workspace_id,
                "source_id": source_id,
                "source_version": source_version,
                "source_chapter_no": source_chapter_no,
                "target_type": target_type,
                "target_scope_id": target_scope_id,
                "target_id": target_id,
                "match_level": match_level,
                "role": role,
                "status": status,
                "evidence_json": evidence_json,
            }
        )

    if not normalized:
        return {"created": 0, "updated": 0, "total": 0, "items": []}

    now = utc_now()
    created = 0
    updated = 0
    saved_ids: list[str] = []
    seen_ids: set[str] = set()

    with db.connect() as conn:
        for entry in normalized:
            existing = conn.execute(
                """
                SELECT * FROM knowledge_mappings
                WHERE source_type = ? AND source_id = ? AND target_type = ? AND target_id = ?
                """,
                (
                    entry["source_type"],
                    entry["source_id"],
                    entry["target_type"],
                    entry["target_id"],
                ),
            ).fetchone()

            if existing is None:
                mid = entry["id"] or f"km-{uuid.uuid4().hex[:12]}"
                conn.execute(
                    """
                    INSERT INTO knowledge_mappings (
                        id, source_type, source_workspace_id, source_id, source_version,
                        source_chapter_no, target_type, target_scope_id, target_id,
                        match_level, role, status, evidence_json, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        mid,
                        entry["source_type"],
                        entry["source_workspace_id"],
                        entry["source_id"],
                        entry["source_version"],
                        entry["source_chapter_no"],
                        entry["target_type"],
                        entry["target_scope_id"],
                        entry["target_id"],
                        entry["match_level"],
                        entry["role"],
                        entry["status"],
                        entry["evidence_json"],
                        now,
                        now,
                    ),
                )
                created += 1
            else:
                mid = str(existing["id"])
                existing_status = str(existing["status"])
                existing_version = str(existing["source_version"] or "")
                old_evidence = _parse_evidence(existing["evidence_json"])
                was_auto = existing_status == "confirmed" and old_evidence.get("confirmed_by") == AUTO
                kept = False
                if preserve_rejected and existing_status == "rejected":
                    next_status = "rejected"
                elif (
                    preserve_confirmed
                    and existing_status == "confirmed"
                    and not was_auto
                    and existing_version == entry["source_version"]
                ):
                    next_status, kept = "confirmed", True
                else:
                    next_status = entry["status"]
                evidence, next_status = _merge_evidence(
                    old_evidence, was_auto, _parse_evidence(entry["evidence_json"]), next_status, kept
                )

                conn.execute(
                    """
                    UPDATE knowledge_mappings
                    SET source_workspace_id = ?,
                        source_version = ?,
                        source_chapter_no = ?,
                        target_scope_id = ?,
                        match_level = ?,
                        role = ?,
                        status = ?,
                        evidence_json = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        entry["source_workspace_id"],
                        entry["source_version"],
                        entry["source_chapter_no"],
                        entry["target_scope_id"],
                        entry["match_level"],
                        entry["role"],
                        next_status,
                        json.dumps(evidence, ensure_ascii=False),
                        now,
                        mid,
                    ),
                )
                updated += 1

            if mid not in seen_ids:
                seen_ids.add(mid)
                saved_ids.append(mid)

        placeholders = ", ".join("?" for _ in saved_ids)
        rows = conn.execute(
            f"SELECT * FROM knowledge_mappings WHERE id IN ({placeholders})",
            saved_ids,
        ).fetchall()

    by_id = {str(r["id"]): _mapping_row(r) for r in rows}
    ordered_items = [by_id[mid] for mid in saved_ids if mid in by_id]
    return {
        "created": created,
        "updated": updated,
        "total": created + updated,
        "items": ordered_items,
    }


def list_by_target(
    db: HeronDB,
    *,
    target_type: str | None = None,
    target_scope_id: str | None = None,
    target_id: str | None = None,
    target_ids: Iterable[str] | None = None,
    source_type: str | None = None,
    source_workspace_id: str | None = None,
    match_level: str | None = None,
    statuses: Iterable[str] | None = None,
    exclude_statuses: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Query mappings filtered from the target side (syllabus point / knowledge graph entry)."""
    clauses: list[str] = []
    params: list[Any] = []

    if target_type is not None:
        clauses.append("target_type = ?")
        params.append(_validate_enum(target_type, _target_types(), "target_type"))
    if target_scope_id is not None:
        clauses.append("target_scope_id = ?")
        params.append(str(target_scope_id).strip())
    if target_id is not None:
        clauses.append("target_id = ?")
        params.append(str(target_id).strip())
    if target_ids is not None:
        tid_list = [str(t).strip() for t in target_ids if str(t).strip()]
        if not tid_list:
            return []
        placeholders = ", ".join("?" for _ in tid_list)
        clauses.append(f"target_id IN ({placeholders})")
        params.extend(tid_list)
    if source_type is not None:
        clauses.append("source_type = ?")
        params.append(_validate_enum(source_type, _source_types(), "source_type"))
    if source_workspace_id is not None:
        clauses.append("source_workspace_id = ?")
        params.append(str(source_workspace_id).strip())
    if match_level is not None:
        clauses.append("match_level = ?")
        params.append(_validate_enum(match_level, VALID_MATCH_LEVELS, "match_level"))
    if statuses is not None:
        st_list = [_validate_enum(s, VALID_STATUSES, "status") for s in statuses]
        if not st_list:
            return []
        placeholders = ", ".join("?" for _ in st_list)
        clauses.append(f"status IN ({placeholders})")
        params.extend(st_list)
    if exclude_statuses is not None:
        ex_list = [_validate_enum(s, VALID_STATUSES, "status") for s in exclude_statuses]
        if ex_list:
            placeholders = ", ".join("?" for _ in ex_list)
            clauses.append(f"status NOT IN ({placeholders})")
            params.extend(ex_list)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        f"SELECT * FROM knowledge_mappings {where_sql} "
        "ORDER BY target_id ASC, source_workspace_id ASC, source_chapter_no ASC, created_at ASC, id ASC"
    )
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_mapping_row(r) for r in rows]


def count_by_targets(
    db: HeronDB,
    target_type: str,
    target_ids: Iterable[str],
    *,
    statuses: Iterable[str] | None = None,
) -> dict[str, int]:
    """Count mappings per target_id in chunks of 500 without exposing raw SQL outside mapping_store."""
    valid_tt = _validate_enum(target_type, _target_types(), "target_type")
    unique_ids = list(dict.fromkeys(str(tid or "").strip() for tid in target_ids if str(tid or "").strip()))
    if not unique_ids:
        return {}
    st_list: list[str] | None = None
    if statuses is not None:
        st_list = [_validate_enum(s, VALID_STATUSES, "status") for s in statuses]
        if not st_list:
            return {}
    counts: dict[str, int] = {}
    with db.connect() as conn:
        for i in range(0, len(unique_ids), 500):
            chunk = unique_ids[i : i + 500]
            placeholders = ", ".join("?" for _ in chunk)
            clauses = ["target_type = ?", f"target_id IN ({placeholders})"]
            params: list[Any] = [valid_tt, *chunk]
            if st_list is not None:
                st_placeholders = ", ".join("?" for _ in st_list)
                clauses.append(f"status IN ({st_placeholders})")
                params.extend(st_list)
            sql = (
                f"SELECT target_id, COUNT(*) AS cnt FROM knowledge_mappings "
                f"WHERE {' AND '.join(clauses)} GROUP BY target_id"
            )
            for row in conn.execute(sql, params).fetchall():
                counts[str(row["target_id"])] = int(row["cnt"])
    return counts


def list_by_source(
    db: HeronDB,
    *,
    source_type: str | None = None,
    source_workspace_id: str | None = None,
    source_chapter_no: str | int | None = None,
    source_id: str | None = None,
    target_type: str | None = None,
    target_scope_id: str | None = None,
    statuses: Iterable[str] | None = None,
    exclude_statuses: Iterable[str] | None = None,
) -> list[dict[str, Any]]:
    """Query mappings filtered from the material source side (textbook workspace / chapter / KP)."""
    clauses: list[str] = []
    params: list[Any] = []

    if source_type is not None:
        clauses.append("source_type = ?")
        params.append(_validate_enum(source_type, _source_types(), "source_type"))
    if source_workspace_id is not None:
        clauses.append("source_workspace_id = ?")
        params.append(str(source_workspace_id).strip())
    if source_chapter_no is not None:
        clauses.append("source_chapter_no = ?")
        params.append(str(source_chapter_no).strip())
    if source_id is not None:
        clauses.append("source_id = ?")
        params.append(str(source_id).strip())
    if target_type is not None:
        clauses.append("target_type = ?")
        params.append(_validate_enum(target_type, _target_types(), "target_type"))
    if target_scope_id is not None:
        clauses.append("target_scope_id = ?")
        params.append(str(target_scope_id).strip())
    if statuses is not None:
        st_list = [_validate_enum(s, VALID_STATUSES, "status") for s in statuses]
        if not st_list:
            return []
        placeholders = ", ".join("?" for _ in st_list)
        clauses.append(f"status IN ({placeholders})")
        params.extend(st_list)
    if exclude_statuses is not None:
        ex_list = [_validate_enum(s, VALID_STATUSES, "status") for s in exclude_statuses]
        if ex_list:
            placeholders = ", ".join("?" for _ in ex_list)
            clauses.append(f"status NOT IN ({placeholders})")
            params.extend(ex_list)

    where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    sql = (
        f"SELECT * FROM knowledge_mappings {where_sql} "
        "ORDER BY source_workspace_id ASC, source_chapter_no ASC, source_id ASC, target_scope_id ASC, target_id ASC, id ASC"
    )
    with db.connect() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_mapping_row(r) for r in rows]


def update_status(
    db: HeronDB,
    mapping_id: str,
    status: str,
    *,
    role: str | None = None,
    evidence_patch: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """Update a single mapping's review status (and optionally role or evidence metadata).

    A value of ``None`` in ``evidence_patch`` takes the key away.
    """
    mid = _require_non_empty(mapping_id, "mapping_id")
    valid_status = _validate_enum(status, VALID_STATUSES, "status")
    valid_role = _validate_enum(role, VALID_ROLES, "role") if role is not None else None

    now = utc_now()
    with db.connect() as conn:
        existing = conn.execute(
            "SELECT * FROM knowledge_mappings WHERE id = ?",
            (mid,),
        ).fetchone()
        if existing is None:
            return None

        next_role = valid_role if valid_role is not None else str(existing["role"])
        if evidence_patch is not None:
            merged_evidence = _parse_evidence(existing["evidence_json"])
            merged_evidence.update(evidence_patch)
            merged_evidence = {k: v for k, v in merged_evidence.items() if v is not None}
            next_evidence_json = json.dumps(merged_evidence, ensure_ascii=False)
        else:
            next_evidence_json = str(existing["evidence_json"] or "{}")

        conn.execute(
            """
            UPDATE knowledge_mappings
            SET status = ?, role = ?, evidence_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (valid_status, next_role, next_evidence_json, now, mid),
        )
        updated_row = conn.execute(
            "SELECT * FROM knowledge_mappings WHERE id = ?",
            (mid,),
        ).fetchone()
    return _mapping_row(updated_row) if updated_row else None


def mark_chapter_mappings_stale(
    db: HeronDB,
    source_workspace_id: str,
    source_chapter_no: str | int,
    *,
    current_version: str | None = None,
    source_types: Iterable[str] | None = ("textbook_kp",),
) -> int:
    """Mark non-rejected mappings for a chapter as ``stale`` when its version changes.

    Only rows in ``suggested`` or ``confirmed`` state are transitioned to ``stale``;
    ``rejected`` rows are never revived and other chapters are unaffected.
    When ``current_version`` is specified, only rows whose ``source_version != current_version``
    are marked stale.
    """
    ws_id = _require_non_empty(source_workspace_id, "source_workspace_id")
    ch_no = _require_non_empty(source_chapter_no, "source_chapter_no")

    clauses = [
        "source_workspace_id = ?",
        "source_chapter_no = ?",
        "status IN ('suggested', 'confirmed')",
    ]
    params: list[Any] = [ws_id, ch_no]

    if source_types is not None:
        st_list = [_validate_enum(st, _source_types(), "source_type") for st in source_types]
        if not st_list:
            return 0
        placeholders = ", ".join("?" for _ in st_list)
        clauses.append(f"source_type IN ({placeholders})")
        params.extend(st_list)

    if current_version is not None:
        clauses.append("source_version != ?")
        params.append(str(current_version).strip())

    now = utc_now()
    sql = f"UPDATE knowledge_mappings SET status = 'stale', updated_at = ? WHERE {' AND '.join(clauses)}"
    with db.connect() as conn:
        cur = conn.execute(sql, [now, *params])
        return int(cur.rowcount)


def revert_mappings(
    db: HeronDB,
    changes: Iterable[tuple[dict[str, Any] | None, dict[str, Any]]],
) -> int:
    """Take back writes, given each row as it was (None if it was new) and as it was written.

    A row that no longer is as it was written has been changed by someone else
    since, and is left as it is.
    """
    reverted = 0
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        for before, written in changes:
            row = conn.execute("SELECT * FROM knowledge_mappings WHERE id = ?", (written["id"],)).fetchone()
            if row is None or _mapping_row(row) != written:
                continue
            if before is None:
                conn.execute("DELETE FROM knowledge_mappings WHERE id = ?", (written["id"],))
            else:
                values = {k: v for k, v in before.items() if k not in ("id", "evidence")}
                values["evidence_json"] = _serialize_evidence(before)
                assignments = ", ".join(f"{column} = ?" for column in values)
                conn.execute(
                    f"UPDATE knowledge_mappings SET {assignments} WHERE id = ?",
                    (*values.values(), written["id"]),
                )
            reverted += 1
    return reverted


def delete_by_target(
    db: HeronDB,
    target_type: str,
    target_id: str | None = None,
    *,
    target_scope_id: str | None = None,
    target_ids: Iterable[str] | None = None,
    conn: sqlite3.Connection | None = None,
) -> int:
    """Delete mappings referencing a target (single point, point list, or entire scope)."""
    valid_tt = _validate_enum(target_type, _target_types(), "target_type")
    clauses = ["target_type = ?"]
    params: list[Any] = [valid_tt]

    has_narrow_filter = False
    if target_scope_id is not None:
        scope = _require_non_empty(target_scope_id, "target_scope_id")
        clauses.append("target_scope_id = ?")
        params.append(scope)
        has_narrow_filter = True
    if target_id is not None:
        tid = _require_non_empty(target_id, "target_id")
        clauses.append("target_id = ?")
        params.append(tid)
        has_narrow_filter = True
    if target_ids is not None:
        tid_list = [str(t).strip() for t in target_ids if str(t).strip()]
        if not tid_list:
            return 0
        placeholders = ", ".join("?" for _ in tid_list)
        clauses.append(f"target_id IN ({placeholders})")
        params.extend(tid_list)
        has_narrow_filter = True

    if not has_narrow_filter:
        raise ValueError("delete_by_target requires target_id, target_ids, or target_scope_id")

    sql = f"DELETE FROM knowledge_mappings WHERE {' AND '.join(clauses)}"
    if conn is not None:
        return int(conn.execute(sql, params).rowcount)
    with db.connect() as own:
        return int(own.execute(sql, params).rowcount)


def snapshot_by_target(
    conn: sqlite3.Connection, target_type: str, target_id: str
) -> list[dict[str, Any]]:
    """The stored rows of one target, for ``restore_rows`` to put back after a delete."""
    valid_tt = _validate_enum(target_type, _target_types(), "target_type")
    rows = conn.execute(
        "SELECT * FROM knowledge_mappings WHERE target_type = ? AND target_id = ?",
        (valid_tt, _require_non_empty(target_id, "target_id")),
    )
    return [dict(row) for row in rows]


def restore_rows(conn: sqlite3.Connection, rows: list[dict[str, Any]]) -> None:
    """Put back what ``snapshot_by_target`` returned; a newer mapping of the same pair wins."""
    for row in rows:
        conn.execute(
            f"INSERT OR IGNORE INTO knowledge_mappings ({', '.join(row)})"
            f" VALUES ({', '.join('?' for _ in row)})",
            tuple(row.values()),
        )


def delete_by_source(
    db: HeronDB,
    *,
    source_type: str | None = None,
    source_workspace_id: str | None = None,
    source_chapter_no: str | int | None = None,
    source_id: str | None = None,
    target_type: str | None = None,
    target_scope_id: str | None = None,
) -> int:
    """Delete mappings originating from a material source (requires workspace or source_id)."""
    if source_workspace_id is None and source_id is None:
        raise ValueError("delete_by_source requires source_workspace_id or source_id")

    clauses: list[str] = []
    params: list[Any] = []
    if source_type is not None:
        clauses.append("source_type = ?")
        params.append(_validate_enum(source_type, _source_types(), "source_type"))
    if source_workspace_id is not None:
        clauses.append("source_workspace_id = ?")
        params.append(_require_non_empty(source_workspace_id, "source_workspace_id"))
    if source_chapter_no is not None:
        clauses.append("source_chapter_no = ?")
        params.append(str(source_chapter_no).strip())
    if source_id is not None:
        clauses.append("source_id = ?")
        params.append(_require_non_empty(source_id, "source_id"))
    if target_type is not None:
        clauses.append("target_type = ?")
        params.append(_validate_enum(target_type, _target_types(), "target_type"))
    if target_scope_id is not None:
        clauses.append("target_scope_id = ?")
        params.append(str(target_scope_id).strip())

    sql = f"DELETE FROM knowledge_mappings WHERE {' AND '.join(clauses)}"
    with db.connect() as conn:
        cur = conn.execute(sql, params)
        return int(cur.rowcount)


def migrate_target_conn(
    conn: sqlite3.Connection,
    target_type: str,
    from_target_id: str,
    to_target_id: str,
    *,
    to_target_scope_id: str | None = None,
    from_target_scope_id: str | None = None,
) -> dict[str, int]:
    """Re-point mappings from ``from_target_id`` to ``to_target_id`` on ``conn``."""
    valid_tt = _validate_enum(target_type, _target_types(), "target_type")
    old_tid = _require_non_empty(from_target_id, "from_target_id")
    new_tid = _require_non_empty(to_target_id, "to_target_id")
    new_scope = str(to_target_scope_id).strip() if to_target_scope_id is not None else None
    old_scope = str(from_target_scope_id).strip() if from_target_scope_id is not None else None

    if old_tid == new_tid and (new_scope is None or new_scope == old_scope):
        return {"migrated": 0, "deduplicated": 0, "total": 0}

    now = utc_now()
    migrated = 0
    deduplicated = 0

    if old_scope is not None:
        rows = conn.execute(
            """
            SELECT * FROM knowledge_mappings
            WHERE target_type = ? AND target_scope_id = ? AND target_id = ?
            """,
            (valid_tt, old_scope, old_tid),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT * FROM knowledge_mappings
            WHERE target_type = ? AND target_id = ?
            """,
            (valid_tt, old_tid),
        ).fetchall()

    for row in rows:
        conflict = conn.execute(
            """
            SELECT * FROM knowledge_mappings
            WHERE source_type = ? AND source_id = ? AND target_type = ? AND target_id = ?
            """,
            (row["source_type"], row["source_id"], valid_tt, new_tid),
        ).fetchone()

        if conflict is None:
            next_scope = new_scope if new_scope is not None else str(row["target_scope_id"] or "")
            conn.execute(
                """
                UPDATE knowledge_mappings
                SET target_id = ?, target_scope_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_tid, next_scope, now, row["id"]),
            )
            migrated += 1
        else:
            source, target = _mapping_row(row), _mapping_row(conflict)
            # Of two confirmed ones the user's counts more than an automatic one.
            src_prio = (_STATUS_PRIORITY.get(source["status"], 0), not is_auto(source))
            dst_prio = (_STATUS_PRIORITY.get(target["status"], 0), not is_auto(target))
            if src_prio > dst_prio:
                evidence = {k: v for k, v in target["evidence"].items() if k != "confirmed_by"}
                if is_auto(source):
                    evidence["confirmed_by"] = AUTO
                conn.execute(
                    """
                    UPDATE knowledge_mappings
                    SET status = ?, evidence_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (source["status"], json.dumps(evidence, ensure_ascii=False), now, target["id"]),
                )
            conn.execute("DELETE FROM knowledge_mappings WHERE id = ?", (row["id"],))
            deduplicated += 1

    return {
        "migrated": migrated,
        "deduplicated": deduplicated,
        "total": migrated + deduplicated,
    }


def migrate_target(
    db: HeronDB,
    target_type: str,
    from_target_id: str,
    to_target_id: str,
    *,
    to_target_scope_id: str | None = None,
    from_target_scope_id: str | None = None,
) -> dict[str, int]:
    """Re-point mappings from ``from_target_id`` to ``to_target_id``, deduplicating conflicts safely.

    When a source already maps to ``to_target_id``, the duplicate row is removed and the
    surviving row keeps the higher-priority status (``confirmed > suggested > stale > rejected``).
    """
    with db.connect() as conn:
        return migrate_target_conn(
            conn,
            target_type,
            from_target_id,
            to_target_id,
            to_target_scope_id=to_target_scope_id,
            from_target_scope_id=from_target_scope_id,
        )


def transfer_mappings_conn(
    conn: sqlite3.Connection,
    target_type: str,
    from_target_id: str,
    to_target_id: str,
    source_ids: Iterable[str],
    *,
    to_target_scope_id: str | None = None,
) -> dict[str, int]:
    """Re-point mappings for specified source_ids from ``from_target_id`` to ``to_target_id`` on ``conn``."""
    valid_tt = _validate_enum(target_type, _target_types(), "target_type")
    old_tid = _require_non_empty(from_target_id, "from_target_id")
    new_tid = _require_non_empty(to_target_id, "to_target_id")
    s_ids = [str(sid).strip() for sid in source_ids if str(sid).strip()]
    if not s_ids or old_tid == new_tid:
        return {"migrated": 0, "deduplicated": 0, "total": 0}

    now = utc_now()
    migrated = 0
    deduplicated = 0
    new_scope = str(to_target_scope_id).strip() if to_target_scope_id is not None else None

    placeholders = ", ".join("?" for _ in s_ids)
    rows = conn.execute(
        f"""
        SELECT * FROM knowledge_mappings
        WHERE target_type = ? AND target_id = ? AND source_id IN ({placeholders})
        """,
        (valid_tt, old_tid, *s_ids),
    ).fetchall()

    for row in rows:
        conflict = conn.execute(
            """
            SELECT * FROM knowledge_mappings
            WHERE source_type = ? AND source_id = ? AND target_type = ? AND target_id = ?
            """,
            (row["source_type"], row["source_id"], valid_tt, new_tid),
        ).fetchone()

        if conflict is None:
            next_scope = new_scope if new_scope is not None else str(row["target_scope_id"] or "")
            conn.execute(
                """
                UPDATE knowledge_mappings
                SET target_id = ?, target_scope_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (new_tid, next_scope, now, row["id"]),
            )
            migrated += 1
        else:
            source, target = _mapping_row(row), _mapping_row(conflict)
            src_prio = (_STATUS_PRIORITY.get(source["status"], 0), not is_auto(source))
            dst_prio = (_STATUS_PRIORITY.get(target["status"], 0), not is_auto(target))
            if src_prio > dst_prio:
                evidence = {k: v for k, v in target["evidence"].items() if k != "confirmed_by"}
                if is_auto(source):
                    evidence["confirmed_by"] = AUTO
                conn.execute(
                    """
                    UPDATE knowledge_mappings
                    SET status = ?, evidence_json = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (source["status"], json.dumps(evidence, ensure_ascii=False), now, target["id"]),
                )
            conn.execute("DELETE FROM knowledge_mappings WHERE id = ?", (row["id"],))
            deduplicated += 1

    return {
        "migrated": migrated,
        "deduplicated": deduplicated,
        "total": migrated + deduplicated,
    }


def transfer_mappings(
    db: HeronDB,
    target_type: str,
    from_target_id: str,
    to_target_id: str,
    source_ids: Iterable[str],
    *,
    to_target_scope_id: str | None = None,
) -> dict[str, int]:
    """Re-point mappings for specified source_ids from ``from_target_id`` to ``to_target_id``, deduplicating conflicts safely."""
    with db.connect() as conn:
        return transfer_mappings_conn(
            conn,
            target_type,
            from_target_id,
            to_target_id,
            source_ids,
            to_target_scope_id=to_target_scope_id,
        )


def distribute_mappings_conn(
    conn: sqlite3.Connection,
    target_type: str,
    from_target_id: str,
    *,
    keep_keys_on_source: Iterable[str],
    assignments: dict[str, Iterable[str]],
    to_target_scope_id: str | None = None,
    statuses: Iterable[str] | None = ("confirmed",),
) -> dict[str, int]:
    """Distribute mappings from ``from_target_id`` by exact ``workspace_id/source_id`` key.

    Exclusive keys (not kept on source and assigned to one non-source target) are updated
    in place to preserve ``id`` and ``created_at``. Shared keys (kept on source or assigned
    to multiple non-source targets) are copied with fresh ``km-*`` IDs; when not kept on
    source the original source row is deleted after copying.
    """
    valid_tt = _validate_enum(target_type, _target_types(), "target_type")
    old_tid = _require_non_empty(from_target_id, "from_target_id")
    st_list: list[str] | None = None
    if statuses is not None:
        st_list = [_validate_enum(s, VALID_STATUSES, "status") for s in statuses]
        if not st_list:
            return {"migrated": 0, "copied": 0, "deduplicated": 0, "total": 0}

    keep_set = {str(k).strip() for k in keep_keys_on_source if str(k).strip()}
    targets_by_key: dict[str, list[str]] = {}
    for raw_tid, keys in (assignments or {}).items():
        dst_tid = str(raw_tid or "").strip()
        if not dst_tid:
            continue
        for raw_key in keys:
            key = str(raw_key or "").strip()
            if not key:
                continue
            if dst_tid == old_tid:
                keep_set.add(key)
                continue
            bucket = targets_by_key.setdefault(key, [])
            if dst_tid not in bucket:
                bucket.append(dst_tid)

    if not targets_by_key:
        return {"migrated": 0, "copied": 0, "deduplicated": 0, "total": 0}

    clauses = ["target_type = ?", "target_id = ?"]
    params: list[Any] = [valid_tt, old_tid]
    if st_list is not None:
        placeholders = ", ".join("?" for _ in st_list)
        clauses.append(f"status IN ({placeholders})")
        params.extend(st_list)

    rows = conn.execute(
        f"SELECT * FROM knowledge_mappings WHERE {' AND '.join(clauses)}",
        params,
    ).fetchall()

    now = utc_now()
    new_scope = str(to_target_scope_id).strip() if to_target_scope_id is not None else None
    migrated = 0
    copied = 0
    deduplicated = 0

    def _merge_conflict(row: sqlite3.Row, conflict: sqlite3.Row) -> None:
        source, target = _mapping_row(row), _mapping_row(conflict)
        src_prio = (_STATUS_PRIORITY.get(source["status"], 0), not is_auto(source))
        dst_prio = (_STATUS_PRIORITY.get(target["status"], 0), not is_auto(target))
        if src_prio > dst_prio:
            evidence = {k: v for k, v in target["evidence"].items() if k != "confirmed_by"}
            if is_auto(source):
                evidence["confirmed_by"] = AUTO
            conn.execute(
                """
                UPDATE knowledge_mappings
                SET status = ?, evidence_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (source["status"], json.dumps(evidence, ensure_ascii=False), now, target["id"]),
            )

    for row in rows:
        key = f"{row['source_workspace_id']}/{row['source_id']}"
        dst_ids = targets_by_key.get(key)
        if not dst_ids:
            continue
        keep_on_source = key in keep_set
        if not keep_on_source and len(dst_ids) == 1:
            dst_tid = dst_ids[0]
            conflict = conn.execute(
                """
                SELECT * FROM knowledge_mappings
                WHERE source_type = ? AND source_id = ? AND target_type = ? AND target_id = ?
                """,
                (row["source_type"], row["source_id"], valid_tt, dst_tid),
            ).fetchone()
            if conflict is None:
                next_scope = new_scope if new_scope is not None else str(row["target_scope_id"] or "")
                conn.execute(
                    """
                    UPDATE knowledge_mappings
                    SET target_id = ?, target_scope_id = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (dst_tid, next_scope, now, row["id"]),
                )
                migrated += 1
            else:
                _merge_conflict(row, conflict)
                conn.execute("DELETE FROM knowledge_mappings WHERE id = ?", (row["id"],))
                deduplicated += 1
        else:
            for dst_tid in dst_ids:
                conflict = conn.execute(
                    """
                    SELECT * FROM knowledge_mappings
                    WHERE source_type = ? AND source_id = ? AND target_type = ? AND target_id = ?
                    """,
                    (row["source_type"], row["source_id"], valid_tt, dst_tid),
                ).fetchone()
                if conflict is None:
                    next_scope = new_scope if new_scope is not None else str(row["target_scope_id"] or "")
                    mid = f"km-{uuid.uuid4().hex[:12]}"
                    conn.execute(
                        """
                        INSERT INTO knowledge_mappings (
                            id, source_type, source_workspace_id, source_id, source_version,
                            source_chapter_no, target_type, target_scope_id, target_id,
                            match_level, role, status, evidence_json, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            mid,
                            row["source_type"],
                            row["source_workspace_id"],
                            row["source_id"],
                            row["source_version"],
                            row["source_chapter_no"],
                            valid_tt,
                            next_scope,
                            dst_tid,
                            row["match_level"],
                            row["role"],
                            row["status"],
                            row["evidence_json"],
                            now,
                            now,
                        ),
                    )
                    copied += 1
                else:
                    _merge_conflict(row, conflict)
                    deduplicated += 1
            if not keep_on_source:
                conn.execute("DELETE FROM knowledge_mappings WHERE id = ?", (row["id"],))

    return {
        "migrated": migrated,
        "copied": copied,
        "deduplicated": deduplicated,
        "total": migrated + copied + deduplicated,
    }



def summarize_source_references(
    db: HeronDB,
    source_workspace_id: str,
    *,
    source_type: str | None = None,
    target_type: str | None = None,
    include_rejected: bool = False,
) -> dict[str, Any]:
    """Return read-only summary of target scopes (e.g. syllabi) referencing a material workspace."""
    ws_id = _require_non_empty(source_workspace_id, "source_workspace_id")
    clauses = ["source_workspace_id = ?"]
    params: list[Any] = [ws_id]

    if source_type is not None:
        clauses.append("source_type = ?")
        params.append(_validate_enum(source_type, _source_types(), "source_type"))
    if target_type is not None:
        clauses.append("target_type = ?")
        params.append(_validate_enum(target_type, _target_types(), "target_type"))

    with db.connect() as conn:
        rows = conn.execute(
            f"SELECT * FROM knowledge_mappings WHERE {' AND '.join(clauses)}",
            params,
        ).fetchall()

        syl_scope_ids = sorted(
            {
                str(r["target_scope_id"]).strip()
                for r in rows
                if str(r["target_type"]) == "syllabus_point" and str(r["target_scope_id"]).strip()
            }
        )
        syllabus_meta: dict[str, dict[str, str]] = {}
        if syl_scope_ids:
            placeholders = ", ".join("?" for _ in syl_scope_ids)
            syl_rows = conn.execute(
                f"SELECT id, title, subject FROM syllabi WHERE id IN ({placeholders})",
                syl_scope_ids,
            ).fetchall()
            for sr in syl_rows:
                syllabus_meta[str(sr["id"])] = {
                    "title": str(sr["title"] or ""),
                    "subject": str(sr["subject"] or ""),
                }

    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for r in rows:
        status = str(r["status"])
        if not include_rejected and status == "rejected":
            continue
        tt = str(r["target_type"])
        scope_id = str(r["target_scope_id"] or "")
        key = (tt, scope_id)
        bucket = grouped.get(key)
        if bucket is None:
            meta = syllabus_meta.get(scope_id, {}) if tt == "syllabus_point" else {}
            bucket = {
                "target_type": tt,
                "target_scope_id": scope_id,
                "target_title": meta.get("title", ""),
                "target_subject": meta.get("subject", ""),
                "total_mappings": 0,
                "_target_ids": set(),
                "_chapters": set(),
                "status_counts": {
                    "suggested": 0,
                    "confirmed": 0,
                    "stale": 0,
                    "rejected": 0,
                },
                "match_level_counts": {
                    "coarse": 0,
                    "refined": 0,
                    "direct": 0,
                },
                "stale_count": 0,
                "latest_updated_at": "",
            }
            grouped[key] = bucket

        bucket["total_mappings"] += 1
        bucket["_target_ids"].add(str(r["target_id"]))
        ch_no = str(r["source_chapter_no"] or "").strip()
        if ch_no:
            bucket["_chapters"].add(ch_no)
        if status in bucket["status_counts"]:
            bucket["status_counts"][status] += 1
        if status == "stale":
            bucket["stale_count"] += 1
        ml = str(r["match_level"])
        if ml in bucket["match_level_counts"]:
            bucket["match_level_counts"][ml] += 1
        updated_at = str(r["updated_at"] or "")
        if updated_at > bucket["latest_updated_at"]:
            bucket["latest_updated_at"] = updated_at

    references: list[dict[str, Any]] = []
    total_mappings = 0
    total_stale = 0
    for bucket in grouped.values():
        tids = bucket.pop("_target_ids")
        chapters = bucket.pop("_chapters")
        bucket["distinct_targets"] = len(tids)
        bucket["chapters"] = sorted(chapters, key=_chapter_sort_key)
        total_mappings += bucket["total_mappings"]
        total_stale += bucket["stale_count"]
        references.append(bucket)

    references.sort(
        key=lambda item: (
            item["target_type"],
            (item["target_title"] or item["target_scope_id"]).casefold(),
            item["target_scope_id"],
        )
    )

    return {
        "source_workspace_id": ws_id,
        "total_mappings": total_mappings,
        "stale_count": total_stale,
        "reference_count": len(references),
        "references": references,
    }
