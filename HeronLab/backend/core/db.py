"""SQLite registry for Heron global settings, LLM profiles, workspaces, and cross-module knowledge entities."""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from .config import ensure_data_root_layout, get_bootstrap_data_root
from .db_parts.chat import ChatMixin
from .db_parts.schema import SCHEMA_SQL, utc_now
from .db_parts.settings_profiles import SettingsProfilesMixin
from .db_parts.syllabus import SyllabusMixin
from .db_parts.workspaces import WorkspacesMixin


class HeronDB(SettingsProfilesMixin, SyllabusMixin, WorkspacesMixin, ChatMixin):
    """Thread-safe SQLite wrapper using short-lived connections."""

    def __init__(self, db_path: Path | None = None) -> None:
        self._data_root = get_bootstrap_data_root()
        self.db_path = db_path or (self._data_root / "heron.db")
        os.makedirs(self.db_path.parent, exist_ok=True)
        self._init_schema()

    def _init_schema(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)
            # Idempotent column migrations for existing databases
            for tbl in ("workspaces", "syllabi"):
                cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({tbl})").fetchall()}
                if "folder_id" not in cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN folder_id TEXT NOT NULL DEFAULT ''")
                if "sort_order" not in cols:
                    conn.execute(f"ALTER TABLE {tbl} ADD COLUMN sort_order INTEGER NOT NULL DEFAULT 0")
            syl_cols = {r["name"] for r in conn.execute("PRAGMA table_info(syllabi)").fetchall()}
            syl_migrations = (
                ("exam_board", "TEXT NOT NULL DEFAULT ''"),
                ("spec_code", "TEXT NOT NULL DEFAULT ''"),
                ("spec_version", "TEXT NOT NULL DEFAULT ''"),
                ("route_rules_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("schema_version", "INTEGER NOT NULL DEFAULT 1"),
            )
            for col_name, col_def in syl_migrations:
                if col_name not in syl_cols:
                    conn.execute(f"ALTER TABLE syllabi ADD COLUMN {col_name} {col_def}")
            msg_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(chat_messages)").fetchall()
            }
            if "usage_json" not in msg_cols:
                conn.execute(
                    "ALTER TABLE chat_messages ADD COLUMN usage_json TEXT NOT NULL DEFAULT ''"
                )
            ses_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(chat_sessions)").fetchall()
            }
            for col_name, default in (
                ("engine_id", "api"),
                ("engine_session_id", ""),
                ("engine_model", ""),
                ("reasoning_effort", ""),
            ):
                if col_name not in ses_cols:
                    conn.execute(
                        f"ALTER TABLE chat_sessions ADD COLUMN {col_name} TEXT NOT NULL DEFAULT '{default}'"
                    )
            llm_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(llm_profiles)").fetchall()
            }
            if "agent_max_steps" not in llm_cols:
                conn.execute(
                    "ALTER TABLE llm_profiles ADD COLUMN agent_max_steps INTEGER DEFAULT NULL"
                )
            if "reasoning_effort" not in llm_cols:
                conn.execute(
                    "ALTER TABLE llm_profiles ADD COLUMN reasoning_effort TEXT NOT NULL DEFAULT ''"
                )
            for table, name, definition in (
                ("question_groups", "text_check_json", "TEXT NOT NULL DEFAULT '{}'"),
                ("question_groups", "label", "TEXT NOT NULL DEFAULT ''"),
                ("question_papers", "title", "TEXT NOT NULL DEFAULT ''"),
                ("question_papers", "source_type", "TEXT NOT NULL DEFAULT ''"),
                ("question_collections", "folder_id", "TEXT NOT NULL DEFAULT ''"),
                ("question_collections", "sort_order", "INTEGER NOT NULL DEFAULT 0"),
                ("question_collections", "updated_at", "TEXT NOT NULL DEFAULT ''"),
            ):
                cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()}
                if name not in cols:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
            branch_cols = {
                r["name"] for r in conn.execute("PRAGMA table_info(kg_branches)").fetchall()
            }
            if "kind" not in branch_cols:
                conn.execute(
                    "ALTER TABLE kg_branches ADD COLUMN kind TEXT NOT NULL DEFAULT 'child'"
                )
                # Only the sample data could create branches before this column existed.
                conn.execute(
                    "UPDATE kg_branches SET kind = 'related' WHERE title IN ('依赖', '联系', '相关')"
                )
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
