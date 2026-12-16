"""Atomic state.json manager for textbook workspaces (single source of truth for step/chapter status)."""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def file_sha256(path: Path) -> str:
    if not path.exists():
        return ""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def default_state(workspace_id: str, slug: str, title: str, subject: str) -> dict[str, Any]:
    return {
        "schema": 1,
        "workspace_id": workspace_id,
        "slug": slug,
        "title": title,
        "subject": subject,
        "page_offset": 0,
        "syllabus": {
            "status": "pending",  # pending | done | failed
            "syllabus_id": "",
            "syllabus_title": "",
            "source_file": "",
            "point_count": 0,
            "updated_at": "",
        },
        "book": {
            "status": "pending",  # pending | ocr_done | sliced | failed
            "source_file": "",
            "ocr_provider": "",
            "page_count": 0,
            "chapter_count": 0,
            "updated_at": "",
        },
        "mapping": {
            "status": "pending",  # pending | coarse | progressive | failed
            "covered_points": 0,
            "uncovered_points": 0,
            "beyond_syllabus_kps": 0,
            "updated_at": "",
        },
        "chapters": {},
        "updated_at": _now(),
    }


def load_state(workspace_dir: Path, workspace_id: str = "", slug: str = "", title: str = "", subject: str = "") -> dict[str, Any]:
    path = workspace_dir / "state.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    return default_state(workspace_id, slug, title, subject)


def save_state(workspace_dir: Path, state: dict[str, Any]) -> dict[str, Any]:
    """Atomic write via sibling temp file + os.replace."""
    os.makedirs(workspace_dir, exist_ok=True)
    state["updated_at"] = _now()
    target = workspace_dir / "state.json"
    tmp = workspace_dir / "state.json.tmp"
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, target)
    return state
