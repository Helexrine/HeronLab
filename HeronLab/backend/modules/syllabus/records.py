"""What a syllabus keeps about reviewing its mappings.

The mappings themselves are rows of the mapping table. One record per syllabus
holds what the table cannot say: the material chosen last, why items have no
home, what the user discarded, and what a model has been asked about.
"""
from __future__ import annotations

import threading
from typing import Any

from backend.core import mapping_review
from backend.core.db import HeronDB

STORE = mapping_review.RunStore("syllabus_mapping_runs", "sylr")
_lock = threading.RLock()


def unit_mark(module: str, kind: str, container_id: str, key: str, route_id: str) -> str:
    """Names a unit a model was asked about, for the points of one route."""
    return f"{module}/{kind}/{container_id}/{key}@{route_id}"


def find(db: HeronDB, syllabus_id: str) -> dict[str, Any] | None:
    return next((run for run in STORE.list(db) if run.get("syllabus_id") == syllabus_id), None)


def ensure(db: HeronDB, syllabus_id: str) -> dict[str, Any]:
    with _lock:
        return find(db, syllabus_id) or STORE.create(
            db,
            {
                "syllabus_id": syllabus_id, "route_id": "", "everything": True, "units": [], "points": [],
                "sections": [], "items": [], "reasons": {}, "dropped": [], "asked": [],
            },
        )


def remember(db: HeronDB, syllabus_id: str, asked: list[str], reasons: dict[str, str]) -> None:
    def change(run: dict[str, Any]) -> None:
        run["asked"] = sorted({*run["asked"], *asked})
        run["reasons"] = {**run["reasons"], **reasons}

    STORE.update(db, ensure(db, syllabus_id)["id"], change)


def restore(db: HeronDB, syllabus_id: str, before: dict[str, Any]) -> None:
    """Put back what ``remember`` changed since ``before`` was read."""
    STORE.update(
        db, before["id"], lambda run: run.update(asked=before["asked"], reasons=before["reasons"])
    )


def forget(db: HeronDB, syllabus_id: str) -> None:
    if run := find(db, syllabus_id):
        STORE.delete(db, run["id"])
