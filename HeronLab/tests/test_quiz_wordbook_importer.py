"""Tests for Memory Quiz Wordbook OCR importer (M3-5 / ADR-008)."""
from __future__ import annotations

import asyncio
import json
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

_HERON_LAB_ROOT = Path(__file__).resolve().parents[1]
if str(_HERON_LAB_ROOT) not in sys.path:
    sys.path.insert(0, str(_HERON_LAB_ROOT))

from backend.core.db import HeronDB
from backend.core.jobs import job_manager
from backend.modules.quiz.cards import get_card, resolve_card_by_alias
from backend.modules.quiz.drafts import commit_draft, get_draft, list_drafts
from backend.modules.quiz.importers import wordbook_ocr
from backend.modules.quiz.importers.wordbook_ocr import (
    WordbookOcrImporter,
    chunk_wordbook_markdown,
    parse_wordbook_markdown_deterministic,
    wordbook_router,
)
from backend.modules.quiz.ingestion import ingest_payload, list_import_audits
from backend.modules.quiz.runtime import (
    enqueue_review_items,
    get_review_queue,
    list_deck_items,
    rate_review_item,
    set_review_card_status,
)
from backend.modules.quiz.schema import QuizValidationError


def _make_db(tmp_path: Path) -> HeronDB:
    data_root = tmp_path / "data"
    data_root.mkdir(parents=True, exist_ok=True)
    db = HeronDB(data_root / "heron.db")
    db.set_global_setting("data_root", str(data_root))
    return db


# ---------------------------------------------------------------------------
# Deterministic parser & chunker tests
# ---------------------------------------------------------------------------


def test_parse_markdown_table_and_lists_deterministic() -> None:
    md = """
<a id="p0001"></a>
<!-- pdf_page 1 printed_page 1 -->

# Unit 1: Academic Table

| Word | POS | Meaning | Phonetic | Synonyms | Antonyms | Examples | Aliases | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ephemeral | adj. | lasting for a very short time | /ɪˈfemərəl/ | fleeting, transient | permanent, enduring | Fame is ephemeral. | ephemerally | GRE high-freq |
| ubiquitous | adj. | present everywhere | /juːˈbɪkwɪtəs/ | omnipresent | rare | Smartphones are ubiquitous. | | |

## Unit 2: Mixed Lists

- **ameliorate** (v.) make something bad better
  - Example: Policies to ameliorate poverty.
  - Synonyms: improve, alleviate
  - Antonyms: worsen
- lucid [adj.] — expressed clearly; easy to understand
  - Example: A lucid explanation of FSRS.
1. pragmatic: dealing with things sensibly and realistically
"""
    entries = parse_wordbook_markdown_deterministic(md)
    by_word = {e["word"]: e for e in entries}

    assert set(by_word.keys()) == {
        "ephemeral",
        "ubiquitous",
        "ameliorate",
        "lucid",
        "pragmatic",
    }

    eph = by_word["ephemeral"]
    assert eph["section_title"] == "Unit 1: Academic Table"
    assert eph["pos"] == "adj."
    assert eph["meaning"] == "lasting for a very short time"
    assert eph["phonetic"] == "ɪˈfemərəl"
    assert eph["synonyms"] == ["fleeting", "transient"]
    assert eph["antonyms"] == ["permanent", "enduring"]
    assert eph["examples"] == ["Fame is ephemeral."]
    assert eph["aliases"] == ["ephemerally"]
    assert eph["notes"] == "GRE high-freq"

    ame = by_word["ameliorate"]
    assert ame["section_title"] == "Unit 2: Mixed Lists"
    assert ame["pos"] == "v."
    assert ame["examples"] == ["Policies to ameliorate poverty."]
    assert ame["synonyms"] == ["improve", "alleviate"]
    assert ame["antonyms"] == ["worsen"]

    luc = by_word["lucid"]
    assert luc["pos"] == "adj."
    assert "expressed clearly" in luc["meaning"]
    assert luc["examples"] == ["A lucid explanation of FSRS."]

    prag = by_word["pragmatic"]
    assert prag["section_title"] == "Unit 2: Mixed Lists"
    assert "sensibly" in prag["meaning"]


def test_chunk_wordbook_markdown_splits_by_heading_and_size() -> None:
    big_lines = [f"- **word{i}** (n.) definition number {i} " + ("x" * 60) for i in range(80)]
    md = "# Section A\n\n" + "\n".join(big_lines) + "\n\n# Section B\n\n- **zeta** (n.) last letter\n"
    chunks = chunk_wordbook_markdown(md, max_chars=2000)

    assert len(chunks) >= 3
    sec_a_chunks = [c for t, c in chunks if t == "Section A"]
    sec_b_chunks = [c for t, c in chunks if t == "Section B"]
    assert len(sec_a_chunks) >= 2
    assert all(len(c) <= 2000 for c in sec_a_chunks)
    assert len(sec_b_chunks) == 1
    assert "zeta" in sec_b_chunks[0]


# ---------------------------------------------------------------------------
# Draft -> Commit -> Disk raw.md & Word Cards persistence
# ---------------------------------------------------------------------------


def test_markdown_wordbook_draft_commit_persists_raw_md_and_cards(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    wb_path = tmp_path / "gre_sample.md"
    raw_md = (
        "# Chapter 1\n\n"
        "| Word | POS | Meaning | Examples | Synonyms | Antonyms |\n"
        "| --- | --- | --- | --- | --- | --- |\n"
        "| cogent | adj. | clear, logical, and convincing | A cogent argument. | persuasive | weak |\n"
        "- **mitigate** (v.) make less severe\n"
        "  - Example: Mitigate the risk.\n"
    )
    wb_path.write_text(raw_md, encoding="utf-8")

    importer = WordbookOcrImporter()
    payload = importer.produce(wb_path, title="GRE Sample", tags=["gre", "vocab"], db=db, llm_profile_id="offline")
    assert payload.deck.source_type == "wordbook_ocr"
    assert payload.deck.question_type == "text_recall"
    assert payload.deck.source_ref == str(wb_path)
    assert len(payload.items) == 2
    assert len(payload.cards) == 2
    assert any(a.ref == "assets/raw.md" and a.content_text == raw_md for a in payload.assets)

    draft_res = ingest_payload(
        db,
        payload,
        mode="draft",
        channel="importer:wordbook_ocr",
        tool_name="wordbook_import_local",
    )
    assert draft_res.draft_id
    draft = get_draft(db, draft_res.draft_id)
    assert draft is not None and draft["status"] == "pending"

    commit_res = commit_draft(db, draft_res.draft_id, conflict_policy="reject", channel="api")
    assert commit_res.status == "committed"
    assert commit_res.items_imported == 2
    assert commit_res.cards_upserted == 2
    assert commit_res.cards_linked == 2

    # Verify assets/raw.md written on disk inside deck workspace
    with db.connect() as conn:
        deck_row = conn.execute(
            "SELECT * FROM quiz_decks WHERE id = ?", (commit_res.deck_id,)
        ).fetchone()
    assert deck_row is not None
    raw_asset_path = Path(deck_row["workspace_path"]) / "assets" / "raw.md"
    assert raw_asset_path.is_file()
    assert raw_asset_path.read_text(encoding="utf-8") == raw_md

    # Verify items & word private cards with structured.senses
    items = list_deck_items(db, commit_res.deck_id)
    by_answer = {it["answer_canonical"]: it for it in items}
    cogent_item = by_answer["cogent"]
    assert cogent_item["card_id"]
    assert cogent_item["payload"]["pos"] == "adj."
    cogent_card = get_card(db, cogent_item["card_id"])
    assert cogent_card is not None
    assert cogent_card["card_type"] == "word"
    assert cogent_card["structured"]["senses"][0]["meaning"] == "clear, logical, and convincing"
    assert cogent_card["structured"]["senses"][0]["synonyms"] == ["persuasive"]
    assert cogent_card["structured"]["senses"][0]["antonyms"] == ["weak"]

    # Verify audit records exist with source_ref
    audits = list_import_audits(db)
    assert any(a["result"] == "drafted" and a["source_ref"] == str(wb_path) for a in audits)
    assert any(a["result"] == "committed" and a["deck_id"] == commit_res.deck_id for a in audits)


# ---------------------------------------------------------------------------
# PDF OCR + LLM Integration tests (mocked providers)
# ---------------------------------------------------------------------------


def test_pdf_wordbook_uses_ocr_providers_and_llm_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _make_db(tmp_path)
    pdf_path = tmp_path / "vocab.pdf"
    pdf_path.write_bytes(b"%PDF-1.4 mock pdf content")

    # Configure OCR & LLM profiles in DB
    ocr_profile = db.create_ocr_profile(
        {
            "id": "ocr-test-custom",
            "name": "Test Custom OCR",
            "provider_type": "custom_http",
            "config": {"endpoint_url": "http://127.0.0.1:9999/ocr"},
            "is_default": True,
        }
    )
    llm_profile = db.create_llm_profile(
        {
            "id": "llm-test-vocab",
            "name": "Test Vocab LLM",
            "base_url": "http://127.0.0.1:9998/v1",
            "api_key": "sk-test",
            "model": "gpt-test",
        }
    )

    calls: dict[str, Any] = {}

    async def _fake_run_ocr(profile: dict[str, Any], src_path: Path, out_dir: Path, **kwargs: Any):
        calls["ocr_profile_id"] = profile["id"]
        calls["ocr_src_path"] = src_path
        return "# OCR Unit\n\n- **laconic** (adj.) using very few words\n", {"page_count": 1}

    async def _fake_chat_json(self: Any, *, profile_id: str, user_prompt: str, **kwargs: Any):
        calls["llm_profile_id"] = profile_id
        calls["llm_prompt"] = user_prompt
        return {
            "entries": [
                {
                    "word": "laconic",
                    "pos": "adj.",
                    "meaning": "using very few words",
                    "section_title": "OCR Unit",
                    "aliases": [],
                    "examples": ["A laconic reply."],
                    "synonyms": ["terse", "concise"],
                    "antonyms": ["verbose"],
                    "phonetic": "ləˈkɒnɪk",
                    "notes": "From Laconia",
                }
            ]
        }

    monkeypatch.setattr(wordbook_ocr.ocr_providers, "run_ocr_with_profile", _fake_run_ocr)
    monkeypatch.setattr(wordbook_ocr.LLMClient, "chat_json", _fake_chat_json)

    importer = WordbookOcrImporter()
    payload, meta = asyncio.run(
        importer.aproduce(
            pdf_path,
            title="PDF Vocab",
            tags=["pdf"],
            db=db,
        )
    )

    assert meta["used_ocr"] is True
    assert meta["used_llm"] is True
    assert calls["ocr_profile_id"] == ocr_profile["id"]
    assert calls["ocr_src_path"] == pdf_path
    assert calls["llm_profile_id"] == llm_profile["id"]
    assert "laconic" in calls["llm_prompt"]
    assert len(payload.items) == 1
    assert payload.items[0].answer_canonical == "laconic"
    assert payload.items[0].payload["phonetic"] == "ləˈkɒnɪk"
    assert payload.cards[0].structured["senses"][0]["synonyms"] == ["terse", "concise"]


def test_pdf_wordbook_raises_when_no_ocr_profile(tmp_path: Path) -> None:
    db = _make_db(tmp_path)
    # Delete the seeded default OCR profile
    for p in db.list_ocr_profiles():
        db.delete_ocr_profile(p["id"])

    pdf_path = tmp_path / "empty_cfg.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")

    importer = WordbookOcrImporter()
    with pytest.raises(QuizValidationError, match="No OCR profile configured"):
        asyncio.run(importer.aproduce(pdf_path, db=db))


def test_pdf_wordbook_vlm_max_pages_and_llm_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _make_db(tmp_path)
    pdf_path = tmp_path / "vlm_vocab.pdf"
    pdf_path.write_bytes(b"%PDF-1.4")

    llm_profile = db.create_llm_profile(
        {
            "id": "llm-vlm",
            "name": "Vision LLM",
            "base_url": "http://127.0.0.1:9998/v1",
            "api_key": "sk-test",
            "model": "gpt-vision",
            "supports_vision": True,
        }
    )
    ocr_profile = db.create_ocr_profile(
        {
            "id": "ocr-vlm",
            "name": "VLM OCR",
            "provider_type": "vlm_api",
            "config": {"llm_profile_id": llm_profile["id"], "dpi": 150},
            "is_default": True,
        }
    )

    seen: dict[str, Any] = {}

    async def _fake_vlm_ocr(**kwargs: Any):
        seen["max_pages"] = kwargs["max_pages"]
        seen["dpi"] = kwargs["dpi"]
        seen["profile_id"] = kwargs["profile_id"]
        return "# Page 1\n\n- **serene** (adj.) calm and peaceful\n", {"page_count": 2}

    async def _failing_chat_json(self: Any, **kwargs: Any):
        raise RuntimeError("LLM offline")

    monkeypatch.setattr(wordbook_ocr.ocr_providers, "run_vlm_ocr", _fake_vlm_ocr)
    monkeypatch.setattr(wordbook_ocr.LLMClient, "chat_json", _failing_chat_json)

    importer = WordbookOcrImporter()
    payload, meta = asyncio.run(
        importer.aproduce(
            pdf_path,
            ocr_profile_id=ocr_profile["id"],
            llm_profile_id=llm_profile["id"],
            max_pages=2,
            db=db,
        )
    )

    assert seen == {"max_pages": 2, "dpi": 150, "profile_id": llm_profile["id"]}
    assert meta["used_ocr"] is True
    assert meta["used_llm"] is False
    assert any("fell back to deterministic parser" in w for w in meta["warnings"])
    assert len(payload.items) == 1
    assert payload.items[0].answer_canonical == "serene"


# ---------------------------------------------------------------------------
# CRITICAL M3-5 ACCEPTANCE TEST:
# Cross-wordbook shared card_id + independent FSRS-5 + retired/restore
# ---------------------------------------------------------------------------


def test_cross_wordbook_shared_card_independent_fsrs_and_retired(tmp_path: Path) -> None:
    db = _make_db(tmp_path)

    wb_a = tmp_path / "wordbook_a.md"
    wb_a.write_text(
        "# Core Words A\n\n"
        "- **ephemeral** (adj.) lasting for a very short time\n"
        "  - Example: Ephemeral summer flowers.\n"
        "- **candor** (n.) the quality of being open and honest\n",
        encoding="utf-8",
    )

    wb_b = tmp_path / "wordbook_b.md"
    wb_b.write_text(
        "# Core Words B\n\n"
        "- **Ephemeral** (adj.) short-lived; transitory\n"
        "- **alacrity** (n.) brisk and cheerful readiness\n",
        encoding="utf-8",
    )

    importer = WordbookOcrImporter()

    # Import & commit Wordbook A
    payload_a = importer.produce(wb_a, title="Wordbook A", db=db, llm_profile_id="offline")
    draft_a = ingest_payload(db, payload_a, mode="draft", channel="importer:wordbook_ocr")
    commit_a = commit_draft(db, draft_a.draft_id, conflict_policy="reject")
    assert commit_a.status == "committed"

    # Import & commit Wordbook B (ephemeral already exists in quiz_card_aliases!)
    payload_b = importer.produce(wb_b, title="Wordbook B", db=db, llm_profile_id="offline")
    draft_b = ingest_payload(db, payload_b, mode="draft", channel="importer:wordbook_ocr")
    commit_b = commit_draft(db, draft_b.draft_id, conflict_policy="reject")
    assert commit_b.status == "committed"

    # Verify alias resolves uniquely to one shared card
    resolved = resolve_card_by_alias(db, "ephemeral", card_type="word")
    assert resolved.matched_card_id is not None
    assert resolved.ambiguous is False

    items_a = {it["answer_canonical"].lower(): it for it in list_deck_items(db, commit_a.deck_id)}
    items_b = {it["answer_canonical"].lower(): it for it in list_deck_items(db, commit_b.deck_id)}

    item_a_eph = items_a["ephemeral"]
    item_b_eph = items_b["ephemeral"]

    assert item_a_eph["id"] != item_b_eph["id"]
    assert item_a_eph["card_id"] == resolved.matched_card_id
    assert item_b_eph["card_id"] == resolved.matched_card_id
    assert item_a_eph["card_id"] == item_b_eph["card_id"]

    # Confirm no duplicate `word` card was created for ephemeral
    with db.connect() as conn:
        cnt = conn.execute(
            "SELECT COUNT(*) AS cnt FROM quiz_cards WHERE card_type = 'word' AND LOWER(canonical_name) = 'ephemeral'"
        ).fetchone()["cnt"]
    assert cnt == 1

    # Enroll both items into FSRS-5 review_cards
    enqueue_review_items(db, commit_a.deck_id, item_ids=[item_a_eph["id"]])
    enqueue_review_items(db, commit_b.deck_id, item_ids=[item_b_eph["id"]])

    # Rate Deck A's item Good
    rate_res = rate_review_item(db, item_a_eph["id"], "Good")
    rc_a_after = rate_res["review_card"]
    assert rc_a_after["reps"] == 1
    assert rc_a_after["stability"] > 0
    saved_reps = rc_a_after["reps"]
    saved_stability = rc_a_after["stability"]

    # Assert Deck B's item retains its own independent `new`/due FSRS-5 schedule
    queue_b_before = get_review_queue(db, commit_b.deck_id)
    due_ids_b = {entry["item"]["id"] for entry in queue_b_before["due_cards"]}
    assert item_b_eph["id"] in due_ids_b
    rc_b = next(e["review_card"] for e in queue_b_before["due_cards"] if e["item"]["id"] == item_b_eph["id"])
    assert rc_b["state"] == "new"
    assert rc_b["reps"] == 0
    assert rc_b["stability"] == 0

    # Retire Deck A's item -> excluded from Deck A due queue, Deck B unaffected
    retired = set_review_card_status(db, item_a_eph["id"], "retired")
    assert retired["status"] == "retired"

    queue_a_retired = get_review_queue(db, commit_a.deck_id)
    assert item_a_eph["id"] not in {e["item"]["id"] for e in queue_a_retired["due_cards"]}
    assert item_a_eph["id"] in {e["item"]["id"] for e in queue_a_retired["retired_cards"]}

    queue_b_still_due = get_review_queue(db, commit_b.deck_id)
    assert item_b_eph["id"] in {e["item"]["id"] for e in queue_b_still_due["due_cards"]}

    # Restore Deck A's item -> FSRS-5 history (reps, stability) preserved
    restored = set_review_card_status(db, item_a_eph["id"], "active")
    assert restored["status"] == "active"
    assert restored["reps"] == saved_reps
    assert restored["stability"] == saved_stability


# ---------------------------------------------------------------------------
# FastAPI wordbook_router endpoint tests
# ---------------------------------------------------------------------------


@contextmanager
def _wordbook_client() -> Iterator[TestClient]:
    app = FastAPI()
    app.include_router(wordbook_router, prefix="/api/modules/quiz")
    # The context keeps one event loop alive, so submitted jobs keep running.
    with TestClient(app) as client:
        yield client


def _wait_for_job(job_id: str, until: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        job = job_manager.get(job_id)
        assert job is not None
        if until(job):
            return job
        time.sleep(0.02)
    raise AssertionError(f"Job did not get there in time: {job}")


def _is_finished(job: dict[str, Any]) -> bool:
    return bool(job["finished_at"])


def test_wordbook_router_import_local_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _make_db(tmp_path)
    monkeypatch.setattr(wordbook_ocr, "get_db", lambda: db)

    wb_file = tmp_path / "router_words.md"
    wb_file.write_text(
        "# Router Test\n\n"
        "- **esoteric** (adj.) intended for a small specialized group\n"
        "- **veracity** (n.) conformity to facts; accuracy\n",
        encoding="utf-8",
    )

    with _wordbook_client() as client:
        resp = client.post(
            "/api/modules/quiz/importers/wordbook/import-local",
            json={
                "file_path": str(wb_file),
                "title": "Router Imported Wordbook",
                "tags": ["test"],
                "llm_profile_id": "offline",
            },
        )
        assert resp.status_code == 200, resp.text
        job = _wait_for_job(resp.json()["id"], _is_finished)
        assert job["status"] == "done", job["error"]
        body = job["result"]
        assert body["draft_id"]
        assert body["title"] == "Router Imported Wordbook"
        assert body["items_count"] == 2
        assert body["cards_count"] == 2
        assert body["source_ref"] == str(wb_file)
        assert body["used_ocr"] is False
        assert body["used_llm"] is False
        assert isinstance(body["warnings"], list)

        draft = get_draft(db, body["draft_id"])
        assert draft is not None and draft["status"] == "pending"

        # Missing file -> 422
        missing_resp = client.post(
            "/api/modules/quiz/importers/wordbook/import-local",
            json={"file_path": str(tmp_path / "nope.md")},
        )
        assert missing_resp.status_code == 422

        # Unsupported extension -> 422
        bad_ext = tmp_path / "words.docx"
        bad_ext.write_text("x", encoding="utf-8")
        ext_resp = client.post(
            "/api/modules/quiz/importers/wordbook/import-local",
            json={"file_path": str(bad_ext)},
        )
        assert ext_resp.status_code == 422


def test_wordbook_router_pdf_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _make_db(tmp_path)
    monkeypatch.setattr(wordbook_ocr, "get_db", lambda: db)

    db.create_llm_profile(
        {
            "id": "llm-ep",
            "name": "Endpoint LLM",
            "base_url": "http://127.0.0.1:9998/v1",
            "api_key": "sk-test",
            "model": "gpt-ep",
        }
    )

    async def _fake_ocr(profile: dict[str, Any], src_path: Path, out_dir: Path, **kwargs: Any):
        return "# PDF\n\n- **tenacious** (adj.) tending to keep a firm hold\n", {"page_count": 1}

    async def _fake_llm(self: Any, **kwargs: Any):
        return json.loads(
            json.dumps(
                {
                    "entries": [
                        {
                            "word": "tenacious",
                            "pos": "adj.",
                            "meaning": "tending to keep a firm hold",
                            "section_title": "PDF",
                        }
                    ]
                }
            )
        )

    monkeypatch.setattr(wordbook_ocr.ocr_providers, "run_ocr_with_profile", _fake_ocr)
    monkeypatch.setattr(wordbook_ocr.LLMClient, "chat_json", _fake_llm)

    pdf_file = tmp_path / "sample.pdf"
    pdf_file.write_bytes(b"%PDF-1.4")

    with _wordbook_client() as client:
        resp = client.post(
            "/api/modules/quiz/importers/wordbook/import-local",
            json={"file_path": str(pdf_file)},
        )
        assert resp.status_code == 200, resp.text
        job = _wait_for_job(resp.json()["id"], _is_finished)
        assert job["status"] == "done", job["error"]
        body = job["result"]
        assert body["used_ocr"] is True
        assert body["used_llm"] is True
        assert body["items_count"] == 1
        assert body["cards_count"] == 1


def test_wordbook_import_shows_progress_and_cancels_without_a_draft(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = _make_db(tmp_path)
    monkeypatch.setattr(wordbook_ocr, "get_db", lambda: db)
    db.create_llm_profile(
        {
            "id": "llm-slow",
            "name": "Slow LLM",
            "base_url": "http://127.0.0.1:9998/v1",
            "api_key": "sk-test",
            "model": "gpt-slow",
        }
    )
    calls: list[str] = []

    async def _slow_second_chunk(self: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs["label"])
        if len(calls) > 1:
            await asyncio.sleep(60)
        return {"entries": [{"word": "candid", "meaning": "frank"}]}

    monkeypatch.setattr(wordbook_ocr.LLMClient, "chat_json", _slow_second_chunk)
    wb_file = tmp_path / "two_units.md"
    wb_file.write_text(
        "# Unit 1\n\n- **candid**: frank\n\n# Unit 2\n\n- **terse**: brief\n",
        encoding="utf-8",
    )

    with _wordbook_client() as client:
        resp = client.post(
            "/api/modules/quiz/importers/wordbook/import-local",
            json={"file_path": str(wb_file)},
        )
        assert resp.status_code == 200, resp.text
        job_id = resp.json()["id"]
        job = _wait_for_job(job_id, lambda j: j["progress_current"] == 1)
        assert (job["progress"], job["progress_total"]) == (0.5, 2)
        assert job["stage"] == "wordbook_extract"
        assert job["workspace_id"] == wordbook_ocr.IMPORT_JOBS_ID

        client.portal.call(job_manager.cancel, job_id)
        assert _wait_for_job(job_id, _is_finished)["status"] == "cancelled"

    assert list_drafts(db) == []
