"""Versions of the notes of one video, with the doubts about their words."""
from __future__ import annotations

import os
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backend.core import text_check

from ..files import read_json, write_atomic, write_json
from .contract import NotesError
from .templates import TEMPLATES
from .upgrade import SCHEMA_VERSION, upgrade

_lock = threading.RLock()  # requests may arrive on several threads


def view(notes: dict[str, Any]) -> dict[str, Any]:
    """The notes with their blocks as they read now, and ``marks`` where the doubts stand in them."""

    def block(b: dict[str, Any]) -> dict[str, Any]:
        text, marks = text_check.shown(b["id"], b["text"], notes["doubts"])
        return {**b, "text": text, "marks": marks}

    originals = {b["id"]: b["text"] for s in notes["sections"] for b in s["blocks"]}
    return {
        **notes,
        "sections": [{**s, "blocks": [block(b) for b in s["blocks"]]} for s in notes["sections"]],
        "doubts": text_check.in_context(notes["doubts"], originals),
    }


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
        return upgrade(notes)  # an old file is only changed once the user decides something

    def add(self, template_id: str, notes: dict[str, Any]) -> dict[str, Any]:
        with _lock:
            index = self.index()
            entry = index.setdefault(template_id, {"active": 0, "versions": []})
            try:
                before = self.load(template_id)["doubts"]
            except NotesError:
                before = []  # the first version, or its file is gone
            text_check.accept_certain(notes["doubts"], text_check.turned_down(before))
            version = max((v["version"] for v in entry["versions"]), default=0) + 1
            created = datetime.now(timezone.utc).isoformat(timespec="seconds")
            notes = {"schema_version": SCHEMA_VERSION, "template": template_id, "version": version,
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

    def decide(
        self, template_id: str, version: int, doubt_id: str, decision: str, custom: str = ""
    ) -> dict[str, Any]:
        """Settle one doubt, or take the decision back with an empty one."""

        def change(doubts: list[text_check.Doubt]) -> None:
            doubt = text_check.decide(doubts, doubt_id, decision, custom)
            if not doubt["places"] and decision in ("accept", "custom"):
                raise ValueError("The original words are no longer in this paragraph.")

        return self._change(template_id, version, change)

    def decide_many(
        self, template_id: str, version: int, ids: list[str], decision: str
    ) -> dict[str, Any]:
        """Accept or keep several doubts, or take their decisions back; those without a place cannot be accepted."""

        def change(doubts: list[text_check.Doubt]) -> None:
            lost = {d["id"] for d in doubts if decision == "accept" and not d["places"]}
            text_check.decide_many(doubts, [i for i in ids if i not in lost], decision)

        return self._change(template_id, version, change)

    def accept_confident(self, template_id: str, version: int) -> dict[str, Any]:
        return self._change(template_id, version, text_check.accept_confident)

    def _change(
        self, template_id: str, version: int, change: Callable[[list[text_check.Doubt]], Any]
    ) -> dict[str, Any]:
        with _lock:
            notes = self.load(template_id, version)
            try:
                change(notes["doubts"])
            except (LookupError, ValueError) as exc:
                raise NotesError(str(exc.args[0])) from exc
            self._keep_old_file(template_id, version)
            self._write(notes)
        return notes

    def _keep_old_file(self, template_id: str, version: int) -> None:
        """Earlier versions of the program cannot read the present format; this copy lets one go back."""
        path = self.path(template_id, version)
        if (read_json(path) or {}).get("schema_version", 1) >= SCHEMA_VERSION:
            return
        copy = self.path(template_id, version, "v1.json")
        temp = copy.with_name(copy.name + ".tmp")
        shutil.copyfile(path, temp)
        os.replace(temp, copy)

    def _write(self, notes: dict[str, Any]) -> None:
        template_id, version = notes["template"], notes["version"]
        write_json(self.path(template_id, version), notes)
        meta = read_json(self._meta_path) or {}
        render = TEMPLATES[template_id].render
        write_atomic(self.path(template_id, version, "md"), render(meta, notes))

    def _write_index(self, templates: dict[str, Any]) -> None:
        write_json(self._index_path, {"schema_version": 1, "templates": templates})
