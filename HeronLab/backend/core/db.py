"""SQLite registry for Heron global settings, LLM profiles, workspaces, and cross-module knowledge entities."""
from __future__ import annotations

import os
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

from . import installed_modules
from .config import ensure_data_root_layout, get_bootstrap_data_root
from .db_parts.chat import ChatMixin
from .db_parts.schema import SCHEMA_SQL, add_missing_columns, utc_now
from .db_parts.settings_profiles import SettingsProfilesMixin
from .db_parts.workspaces import WorkspacesMixin
from .module_registry import ModuleManifest, drop_failed_module, list_modules


class HeronDB(SettingsProfilesMixin, WorkspacesMixin, ChatMixin):
    """Thread-safe SQLite wrapper using short-lived connections."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._data_root = get_bootstrap_data_root()
        self.db_path = db_path or (self._data_root / "heron.db")
        os.makedirs(self.db_path.parent, exist_ok=True)
        self._init_schema()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            # Columns that older databases lack
            add_missing_columns(conn, "workspaces", (
                ("folder_id", "TEXT NOT NULL DEFAULT ''"),
                ("sort_order", "INTEGER NOT NULL DEFAULT 0"),
            ))
            add_missing_columns(conn, "chat_messages", (("usage_json", "TEXT NOT NULL DEFAULT ''"),))
            add_missing_columns(conn, "chat_sessions", (
                ("engine_id", "TEXT NOT NULL DEFAULT 'api'"),
                ("engine_session_id", "TEXT NOT NULL DEFAULT ''"),
                ("engine_model", "TEXT NOT NULL DEFAULT ''"),
                ("reasoning_effort", "TEXT NOT NULL DEFAULT ''"),
            ))
            add_missing_columns(conn, "llm_profiles", (
                ("agent_max_steps", "INTEGER DEFAULT NULL"),
                ("reasoning_effort", "TEXT NOT NULL DEFAULT ''"),
            ))
            for manifest in list_modules():
                try:
                    with installed_modules.starting(manifest.id):
                        self._open_module(conn, manifest)
                except Exception as exc:  # noqa: BLE001
                    drop_failed_module(manifest, exc)
            now = utc_now()
            defaults = {
                "data_root": str(self._data_root),
                "obsidian_vault_path": "",
            }
            for k, v in defaults.items():
                conn.execute(
                    "INSERT OR IGNORE INTO global_settings (key, value, updated_at) VALUES (?, ?, ?)",
                    (k, v, now),
                )
        self.ensure_default_ocr_profile()

    def _open_module(self, conn: sqlite3.Connection, manifest: ModuleManifest) -> None:
        """Brings the module's tables and stored paths up to date."""
        row = conn.execute("SELECT * FROM module_data WHERE module_id = ?", (manifest.id,)).fetchone()
        version = row["data_version"] if row else 1
        root = str(self._data_root)
        if not installed_modules.is_built_in(manifest.id):
            installed_modules.refuse_newer_data(version, manifest.data_version)
        conn.commit()
        backup = self._back_up(conn, manifest) if version < manifest.data_version else None
        try:
            if manifest.tables is not None:
                conn.executescript(manifest.tables.create)
                if manifest.tables.upgrade is not None:
                    manifest.tables.upgrade(conn)
            # The data may have moved while the module was not installed.
            if row and row["data_root"] != root and manifest.rewrite_stored_paths:
                from .storage_migrator import path_rewriter

                rewrite = path_rewriter([Path(row["data_root"])], self._data_root)
                manifest.rewrite_stored_paths(conn, rewrite, utc_now())
            now = (manifest.id, max(version, manifest.data_version), root)
            if row is None or tuple(row) != now:
                conn.execute("INSERT OR REPLACE INTO module_data VALUES (?, ?, ?)", now)
            conn.commit()
        except Exception:
            conn.rollback()
            if backup is not None:
                with closing(sqlite3.connect(backup)) as saved:
                    saved.backup(conn)
            raise

    def _back_up(self, conn: sqlite3.Connection, manifest: ModuleManifest) -> Path:
        folder = self.db_path.parent / "db-backup"
        folder.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        path = folder / f"heron-{stamp}-before-{manifest.id}-data-{manifest.data_version}.db"
        with closing(sqlite3.connect(path)) as copy:
            conn.backup(copy)
        return path

    def module_data_version(self, module_id: str) -> int:
        with self.connect() as conn:
            row = conn.execute(
                "SELECT data_version FROM module_data WHERE module_id = ?", (module_id,)
            ).fetchone()
        return row["data_version"] if row else 1

    def rebind_data_root(self, new_root: Path) -> None:
        """Switch active data_root and db_path after storage migration."""
        self._data_root = new_root
        self.db_path = new_root / "heron.db"
        ensure_data_root_layout(new_root)
        self._init_schema()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=30.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


_db_singleton: HeronDB | None = None


def get_db() -> HeronDB:
    global _db_singleton
    if _db_singleton is None:
        _db_singleton = HeronDB()
    return _db_singleton


def reset_db_singleton(db: HeronDB | None = None) -> None:
    """Test helper to swap or clear singleton."""
    global _db_singleton
    _db_singleton = db
