"""M3-2 tests for Memory Quiz unified ingestion gate, drafts, rollback, and audits."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from backend.core.db import HeronDB, reset_db_singleton
from backend.modules.quiz import ingestion as ingestion_mod
from backend.modules.quiz.drafts import (
    commit_draft,
    discard_draft,
    drafts_router,
    get_draft,
    ingest_router,
    list_drafts,
    update_draft,
)
from backend.modules.quiz.ingestion import (
    ingest_payload,
    list_import_audits,
    validate_payload,
)
from backend.modules.quiz.repository import count_deck_items, get_deck, list_decks
from backend.modules.quiz.schema import (
    MAX_INLINE_ASSET_BYTES,
    QuizConflictError,
    QuizIntegrityError,
    QuizNotFoundError,
    QuizValidationError,
)
from backend.modules.quiz.storage import quiz_shared_assets_root, read_deck_manifest

TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp"


def _fresh_db(name: str) -> HeronDB:
    tmp = TMP_ROOT / name
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "heron_data"))
    reset_db_singleton(db)
    return db


@pytest.fixture(autouse=True)
def _reset_singleton():
    yield
    reset_db_singleton(None)


def _sample_vocab_payload(
    *,
    title: str = "Core Vocabulary",
    slug: str | None = "core-vocabulary",
    source_type: str = "json_package",
    source_ref: str = "",
    items: list[dict[str, Any]] | None = None,
    cards: list[dict[str, Any]] | None = None,
    assets: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "deck": {
            "title": title,
            "slug": slug,
            "description": "Test vocabulary deck",
            "question_type": "text_recall",
            "source_type": source_type,
            "source_ref": source_ref,
            "tags": ["vocab"],
        },
        "items": items
        if items is not None
        else [
            {
                "id": "item-fixed-1",
                "prompt": "to leave permanently",
                "answer_canonical": "abandon",
                "aliases": ["desert"],
                "card_type": "word",
            }
        ],
        "cards": cards if cards is not None else [],
        "assets": assets if assets is not None else [],
    }


def _get_deck_items(db: HeronDB, deck_id: str) -> list[dict[str, Any]]:
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM quiz_items WHERE deck_id = ? ORDER BY section_order, item_order, id",
            (deck_id,),
        ).fetchall()
    return [dict(r) for r in rows]


def _make_test_app() -> FastAPI:
    app = FastAPI()
    app.include_router(drafts_router, prefix="/api/modules/quiz")
    app.include_router(ingest_router, prefix="/api/modules/quiz")
    return app


def test_conflict_policies_never_silently_overwrite() -> None:
    db = _fresh_db("quiz_ingest_conflicts")
    base_payload = _sample_vocab_payload(
        title="Europe Capitals",
        slug="europe-capitals",
        source_type="json_package",
        source_ref="urn:heron:europe-capitals",
        items=[
            {
                "id": "item-cap-1",
                "prompt": "Capital of France",
                "answer_canonical": "Paris",
            }
        ],
    )

    res1 = ingest_payload(
        db, base_payload, mode="commit", conflict_policy="reject", channel="api"
    )
    assert res1.status == "committed"
    assert res1.slug == "europe-capitals"
    assert res1.version == 1
    deck1 = get_deck(db, res1.deck_id)
    assert deck1 is not None
    deck1_dir = Path(deck1["workspace_path"])
    manifest1 = read_deck_manifest(deck1_dir)
    assert manifest1 is not None and manifest1["version"] == 1

    # Seed review history on deck1's item to prove new_version never mutates it.
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO review_cards (
                id, item_id, deck_id, algorithm, state, status,
                stability, difficulty, reps, lapses, last_review_at, due_at,
                created_at, updated_at
            )
            VALUES ('rev-1', 'item-cap-1', ?, 'fsrs5', 'review', 'active',
                    4.5, 5.0, 3, 0, '2026-01-01T00:00:00+00:00',
                    '2026-01-05T00:00:00+00:00',
                    '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')
            """,
            (res1.deck_id,),
        )

    # 1. reject (by slug OR by source_type+source_ref) raises and logs rejected audit.
    updated_payload = _sample_vocab_payload(
        title="Europe Capitals Updated",
        slug="europe-capitals",
        source_type="json_package",
        source_ref="urn:heron:europe-capitals",
        items=[
            {
                "id": "item-cap-1",
                "prompt": "Capital of Germany",
                "answer_canonical": "Berlin",
            }
        ],
    )
    with pytest.raises(QuizConflictError) as exc_info:
        ingest_payload(db, updated_payload, mode="commit", conflict_policy="reject")
    assert exc_info.value.existing_deck_id == res1.deck_id

    # Conflict by (source_type, source_ref) even with different slug.
    diff_slug_same_source = _sample_vocab_payload(
        title="Europe Capitals Copy",
        slug="europe-capitals-alt",
        source_type="json_package",
        source_ref="urn:heron:europe-capitals",
    )
    with pytest.raises(QuizConflictError):
        ingest_payload(
            db, diff_slug_same_source, mode="commit", conflict_policy="reject"
        )

    # Original deck and its item must remain completely untouched.
    assert get_deck(db, res1.deck_id)["title"] == "Europe Capitals"
    orig_items = _get_deck_items(db, res1.deck_id)
    assert len(orig_items) == 1 and orig_items[0]["answer_canonical"] == "Paris"

    # 2. create_new allocates unique slug with version=1.
    res_new = ingest_payload(
        db, updated_payload, mode="commit", conflict_policy="create_new"
    )
    assert res_new.deck_id != res1.deck_id
    assert res_new.slug != res1.slug
    assert res_new.version == 1
    assert count_deck_items(db, res_new.deck_id) == 1

    # 3. new_version creates v2 then v3 without touching v1 or review history.
    res_v2 = ingest_payload(
        db, updated_payload, mode="commit", conflict_policy="new_version"
    )
    assert res_v2.version == 2
    assert res_v2.slug == "europe-capitals-v2"
    v2_items = _get_deck_items(db, res_v2.deck_id)
    assert len(v2_items) == 1 and v2_items[0]["id"] != "item-cap-1"
    assert v2_items[0]["answer_canonical"] == "Berlin"

    res_v3 = ingest_payload(
        db, updated_payload, mode="commit", conflict_policy="new_version"
    )
    assert res_v3.version == 3
    assert res_v3.slug == "europe-capitals-v3"

    # Verify v1 & review_cards untouched.
    with db.connect() as conn:
        rev = conn.execute(
            "SELECT * FROM review_cards WHERE id = 'rev-1'"
        ).fetchone()
    assert rev is not None and rev["deck_id"] == res1.deck_id and rev["reps"] == 3
    assert len(list_decks(db)) == 4

    audits = list_import_audits(db, limit=20)
    results = [a["result"] for a in audits]
    assert results.count("rejected") == 2
    assert results.count("committed") == 4


def test_cross_deck_card_auto_sharing_and_ambiguous_alias_warning() -> None:
    db = _fresh_db("quiz_ingest_cards_alias")

    # Deck 1 defines "abandon" word card + two homonym "bank" word cards.
    deck1_payload = _sample_vocab_payload(
        title="Deck One",
        slug="deck-one",
        cards=[
            {
                "card_type": "word",
                "canonical_name": "abandon",
                "aliases": ["give up"],
                "structured": {"senses": [{"pos": "v.", "meaning": "desert"}]},
            },
            {
                "card_type": "word",
                "canonical_name": "bank",
                "disambiguation_hint": "financial institution",
                "structured": {"senses": [{"pos": "n.", "meaning": "money bank"}]},
            },
            {
                "card_type": "word",
                "canonical_name": "bank",
                "disambiguation_hint": "river side",
                "structured": {"senses": [{"pos": "n.", "meaning": "riverbank"}]},
            },
        ],
        items=[
            {
                "prompt": "leave behind",
                "answer_canonical": "abandon",
                "card_type": "word",
            }
        ],
    )
    r1 = ingest_payload(db, deck1_payload, mode="commit")
    assert r1.cards_upserted == 3
    assert r1.cards_linked == 1
    d1_items = _get_deck_items(db, r1.deck_id)
    abandon_card_id = d1_items[0]["card_id"]
    assert abandon_card_id.startswith("card-")

    # Deck 2 references "abandon" without defining cards, plus ambiguous "bank"
    # and disambiguated "bank" (river side).
    deck2_payload = _sample_vocab_payload(
        title="Deck Two",
        slug="deck-two",
        cards=[],
        items=[
            {
                "prompt": "forsake",
                "answer_canonical": "abandon",
                "card_type": "word",
            },
            {
                "prompt": "ambiguous word",
                "answer_canonical": "bank",
                "card_type": "word",
            },
            {
                "prompt": "land beside a river",
                "answer_canonical": "bank",
                "card_type": "word",
                "disambiguation_hint": "river side",
            },
        ],
    )
    val = validate_payload(db, deck2_payload)
    assert val.valid is True
    assert any(w.code == "AMBIGUOUS_CARD_ALIAS" for w in val.warnings)

    r2 = ingest_payload(db, deck2_payload, mode="commit")
    assert any(w.code == "AMBIGUOUS_CARD_ALIAS" for w in r2.warnings)
    assert r2.cards_linked == 2  # abandon + disambiguated river bank

    d2_items = {it["prompt"]: it for it in _get_deck_items(db, r2.deck_id)}
    # Cross-deck unambiguous word auto-shares exact card_id.
    assert d2_items["forsake"]["card_id"] == abandon_card_id
    # Ambiguous alias MUST NOT mislink.
    assert d2_items["ambiguous word"]["card_id"] == ""
    # Disambiguated hint links to the exact river side card.
    river_card_id = d2_items["land beside a river"]["card_id"]
    assert river_card_id.startswith("card-")
    with db.connect() as conn:
        river_row = conn.execute(
            "SELECT disambiguation_hint FROM quiz_cards WHERE id = ?",
            (river_card_id,),
        ).fetchone()
    assert river_row is not None and river_row["disambiguation_hint"] == "river side"


def test_integrity_and_validation_errors_and_failed_audits() -> None:
    db = _fresh_db("quiz_ingest_integrity")

    # 1. Missing explicit card_id
    missing_card = _sample_vocab_payload(
        items=[
            {
                "prompt": "test",
                "answer_canonical": "ans",
                "card_id": "card-does-not-exist",
            }
        ]
    )
    v_card = validate_payload(db, missing_card)
    assert v_card.valid is False
    assert any(e.code == "MISSING_CARD_ID" for e in v_card.errors)
    with pytest.raises(QuizIntegrityError):
        ingest_payload(db, missing_card, mode="commit")

    # 2. Path traversal asset_ref on item & asset
    for bad_ref in ("../secret.svg", "shared:../../evil.png", "a\\b.png", "https://x.io/a.png"):
        bad_payload = _sample_vocab_payload(
            items=[
                {
                    "prompt": "bad asset",
                    "answer_canonical": "ans",
                    "asset_ref": bad_ref,
                }
            ]
        )
        v_bad = validate_payload(db, bad_payload)
        assert v_bad.valid is False, bad_ref
        assert any(e.code == "INVALID_ASSET_REF" for e in v_bad.errors), bad_ref
        with pytest.raises(QuizIntegrityError):
            ingest_payload(db, bad_payload, mode="draft")

    # 3. Missing asset reference
    missing_asset = _sample_vocab_payload(
        items=[
            {
                "prompt": "needs svg",
                "answer_canonical": "ans",
                "asset_ref": "assets/missing.svg",
            }
        ]
    )
    v_miss = validate_payload(db, missing_asset)
    assert v_miss.valid is False
    assert any(e.code == "MISSING_ASSET" for e in v_miss.errors)

    # 4. Shared asset on disk passes validation without inline content.
    shared_root = quiz_shared_assets_root(db)
    (shared_root / "flags").mkdir(parents=True, exist_ok=True)
    (shared_root / "flags" / "fr.svg").write_text("<svg/>", encoding="utf-8")
    shared_ok = _sample_vocab_payload(
        items=[
            {
                "prompt": "France flag",
                "answer_canonical": "France",
                "asset_ref": "shared:flags/fr.svg",
            }
        ]
    )
    assert validate_payload(db, shared_ok).valid is True

    # 5. Inline asset exceeding MAX_INLINE_ASSET_BYTES
    oversized = _sample_vocab_payload(
        items=[
            {
                "prompt": "big",
                "answer_canonical": "ans",
                "asset_ref": "assets/big.txt",
            }
        ],
        assets=[
            {
                "ref": "assets/big.txt",
                "content_text": "x" * (MAX_INLINE_ASSET_BYTES + 1),
            }
        ],
    )
    v_big = validate_payload(db, oversized)
    assert v_big.valid is False
    assert any(e.code == "ASSET_TOO_LARGE" for e in v_big.errors)

    # 6. Question-type plugin validation failure (svg_map_click missing region_id/region_ids)
    bad_map = {
        "schema_version": 1,
        "deck": {
            "title": "Bad Map",
            "question_type": "svg_map_click",
        },
        "items": [{"prompt": "Locate", "answer_canonical": "France", "payload": {}}],
    }
    with pytest.raises(QuizValidationError):
        ingest_payload(db, bad_map, mode="commit")

    # 7. Invalid mode / conflict_policy
    with pytest.raises(QuizValidationError):
        ingest_payload(db, _sample_vocab_payload(), mode="overwrite")
    with pytest.raises(QuizValidationError):
        ingest_payload(db, _sample_vocab_payload(), mode="commit", conflict_policy="silent")

    audits = list_import_audits(db, limit=20)
    assert all(a["result"] == "failed" for a in audits)
    assert len(audits) >= 6


def test_inline_assets_written_and_disk_failure_rolls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("quiz_ingest_rollback")
    data_root = db.get_data_root()
    svg_bytes = b"<svg id='map'></svg>"
    flag_bytes = b"<svg id='flag'></svg>"

    payload = _sample_vocab_payload(
        title="Atomic Map",
        slug="atomic-map",
        cards=[{"card_type": "country", "canonical_name": "France"}],
        items=[
            {
                "prompt": "France",
                "answer_canonical": "France",
                "asset_ref": "assets/map.svg",
                "card_type": "country",
            }
        ],
        assets=[
            {
                "ref": "assets/map.svg",
                "content_base64": base64.b64encode(svg_bytes).decode("ascii"),
            },
            {
                "ref": "shared:flags/new_flag.svg",
                "content_text": flag_bytes.decode("utf-8"),
            },
        ],
    )

    # Pre-create an existing shared asset that we ensure is preserved if overwritten & rolled back.
    shared_existing = quiz_shared_assets_root(db) / "flags" / "existing.svg"
    shared_existing.parent.mkdir(parents=True, exist_ok=True)
    shared_existing.write_bytes(b"ORIGINAL")
    payload["assets"].append(
        {"ref": "shared:flags/existing.svg", "content_text": "NEW_BYTES"}
    )

    # Simulate disk failure during write_deck_manifest.
    def _boom(*_args: Any, **_kwargs: Any) -> Path:
        raise OSError("Simulated disk full during manifest write")

    monkeypatch.setattr(ingestion_mod, "write_deck_manifest", _boom)
    with pytest.raises(OSError, match="Simulated disk full"):
        ingest_payload(db, payload, mode="commit")

    # Zero orphan DB rows & no leftover deck directory.
    assert list_decks(db) == []
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM quiz_items").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM quiz_cards").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM quiz_card_aliases").fetchone()[0] == 0
    assert not (data_root / "workspaces" / "quiz" / "atomic-map").exists()
    assert shared_existing.read_bytes() == b"ORIGINAL"

    # Now fail during asset write AFTER manifest was written -> verify shared asset rollback too.
    monkeypatch.undo()
    real_write_bytes = Path.write_bytes

    def _fail_on_new_flag(self: Path, data: bytes) -> int:
        if self.name == "new_flag.svg":
            raise OSError("Simulated asset write failure")
        return real_write_bytes(self, data)

    monkeypatch.setattr(Path, "write_bytes", _fail_on_new_flag)
    with pytest.raises(OSError, match="Simulated asset write failure"):
        ingest_payload(db, payload, mode="commit")

    assert list_decks(db) == []
    assert not (data_root / "workspaces" / "quiz" / "atomic-map").exists()
    assert not (quiz_shared_assets_root(db) / "flags" / "new_flag.svg").exists()
    assert shared_existing.read_bytes() == b"ORIGINAL"

    audits = list_import_audits(db)
    assert len(audits) == 2 and all(a["result"] == "failed" for a in audits)

    # Without fault injection, commit succeeds and writes deck.json + assets.
    monkeypatch.undo()
    res = ingest_payload(db, payload, mode="commit")
    assert res.status == "committed"
    deck_dir = data_root / "workspaces" / "quiz" / "atomic-map"
    assert (deck_dir / "deck.json").is_file()
    assert (deck_dir / "assets" / "map.svg").read_bytes() == svg_bytes
    assert (quiz_shared_assets_root(db) / "flags" / "new_flag.svg").read_bytes() == flag_bytes
    assert shared_existing.read_bytes() == b"NEW_BYTES"


def test_mid_commit_db_failure_rolls_back_all_tables() -> None:
    db = _fresh_db("quiz_ingest_db_rollback")
    with db.connect() as conn:
        conn.execute(
            """
            CREATE TRIGGER abort_quiz_item_insert
            BEFORE INSERT ON quiz_items
            BEGIN
                SELECT RAISE(ABORT, 'simulated db constraint failure');
            END;
            """
        )

    payload = _sample_vocab_payload(
        title="DB Fail Deck",
        slug="db-fail-deck",
        cards=[{"card_type": "word", "canonical_name": "resilient"}],
    )
    with pytest.raises(sqlite3.IntegrityError, match="simulated db constraint failure"):
        ingest_payload(db, payload, mode="commit")

    assert list_decks(db) == []
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM quiz_cards").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM quiz_card_aliases").fetchone()[0] == 0
    assert not (db.get_data_root() / "workspaces" / "quiz" / "db-fail-deck").exists()
    audits = list_import_audits(db)
    assert len(audits) == 1 and audits[0]["result"] == "failed"


def test_draft_lifecycle_and_fastapi_routers() -> None:
    db = _fresh_db("quiz_ingest_drafts_http")
    app = _make_test_app()

    async def _run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            payload = _sample_vocab_payload(title="Draft Deck", slug="draft-deck")

            # Validate endpoint accepts wrapped {"payload": ...} and raw payload.
            rv1 = await c.post("/api/modules/quiz/import/validate", json={"payload": payload})
            assert rv1.status_code == 200 and rv1.json()["valid"] is True
            rv2 = await c.post("/api/modules/quiz/import/validate", json=payload)
            assert rv2.status_code == 200 and rv2.json()["valid"] is True

            # Stage draft via ingest endpoint.
            ri = await c.post(
                "/api/modules/quiz/import/ingest",
                json={"payload": payload, "mode": "draft", "channel": "api"},
            )
            assert ri.status_code == 200
            draft_id = ri.json()["draft_id"]
            assert draft_id.startswith("draft-")
            assert list_decks(db) == []

            # List & get draft.
            rl = await c.get("/api/modules/quiz/drafts", params={"status": "pending"})
            assert rl.status_code == 200 and len(rl.json()["drafts"]) == 1
            rg = await c.get(f"/api/modules/quiz/drafts/{draft_id}")
            assert rg.status_code == 200 and rg.json()["title"] == "Draft Deck"

            # Update title & payload via PUT.
            edited_payload = _sample_vocab_payload(
                title="Draft Deck Edited",
                slug="draft-deck-edited",
                items=[
                    {
                        "prompt": "to endure",
                        "answer_canonical": "persist",
                    }
                ],
            )
            ru = await c.put(
                f"/api/modules/quiz/drafts/{draft_id}",
                json={"title": "Draft Deck Edited", "payload": edited_payload},
            )
            assert ru.status_code == 200
            assert ru.json()["title"] == "Draft Deck Edited"

            # Commit draft.
            rc = await c.post(
                f"/api/modules/quiz/drafts/{draft_id}/commit",
                json={"conflict_policy": "reject", "channel": "api"},
            )
            assert rc.status_code == 200
            committed = rc.json()
            assert committed["status"] == "committed"
            assert committed["draft_id"] == draft_id
            assert committed["slug"] == "draft-deck-edited"

            # Draft is now committed -> cannot edit, re-commit, or discard.
            assert get_draft(db, draft_id)["status"] == "committed"
            with pytest.raises(QuizValidationError):
                update_draft(db, draft_id, title="Nope")
            with pytest.raises(QuizValidationError):
                commit_draft(db, draft_id)
            with pytest.raises(QuizValidationError):
                discard_draft(db, draft_id)

            # Second commit of same slug via HTTP ingest returns 409.
            r_conflict = await c.post(
                "/api/modules/quiz/import/ingest",
                json={"payload": edited_payload, "mode": "commit", "conflict_policy": "reject"},
            )
            assert r_conflict.status_code == 409

            # Draft -> Discard path.
            ri2 = await c.post(
                "/api/modules/quiz/import/ingest",
                json={"payload": _sample_vocab_payload(title="To Discard", slug="to-discard"), "mode": "draft"},
            )
            assert ri2.status_code == 200
            draft2_id = ri2.json()["draft_id"]
            rd = await c.delete(f"/api/modules/quiz/drafts/{draft2_id}")
            assert rd.status_code == 200 and rd.json()["status"] == "discarded"
            assert len(list_drafts(db, status="discarded")) == 1
            assert len(list_drafts(db, status="pending")) == 0

            # Missing draft returns 404.
            assert (await c.get("/api/modules/quiz/drafts/draft-missing")).status_code == 404
            with pytest.raises(QuizNotFoundError):
                commit_draft(db, "draft-missing")

            # Audits endpoint reports drafted, committed, rejected entries.
            ra = await c.get("/api/modules/quiz/audits")
            assert ra.status_code == 200
            audit_results = [a["result"] for a in ra.json()["audits"]]
            assert "drafted" in audit_results
            assert "committed" in audit_results
            assert "rejected" in audit_results

            # Invalid JSON payload returns 422 on ingest.
            r_bad = await c.post(
                "/api/modules/quiz/import/ingest",
                json={"payload": {"deck": {"title": ""}}, "mode": "commit"},
            )
            assert r_bad.status_code == 422

    asyncio.run(_run())
