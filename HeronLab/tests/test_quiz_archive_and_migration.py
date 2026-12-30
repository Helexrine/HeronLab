"""Quiz decks must survive archive/restore, data-root migration and folder grouping intact."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.core.agent_tools import read_folder_agents_md_for_workspace
from backend.core.archive import ARCHIVE_META_FILENAME, ARCHIVE_STATE_FILENAME
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.quiz import repository

TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp"
TABLES = ("quiz_items", "quiz_attempts", "review_cards")
ARCHIVES = "/api/modules-manager/modules/quiz/archives"


@pytest.fixture
def env(request: pytest.FixtureRequest):
    tmp = TMP_ROOT / f"quiz_arch_{request.node.name}"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "heron_data"))
    reset_db_singleton(db)
    yield TestClient(create_app(), base_url="http://127.0.0.1"), db
    reset_db_singleton(None)


def _rows(db: HeronDB, deck_id: str) -> dict[str, list[dict[str, Any]]]:
    return repository.snapshot_deck_children(db, deck_id)


def _seed_deck(db: HeronDB, title: str, prefix: str = "a") -> dict[str, Any]:
    """Two items; the first has a mid-schedule review card and an attempt that names it."""
    deck = repository.create_deck(db, title=title)
    now = "2026-01-01T00:00:00+00:00"
    with db.connect() as conn:
        for n in (1, 2):
            conn.execute(
                "INSERT INTO quiz_items (id, deck_id, item_order, prompt, answer_canonical,"
                " asset_ref, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (f"item-{prefix}{n}", deck["id"], n, f"Q{n}", f"A{n}", "assets/x.png", now, now),
            )
        conn.execute(
            "INSERT INTO review_schedule (module_id, item_id, state, status, stability, reps,"
            " due_at, created_at, updated_at) VALUES ('quiz', ?, 'review', 'paused', 12.5, 7, ?, ?, ?)",
            (f"item-{prefix}1", "2026-03-01", now, now),
        )
        conn.execute(
            "INSERT INTO quiz_attempts (id, deck_id, score, total, detail_json, created_at)"
            " VALUES (?, ?, 1, 2, ?, ?)",
            (
                f"att-{prefix}1",
                deck["id"],
                json.dumps({"answers": [{"item_id": f"item-{prefix}1", "ok": True}]}),
                now,
            ),
        )
    return deck


def _archive(client: TestClient, deck_id: str) -> Path:
    res = client.delete(f"/api/modules/quiz/decks/{deck_id}")
    assert res.status_code == 200
    return Path(res.json()["archived_to"])


def _restore(client: TestClient, name: str, **payload: Any):
    return client.post(f"{ARCHIVES}/{name}/restore", json=payload)


@pytest.mark.parametrize(
    "payload",
    [
        {"strategy": "direct"},
        {"strategy": "rename", "new_title": "Capitals 2", "new_slug": "capitals-2"},
    ],
    ids=["direct", "rename"],
)
def test_restore_brings_back_items_progress_and_attempts(env, payload) -> None:
    client, db = env
    deck = _seed_deck(db, "Capitals")
    before = _rows(db, deck["id"])
    archived = _archive(client, deck["id"])
    assert _rows(db, deck["id"]) == {"quiz_items": [], "quiz_attempts": [], "quiz_flash_state": [], "review": {"schedule": [], "log": []}}
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM review_schedule").fetchone()[0] == 0

    res = _restore(client, archived.name, **payload)
    assert res.status_code == 200
    item = res.json()["restored_item"]
    assert _rows(db, item["id"]) == before
    restored_dir = Path(repository.get_deck(db, item["id"])["workspace_path"])
    assert not (restored_dir / ARCHIVE_STATE_FILENAME).exists()
    assert not (restored_dir / ARCHIVE_META_FILENAME).exists()


def test_restore_renames_ids_taken_by_a_live_deck(env) -> None:
    client, db = env
    deck = _seed_deck(db, "Capitals")
    archived = _archive(client, deck["id"])
    # Re-importing exported JSON keeps item ids, so the archived ids are in use again.
    live = _seed_deck(db, "Capitals")
    live_before = _rows(db, live["id"])

    res = _restore(client, archived.name, strategy="auto_suffix")
    assert res.status_code == 200
    restored = _rows(db, res.json()["restored_item"]["id"])
    assert [i["prompt"] for i in restored["quiz_items"]] == ["Q1", "Q2"]
    first_id = restored["quiz_items"][0]["id"]
    assert first_id != "item-a1"
    assert restored["review"]["schedule"][0]["item_id"] == first_id
    assert restored["review"]["schedule"][0]["reps"] == 7
    detail = json.loads(restored["quiz_attempts"][0]["detail_json"])
    assert detail["answers"][0]["item_id"] == first_id
    assert _rows(db, live["id"]) == live_before


def test_overwritten_deck_can_itself_be_restored(env) -> None:
    client, db = env
    old = _seed_deck(db, "Capitals", "old")
    old_rows = _rows(db, old["id"])
    archived = _archive(client, old["id"])
    active = _seed_deck(db, "Capitals", "new")
    active_rows = _rows(db, active["id"])

    res = _restore(client, archived.name, strategy="archive_and_overwrite")
    assert res.status_code == 200
    assert _rows(db, old["id"]) == old_rows

    res2 = _restore(
        client, res.json()["displaced_archive_name"], strategy="archive_and_overwrite"
    )
    assert res2.status_code == 200
    assert _rows(db, active["id"]) == active_rows


def test_failed_restore_leaves_archive_and_active_deck_unchanged(env, monkeypatch) -> None:
    client, db = env
    old = _seed_deck(db, "Capitals", "old")
    archived = _archive(client, old["id"])
    saved = (archived / ARCHIVE_STATE_FILENAME).read_bytes()
    active = _seed_deck(db, "Capitals", "new")
    active_rows = _rows(db, active["id"])

    def _boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("boom")

    with monkeypatch.context() as m:
        m.setattr(repository, "restore_deck_children", _boom)
        assert _restore(client, archived.name, strategy="archive_and_overwrite").status_code == 500

    assert [d["id"] for d in repository.list_decks(db)] == [active["id"]]
    assert _rows(db, active["id"]) == active_rows
    active_dir = Path(active["workspace_path"])
    assert (active_dir / "deck.json").is_file()
    assert not (active_dir / ARCHIVE_STATE_FILENAME).exists()
    assert (archived / ARCHIVE_STATE_FILENAME).read_bytes() == saved
    assert (archived / ARCHIVE_META_FILENAME).is_file()


def test_failed_archive_rolls_back(env, monkeypatch) -> None:
    client, db = env
    deck = _seed_deck(db, "Capitals")
    before = _rows(db, deck["id"])

    def _boom(*_a: Any, **_k: Any) -> bool:
        raise RuntimeError("boom")

    monkeypatch.setattr(repository, "delete_deck_row", _boom)
    with pytest.raises(RuntimeError):
        repository.archive_deck(db, deck["id"])
    deck_dir = Path(deck["workspace_path"])
    assert (deck_dir / "deck.json").is_file()
    assert not (deck_dir / ARCHIVE_STATE_FILENAME).exists()
    assert _rows(db, deck["id"]) == before


def test_archive_without_state_file_still_restores_deck(env) -> None:
    client, db = env
    deck = _seed_deck(db, "Capitals")
    archived = _archive(client, deck["id"])
    (archived / ARCHIVE_STATE_FILENAME).unlink()
    assert _restore(client, archived.name, strategy="direct").status_code == 200
    assert repository.get_deck(db, deck["id"]) is not None


def test_unreadable_state_file_stops_restore(env) -> None:
    client, db = env
    deck = _seed_deck(db, "Capitals")
    archived = _archive(client, deck["id"])
    (archived / ARCHIVE_STATE_FILENAME).write_text("{broken", encoding="utf-8")
    assert _restore(client, archived.name, strategy="direct").status_code == 422
    assert archived.is_dir()
    assert repository.get_deck(db, deck["id"]) is None


def test_data_root_migration_moves_decks_and_shared_assets(env, monkeypatch) -> None:
    from backend.core.storage_migrator import migrate_data_root

    client, db = env
    old_root = db.get_data_root()
    pointer_dir = old_root.parent / "pointer"
    pointer_dir.mkdir()
    monkeypatch.setenv("HERON_POINTER_DIR", str(pointer_dir))
    deck = _seed_deck(db, "Capitals")
    before = _rows(db, deck["id"])
    shared = old_root / "assets" / "quiz" / "flags" / "fr.svg"
    shared.parent.mkdir(parents=True)
    shared.write_text("<svg/>", encoding="utf-8")

    new_root = (old_root.parent / "moved").resolve()
    assert migrate_data_root(db, new_root)["warnings"] == []

    moved = repository.get_deck(db, deck["id"])
    assert Path(moved["workspace_path"]) == new_root / "workspaces" / "quiz" / deck["slug"]
    assert moved["updated_at"] == deck["updated_at"]
    assert (new_root / "assets" / "quiz" / "flags" / "fr.svg").is_file()
    assert not (old_root / "assets").exists()

    # Archiving after a migration must still produce a restorable archive.
    archived = _archive(client, deck["id"])
    assert archived.is_relative_to(new_root)
    assert _restore(client, archived.name, strategy="direct").status_code == 200
    assert _rows(db, deck["id"]) == before


def test_quiz_deck_inherits_folder_agents_md(env) -> None:
    client, db = env
    deck = _seed_deck(db, "Capitals")
    assert read_folder_agents_md_for_workspace(db, "quiz", deck["id"]) == (False, "")
    folder = client.post("/api/folders", json={"module_type": "quiz", "name": "Geo"}).json()
    repository.move_decks_to_folder(db, [deck["id"]], folder["id"])
    res = client.put(
        "/api/agent/folder-agents-md",
        json={"module_type": "quiz", "folder_id": folder["id"], "content": "RULE"},
    )
    assert res.status_code == 200
    assert read_folder_agents_md_for_workspace(db, "quiz", deck["id"]) == (True, "RULE")
    assert read_folder_agents_md_for_workspace(db, "unknown", deck["id"]) == (False, "")
