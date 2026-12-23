"""M3-3 unit and end-to-end tests: QuestionTypePlugin and the Quiz runtime API."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core import config as core_config
from backend.core import db as core_db
from backend.main import create_app
from backend.modules.quiz.plugins import TextRecallPlugin, get_question_type_plugin
from backend.modules.quiz.schema import QuizItemInput


@pytest.fixture()
def quiz_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    data_root = tmp_path / "heron_data"
    data_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HERON_DATA_ROOT", str(data_root))
    monkeypatch.setattr(core_config, "_data_root_override", None, raising=False)
    monkeypatch.setattr(core_db, "_db_singleton", None, raising=False)
    app = create_app()
    with TestClient(app) as client:
        yield client
    monkeypatch.setattr(core_db, "_db_singleton", None, raising=False)


def _sample_vocab_payload() -> dict:
    return {
        "schema_version": 1,
        "deck": {
            "title": "GRE Core Vocab",
            "slug": "gre-core-vocab",
            "description": "Sample vocabulary deck for M3-3 E2E verification",
            "question_type": "text_recall",
            "source_type": "json_package",
            "tags": ["gre", "english"],
        },
        "items": [
            {
                "section_title": "Unit 1",
                "section_order": 0,
                "item_order": 0,
                "prompt": "lasting for a very short time",
                "answer_canonical": "ephemeral",
                "aliases": ["transient", "fleeting"],
                "payload": {"hint": "starts with e", "explanation": "From Greek ephemeros."},
                "card_ref": "ephemeral",
                "card_type": "word",
            },
            {
                "section_title": "Unit 1",
                "section_order": 0,
                "item_order": 1,
                "prompt": "present, appearing, or found everywhere",
                "answer_canonical": "ubiquitous",
                "aliases": ["omnipresent"],
                "payload": {"hint": "starts with u"},
                "card_ref": "ubiquitous",
                "card_type": "word",
            },
        ],
        "cards": [
            {
                "card_type": "word",
                "canonical_name": "ephemeral",
                "disambiguation_hint": "adjective",
                "aliases": ["ephemerally"],
                "structured": {
                    "senses": [
                        {
                            "pos": "adj.",
                            "meaning": "lasting for a very short time",
                            "examples": ["Fashions are ephemeral."],
                            "synonyms": ["transient", "fleeting"],
                            "antonyms": ["permanent"],
                        }
                    ]
                },
                "body_md": "Remember: **ephemeral** = short-lived.",
            }
        ],
    }


# ---------------------------------------------------------------------------
# 1. TextRecallPlugin unit tests
# ---------------------------------------------------------------------------


def test_text_recall_plugin_matching_and_validation() -> None:
    plugin = get_question_type_plugin("text_recall")
    assert isinstance(plugin, TextRecallPlugin)

    # Exact (case-insensitive + edge punctuation + diacritics)
    res_exact = plugin.check_answer("  Éphemeral! ", answer_canonical="ephemeral")
    assert res_exact.correct is True
    assert res_exact.match_type == "exact"

    # Alias match
    res_alias = plugin.check_answer(
        "Transient", answer_canonical="ephemeral", aliases=["transient", "fleeting"]
    )
    assert res_alias.correct is True
    assert res_alias.match_type == "alias"
    assert res_alias.matched_answer == "transient"

    # Fuzzy match (1 transposition typo on >= 5 char word)
    res_fuzzy = plugin.check_answer("ephemreal", answer_canonical="ephemeral")
    assert res_fuzzy.correct is True
    assert res_fuzzy.match_type == "fuzzy"
    assert res_fuzzy.feedback

    # Short words (<5 chars) should NOT fuzzy match
    res_short = plugin.check_answer("cat", answer_canonical="car")
    assert res_short.correct is False
    assert res_short.match_type == "none"

    # Case-sensitive mode rejects case mismatch & fuzzy
    res_cs = plugin.check_answer(
        "ephemeral", answer_canonical="Ephemeral", payload={"case_sensitive": True}
    )
    assert res_cs.correct is False

    # Payload validation catches invalid fuzzy_tolerance
    bad_item = QuizItemInput(
        prompt="q", answer_canonical="a", payload={"fuzzy_tolerance": 9}
    )
    issues = plugin.validate_item_payload(bad_item, 0)
    assert any(i.code == "OUT_OF_RANGE" for i in issues)


# ---------------------------------------------------------------------------
# 2. Full E2E REST API flow (JSON draft -> commit -> quiz -> card -> review -> pause/resume)
# ---------------------------------------------------------------------------


def test_m3_3_full_consumer_loop_e2e(quiz_client: TestClient) -> None:
    # 1. Stage via draft, commit via drafts API
    res_draft = quiz_client.post(
        "/api/modules/quiz/import/ingest",
        json={"payload": _sample_vocab_payload(), "mode": "draft"},
    )
    assert res_draft.status_code == 200, res_draft.text
    draft_id = res_draft.json()["draft_id"]
    assert draft_id

    res_commit = quiz_client.post(
        f"/api/modules/quiz/drafts/{draft_id}/commit",
        json={"conflict_policy": "reject"},
    )
    assert res_commit.status_code == 200, res_commit.text
    deck_id = res_commit.json()["deck_id"]
    assert res_commit.json()["items_imported"] == 2
    assert res_commit.json()["cards_linked"] == 1

    # 2. List decks shows enriched counters
    decks = quiz_client.get("/api/modules/quiz/decks").json()
    assert len(decks) == 1
    assert decks[0]["id"] == deck_id
    assert decks[0]["item_count"] == 2
    assert decks[0]["review_count"] == 0

    # 3. Fetch items & check answers
    items = quiz_client.get(f"/api/modules/quiz/decks/{deck_id}/items").json()["items"]
    assert len(items) == 2
    ephemeral_item = items[0]
    ubiquitous_item = items[1]
    assert ephemeral_item["has_card"] is True
    assert ephemeral_item["card_id"]

    # Check correct (fuzzy) and wrong answers
    chk_ok = quiz_client.post(
        f"/api/modules/quiz/decks/{deck_id}/check-answer",
        json={"item_id": ephemeral_item["id"], "user_input": "ephemreal"},
    )
    assert chk_ok.status_code == 200
    assert chk_ok.json()["correct"] is True
    assert chk_ok.json()["match_type"] == "fuzzy"
    assert chk_ok.json()["card_id"] == ephemeral_item["card_id"]

    # Fetch linked side card
    card_res = quiz_client.get(f"/api/modules/quiz/cards/{ephemeral_item['card_id']}")
    assert card_res.status_code == 200
    assert card_res.json()["canonical_name"] == "ephemeral"

    chk_wrong = quiz_client.post(
        f"/api/modules/quiz/decks/{deck_id}/check-answer",
        json={"item_id": ubiquitous_item["id"], "user_input": "rare"},
    )
    assert chk_wrong.status_code == 200
    assert chk_wrong.json()["correct"] is False

    # 4. Save Quiz attempt
    att = quiz_client.post(
        f"/api/modules/quiz/decks/{deck_id}/attempts",
        json={"mode": "quiz", "score": 1, "total": 2, "duration_sec": 18.5},
    )
    assert att.status_code == 200
    attempts = quiz_client.get(f"/api/modules/quiz/decks/{deck_id}/attempts").json()["attempts"]
    assert len(attempts) == 1
    assert attempts[0]["score"] == 1.0

    # 5. The missed item joins review
    def change(action: str, **ids: list[str]) -> dict:
        res = quiz_client.post("/api/modules/quiz/review", json={"action": action, **ids})
        assert res.status_code == 200, res.text
        return res.json()

    missed = [ubiquitous_item["id"]]
    assert change("add", item_ids=missed)["added"] == 1
    assert quiz_client.get("/api/modules/quiz/decks").json()[0]["review_count"] == 1
    shown = quiz_client.get(f"/api/modules/quiz/items/{missed[0]}").json()
    assert shown["deck"]["id"] == deck_id and shown["item"]["review"]["reps"] == 0

    # 6. Pause and resume
    assert change("pause", item_ids=missed)["changed"] == missed
    assert quiz_client.get("/api/modules/quiz/decks").json()[0]["paused_count"] == 1
    assert change("resume", deck_ids=[deck_id])["changed"] == missed

    # 7. Joining the whole deck only adds what is not there yet
    added = change("add", deck_ids=[deck_id])
    assert (added["added"], added["existing"]) == (1, 1)
    assert added["changed"] == [ephemeral_item["id"]]
    assert quiz_client.post(
        "/api/modules/quiz/review", json={"action": "add", "item_ids": ["nope"]}
    ).status_code == 404

    # 9. Export deck as standard JSON payload and validate it
    exported = quiz_client.get(f"/api/modules/quiz/decks/{deck_id}/export")
    assert exported.status_code == 200
    exp_payload = exported.json()
    assert exp_payload["schema_version"] == 1
    assert len(exp_payload["items"]) == 2
    assert len(exp_payload["cards"]) == 1

    val = quiz_client.post("/api/modules/quiz/import/validate", json=exp_payload)
    assert val.status_code == 200
    assert val.json()["valid"] is True


def test_consumer_core_does_not_import_importers() -> None:
    """Enforce ADR-008 one-way dependency: consumer core must never import importers."""
    quiz_dir = Path(__file__).resolve().parents[1] / "backend" / "modules" / "quiz"
    core_files = [
        quiz_dir / "ingestion.py",
        quiz_dir / "cards.py",
        quiz_dir / "runtime.py",
        quiz_dir / "plugins" / "base.py",
        quiz_dir / "plugins" / "text_recall.py",
    ]
    for path in core_files:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "importers" not in alias.name, f"{path} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert "importers" not in mod, f"{path} imports from {mod}"
