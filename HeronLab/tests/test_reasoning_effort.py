"""Thinking levels of API models: which are offered, which is sent, and what history goes along."""
from __future__ import annotations

import asyncio
import sqlite3
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.core import agent_harness, llm_client
from backend.core.agent_run_manager import agent_run_manager
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app

DEEPSEEK = {
    "name": "DS",
    "base_url": "https://api.deepseek.com/v1",
    "api_key": "sk-mock123456",
    "model": "deepseek-flash",
}
OTHER = {**DEEPSEEK, "name": "Other", "base_url": "https://example.com/v1"}
PROFILES = "/api/global/llm-profiles"


@pytest.fixture
def env(tmp_path, monkeypatch):
    """A client, its database, and every request sent to the model."""
    db = HeronDB(db_path=tmp_path / "heron.db")
    db.set_global_setting("data_root", str(tmp_path))
    reset_db_singleton(db)
    requests: list[dict[str, Any]] = []

    async def create(**kwargs: Any):
        requests.append(kwargs)

        async def chunks():
            delta = SimpleNamespace(reasoning_content="想", content="好", tool_calls=None)
            yield SimpleNamespace(choices=[SimpleNamespace(delta=delta)], usage=None)

        return chunks()

    fake = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    for module in (agent_harness, llm_client):
        monkeypatch.setattr(module, "AsyncOpenAI", lambda **_kw: fake)
    yield SimpleNamespace(client=TestClient(create_app()), db=db, requests=requests)
    agent_run_manager.reset_for_tests()
    reset_db_singleton(None)


def test_levels_are_offered_only_where_they_are_known(env) -> None:
    assert env.client.post(PROFILES, json=DEEPSEEK).json()["efforts"] == ["none", "low", "high", "max"]
    other = env.client.post(PROFILES, json=OTHER).json()
    assert (other["efforts"], other["reasoning_effort"]) == ([], "")
    url = f"{PROFILES}/{other['id']}"
    assert env.client.put(url, json={"reasoning_effort": "high"}).status_code == 400
    assert env.client.post(PROFILES, json={**DEEPSEEK, "reasoning_effort": "medium"}).status_code == 400


def test_chat_level_wins_over_the_profile_and_nothing_is_sent_by_default(env) -> None:
    profile = env.client.post(PROFILES, json=DEEPSEEK).json()
    other = env.client.post(PROFILES, json=OTHER).json()
    workspace = env.client.post("/api/modules/textbook/workspaces", json={"title": "W", "subject": ""}).json()
    session = env.client.post(
        "/api/agent/sessions", json={"module_type": "textbook", "workspace_id": workspace["id"]}
    ).json()
    url = f"/api/agent/sessions/{session['id']}"

    def send(profile_id: str = profile["id"]) -> dict[str, Any]:
        body = {"message": "hi", "model_profile_id": profile_id}
        assert '"error"' not in env.client.post(f"{url}/stream", json=body).text.replace('"error": ""', "")
        return env.requests[-1]

    assert "reasoning_effort" not in send()
    env.client.put(f"{PROFILES}/{profile['id']}", json={"reasoning_effort": "low"})
    assert send()["reasoning_effort"] == "low"
    # DeepSeek rejects a thinking request with tools unless it gets its earlier reasoning back.
    assert [m["reasoning_content"] for m in env.requests[-1]["messages"] if m["role"] == "assistant"] == ["想"]

    assert env.client.patch(url, json={"reasoning_effort": "max"}).json()["reasoning_effort"] == "max"
    assert env.client.patch(url, json={"title": "T"}).json()["reasoning_effort"] == "max"
    assert send()["reasoning_effort"] == "max"

    request = send(other["id"])
    assert "reasoning_effort" not in request
    assert not any("reasoning_content" in m for m in request["messages"])

    env.client.patch(url, json={"reasoning_effort": "none"})
    request = send()
    assert request["reasoning_effort"] == "none"
    assert not any("reasoning_content" in m for m in request["messages"])
    assert env.client.patch(url, json={"reasoning_effort": "huge"}).status_code == 422


def test_profile_level_applies_outside_chats(env) -> None:
    profile = env.db.create_llm_profile({**DEEPSEEK, "reasoning_effort": "none"})
    client = llm_client.LLMClient(env.db)
    assert asyncio.run(client.chat_text(profile["id"], "s", "u")) == "好"
    assert env.requests[-1]["reasoning_effort"] == "none"


def test_existing_profiles_and_sessions_keep_the_model_default(tmp_path) -> None:
    path = tmp_path / "heron.db"
    db = HeronDB(db_path=path)
    profile, session = db.create_llm_profile(DEEPSEEK), db.create_chat_session("textbook", "ws")
    with sqlite3.connect(path) as conn:
        for table in ("llm_profiles", "chat_sessions"):
            conn.execute(f"ALTER TABLE {table} DROP COLUMN reasoning_effort")
    db = HeronDB(db_path=path)
    assert db.get_llm_profile(profile["id"])["reasoning_effort"] == ""
    assert db.get_chat_session(session["id"])["reasoning_effort"] == ""
