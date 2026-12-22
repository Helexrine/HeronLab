"""Versions of the notes of one video, with their unclear words and corrections."""
from __future__ import annotations

import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..files import read_json, write_atomic, write_json
from .contract import NotesError
from .templates import TEMPLATES

_lock = threading.RLock()  # requests may arrive on several threads


def _block(notes: dict[str, Any], block_id: str) -> dict[str, Any]:
    return next(b for s in notes["sections"] for b in s["blocks"] if b["id"] == block_id)


def _replace(notes: dict[str, Any], block_id: str, at: int, old: str, new: str) -> None:
    """Exchange words and keep the recorded places of all later corrections in the block right."""
    block = _block(notes, block_id)
    end = at + len(old)
    if at < 0 or block["text"][at:end] != old:
        raise NotesError("The original words are no longer in this paragraph.")
    block["text"] = block["text"][:at] + new + block["text"][end:]
    for correction in notes["corrections"]:
        for place in correction["places"]:
            if place["block"] == block_id and place["at"] >= end:
                place["at"] += len(new) - len(old)


class NotesStore:
    """``output/<template>/v0001.{json,md}``; ``output/notes.json`` says which version is active."""

    def __init__(self, work_dir: Path) -> None:
        self.output = work_dir / "output"
        self._index_path = self.output / "notes.json"
        self._meta_path = work_dir / "raw" / "meta.json"

    def index(self) -> dict[str, Any]:
        """``{template: {"active": n, "versions": [...]}}``"""
        data = read_json(self._index_path)
        if data is None:
            if self._index_path.exists():
                raise NotesError("The list of note versions is damaged; it was left unchanged.")
            return {}
        return data.get("templates") or {}

    def path(self, template_id: str, version: int, suffix: str = "json") -> Path:
        if not re.fullmatch(r"[a-z0-9_]+", template_id):
            raise NotesError("Invalid template id.")
        return self.output / template_id / f"v{int(version):04d}.{suffix}"

    def load(self, template_id: str, version: int | None = None) -> dict[str, Any]:
        with _lock:
            if version is None:
                version = (self.index().get(template_id) or {}).get("active")
            notes = read_json(self.path(template_id, version)) if version else None
        if notes is None:
            raise NotesError("These notes do not exist.")
        return notes

    def add(self, template_id: str, notes: dict[str, Any]) -> dict[str, Any]:
        with _lock:
            index = self.index()
            entry = index.setdefault(template_id, {"active": 0, "versions": []})
            version = max((v["version"] for v in entry["versions"]), default=0) + 1
            created = datetime.now(timezone.utc).isoformat(timespec="seconds")
            notes = {"schema_version": 1, "template": template_id, "version": version,
                     "created_at": created, **notes}
            self._write(notes)
            entry["versions"].append(
                {k: notes[k] for k in ("version", "created_at", "model", "feedback", "transcript_hash")}
            )
            entry["active"] = version
            self._write_index(index)  # last: a version exists only once it is listed
        return notes

    def activate(self, template_id: str, version: int) -> dict[str, Any]:
        with _lock:
            index = self.index()
            entry = index.get(template_id) or {}
            if version not in [v["version"] for v in entry.get("versions") or []]:
                raise NotesError("This version does not exist.")
            notes = self.load(template_id, version)
            entry["active"] = version
            self._write_index(index)
        return notes

    def resolve(
        self, template_id: str, version: int, unclear_id: str, replacement: str | None = None
    ) -> dict[str, Any]:
        """Settle one unclear item: keep the text as it is, or put ``replacement`` in its place."""
        with _lock:
            notes = self.load(template_id, version)
            item = next((u for u in notes["unclear"] if u["id"] == unclear_id), None)
            if item is None:
                raise NotesError("This item does not exist.")
            if item["status"] != "open":
                raise NotesError("This item has already been settled.")
            if replacement is not None:
                replacement = replacement.strip()
                if not replacement:
                    raise NotesError("The replacement is empty.")
                at = _block(notes, item["block"])["text"].find(item["text"])
                _replace(notes, item["block"], at, item["text"], replacement)
                item["replacement"] = replacement
            item["status"] = "settled"
            self._write(notes)
        return notes

    def set_correction(
        self, template_id: str, version: int, correction_id: str, applied: bool
    ) -> dict[str, Any]:
        """Put the words of the transcript back everywhere, or the corrected ones again."""
        with _lock:
            notes = self.load(template_id, version)
            item = next((c for c in notes["corrections"] if c["id"] == correction_id), None)
            if item is None:
                raise NotesError("This item does not exist.")
            if applied != (item["status"] == "applied"):
                old, new = (item["from"], item["to"]) if applied else (item["to"], item["from"])
                for place in item["places"]:
                    _replace(notes, place["block"], place["at"], old, new)
                item["status"] = "applied" if applied else "reverted"
                self._write(notes)
        return notes

    def _write(self, notes: dict[str, Any]) -> None:
        template_id, version = notes["template"], notes["version"]
        write_json(self.path(template_id, version), notes)
        meta = read_json(self._meta_path) or {}
        render = TEMPLATES[template_id].render
        write_atomic(self.path(template_id, version, "md"), render(meta, notes))

    def _write_index(self, templates: dict[str, Any]) -> None:
        write_json(self._index_path, {"schema_version": 1, "templates": templates})
