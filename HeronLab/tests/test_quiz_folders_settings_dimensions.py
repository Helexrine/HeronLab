"""Tests for Wave 1B Quiz backend:
- N3: Quiz module settings (GET/PUT /api/modules/quiz/settings)
- N4: Folders support for quiz_decks (delete_folder, reorder, move, batch-archive)
- N5: Deck snapshot backup & restore (deck_backup.py)
- N6: Generic multi-dimension answers (answer_dimensions) & short-answer grading guard
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path

import httpx
import pytest

from backend.core.archive import ARCHIVE_META_FILENAME
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.quiz.deck_backup import (
    create_deck_backup,
    list_deck_backups,
    restore_deck_backup,
)
from backend.modules.quiz.deck_editor import create_deck_item, delete_deck_item, update_deck_item
from backend.modules.quiz.plugins.text_recall import TextRecallPlugin
from backend.modules.quiz.repository import create_deck, get_deck
from backend.modules.quiz.runtime import (
    check_item_answer,
    enqueue_review_items,
    list_deck_items,
    rate_review_item,
)
from backend.modules.quiz.schema import (
    QuizItemInput,
    QuizNotFoundError,
    QuizValidationError,
    validate_item_payload_for_type,
)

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


# ---------------------------------------------------------------------------
# N4: Folders support for quiz_decks
# ---------------------------------------------------------------------------


def test_quiz_folders_create_move_reorder_delete_and_batch_archive() -> None:
    db = _fresh_db("quiz_folders_n4")
    f1 = db.create_folder("quiz", "Languages")
    f2 = db.create_folder("quiz", "Sciences")
    tb_folder = db.create_folder("textbook", "Textbooks Only")

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            # Create deck inside folder f1
            r1 = await c.post(
                "/api/modules/quiz/decks",
                json={"title": "Deck A", "folder_id": f1["id"]},
            )
            assert r1.status_code == 200
            d1 = r1.json()
            assert d1["folder_id"] == f1["id"]
            assert d1["sort_order"] == 0

            r2 = await c.post(
                "/api/modules/quiz/decks",
                json={"title": "Deck B"},
            )
            assert r2.status_code == 200
            d2 = r2.json()
            assert d2["folder_id"] == ""

            # Move both decks into f2
            r_move = await c.post(
                "/api/modules/quiz/decks/move",
                json={"deck_ids": [d1["id"], d2["id"]], "folder_id": f2["id"]},
            )
            assert r_move.status_code == 200
            assert r_move.json()["moved"] == 2
            assert r_move.json()["folder_id"] == f2["id"]

            # Reject moving to a folder of another module_type
            r_bad_move = await c.post(
                "/api/modules/quiz/decks/move",
                json={"deck_ids": [d1["id"]], "folder_id": tb_folder["id"]},
            )
            assert r_bad_move.status_code == 404

            # Reorder folders and quiz_decks via db.reorder_folders_and_items
            db.reorder_folders_and_items(
                "quiz",
                folder_orders=[
                    {"id": f2["id"], "sort_order": 0},
                    {"id": f1["id"], "sort_order": 1},
                ],
                item_orders=[
                    {"id": d2["id"], "folder_id": f1["id"], "sort_order": 1},
                    {"id": d1["id"], "folder_id": f2["id"], "sort_order": 5},
                ],
            )
            r_list = await c.get("/api/modules/quiz/decks")
            assert r_list.status_code == 200
            by_id = {d["id"]: d for d in r_list.json()}
            assert by_id[d2["id"]]["folder_id"] == f1["id"]
            assert by_id[d2["id"]]["sort_order"] == 1
            assert by_id[d1["id"]]["folder_id"] == f2["id"]
            assert by_id[d1["id"]]["sort_order"] == 5

            # Deleting folder f2 clears quiz_decks.folder_id back to ''
            assert db.delete_folder(f2["id"]) is True
            r_get1 = await c.get(f"/api/modules/quiz/decks/{d1['id']}")
            assert r_get1.status_code == 200
            assert r_get1.json()["folder_id"] == ""

            # Move d2 back to top-level explicitly via API
            r_top = await c.post(
                "/api/modules/quiz/decks/move",
                json={"deck_ids": [d2["id"]], "folder_id": ""},
            )
            assert r_top.status_code == 200
            assert get_deck(db, d2["id"])["folder_id"] == ""

            # Batch archive both decks + one nonexistent id
            r_arch = await c.post(
                "/api/modules/quiz/decks/batch-archive",
                json={"deck_ids": [d1["id"], d2["id"], "deck-missing"]},
            )
            assert r_arch.status_code == 200
            arch_body = r_arch.json()
            assert arch_body["archived_count"] == 2
            assert arch_body["not_found"] == ["deck-missing"]
            assert arch_body["errors"] == []
            for entry in arch_body["archived"]:
                archived_dir = Path(entry["archived_to"])
                assert archived_dir.is_dir()
                assert (archived_dir / ARCHIVE_META_FILENAME).is_file()
            assert get_deck(db, d1["id"]) is None
            assert get_deck(db, d2["id"]) is None

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# N3: Quiz module settings
# ---------------------------------------------------------------------------


def test_quiz_settings_defaults_update_and_validation() -> None:
    _fresh_db("quiz_settings_n3")

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            r_get = await c.get("/api/modules/quiz/settings")
            assert r_get.status_code == 200
            assert r_get.json() == {
                "default_shuffle": True,
                "auto_advance_on_locate_correct": True,
                "default_visual_play_mode": "sequential_card",
                "sequential_max_retries": 3,
                "allow_fuzzy_spelling": True,
                "anki_reminder_enabled": True,
                "anki_default_view": "card",
            }

            # Partial update
            r_put = await c.put(
                "/api/modules/quiz/settings",
                json={
                    "default_shuffle": False,
                    "default_visual_play_mode": "visual_grid_recall",
                },
            )
            assert r_put.status_code == 200
            assert r_put.json() == {
                "default_shuffle": False,
                "auto_advance_on_locate_correct": True,
                "default_visual_play_mode": "visual_grid_recall",
                "sequential_max_retries": 3,
                "allow_fuzzy_spelling": True,
                "anki_reminder_enabled": True,
                "anki_default_view": "card",
            }

            # Persisted on subsequent GET
            r_get2 = await c.get("/api/modules/quiz/settings")
            assert r_get2.status_code == 200
            assert r_get2.json() == {
                "default_shuffle": False,
                "auto_advance_on_locate_correct": True,
                "default_visual_play_mode": "visual_grid_recall",
                "sequential_max_retries": 3,
                "allow_fuzzy_spelling": True,
                "anki_reminder_enabled": True,
                "anki_default_view": "card",
            }

            # Reject non-boolean / invalid play mode values strictly
            for bad_payload in (
                {"default_shuffle": "false"},
                {"default_shuffle": 1},
                {"auto_advance_on_locate_correct": "yes"},
                {"default_visual_play_mode": "invalid_mode"},
            ):
                r_bad = await c.put("/api/modules/quiz/settings", json=bad_payload)
                assert r_bad.status_code == 422

    asyncio.run(_run())


def test_quiz_deck_rename_and_play_mode_meta() -> None:
    db = _fresh_db("quiz_deck_rename")

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            r_create = await c.post(
                "/api/modules/quiz/decks",
                json={
                    "title": "Original Deck",
                    "meta": {"default_play_mode": "visual_grid_recall"},
                },
            )
            assert r_create.status_code == 200
            deck = r_create.json()
            assert deck["title"] == "Original Deck"
            assert deck["meta"]["default_play_mode"] == "visual_grid_recall"
            original_slug = deck["slug"]
            original_path = Path(deck["workspace_path"])

            # Rename via PATCH without changing slug/workspace_path
            r_patch = await c.patch(
                f"/api/modules/quiz/decks/{deck['id']}",
                json={"title": "Renamed Deck"},
            )
            assert r_patch.status_code == 200
            updated = r_patch.json()
            assert updated["title"] == "Renamed Deck"
            assert updated["slug"] == original_slug
            assert Path(updated["workspace_path"]) == original_path
            assert updated["meta"]["default_play_mode"] == "visual_grid_recall"

            # Verify deck.json on disk is updated
            manifest = json.loads((original_path / "deck.json").read_text(encoding="utf-8"))
            assert manifest["title"] == "Renamed Deck"
            assert manifest["slug"] == original_slug

            # Empty title rejected
            r_empty = await c.patch(
                f"/api/modules/quiz/decks/{deck['id']}",
                json={"title": "   "},
            )
            assert r_empty.status_code == 400

            # Invalid default_play_mode rejected
            r_bad_pm = await c.patch(
                f"/api/modules/quiz/decks/{deck['id']}",
                json={"meta": {"default_play_mode": "unknown_mode"}},
            )
            assert r_bad_pm.status_code == 400

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# N6: Generic multi-dimension answers & short-answer grading guard
# ---------------------------------------------------------------------------


def test_answer_dimensions_validation_grading_and_deck_summary() -> None:
    db = _fresh_db("quiz_dimensions_n6")

    # Schema validation: invalid answer_dimensions rejected
    bad_item = QuizItemInput(
        prompt="Item 1",
        answer_canonical="Iron",
        payload={"answer_dimensions": {"sym": {"label": "Symbol", "answer": ""}}},
    )
    issues = validate_item_payload_for_type("text_recall", bad_item, 0)
    assert any(i.level == "error" for i in issues)

    # Direct plugin check: short target length <= 3 disables fuzzy tolerance
    plugin = TextRecallPlugin()
    multi_payload = {
        "fuzzy_tolerance": 2,  # even with explicit tolerance, <= 3 must stay exact/case-only
        "answer_dimensions": {
            "zh": {"label": "中文名", "answer": "丙氨酸", "aliases": ["L-丙氨酸"]},
            "en": {"label": "英文名", "answer": "Alanine", "aliases": ["L-Alanine"]},
            "code3": {"label": "三字母", "answer": "Ala", "aliases": []},
            "code1": {"label": "单字母", "answer": "A", "aliases": []},
            "sym": {"label": "元素符号", "answer": "Fe", "aliases": []},
        },
    }

    # Single-letter code1: "A" vs "a" vs " a " (pass) vs "G" (MUST fail)
    res_a = plugin.check_answer(" a ", answer_canonical="丙氨酸", payload=multi_payload, dimension_key="code1")
    assert res_a.correct is True
    assert res_a.match_type == "exact"
    assert res_a.expected_canonical == "A"

    res_g = plugin.check_answer("G", answer_canonical="丙氨酸", payload=multi_payload, dimension_key="code1")
    assert res_g.correct is False
    assert res_g.match_type == "none"

    # Three-letter code3: "ala" passes, "Al" or "Val" fails
    assert plugin.check_answer("ala", answer_canonical="丙氨酸", payload=multi_payload, dimension_key="code3").correct is True
    assert plugin.check_answer("Al", answer_canonical="丙氨酸", payload=multi_payload, dimension_key="code3").correct is False
    assert plugin.check_answer("Val", answer_canonical="丙氨酸", payload=multi_payload, dimension_key="code3").correct is False

    # Two-letter element symbol "Fe": "fe" passes, "F" fails
    assert plugin.check_answer("fe", answer_canonical="丙氨酸", payload=multi_payload, dimension_key="sym").correct is True
    assert plugin.check_answer("F", answer_canonical="丙氨酸", payload=multi_payload, dimension_key="sym").correct is False

    # Longer dimension "en" still allows minor typo fuzzy match & alias match
    res_en_fuzzy = plugin.check_answer("Alannie", answer_canonical="丙氨酸", payload=multi_payload, dimension_key="en")
    assert res_en_fuzzy.correct is True
    assert res_en_fuzzy.match_type == "fuzzy"
    res_zh_alias = plugin.check_answer("L-丙氨酸", answer_canonical="丙氨酸", payload=multi_payload, dimension_key="zh")
    assert res_zh_alias.correct is True
    assert res_zh_alias.match_type == "alias"

    # Legacy compatibility: omitted dimension_key or missing dimension uses answer_canonical/aliases
    res_legacy = plugin.check_answer("丙氨酸", answer_canonical="丙氨酸", aliases=["Ala-legacy"], payload=multi_payload)
    assert res_legacy.correct is True
    assert res_legacy.expected_canonical == "丙氨酸"

    # End-to-end API test: deck detail & items expose ordered dimensions; check-answer honors dimension_key
    deck = create_deck(
        db,
        title="Multi-Dim Deck",
        meta={"dimensions": [{"key": "en", "label": "English"}, {"key": "code1", "label": "1-Letter"}]},
    )
    item = create_deck_item(
        db,
        deck["id"],
        prompt="Structure #1",
        answer_canonical="丙氨酸",
        aliases=["Fallback"],
        payload=multi_payload,
    )

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            r_deck = await c.get(f"/api/modules/quiz/decks/{deck['id']}")
            assert r_deck.status_code == 200
            dims = r_deck.json()["dimensions"]
            # deck.meta.dimensions order comes first, then remaining item dimensions
            assert [d["key"] for d in dims[:2]] == ["en", "code1"]
            assert dims[0]["label"] == "English"
            assert {d["key"] for d in dims} == {"en", "code1", "zh", "code3", "sym"}

            r_items = await c.get(f"/api/modules/quiz/decks/{deck['id']}/items")
            assert r_items.status_code == 200
            assert r_items.json()["dimensions"] == dims

            # API check-answer with dimension_key
            r_chk_ok = await c.post(
                f"/api/modules/quiz/decks/{deck['id']}/check-answer",
                json={"item_id": item["id"], "user_input": "a", "dimension_key": "code1"},
            )
            assert r_chk_ok.status_code == 200
            assert r_chk_ok.json()["correct"] is True
            assert r_chk_ok.json()["dimension_key"] == "code1"

            r_chk_bad = await c.post(
                f"/api/modules/quiz/decks/{deck['id']}/check-answer",
                json={"item_id": item["id"], "user_input": "G", "dimension_key": "code1"},
            )
            assert r_chk_bad.status_code == 200
            assert r_chk_bad.json()["correct"] is False

            # API check-answer without dimension_key uses canonical/aliases
            r_chk_default = await c.post(
                f"/api/modules/quiz/decks/{deck['id']}/check-answer",
                json={"item_id": item["id"], "user_input": "Fallback"},
            )
            assert r_chk_default.status_code == 200
            assert r_chk_default.json()["correct"] is True
            assert r_chk_default.json()["match_type"] == "alias"

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# N5: Deck snapshot backup & restore (deck_backup.py)
# ---------------------------------------------------------------------------


def test_deck_backup_create_list_restore_preserves_fsrs() -> None:
    db = _fresh_db("quiz_backup_n5")

    # Read-only list_deck_backups must NOT create workspace directories
    phantom_dir = db.get_data_root() / "workspaces" / "quiz" / "phantom-backup"
    phantom = create_deck(
        db,
        title="Phantom Backup",
        slug="phantom-backup",
        workspace_path=phantom_dir,
        create_dir=False,
    )
    assert list_deck_backups(db, phantom["id"]) == []
    assert not phantom_dir.exists()

    # Real deck with 2 items + FSRS review schedules
    deck = create_deck(db, title="Original Title", description="v1 desc", tags=["bio"])
    it1 = create_deck_item(
        db,
        deck["id"],
        prompt="Q1",
        answer_canonical="Ans1",
        payload={"item_key": "k-1"},
    )
    it2 = create_deck_item(
        db,
        deck["id"],
        prompt="Q2",
        answer_canonical="Ans2",
        payload={"item_key": "k-2"},
    )
    enqueue_review_items(db, deck["id"])
    rated = rate_review_item(db, it1["id"], "good")
    original_stability = rated["review_card"]["stability"]
    original_reps = rated["review_card"]["reps"]
    assert original_reps == 1

    # Create first backup (with unsafe reason characters to verify sanitization)
    b1 = create_deck_backup(db, deck["id"], reason="../Manual Edit!")
    assert b1["item_count"] == 2
    assert b1["relative_path"].startswith("backups/")
    assert ".." not in b1["filename"]
    assert (Path(deck["workspace_path"]) / b1["relative_path"]).is_file()

    # Create second backup immediately -> collision suffix handled cleanly
    b2 = create_deck_backup(db, deck["id"], reason="../Manual Edit!")
    assert b2["filename"] != b1["filename"]

    # Mutate deck: edit it1, delete it2, add it3
    update_deck_item(db, deck["id"], it1["id"], {"prompt": "Q1 Mutated", "answer_canonical": "Wrong"})
    delete_deck_item(db, deck["id"], it2["id"])
    it3 = create_deck_item(db, deck["id"], prompt="Q3 Extra", answer_canonical="Ans3")
    enqueue_review_items(db, deck["id"], item_ids=[it3["id"]])

    # Path traversal rejected
    with pytest.raises(QuizValidationError):
        restore_deck_backup(db, deck["id"], "../deck.json")
    with pytest.raises(QuizValidationError):
        restore_deck_backup(db, deck["id"], "sub/file.json")
    with pytest.raises(QuizNotFoundError):
        restore_deck_backup(db, deck["id"], "20260101-000000_missing.json")

    # Restore from b1
    res = restore_deck_backup(db, deck["id"], b1["filename"])
    assert res["restored"] is True
    assert res["item_count"] == 2
    assert res["preserved_item_ids"] >= 1
    assert res["pre_restore_backup"]["reason"] == "pre_restore"

    # Verify items restored to original content and extra item removed
    restored_items = list_deck_items(db, deck["id"])
    assert len(restored_items) == 2
    by_prompt = {i["prompt"]: i for i in restored_items}
    assert by_prompt["Q1"]["id"] == it1["id"]
    assert by_prompt["Q1"]["answer_canonical"] == "Ans1"
    assert by_prompt["Q2"]["answer_canonical"] == "Ans2"
    assert "Q3 Extra" not in by_prompt

    # FSRS schedule on it1 is 100% preserved!
    rc1 = by_prompt["Q1"]["review_card"]
    assert rc1 is not None
    assert rc1["reps"] == original_reps
    assert rc1["stability"] == pytest.approx(original_stability)

    # list_deck_backups returns b1, b2, and pre_restore in reverse chronological order
    backups = list_deck_backups(db, deck["id"])
    assert len(backups) == 3
    assert backups[0]["reason"] == "pre_restore"
    assert backups[0]["created_at"] >= backups[1]["created_at"] >= backups[2]["created_at"]


def test_chem_smiles_asset_ref_validation_and_ingestion(tmp_path: Path, monkeypatch):
    """OpenChemLib inline chem asset_refs (smiles:/ocl:/idcode:) validate and ingest without disk files."""
    from backend.modules.quiz.ingestion import ingest_payload
    from backend.modules.quiz.schema import (
        QuizImportPayload,
        format_asset_ref,
        validate_relative_asset_ref,
    )

    monkeypatch.setenv("HERON_DATA_ROOT", str(tmp_path))
    reset_db_singleton()
    db = HeronDB(tmp_path / "heron.db")

    # E/Z stereochemistry contains backslashes (`\`) — must be accepted for smiles:
    scope, val = validate_relative_asset_ref(r"smiles:C/C=C\C")
    assert scope == "chem"
    assert val == r"smiles:C/C=C\C"
    assert format_asset_ref(scope, val) == r"smiles:C/C=C\C"

    payload = QuizImportPayload.model_validate(
        {
            "schema_version": 1,
            "deck": {
                "title": "Amino Acid SMILES Test",
                "slug": "amino-acid-smiles-test",
                "question_type": "text_recall",
                "meta": {
                    "dimensions": [
                        {"key": "zh", "label": "中文名"},
                        {"key": "code3", "label": "三字母"},
                        {"key": "code1", "label": "单字母"},
                    ]
                },
            },
            "items": [
                {
                    "prompt": "Identify this amino acid",
                    "answer_canonical": "Alanine",
                    "aliases": ["丙氨酸", "Ala", "A"],
                    "asset_ref": "smiles:C[C@H](N)C(=O)O",
                    "payload": {
                        "answer_dimensions": {
                            "zh": {"label": "中文名", "answer": "丙氨酸", "aliases": ["L-丙氨酸"]},
                            "code3": {"label": "三字母", "answer": "Ala", "aliases": []},
                            "code1": {"label": "单字母", "answer": "A", "aliases": []},
                        }
                    },
                }
            ],
            "assets": [],
        }
    )

    res = ingest_payload(db, payload, mode="commit", conflict_policy="create_new", channel="api")
    assert res.status == "committed"
    assert res.deck_id is not None
    items = list_deck_items(db, res.deck_id)
    assert len(items) == 1
    assert items[0]["asset_ref"] == "smiles:C[C@H](N)C(=O)O"

    # Also verify bundled 22-amino-acid preset JSON validates & commits cleanly
    preset_path = Path(__file__).resolve().parents[1] / "presets" / "quiz" / "natural_amino_acids_22.json"
    preset_payload = QuizImportPayload.model_validate(json.loads(preset_path.read_text(encoding="utf-8")))
    res2 = ingest_payload(db, preset_payload, mode="commit", conflict_policy="create_new", channel="api")
    assert res2.status == "committed"
    assert res2.deck_id is not None
    aa_items = list_deck_items(db, res2.deck_id)
    assert len(aa_items) == 22
    assert all(it["asset_ref"].startswith("smiles:") for it in aa_items)

    # Verify desktop local JSON reader endpoint
    async def _run_local_json_check() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            r_ok = await c.post(
                "/api/modules/quiz/importers/json/read-local",
                json={"path": str(preset_path)},
            )
            assert r_ok.status_code == 200
            data = r_ok.json()
            assert data["payload"]["deck"]["slug"] == "natural-amino-acids-22-openchemlib"
            assert len(data["payload"]["items"]) == 22

            r_bad_ext = await c.post(
                "/api/modules/quiz/importers/json/read-local",
                json={"path": str(tmp_path / "nope.txt")},
            )
            assert r_bad_ext.status_code == 400

            r_missing = await c.post(
                "/api/modules/quiz/importers/json/read-local",
                json={"path": str(tmp_path / "missing.json")},
            )
            assert r_missing.status_code == 404

    asyncio.run(_run_local_json_check())
