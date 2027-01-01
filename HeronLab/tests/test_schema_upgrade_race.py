"""Two processes that open an old database at the same time both start."""
from __future__ import annotations

import sqlite3

import pytest

from backend.core.db_parts.schema import add_missing_columns


class _OtherProcessFirst(sqlite3.Connection):
    """Another connection adds the column right after this one saw that it was missing."""

    def execute(self, sql: str, *args):  # type: ignore[override]
        if sql.startswith("ALTER TABLE") and "first" in sql:
            super().execute(sql)
        return super().execute(sql, *args)


def _open() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", factory=_OtherProcessFirst)
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE t (id TEXT)")
    return conn


def test_a_column_added_by_another_process_meanwhile_is_fine() -> None:
    conn = _open()
    assert add_missing_columns(conn, "t", (("first", "TEXT"), ("second", "TEXT"))) == ["second"]
    assert [row["name"] for row in conn.execute("PRAGMA table_info(t)")] == ["id", "first", "second"]


def test_other_errors_are_not_hidden() -> None:
    with pytest.raises(sqlite3.OperationalError):
        add_missing_columns(_open(), "t", (("third", "TEXT UNIQUE"),))
