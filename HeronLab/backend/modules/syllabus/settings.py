"""Syllabus module-specific settings stored under tool_settings['syllabus']."""
from __future__ import annotations

import json
from typing import Any

from backend.core import legacy_links
from backend.core.db import HeronDB, get_db

MODULE_ID = "syllabus"

DEFAULT_SYLLABUS_SETTINGS: dict[str, Any] = {
    "default_ocr_profile_id": "",
    "extract_profile_id": "",
    "mapping_profile_id": "",
    "auto_confirm": "on",
}


def _former_defaults(database: HeronDB) -> dict[str, Any]:
    """The defaults of the time before the syllabus had settings of its own."""
    tb_cfg = legacy_links.former_settings(database)
    default_ocr = str(tb_cfg.get("default_ocr_profile_id") or "").strip()
    extract_pid = str(
        tb_cfg.get("toc_profile_id") or tb_cfg.get("chapter_profile_id") or ""
    ).strip()
    return {
        "default_ocr_profile_id": default_ocr,
        "extract_profile_id": extract_pid,
        "mapping_profile_id": "",
        "auto_confirm": "on",
    }


def get_syllabus_settings(db: HeronDB | None = None) -> dict[str, Any]:
    """Return syllabus settings, falling back to textbook defaults only before first save."""
    database = db or get_db()
    with database.connect() as conn:
        row = conn.execute(
            "SELECT settings_json FROM tool_settings WHERE module_id = ?",
            (MODULE_ID,),
        ).fetchone()
    if row is not None:
        try:
            saved = json.loads(row["settings_json"])
        except (TypeError, json.JSONDecodeError):
            saved = None
        if isinstance(saved, dict) and saved:
            merged = dict(DEFAULT_SYLLABUS_SETTINGS)
            for key in DEFAULT_SYLLABUS_SETTINGS:
                if key in saved:
                    merged[key] = str(saved.get(key) or "").strip()
            return merged
    return _former_defaults(database)


def save_syllabus_settings(patch: dict[str, Any], db: HeronDB | None = None) -> dict[str, Any]:
    """Persist syllabus settings under tool_settings['syllabus']."""
    database = db or get_db()
    current = get_syllabus_settings(database)
    for key in DEFAULT_SYLLABUS_SETTINGS:
        if key in patch:
            current[key] = str(patch.get(key) or "").strip()
    return database.save_tool_settings(MODULE_ID, current)


def auto_confirm_on(db: HeronDB | None = None) -> bool:
    """Whether certain mappings are confirmed without the user."""
    return get_syllabus_settings(db)["auto_confirm"] != "off"


def resolve_mapping_profile_id(explicit_profile_id: str = "", db: HeronDB | None = None) -> str:
    """Resolve LLM profile ID for mapping: explicit -> mapping_profile_id -> extract_profile_id."""
    explicit = str(explicit_profile_id or "").strip()
    if explicit:
        return explicit
    cfg = get_syllabus_settings(db)
    mapping_pid = str(cfg.get("mapping_profile_id") or "").strip()
    if mapping_pid:
        return mapping_pid
    return str(cfg.get("extract_profile_id") or "").strip()
