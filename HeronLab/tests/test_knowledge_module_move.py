"""Data written before the knowledge graph became a module opens unchanged (ADR-012)."""
from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app

DUMP = Path(__file__).resolve().parent / "fixtures" / "knowledge_before_module.sql"
KNOWLEDGE_TABLES = {
    "kg_cards", "kg_card_names", "kg_branches", "kg_branch_items", "kg_positions", "kg_runs",
    "knowledge_mappings", "tool_settings",
}


def _tables(path: Path) -> dict[str, list[tuple]]:
    conn = sqlite3.connect(path)
    try:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
        return {n: sorted(conn.execute(f'SELECT * FROM "{n}"').fetchall(), key=repr) for n in names}
    finally:
        conn.close()


def test_old_database_is_read_without_changing_a_row(tmp_path: Path) -> None:
    path = tmp_path / "heron.db"
    conn = sqlite3.connect(path)
    dump = DUMP.read_text(encoding="utf-8").replace("/old_data", tmp_path.as_posix())
    conn.executescript(dump)
    conn.close()
    before = _tables(path)
    assert all(before[name] for name in KNOWLEDGE_TABLES)

    reset_db_singleton(HeronDB(path))
    try:
        client = TestClient(create_app(), base_url="http://127.0.0.1")
        cards = {c["title"]: c for c in client.get("/api/knowledge/graph").json()["cards"]}
        body = client.get(f"/api/knowledge/cards/{cards['Ammonia']['id']}/body").json()["body"]
        runs = client.get("/api/knowledge/mapping/runs").json()
        settings = client.get("/api/knowledge/mapping/settings").json()
    finally:
        reset_db_singleton(None)

    assert len(cards) == 6 and "氨" in cards["Ammonia"]["aliases"] and "三角锥形" in body
    assert len(runs) == 2 and "用中文写。" in str(settings)
    after = _tables(path)
    assert {name: after[name] for name in before} == before
    # Tables that other modules added since are created empty (the FTS index keeps tables of its own);
    # ``module_data`` notes the data version of each module.
    after.pop("module_data")
    assert not any(rows for name, rows in after.items() if name not in before and "_search_" not in name)
