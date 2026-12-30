"""Deck snapshot backup and restore utilities for Memory Quiz (N5 foundation).

Stores timestamped QuizImportPayload v1 JSON snapshots under
``<deck_workspace>/backups/<YYYYMMDD-HHMMSS>_<safe_reason>.json``.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from backend.core import review
from backend.core.db import utc_now

from .importers.json_package import export_deck_as_payload
from .repository import get_deck
from .review_items import REVIEW_ID
from .schema import SCHEMA_VERSION, QuizNotFoundError, QuizValidationError
from .storage import resolve_deck_dir, write_deck_manifest

if TYPE_CHECKING:
    from backend.core.db import HeronDB

BACKUPS_DIRNAME = "backups"
_SAFE_REASON_RE = re.compile(r"[^a-zA-Z0-9_-]+")


def _sanitize_reason(reason: str) -> str:
    cleaned = _SAFE_REASON_RE.sub("_", str(reason or "manual").strip().lower()).strip("_")
    return (cleaned[:40].strip("_")) or "manual"


def _validate_backup_filename(filename: str) -> str:
    raw = str(filename or "").strip()
    if not raw:
        raise QuizValidationError("Backup filename must not be empty")
    if "\x00" in raw or "/" in raw or "\\" in raw or ".." in raw:
        raise QuizValidationError(f"Illegal backup filename: {raw!r}")
    if not raw.lower().endswith(".json"):
        raise QuizValidationError(f"Backup filename must end with .json: {raw!r}")
    if Path(raw).name != raw:
        raise QuizValidationError(f"Backup filename must be a bare filename: {raw!r}")
    return raw


def _loads_dict(raw: str | None) -> dict[str, Any]:
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, dict) else {}
    except json.JSONDecodeError:
        return {}


def create_deck_backup(
    db: "HeronDB", deck_id: str, reason: str = "manual"
) -> dict[str, Any]:
    """Export a deck snapshot into ``<deck_workspace>/backups/`` as QuizImportPayload v1."""
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")

    payload = export_deck_as_payload(db, deck_id, include_cards=True)
    now_dt = datetime.now(timezone.utc)
    created_at = now_dt.isoformat()
    safe_reason = _sanitize_reason(reason)

    source_meta = dict(payload.get("source_meta") or {})
    source_meta.update(
        {
            "backup_reason": safe_reason,
            "backup_created_at": created_at,
            "deck_id": deck_id,
        }
    )
    payload["source_meta"] = source_meta

    deck_dir = resolve_deck_dir(db, deck_id, create=True)
    assert deck_dir is not None
    backups_dir = deck_dir / BACKUPS_DIRNAME
    backups_dir.mkdir(parents=True, exist_ok=True)
    backups_resolved = backups_dir.resolve()

    ts = now_dt.strftime("%Y%m%d-%H%M%S")
    base_stem = f"{ts}_{safe_reason}"
    candidate = f"{base_stem}.json"
    suffix = 2
    while (backups_dir / candidate).exists():
        candidate = f"{base_stem}-{suffix}.json"
        suffix += 1

    target = (backups_dir / candidate).resolve()
    if target.parent != backups_resolved or not target.is_relative_to(backups_resolved):
        raise QuizValidationError("Backup target path escaped backups directory")

    target.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    items = payload.get("items")
    item_count = len(items) if isinstance(items, list) else 0
    return {
        "filename": target.name,
        "relative_path": f"{BACKUPS_DIRNAME}/{target.name}",
        "item_count": item_count,
        "created_at": created_at,
        "reason": safe_reason,
    }


def list_deck_backups(db: "HeronDB", deck_id: str) -> list[dict[str, Any]]:
    """List deck snapshot backups in reverse chronological order (read-only, never creates dirs)."""
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")

    deck_dir = resolve_deck_dir(db, deck_id, create=False)
    if deck_dir is None:
        return []
    backups_dir = deck_dir / BACKUPS_DIRNAME
    if not backups_dir.is_dir():
        return []

    backups_resolved = backups_dir.resolve()
    entries: list[dict[str, Any]] = []
    for path in backups_dir.iterdir():
        if not path.is_file() or path.suffix.lower() != ".json":
            continue
        try:
            resolved = path.resolve()
            if resolved.parent != backups_resolved or not resolved.is_relative_to(backups_resolved):
                continue
            stat = path.stat()
        except OSError:
            continue

        item_count = 0
        created_at = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()
        reason = "manual"
        stem_parts = path.stem.split("_", 1)
        if len(stem_parts) == 2 and stem_parts[1]:
            reason = stem_parts[1]

        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(parsed, dict):
                items = parsed.get("items")
                if isinstance(items, list):
                    item_count = len(items)
                smeta = parsed.get("source_meta")
                if isinstance(smeta, dict):
                    if isinstance(smeta.get("backup_created_at"), str) and smeta["backup_created_at"].strip():
                        created_at = smeta["backup_created_at"].strip()
                    if isinstance(smeta.get("backup_reason"), str) and smeta["backup_reason"].strip():
                        reason = smeta["backup_reason"].strip()
        except (OSError, json.JSONDecodeError):
            pass

        entries.append(
            {
                "filename": path.name,
                "relative_path": f"{BACKUPS_DIRNAME}/{path.name}",
                "item_count": item_count,
                "created_at": created_at,
                "reason": reason,
                "size_bytes": int(stat.st_size),
            }
        )

    entries.sort(key=lambda e: (e["created_at"], e["filename"]), reverse=True)
    return entries


def restore_deck_backup(
    db: "HeronDB", deck_id: str, backup_filename: str
) -> dict[str, Any]:
    """Restore a deck's metadata and items from a snapshot backup in a single transaction.

    Always creates a ``pre_restore`` safety backup first, and preserves existing
    ``item_id`` values (matching by id -> payload.item_key -> (prompt, answer_canonical)
    -> order position) so review schedules remain intact.
    """
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")

    safe_name = _validate_backup_filename(backup_filename)
    deck_dir = resolve_deck_dir(db, deck_id, create=False)
    if deck_dir is None:
        raise QuizNotFoundError(f"Deck workspace not found for deck: {deck_id}")

    backups_dir = (deck_dir / BACKUPS_DIRNAME).resolve()
    if not backups_dir.is_dir():
        raise QuizNotFoundError(f"Backup not found: {safe_name}")

    target = (backups_dir / safe_name).resolve()
    if target.parent != backups_dir or not target.is_relative_to(backups_dir):
        raise QuizValidationError(f"Illegal backup path: {backup_filename!r}")
    if not target.is_file():
        raise QuizNotFoundError(f"Backup not found: {safe_name}")

    try:
        snapshot = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise QuizValidationError(f"Failed to read backup snapshot: {exc}") from exc

    if not isinstance(snapshot, dict):
        raise QuizValidationError("Backup snapshot must be a JSON object")
    if snapshot.get("schema_version") != SCHEMA_VERSION:
        raise QuizValidationError(
            f"Unsupported backup schema_version: {snapshot.get('schema_version')!r}"
        )
    deck_meta_snap = snapshot.get("deck")
    items_snap = snapshot.get("items")
    if not isinstance(deck_meta_snap, dict) or not isinstance(items_snap, list):
        raise QuizValidationError("Backup snapshot must contain 'deck' object and 'items' list")

    # Always capture a pre-restore safety snapshot before mutating DB state.
    pre_backup = create_deck_backup(db, deck_id, reason="pre_restore")
    now = utc_now()

    with db.connect() as conn:
        existing_rows = conn.execute(
            """
            SELECT * FROM quiz_items
            WHERE deck_id = ?
            ORDER BY section_order ASC, item_order ASC, created_at ASC
            """,
            (deck_id,),
        ).fetchall()
        existing_items = [dict(r) for r in existing_rows]

        # Build matching indices to preserve existing item_ids (and thus review schedules)
        unused_by_id: dict[str, dict[str, Any]] = {
            str(r["id"]): r for r in existing_items
        }
        by_item_key: dict[str, list[str]] = {}
        by_prompt_answer: dict[tuple[str, str], list[str]] = {}
        by_position: dict[tuple[int, int], list[str]] = {}

        for r in existing_items:
            rid = str(r["id"])
            payload_d = _loads_dict(r.get("payload_json"))
            ikey = str(payload_d.get("item_key") or "").strip()
            if ikey:
                by_item_key.setdefault(ikey, []).append(rid)
            pa = (str(r.get("prompt") or "").strip(), str(r.get("answer_canonical") or "").strip())
            by_prompt_answer.setdefault(pa, []).append(rid)
            pos = (int(r.get("section_order") or 0), int(r.get("item_order") or 0))
            by_position.setdefault(pos, []).append(rid)

        def _claim(candidate_ids: list[str] | None) -> str | None:
            if not candidate_ids:
                return None
            for cid in candidate_ids:
                if cid in unused_by_id:
                    unused_by_id.pop(cid)
                    return cid
            return None

        # Pre-pass: resolve exact ID matches first so they don't get stolen by position fallback
        assigned_ids: list[str | None] = [None] * len(items_snap)
        for idx, raw_item in enumerate(items_snap):
            if not isinstance(raw_item, dict):
                raise QuizValidationError(f"Backup item at index {idx} must be an object")
            snap_id = str(raw_item.get("id") or "").strip()
            if snap_id and snap_id in unused_by_id:
                unused_by_id.pop(snap_id)
                assigned_ids[idx] = snap_id

        # Second pass: match by payload.item_key, then (prompt, answer_canonical), then position
        for idx, raw_item in enumerate(items_snap):
            if assigned_ids[idx] is not None:
                continue
            payload_d = raw_item.get("payload") if isinstance(raw_item.get("payload"), dict) else {}
            ikey = str(payload_d.get("item_key") or "").strip()
            matched = _claim(by_item_key.get(ikey)) if ikey else None
            if matched is None:
                pa = (
                    str(raw_item.get("prompt") or "").strip(),
                    str(raw_item.get("answer_canonical") or "").strip(),
                )
                matched = _claim(by_prompt_answer.get(pa))
            if matched is None:
                pos = (
                    int(raw_item.get("section_order") or 0),
                    int(raw_item.get("item_order") or idx),
                )
                matched = _claim(by_position.get(pos))
            assigned_ids[idx] = matched

        # Update deck metadata (preserve id, slug, workspace_path, folder_id, sort_order)
        new_title = str(deck_meta_snap.get("title") or deck["title"]).strip() or deck["title"]
        new_desc = str(deck_meta_snap.get("description", deck.get("description", "")) or "").strip()
        new_qtype = str(deck_meta_snap.get("question_type") or deck["question_type"]).strip() or deck["question_type"]
        new_source_ref = str(deck_meta_snap.get("source_ref", deck.get("source_ref", "")) or "").strip()
        new_version = int(deck_meta_snap.get("version") or deck.get("version") or 1)
        raw_tags = deck_meta_snap.get("tags")
        new_tags = (
            [str(t).strip() for t in raw_tags if str(t).strip()]
            if isinstance(raw_tags, list)
            else list(deck.get("tags") or [])
        )
        raw_meta = deck_meta_snap.get("meta")
        new_meta = dict(raw_meta) if isinstance(raw_meta, dict) else dict(deck.get("meta") or {})

        conn.execute(
            """
            UPDATE quiz_decks
            SET title = ?,
                description = ?,
                question_type = ?,
                source_ref = ?,
                version = ?,
                tags_json = ?,
                meta_json = ?,
                updated_at = ?
            WHERE id = ?
            """,
            (
                new_title,
                new_desc,
                new_qtype,
                new_source_ref,
                new_version,
                json.dumps(new_tags, ensure_ascii=False),
                json.dumps(new_meta, ensure_ascii=False),
                now,
                deck_id,
            ),
        )

        # Upsert restored items
        kept_ids: set[str] = set()
        preserved_count = 0
        restored_item_ids: list[str] = []

        for idx, raw_item in enumerate(items_snap):
            prompt = str(raw_item.get("prompt") or "").strip()
            answer_canonical = str(raw_item.get("answer_canonical") or "").strip()
            if not prompt or not answer_canonical:
                raise QuizValidationError(
                    f"Backup item at index {idx} is missing prompt or answer_canonical"
                )
            section_title = str(raw_item.get("section_title") or "")
            section_order = int(raw_item.get("section_order") or 0)
            item_order = int(raw_item.get("item_order") if raw_item.get("item_order") is not None else idx)
            raw_aliases = raw_item.get("aliases")
            clean_aliases = (
                [str(a).strip() for a in raw_aliases if str(a).strip()]
                if isinstance(raw_aliases, list)
                else []
            )
            payload_d = raw_item.get("payload") if isinstance(raw_item.get("payload"), dict) else {}
            asset_ref = str(raw_item.get("asset_ref") or "").strip()
            card_id = str(raw_item.get("card_id") or "").strip()

            matched_id = assigned_ids[idx]
            if matched_id is not None:
                kept_ids.add(matched_id)
                preserved_count += 1
                restored_item_ids.append(matched_id)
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
                        section_title,
                        section_order,
                        item_order,
                        prompt,
                        answer_canonical,
                        json.dumps(clean_aliases, ensure_ascii=False),
                        json.dumps(payload_d, ensure_ascii=False),
                        asset_ref,
                        card_id,
                        now,
                        matched_id,
                        deck_id,
                    ),
                )
            else:
                # Choose an unused id (prefer snapshot id if not already taken in quiz_items)
                snap_id = str(raw_item.get("id") or "").strip()
                new_id = snap_id
                if not new_id or new_id in kept_ids:
                    new_id = f"item-{uuid.uuid4().hex[:10]}"
                else:
                    collision = conn.execute(
                        "SELECT id FROM quiz_items WHERE id = ?", (new_id,)
                    ).fetchone()
                    if collision is not None:
                        new_id = f"item-{uuid.uuid4().hex[:10]}"

                kept_ids.add(new_id)
                restored_item_ids.append(new_id)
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
                        new_id,
                        deck_id,
                        section_title,
                        section_order,
                        item_order,
                        prompt,
                        answer_canonical,
                        json.dumps(clean_aliases, ensure_ascii=False),
                        json.dumps(payload_d, ensure_ascii=False),
                        asset_ref,
                        card_id,
                        now,
                        now,
                    ),
                )

        # Remove items that no longer exist in the restored snapshot
        stale_ids = list(unused_by_id.keys())
        if stale_ids:
            stale_ph = ", ".join("?" for _ in stale_ids)
            review.remove(db, REVIEW_ID, stale_ids, conn=conn)
            conn.execute(f"DELETE FROM quiz_flash_state WHERE id IN ({stale_ph})", tuple(stale_ids))
            conn.execute(
                f"DELETE FROM quiz_items WHERE deck_id = ? AND id IN ({stale_ph})",
                (deck_id, *stale_ids),
            )

    updated_deck = get_deck(db, deck_id)
    if updated_deck is not None:
        write_deck_manifest(deck_dir, updated_deck)

    return {
        "restored": True,
        "deck_id": deck_id,
        "backup_filename": target.name,
        "pre_restore_backup": pre_backup,
        "item_count": len(restored_item_ids),
        "preserved_item_ids": preserved_count,
    }
