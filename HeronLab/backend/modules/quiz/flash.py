"""Flash-card play: what was recalled, which cards are flagged, and fixing them.

One row of ``quiz_flash_state`` per item; its ``id`` is the item id, so the
deck's archive, delete and backup paths carry it like any other deck child.
Field names of the export folder are listed in ``agents_documents/modules/quiz``.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from backend.core.db import get_db, utc_now
from backend.core.open_file import open_with_default_app

from .flash_state import clear_flag, ensure_row, set_flag
from .repository import get_deck
from .deck_backup import create_deck_backup
from .schema import (
    MAX_INLINE_ASSET_BYTES,
    QuizError,
    QuizNotFoundError,
    QuizValidationError,
    validate_relative_asset_ref,
)
from .storage import quiz_shared_assets_root, resolve_deck_dir

if TYPE_CHECKING:
    import sqlite3

    from backend.core.db import HeronDB

EXPORTS_DIRNAME = "exports"
MANIFEST_NAME = "manifest.json"
EXPORT_FORMAT = "heron-quiz-flagged/1"
_EXPORT_NAME_RE = re.compile(r"^flagged-[0-9]{8}-[0-9]{6}(-[0-9]+)?$")
_IMAGE_MAGIC = {
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
    ".webp": b"RIFF",
}


# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------


def _row_to_state(row: Any) -> dict[str, Any]:
    return {
        "item_id": row["id"],
        "last_result": row["last_result"],
        "seen_count": int(row["seen_count"]),
        "last_reviewed_at": row["last_reviewed_at"],
        "flagged": bool(row["flagged"]),
        "reasons": json.loads(row["flag_reasons_json"] or "[]"),
        "note": row["flag_note"],
        "flagged_at": row["flagged_at"],
    }


def _require_item(conn: "sqlite3.Connection", deck_id: str, item_id: str) -> None:
    if conn.execute(
        "SELECT 1 FROM quiz_items WHERE id = ? AND deck_id = ?", (item_id, deck_id)
    ).fetchone() is None:
        raise QuizNotFoundError(f"Quiz item not found: {item_id}")


def _state(conn: "sqlite3.Connection", item_id: str) -> dict[str, Any]:
    return _row_to_state(
        conn.execute("SELECT * FROM quiz_flash_state WHERE id = ?", (item_id,)).fetchone()
    )


def list_states(db: "HeronDB", deck_id: str) -> list[dict[str, Any]]:
    if get_deck(db, deck_id) is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM quiz_flash_state WHERE deck_id = ?", (deck_id,)
        ).fetchall()
    return [_row_to_state(r) for r in rows]


def record_result(db: "HeronDB", deck_id: str, item_id: str, result: str) -> dict[str, Any]:
    if result not in ("known", "unknown"):
        raise QuizValidationError("result must be 'known' or 'unknown'")
    with db.connect() as conn:
        _require_item(conn, deck_id, item_id)
        ensure_row(conn, deck_id, item_id)
        conn.execute(
            "UPDATE quiz_flash_state SET last_result = ?, seen_count = seen_count + 1,"
            " last_reviewed_at = ? WHERE id = ?",
            (result, utc_now(), item_id),
        )
        return _state(conn, item_id)


def flag_item(
    db: "HeronDB", deck_id: str, item_id: str, reasons: list[str], note: str = ""
) -> dict[str, Any]:
    with db.connect() as conn:
        _require_item(conn, deck_id, item_id)
        set_flag(conn, deck_id, item_id, reasons, note)
        return _state(conn, item_id)


def unflag_item(db: "HeronDB", deck_id: str, item_id: str) -> dict[str, Any]:
    with db.connect() as conn:
        _require_item(conn, deck_id, item_id)
        ensure_row(conn, deck_id, item_id)
        clear_flag(conn, item_id)
        return _state(conn, item_id)


# ---------------------------------------------------------------------------
# Export of flagged cards
# ---------------------------------------------------------------------------


def _asset_path(db: "HeronDB", deck_dir: Path, ref: str) -> Path | None:
    """The file behind an image ref, or None when there is no such local picture."""
    try:
        scope, rel = validate_relative_asset_ref(ref)
    except ValueError:
        return None
    if scope == "chem":
        return None
    root = (deck_dir / "assets" if scope == "deck" else quiz_shared_assets_root(db)).resolve()
    path = (root / rel).resolve()
    return path if path.is_relative_to(root) and path.is_file() else None


def _card_images(conn: "sqlite3.Connection", card_id: str) -> list[dict[str, Any]]:
    row = conn.execute(
        "SELECT structured_json FROM quiz_cards WHERE id = ?", (card_id,)
    ).fetchone()
    images = json.loads(row["structured_json"] or "{}").get("images") if row else None
    return list(images) if isinstance(images, list) else []


def _copy_out(source: Path, folder: Path, name: str) -> tuple[str, str]:
    data = source.read_bytes()
    target = folder / f"{name}{source.suffix.lower()}"
    target.write_bytes(data)
    return f"{folder.name}/{target.name}", hashlib.sha256(data).hexdigest()


def export_flagged(db: "HeronDB", deck_id: str) -> dict[str, Any]:
    """Write every flagged card (details and pictures) into a new folder of the deck."""
    deck = get_deck(db, deck_id)
    if deck is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT i.*, f.flag_reasons_json, f.flag_note FROM quiz_items i"
            " JOIN quiz_flash_state f ON f.id = i.id"
            " WHERE i.deck_id = ? AND f.flagged = 1"
            " ORDER BY i.section_order, i.item_order",
            (deck_id,),
        ).fetchall()
        if not rows:
            raise QuizValidationError("No flagged cards to export")
        deck_cards = conn.execute(
            "SELECT DISTINCT c.id, c.canonical_name FROM quiz_cards c"
            " JOIN quiz_items i ON i.card_id = c.id WHERE i.deck_id = ?",
            (deck_id,),
        ).fetchall()
        images = {r["card_id"]: _card_images(conn, r["card_id"]) for r in rows}

    deck_dir = resolve_deck_dir(db, deck_id, create=True)
    assert deck_dir is not None
    exports = deck_dir / EXPORTS_DIRNAME
    exports.mkdir(parents=True, exist_ok=True)
    stem = f"flagged-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
    name, n = stem, 2
    while (exports / name).exists():
        name, n = f"{stem}-{n}", n + 1
    target = exports / name
    target.mkdir()

    entries: list[dict[str, Any]] = []
    for index, row in enumerate(rows, 1):
        folder = target / f"{index:03d}"
        folder.mkdir()
        payload = json.loads(row["payload_json"] or "{}")
        front, front_hash = "", ""
        source = _asset_path(db, deck_dir, row["asset_ref"])
        if source is not None:
            front, front_hash = _copy_out(source, folder, "front")
        back: list[dict[str, str]] = []
        for k, image in enumerate(images[row["card_id"]], 1):
            source = _asset_path(db, deck_dir, str(image.get("ref") or ""))
            if source is None:
                continue
            file, digest = _copy_out(source, folder, f"back-{k}")
            back.append({"file": file, "kind": str(image.get("kind") or ""), "sha256": digest})
        values = {
            "answer_canonical": row["answer_canonical"],
            "aliases": json.loads(row["aliases_json"] or "[]"),
            "section_title": row["section_title"],
            "card_id": row["card_id"],
        }
        entries.append(
            {
                "item_id": row["id"],
                "reasons": json.loads(row["flag_reasons_json"] or "[]"),
                "note": row["flag_note"],
                **values,
                "front_image": front,
                "back_images": [{"file": b["file"], "kind": b["kind"]} for b in back],
                "source": payload.get("source") or {},
                "fixed": False,
                "original": {**values, "front_sha256": front_hash, "back_images": back},
            }
        )

    manifest = {
        "format": EXPORT_FORMAT,
        "deck_id": deck_id,
        "deck_title": deck["title"],
        "exported_at": utc_now(),
        "deck_cards": [{"card_id": c["id"], "name": c["canonical_name"]} for c in deck_cards],
        "items": entries,
    }
    (target / MANIFEST_NAME).write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return {"name": name, "path": str(target), "count": len(entries)}


def list_exports(db: "HeronDB", deck_id: str) -> list[dict[str, str]]:
    if get_deck(db, deck_id) is None:
        raise QuizNotFoundError(f"Quiz deck not found: {deck_id}")
    deck_dir = resolve_deck_dir(db, deck_id, create=False)
    exports = deck_dir / EXPORTS_DIRNAME if deck_dir else None
    if exports is None or not exports.is_dir():
        return []
    return [
        {"name": p.name, "path": str(p)}
        for p in sorted(exports.iterdir(), reverse=True)
        if _EXPORT_NAME_RE.match(p.name) and (p / MANIFEST_NAME).is_file()
    ]


def _export_dir(db: "HeronDB", deck_id: str, name: str) -> Path:
    if not _EXPORT_NAME_RE.match(name or ""):
        raise QuizValidationError(f"Illegal export name: {name!r}")
    for entry in list_exports(db, deck_id):
        if entry["name"] == name:
            return Path(entry["path"])
    raise QuizNotFoundError(f"Export not found: {name}")


# ---------------------------------------------------------------------------
# Bringing fixes back
# ---------------------------------------------------------------------------


def _read_fixed_image(folder: Path, ref: Any) -> tuple[bytes, str]:
    try:
        scope, rel = validate_relative_asset_ref(str(ref or ""))
    except ValueError as exc:
        raise QuizValidationError(str(exc)) from exc
    root = folder.resolve()
    path = (root / rel).resolve()
    suffix = path.suffix.lower()
    if scope != "deck" or not path.is_relative_to(root) or not path.is_file():
        raise QuizValidationError(f"Image not found in the export folder: {ref}")
    if path.stat().st_size > MAX_INLINE_ASSET_BYTES:
        raise QuizValidationError(f"Image is too large: {ref}")
    data = path.read_bytes()
    if suffix not in _IMAGE_MAGIC or not data.startswith(_IMAGE_MAGIC[suffix]):
        raise QuizValidationError(f"Not a PNG, JPEG or WebP image: {ref}")
    return data, suffix


def _new_asset(files: dict[str, bytes], stem: str, data: bytes, suffix: str) -> str:
    """Name a picture after its content, so that a replaced one is never cached."""
    name = f"{stem}-{hashlib.sha256(data).hexdigest()[:8]}{suffix}"
    files[name] = data
    return f"assets/{name}"


def _own_card(conn: "sqlite3.Connection", deck_id: str, card_id: str) -> str:
    """Make sure a card about to change belongs to this deck alone.

    Another deck (or a later import of the same file) shares a card by name and
    hint, so a fixed card gets the deck in its hint, and is copied first when
    other decks already use it.
    """
    row = conn.execute("SELECT * FROM quiz_cards WHERE id = ?", (card_id,)).fetchone()
    hint = str(row["disambiguation_hint"] or "")
    if hint.endswith(deck_id):
        return card_id
    hint = f"{hint} · {deck_id}" if hint else deck_id
    shared = conn.execute(
        "SELECT 1 FROM quiz_items WHERE card_id = ? AND deck_id != ?", (card_id, deck_id)
    ).fetchone()
    if shared is None:
        conn.execute(
            "UPDATE quiz_cards SET disambiguation_hint = ?, updated_at = ? WHERE id = ?",
            (hint, utc_now(), card_id),
        )
        return card_id
    new_id = f"card-{uuid.uuid4().hex[:12]}"
    values = dict(row) | {"id": new_id, "disambiguation_hint": hint, "updated_at": utc_now()}
    conn.execute(
        f"INSERT INTO quiz_cards ({', '.join(values)}) VALUES ({', '.join('?' for _ in values)})",
        tuple(values.values()),
    )
    conn.execute(
        "INSERT INTO quiz_card_aliases (alias_norm, card_id, alias_raw, card_type, priority, created_at)"
        " SELECT alias_norm, ?, alias_raw, card_type, priority, created_at"
        " FROM quiz_card_aliases WHERE card_id = ?",
        (new_id, card_id),
    )
    conn.execute(
        "UPDATE quiz_items SET card_id = ? WHERE card_id = ? AND deck_id = ?",
        (new_id, card_id, deck_id),
    )
    return new_id


def _read_manifest(folder: Path, deck_id: str) -> list[dict[str, Any]]:
    try:
        manifest = json.loads((folder / MANIFEST_NAME).read_text(encoding="utf-8-sig"))
        if manifest["format"] != EXPORT_FORMAT or manifest["deck_id"] != deck_id:
            raise QuizValidationError("The manifest does not belong to this deck")
        entries = manifest["items"]
        if not isinstance(entries, list) or not all(isinstance(e, dict) for e in entries):
            raise QuizValidationError("manifest.items must be a list of objects")
        return entries
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise QuizValidationError(f"Cannot read {MANIFEST_NAME}: {exc}") from exc


def _changed_values(entry: dict[str, Any]) -> dict[str, Any]:
    """Column values of an entry that differ from what was exported."""
    original = entry.get("original") or {}
    changes: dict[str, Any] = {}
    for key in ("answer_canonical", "section_title", "card_id", "aliases"):
        if key not in entry or entry[key] == original.get(key):
            continue
        value = entry[key]
        if key == "aliases":
            if not isinstance(value, list) or not all(isinstance(a, str) for a in value):
                raise QuizValidationError(f"{entry.get('item_id')}: aliases must be a list of strings")
            changes["aliases_json"] = json.dumps(value, ensure_ascii=False)
            continue
        if not isinstance(value, str) or (key != "section_title" and not value.strip()):
            raise QuizValidationError(f"{entry.get('item_id')}: {key} must be a non-empty string")
        changes[key] = value
    return changes


def apply_fixes(db: "HeronDB", deck_id: str, export_name: str) -> dict[str, Any]:
    """Take an edited export folder back: same item ids, so records and schedules stay.

    An entry is applied, and its flag cleared, when a picture or a value differs
    from what was exported, or when it says ``"fixed": true``.
    """
    folder = _export_dir(db, deck_id, export_name)
    entries = _read_manifest(folder, deck_id)
    deck_dir = resolve_deck_dir(db, deck_id, create=True)
    assert deck_dir is not None
    with db.connect() as conn:
        flagged = {
            r["id"]
            for r in conn.execute(
                "SELECT f.id FROM quiz_flash_state f JOIN quiz_items i ON i.id = f.id"
                " WHERE f.deck_id = ? AND f.flagged = 1",
                (deck_id,),
            )
        }
        deck_card_ids = {
            r["card_id"]
            for r in conn.execute("SELECT card_id FROM quiz_items WHERE deck_id = ?", (deck_id,))
        }

    # Read and check everything before anything is written.
    files: dict[str, bytes] = {}
    plan: list[dict[str, Any]] = []
    skipped = 0
    for entry in entries:
        item_id = str(entry.get("item_id") or "")
        if item_id not in flagged:
            skipped += 1
            continue
        original = entry.get("original") or {}
        changes = _changed_values(entry)
        if "card_id" in changes and changes["card_id"] not in deck_card_ids:
            raise QuizValidationError(f"{item_id}: card {changes['card_id']!r} is not in this deck")
        if entry.get("front_image"):
            data, suffix = _read_fixed_image(folder, entry["front_image"])
            if hashlib.sha256(data).hexdigest() != original.get("front_sha256"):
                changes["asset_ref"] = _new_asset(files, f"fix-{item_id}", data, suffix)
        back: list[dict[str, str]] | None = None
        listed = entry.get("back_images")
        if isinstance(listed, list):
            pictures = [
                (_read_fixed_image(folder, (b or {}).get("file")), str(b.get("kind") or "other"))
                for b in listed
            ]
            before = [(b.get("sha256"), b.get("kind")) for b in original.get("back_images") or []]
            if [(hashlib.sha256(d).hexdigest(), kind) for (d, _), kind in pictures] != before:
                back = [
                    {"ref": _new_asset(files, "fix-back", data, suffix), "kind": kind}
                    for (data, suffix), kind in pictures
                ]
        if changes or back is not None or entry.get("fixed") is True:
            plan.append({"item_id": item_id, "changes": changes, "back": back})
        else:
            skipped += 1

    if not plan:
        return {"updated": 0, "skipped": skipped, "backup": None}

    backup = create_deck_backup(db, deck_id, reason="pre_flag_fix")
    assets = deck_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (assets / name).write_bytes(data)

    now = utc_now()
    with db.connect() as conn:
        for step in plan:
            item_id, changes = step["item_id"], step["changes"]
            if changes:
                columns = ", ".join(f"{c} = ?" for c in changes)
                conn.execute(
                    f"UPDATE quiz_items SET {columns}, updated_at = ? WHERE id = ? AND deck_id = ?",
                    (*changes.values(), now, item_id, deck_id),
                )
            if step["back"] is not None:
                card_id = conn.execute(
                    "SELECT card_id FROM quiz_items WHERE id = ?", (item_id,)
                ).fetchone()["card_id"]
                if card_id and conn.execute(
                    "SELECT 1 FROM quiz_cards WHERE id = ?", (card_id,)
                ).fetchone():
                    card_id = _own_card(conn, deck_id, card_id)
                    row = conn.execute(
                        "SELECT structured_json FROM quiz_cards WHERE id = ?", (card_id,)
                    ).fetchone()
                    structured = json.loads(row["structured_json"] or "{}")
                    structured["images"] = step["back"]
                    conn.execute(
                        "UPDATE quiz_cards SET structured_json = ?, updated_at = ? WHERE id = ?",
                        (json.dumps(structured, ensure_ascii=False), now, card_id),
                    )
            clear_flag(conn, item_id)
        conn.execute("UPDATE quiz_decks SET updated_at = ? WHERE id = ?", (now, deck_id))

    return {"updated": len(plan), "skipped": skipped, "backup": backup["filename"]}


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

flash_router = APIRouter()


class FlashResultRequest(BaseModel):
    item_id: str
    result: Literal["known", "unknown"]


class FlashFlagRequest(BaseModel):
    item_id: str
    reasons: list[str] = []
    note: str = ""


class FlashExportRequest(BaseModel):
    name: str


def _run(call: Any) -> Any:
    try:
        return call()
    except QuizNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except QuizError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@flash_router.get("/decks/{deck_id}/flash")
def api_flash_states(deck_id: str) -> dict[str, Any]:
    return {"states": _run(lambda: list_states(get_db(), deck_id))}


@flash_router.post("/decks/{deck_id}/flash/result")
def api_flash_result(deck_id: str, body: FlashResultRequest) -> dict[str, Any]:
    return _run(lambda: record_result(get_db(), deck_id, body.item_id, body.result))


@flash_router.post("/decks/{deck_id}/flash/flag")
def api_flash_flag(deck_id: str, body: FlashFlagRequest) -> dict[str, Any]:
    return _run(lambda: flag_item(get_db(), deck_id, body.item_id, body.reasons, body.note))


@flash_router.delete("/decks/{deck_id}/flash/flag/{item_id}")
def api_flash_unflag(deck_id: str, item_id: str) -> dict[str, Any]:
    return _run(lambda: unflag_item(get_db(), deck_id, item_id))


@flash_router.get("/decks/{deck_id}/flash/exports")
def api_flash_exports(deck_id: str) -> dict[str, Any]:
    return {"exports": _run(lambda: list_exports(get_db(), deck_id))}


@flash_router.post("/decks/{deck_id}/flash/exports")
def api_flash_export(deck_id: str) -> dict[str, Any]:
    return _run(lambda: export_flagged(get_db(), deck_id))


@flash_router.post("/decks/{deck_id}/flash/exports/open")
def api_flash_open_export(deck_id: str, body: FlashExportRequest) -> dict[str, Any]:
    folder = _run(lambda: _export_dir(get_db(), deck_id, body.name))
    open_with_default_app(folder)
    return {"opened": True}


@flash_router.post("/decks/{deck_id}/flash/exports/apply")
def api_flash_apply(deck_id: str, body: FlashExportRequest) -> dict[str, Any]:
    return _run(lambda: apply_fixes(get_db(), deck_id, body.name))
