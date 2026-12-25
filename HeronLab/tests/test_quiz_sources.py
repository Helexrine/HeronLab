"""Quiz import sources: what counts for which source, and what a switched-off source refuses."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core import import_sources
from backend.core.db import HeronDB
from backend.modules.quiz.drafts import commit_draft
from backend.modules.quiz.ingestion import ingest_payload
from backend.modules.quiz.mcp_service import handle_mcp_jsonrpc
from backend.modules.quiz.router import router


def deck(title: str, source_type: str = "json_package") -> dict:
    return {
        "schema_version": 1,
        "deck": {"title": title, "question_type": "text_recall", "source_type": source_type},
        "items": [{"prompt": "capital of France", "answer_canonical": "Paris"}],
    }


class QuizSourcesTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = HeronDB(Path(tmp.name) / "heron.db")

    def push(self, title: str, mode: str) -> dict:
        reply = handle_mcp_jsonrpc(
            self.db,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "quiz_upsert_deck", "arguments": {"payload": deck(title), "mode": mode}},
            },
        )
        return reply["result"]

    def counts(self) -> dict[str, int]:
        return {s["id"]: s["count"] for s in import_sources.list_sources(self.db, "quiz")}

    def test_decks_count_for_the_source_they_came_through(self) -> None:
        for title, kind in (("a", "json_package"), ("b", "jetpunk"), ("c", "wordbook_ocr")):
            ingest_payload(self.db, deck(title, kind), mode="commit")
        self.push("pushed", "commit")
        draft = self.push("pushed as a draft", "draft")["structuredContent"]["draft_id"]
        commit_draft(self.db, draft)
        self.assertEqual(self.counts(), {"json": 1, "jetpunk": 1, "wordbook": 1, "mcp": 2})

    def test_a_source_that_is_off_takes_nothing_new(self) -> None:
        for source in ("json", "jetpunk", "wordbook", "mcp"):
            import_sources.set_enabled(self.db, "quiz", source, False)
        self.assertTrue(self.push("late", "commit")["isError"])

        app = FastAPI()
        app.include_router(router)
        client = TestClient(app)
        with (
            patch("backend.modules.quiz.drafts.get_db", return_value=self.db),
            patch("backend.modules.quiz.importers.jetpunk.get_db", return_value=self.db),
            patch("backend.modules.quiz.importers.wordbook_ocr.get_db", return_value=self.db),
        ):
            for path, body in (
                ("import/ingest", {"payload": deck("late"), "mode": "commit"}),
                ("importers/jetpunk/fetch-url", {"url": "https://www.jetpunk.com/quizzes/x"}),
                ("importers/jetpunk/import-local", {"html_content": "<p>x</p>"}),
                ("importers/wordbook/import-local", {"file_path": "words.md"}),
            ):
                self.assertEqual(client.post(f"/api/modules/quiz/{path}", json=body).status_code, 409, path)
        self.assertEqual(sum(self.counts().values()), 0)


if __name__ == "__main__":
    unittest.main()
