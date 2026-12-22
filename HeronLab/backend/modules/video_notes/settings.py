"""Module settings: runtime folder, default models and the editable template instructions."""
from __future__ import annotations

import ipaddress
from dataclasses import replace
from typing import Any
from urllib.parse import urlsplit

from backend.core.db import HeronDB

from .notes import TEMPLATES, NotesError, Template
from .transcribe import Toolchain

MODULE_ID = "video_notes"

DEFAULTS: dict[str, Any] = {
    "toolchain_dir": "",  # empty = VIDEO_TEXT_HOME or the default folder
    "online_profile_id": "",
    "local_profile_id": "",
    "instructions": {},  # template id -> text that replaces the built-in instructions
}


def get_settings(db: HeronDB) -> dict[str, Any]:
    return db.get_tool_settings(MODULE_ID, DEFAULTS)


def save_settings(db: HeronDB, patch: dict[str, Any]) -> dict[str, Any]:
    current = get_settings(db)
    for key in ("toolchain_dir", "online_profile_id", "local_profile_id"):
        if isinstance(patch.get(key), str):
            current[key] = patch[key].strip()
    if isinstance(patch.get("instructions"), dict):
        # The built-in text is not stored, so that later improvements to it still arrive.
        current["instructions"] = {
            tid: text.strip()
            for tid, text in patch["instructions"].items()
            if tid in TEMPLATES and isinstance(text, str)
            and text.strip() not in ("", TEMPLATES[tid].instructions)
        }
    return db.save_tool_settings(MODULE_ID, current)


def get_toolchain(db: HeronDB) -> Toolchain:
    return Toolchain.locate(get_settings(db)["toolchain_dir"])


def get_template(db: HeronDB, template_id: str) -> Template:
    template = TEMPLATES.get(template_id)
    if template is None:
        raise NotesError("This template does not exist.")
    text = get_settings(db)["instructions"].get(template_id)
    return replace(template, instructions=text) if text else template


def is_local_model(base_url: str) -> bool:
    host = (urlsplit(base_url).hostname or "").lower()
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host == "localhost"
    return address.is_loopback or address.is_private


def default_profile_id(db: HeronDB, platform: str) -> str:
    """The model offered first; empty when a local video has no local model to go to."""
    settings, profiles = get_settings(db), db.list_llm_profiles()
    local = platform == "local"
    chosen = settings["local_profile_id" if local else "online_profile_id"]
    if any(p["id"] == chosen for p in profiles):
        return chosen
    usable = [p for p in profiles if not local or is_local_model(p["base_url"])]
    return usable[0]["id"] if usable else ""


def public_settings(db: HeronDB) -> dict[str, Any]:
    settings = get_settings(db)
    return {
        "settings": settings,
        "templates": [
            {
                "id": t.id,
                "name": t.name,
                "instructions": settings["instructions"].get(t.id) or t.instructions,
                "builtin_instructions": t.instructions,
            }
            for t in TEMPLATES.values()
        ],
        "toolchain": get_toolchain(db).status(),
        "default_profiles": {p: default_profile_id(db, p) for p in ("online", "local")},
        # For a warning before the transcript of a local video leaves the computer.
        "local_profile_ids": [p["id"] for p in db.list_llm_profiles() if is_local_model(p["base_url"])],
    }
