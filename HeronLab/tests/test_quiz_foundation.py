"""M3-1 foundation tests for Memory Quiz DB tables, deck lifecycle, and 4-option restore."""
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
from backend.modules.quiz.repository import get_deck, list_decks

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


def test_quiz_eight_tables_and_directories_initialized_idempotently() -> None:
    db = _fresh_db("quiz_schema_idempotent")
    expected_tables = {
        "quiz_decks",
        "quiz_items",
        "quiz_cards",
        "quiz_card_aliases",
        "quiz_attempts",
        "review_cards",
        "quiz_drafts",
        "quiz_import_audits",
    }
    with db.connect() as conn:
        existing = {
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    assert expected_tables <= existing

    # Re-initializing on an existing DB must be 100% idempotent.
    db_reopened = HeronDB(db_path=db.db_path)
    with db_reopened.connect() as conn:
        existing_after = {
            r["name"]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
    assert expected_tables <= existing_after

    data_root = db.get_data_root()
    assert (data_root / "workspaces" / "quiz").is_dir()
    assert (data_root / "assets" / "quiz").is_dir()


def test_quiz_four_option_conflict_restore_and_generic_archive_endpoint() -> None:
    db = _fresh_db("quiz_four_option_restore")
    data_root = db.get_data_root()
    quiz_root = data_root / "workspaces" / "quiz"

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            # 1. Create initial deck and archive via generic module_manager endpoint
            r1 = await c.post(
                "/api/modules/quiz/decks",
                json={"title": "Europe Countries", "description": "Original"},
            )
            assert r1.status_code == 200
            deck1 = r1.json()
            deck1_dir = Path(deck1["workspace_path"])
            (deck1_dir / "assets" / "orig.txt").write_text("v1", encoding="utf-8")

            r_arch = await c.delete(f"/api/modules-manager/modules/quiz/items/{deck1['id']}")
            assert r_arch.status_code == 200
            arch_name = Path(r_arch.json()["archived_to"]).name
            assert not deck1_dir.exists()

            # 2. Create conflicting active deck with same title/slug
            r2 = await c.post(
                "/api/modules/quiz/decks",
                json={"title": "Europe Countries", "description": "Active replacement"},
            )
            assert r2.status_code == 200
            deck2 = r2.json()
            assert deck2["slug"] == deck1["slug"]

            # 3. Check restore -> conflict detected, direct restore rejected (409)
            r_chk = await c.post(
                f"/api/modules-manager/modules/quiz/archives/{arch_name}/check-restore"
            )
            assert r_chk.status_code == 200
            chk = r_chk.json()
            assert chk["has_conflict"] is True
            assert chk["can_restore_directly"] is False
            assert chk["conflict_reason"] == "slug_exists"
            assert chk["suggested_slug"]

            r_direct = await c.post(
                f"/api/modules-manager/modules/quiz/archives/{arch_name}/restore",
                json={"strategy": "direct"},
            )
            assert r_direct.status_code == 409

            # 4. Option 1: rename strategy
            r_rename = await c.post(
                f"/api/modules-manager/modules/quiz/archives/{arch_name}/restore",
                json={
                    "strategy": "rename",
                    "new_title": "Europe Countries Renamed",
                    "new_slug": "europe-renamed",
                },
            )
            assert r_rename.status_code == 200
            renamed = r_rename.json()["restored_item"]
            assert renamed["slug"] == "europe-renamed"
            renamed_dir = quiz_root / "europe-renamed"
            assert (renamed_dir / "assets" / "orig.txt").read_text(encoding="utf-8") == "v1"
            manifest = json.loads((renamed_dir / "deck.json").read_text(encoding="utf-8"))
            assert manifest["slug"] == "europe-renamed"
            assert manifest["title"] == "Europe Countries Renamed"

            # 5. Archive active deck2 and create another conflict to test auto_suffix & archive_and_overwrite
            r_arch2 = await c.delete(f"/api/modules/quiz/decks/{deck2['id']}")
            assert r_arch2.status_code == 200
            arch2_name = Path(r_arch2.json()["archived_to"]).name

            r3 = await c.post(
                "/api/modules/quiz/decks",
                json={"title": "Europe Countries", "description": "Third"},
            )
            assert r3.status_code == 200
            deck3 = r3.json()

            # Option 2: auto_suffix
            r_auto = await c.post(
                f"/api/modules-manager/modules/quiz/archives/{arch2_name}/restore",
                json={"strategy": "auto_suffix"},
            )
            assert r_auto.status_code == 200
            auto_item = r_auto.json()["restored_item"]
            assert "(Restored)" in auto_item["title"]
            assert auto_item["slug"] != deck3["slug"]

            # Archive auto_item, then archive_and_overwrite back over deck3
            r_arch3 = await c.delete(f"/api/modules/quiz/decks/{deck3['id']}")
            assert r_arch3.status_code == 200
            arch3_name = Path(r_arch3.json()["archived_to"]).name

            r4 = await c.post(
                "/api/modules/quiz/decks",
                json={"title": "Europe Countries", "description": "Fourth active"},
            )
            assert r4.status_code == 200
            deck4 = r4.json()
            deck4_dir = Path(deck4["workspace_path"])
            (deck4_dir / "assets" / "fourth.txt").write_text("v4", encoding="utf-8")

            # Option 3: archive_and_overwrite
            r_over = await c.post(
                f"/api/modules-manager/modules/quiz/archives/{arch3_name}/restore",
                json={"strategy": "archive_and_overwrite"},
            )
            assert r_over.status_code == 200
            over_body = r_over.json()
            assert over_body["ok"] is True
            assert over_body["displaced_archive_name"]
            displaced_dir = quiz_root / "ARCHIVED" / over_body["displaced_archive_name"]
            assert (displaced_dir / ARCHIVE_META_FILENAME).is_file()
            assert (displaced_dir / "assets" / "fourth.txt").read_text(encoding="utf-8") == "v4"
            assert get_deck(db, deck4["id"]) is None
            assert len(list_decks(db)) == 3

    asyncio.run(_run())
