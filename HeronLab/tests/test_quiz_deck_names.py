"""Folder names of decks whose titles a folder name cannot spell."""

from __future__ import annotations

import re
import tempfile
from pathlib import Path

import pytest

from backend.core import config
from backend.core.db import HeronDB
from backend.modules.quiz.ingestion import ingest_payload
from backend.modules.quiz.repository import create_deck
from backend.modules.quiz.schema import QuizConflictError
from backend.modules.quiz.storage import slugify_deck


@pytest.fixture()
def db(monkeypatch: pytest.MonkeyPatch):
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        monkeypatch.setenv("HERON_DATA_ROOT", str(root))
        config._DATA_ROOT_OVERRIDE = None
        yield HeronDB(db_path=root / "heron.db")


def payload(title: str, **deck: str) -> dict:
    return {
        "schema_version": 1,
        "deck": {"title": title, "question_type": "text_recall", **deck},
        "items": [{"prompt": "?", "answer_canonical": "a"}],
    }


def load(db, title: str, policy: str = "reject", **deck: str):
    return ingest_payload(db, payload(title, **deck), mode="commit", conflict_policy=policy)


def test_slugs_keep_titles_apart_and_stay_safe() -> None:
    titles = ["人名反应（试样）", "人名反应（全书）", "人名反应 v2", "单词 v2", "v2"]
    slugs = [slugify_deck(t) for t in titles]
    assert len(set(slugs)) == len(titles)
    assert slugs == [slugify_deck(t) for t in titles]
    assert all(re.fullmatch(r"[a-z0-9_-]+", s) for s in slugs)
    assert [slugify_deck(s) for s in slugs] == slugs
    assert slugify_deck("Name Reactions (full)") == "name-reactions-full"


def test_two_chinese_decks_do_not_collide_but_a_repeat_does(db) -> None:
    load(db, "人名反应（试样）")
    load(db, "人名反应（全书）")
    with pytest.raises(QuizConflictError) as caught:
        load(db, "人名反应（全书）")
    assert caught.value.details["existing_title"] == "人名反应（全书）"


def test_a_deck_saved_under_the_old_name_is_still_recognised(db) -> None:
    old = create_deck(db, title="有机化学", slug="quiz-deck")
    assert old["slug"] == "quiz-deck"
    load(db, "无机化学")
    with pytest.raises(QuizConflictError) as caught:
        load(db, "有机化学")
    assert caught.value.existing_deck_id == old["id"]
    assert load(db, "有机化学", "new_version").version == 2
    assert load(db, "有机化学", "create_new").slug != "quiz-deck"
