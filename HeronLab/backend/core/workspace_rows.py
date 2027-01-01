"""Archive, restore and move helpers for modules whose items are rows of the ``workspaces`` table."""
from __future__ import annotations

import contextlib
import json
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from .archive import move_to_archive, remove_archive_sidecars
from .db_parts.workspaces import workspace_child_tables

if TYPE_CHECKING:
    import sqlite3

    from .db import HeronDB

_ROW_COLUMNS = (
    "id", "module_type", "slug", "title", "subject", "workspace_path", "output_path",
    "status", "folder_id", "sort_order", "created_at", "updated_at",
)


def archive_metadata(ws: dict[str, Any], _item_dir: Path | None = None) -> dict[str, Any]:
    return {
        "module_type": ws.get("module_type", ""),
        "original_id": ws.get("id", ""),
        "title": ws.get("title", ""),
        "slug": ws.get("slug", ""),
        "subject": ws.get("subject", ""),
        "meta": ws.get("meta") or {},
        "status": ws.get("status", ""),
    }


def archive_workspace(db: "HeronDB", ws: dict[str, Any], archive_root: Path) -> dict[str, Any]:
    """Move the directory to the archive and delete the row; the move is undone if that fails."""
    ws_dir = Path(ws["workspace_path"])
    archived = move_to_archive(ws_dir, archive_root, metadata=archive_metadata(ws))
    try:
        db.delete_workspace(ws["id"])
    except Exception:
        if archived is not None:
            shutil.move(str(archived), str(ws_dir))
            remove_archive_sidecars(ws_dir)
            with contextlib.suppress(OSError):  # only when empty
                archived.parent.rmdir()
        raise
    return {"deleted": True, "archived_to": str(archived) if archived is not None else ""}


def insert_workspace_row(conn: "sqlite3.Connection", row: dict[str, Any]) -> None:
    """Put a deleted row back as it was."""
    values = [row.get(c) for c in _ROW_COLUMNS]
    marks = ", ".join("?" for _ in range(len(values) + 1))
    conn.execute(
        f"INSERT INTO workspaces ({', '.join(_ROW_COLUMNS)}, meta_json) VALUES ({marks})",
        (*values, json.dumps(row.get("meta") or {}, ensure_ascii=False)),
    )


def snapshot_child_rows(db: "HeronDB", workspace_id: str) -> dict[str, list[dict[str, Any]]]:
    """The rows that ``delete_workspace`` deletes along with the workspace, by table."""
    with db.connect() as conn:
        return {
            table: [
                dict(row)
                for row in conn.execute(f"SELECT * FROM {table} WHERE workspace_id = ?", (workspace_id,))
            ]
            for table in workspace_child_tables()
        }


def restore_workspace(db: "HeronDB", row: dict[str, Any], child_rows: Any) -> None:
    """Put a deleted workspace back with the rows from ``snapshot_child_rows``."""
    with db.connect() as conn:
        insert_workspace_row(conn, row)
        for table in workspace_child_tables():
            for child in (child_rows or {}).get(table, []):
                marks = ", ".join("?" for _ in child)
                conn.execute(
                    f"INSERT OR IGNORE INTO {table} ({', '.join(child)}) VALUES ({marks})",
                    tuple(child.values()),
                )


def make_path_rewriter(
    module_id: str,
) -> Callable[["sqlite3.Connection", Callable[[str], str], str], None]:
    """``rewrite_stored_paths`` for a manifest: each module moves only its own rows."""

    def _rewrite(conn: "sqlite3.Connection", rewrite: Callable[[str], str], now: str) -> None:
        rows = conn.execute(
            "SELECT id, workspace_path, output_path FROM workspaces WHERE module_type = ?", (module_id,)
        ).fetchall()
        for r in rows:
            paths = (rewrite(r["workspace_path"]), rewrite(r["output_path"]))
            if paths != (r["workspace_path"], r["output_path"]):
                conn.execute(
                    "UPDATE workspaces SET workspace_path=?, output_path=?, updated_at=? WHERE id=?",
                    (*paths, now, r["id"]),
                )

    return _rewrite
