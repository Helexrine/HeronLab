"""Tests for Wave 1 upgrades: duplicate deck titles, fuzzy toggle, quiz settings, and per-model agent_max_steps."""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.core.agent_harness import get_configured_max_steps
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.quiz.repository import DuplicateDeckTitleError, create_deck
from backend.modules.quiz.runtime import check_item_answer


@pytest.fixture()
def isolated_env(tmp_path):
    data_root = tmp_path / "heron_data"
    db = HeronDB(tmp_path / "heron.db")
    db.set_global_setting("data_root", str(data_root))
    reset_db_singleton(db)
    app = create_app()
    client = TestClient(app)
    try:
        yield db, client
    finally:
        reset_db_singleton(None)


def test_duplicate_deck_title_rejected_on_create_and_rename(isolated_env):
    db, client = isolated_env
    d1 = create_deck(db, title="Amino Acids")
    with pytest.raises(DuplicateDeckTitleError):
        create_deck(db, title="  amino acids  ")

    r_dup = client.post("/api/modules/quiz/decks", json={"title": "AMINO ACIDS"})
    assert r_dup.status_code == 409

    d2 = create_deck(db, title="World Capitals")
    r_rename_dup = client.patch(
        f"/api/modules/quiz/decks/{d2['id']}", json={"title": "amino acids"}
    )
    assert r_rename_dup.status_code == 409

    # Updating description/tags/meta on same title succeeds
    r_ok = client.patch(
        f"/api/modules/quiz/decks/{d1['id']}",
        json={
            "title": "Amino Acids",
            "description": "20 standard amino acids",
            "tags": ["biochem", "organic"],
            "meta": {"i18n": {"zh": {"title": "氨基酸"}}},
        },
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["description"] == "20 standard amino acids"
    assert body["tags"] == ["biochem", "organic"]
    assert body["meta"]["i18n"]["zh"]["title"] == "氨基酸"


def test_quiz_settings_extended_and_fuzzy_toggle(isolated_env):
    db, client = isolated_env
    r_get = client.get("/api/modules/quiz/settings")
    assert r_get.status_code == 200
    cfg = r_get.json()
    assert cfg["sequential_max_retries"] == 3
    assert cfg["allow_fuzzy_spelling"] is True
    assert cfg["anki_reminder_enabled"] is True
    assert cfg["anki_default_view"] == "card"

    r_put = client.put(
        "/api/modules/quiz/settings",
        json={
            "sequential_max_retries": 5,
            "allow_fuzzy_spelling": False,
            "anki_reminder_enabled": False,
            "anki_default_view": "list",
        },
    )
    assert r_put.status_code == 200
    updated = r_put.json()
    assert updated["sequential_max_retries"] == 5
    assert updated["allow_fuzzy_spelling"] is False
    assert updated["anki_reminder_enabled"] is False
    assert updated["anki_default_view"] == "list"

    # Verify fuzzy spelling is disabled when allow_fuzzy_spelling=False
    deck = create_deck(db, title="Biochem Test")
    r_item = client.post(
        f"/api/modules/quiz/decks/{deck['id']}/items",
        json={"prompt": "Q1", "answer_canonical": "Alanine"},
    )
    assert r_item.status_code == 200
    item_id = r_item.json()["id"]

    res_strict = check_item_answer(db, deck["id"], item_id, "Alanin")
    assert res_strict["correct"] is False

    # Re-enable fuzzy spelling
    client.put("/api/modules/quiz/settings", json={"allow_fuzzy_spelling": True})
    res_fuzzy = check_item_answer(db, deck["id"], item_id, "Alanin")
    assert res_fuzzy["correct"] is True
    assert res_fuzzy["match_type"] == "fuzzy"


def test_per_model_agent_max_steps_and_concurrency(isolated_env):
    db, client = isolated_env
    db.set_global_setting("agent_max_steps", "12")

    r_create = client.post(
        "/api/global/llm-profiles",
        json={
            "name": "DeepSeek",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "sk-test-1234567890",
            "model": "deepseek-chat",
            "max_concurrency": 6,
            "agent_max_steps": 25,
            "supports_vision": False,
        },
    )
    assert r_create.status_code == 200
    prof = r_create.json()
    assert prof["max_concurrency"] == 6
    assert prof["agent_max_steps"] == 25
    assert get_configured_max_steps(db, profile=prof) == 25

    # Update concurrency & clear agent_max_steps back to null (inherit global)
    r_upd = client.put(
        f"/api/global/llm-profiles/{prof['id']}",
        json={"max_concurrency": 8, "agent_max_steps": None},
    )
    assert r_upd.status_code == 200
    prof2 = r_upd.json()
    assert prof2["max_concurrency"] == 8
    assert prof2["agent_max_steps"] is None
    assert get_configured_max_steps(db, profile=prof2) == 12

    # Set unlimited (0)
    r_unlim = client.put(
        f"/api/global/llm-profiles/{prof['id']}",
        json={"agent_max_steps": 0},
    )
    assert r_unlim.status_code == 200
    assert get_configured_max_steps(db, profile=r_unlim.json()) == 0
