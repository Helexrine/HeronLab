"""Deleting, renaming and archiving chat sessions."""
from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from backend.core import agent_run_manager as runs
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import app


@pytest.fixture
def db(tmp_path: Path):
    database = HeronDB(tmp_path / "heron.db")
    reset_db_singleton(database)
    runs.agent_run_manager.reset_for_tests()
    yield database
    runs.agent_run_manager.reset_for_tests()
    reset_db_singleton(None)


def test_deleting_a_session_ends_its_run(db: HeronDB, monkeypatch: pytest.MonkeyPatch) -> None:
    class SlowEngine:
        async def run_turn(self, turn):
            while True:
                turn.db.add_chat_message(turn.session["id"], role="assistant", content="x")
                yield {"type": "tick"}
                await asyncio.sleep(0.02)

    monkeypatch.setattr(runs, "get_engine", lambda _id: SlowEngine())
    session = db.create_chat_session("textbook", "w", "Chat")

    async def scenario() -> None:
        runs.agent_run_manager.start_run(
            db=db, session_id=session["id"], user_message="hi", model_profile_id=""
        )
        await asyncio.sleep(0.1)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            res = await client.delete(f"/api/agent/sessions/{session['id']}")
            assert res.json() == {"deleted": True}
            assert not runs.agent_run_manager.has_active_run(session["id"])
            await asyncio.sleep(0.1)
            again = await client.delete(f"/api/agent/sessions/{session['id']}")
            assert again.status_code == 404

    asyncio.run(scenario())
    assert db.list_chat_messages(session["id"]) == []


def test_only_messages_change_the_session_order(db: HeronDB) -> None:
    session = db.create_chat_session("textbook", "w", "Old")
    with db.connect() as conn:
        conn.execute("UPDATE chat_sessions SET updated_at = '2020-01-01T00:00:00+00:00'")

    db.update_chat_session(session["id"], title="Renamed")
    changed = db.update_chat_session(session["id"], archived=True)
    assert changed["title"] == "Renamed"
    assert changed["updated_at"].startswith("2020")

    db.add_chat_message(session["id"], role="user", content="hi")
    assert not db.get_chat_session(session["id"])["updated_at"].startswith("2020")
