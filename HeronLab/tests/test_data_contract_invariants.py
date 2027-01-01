"""Cross-module data-contract invariant tests (ADR-005).

Verifies that every workspace-bearing module registered in ``module_registry``:
1. Declares valid ``list_workspaces``, ``resolve_workspace_dir``, and ``get_archive_root``.
2. Never creates phantom directories on disk during read-only probes.
3. Archives active (including partially-processed, pre-Step-3 syllabus) directories
   into its archive root with ``.heron_archive.json``, leaves no orphan directory behind,
   and supports listing + direct restore via the Module Manager API.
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
from backend.core.module_registry import list_workspace_modules, resolve_module_workspace_dir
from backend.main import create_app
from backend.modules.quiz.repository import create_deck as create_quiz_deck
from backend.modules.quiz.repository import get_deck as get_quiz_deck
from backend.modules.syllabus import store
from backend.modules.syllabus.library import (
    find_syllabus_dir,
    migrate_legacy_syllabi_dir,
    syllabus_dir,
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


def _non_archive_dirs(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return [
        child
        for child in sorted(root.iterdir(), key=lambda p: p.name.casefold())
        if child.is_dir() and child.name.casefold() != "archived"
    ]


def test_workspace_modules_declare_valid_contract_callables() -> None:
    db = _fresh_db("inv_contract_callables")
    modules = list_workspace_modules()
    assert len(modules) >= 4
    module_ids = {m.id for m in modules}
    assert {"textbook", "syllabus", "quiz", "knowledge"} <= module_ids

    for manifest in modules:
        assert manifest.supports_workspaces is True
        assert manifest.id
        assert manifest.name
        assert manifest.api_prefix.startswith("/")
        assert callable(manifest.list_workspaces)
        assert callable(manifest.resolve_workspace_dir)
        assert callable(manifest.get_archive_root)
        assert manifest.restore_handler is not None

        items = manifest.list_workspaces(db)
        assert isinstance(items, list)
        archive_root = manifest.get_archive_root(db)
        assert isinstance(archive_root, Path)
        assert archive_root.name.casefold() == "archived"
        missing = manifest.resolve_workspace_dir(db, "nonexistent-id", False)
        assert missing is None


def test_read_only_probes_never_create_directories() -> None:
    db = _fresh_db("inv_readonly_probes")
    data_root = db.get_data_root()

    # Seed DB rows without creating any directories on disk for each workspace module.
    ws_dir = data_root / "workspaces" / "textbook" / "phantom-book"
    ws = db.create_workspace(
        "textbook",
        "phantom-book",
        "Phantom Book",
        "AL-Mathematics",
        ws_dir,
        ws_dir / "output",
    )
    syl = store.create_syllabus(db, "Phantom Syllabus", "AL-Mathematics")
    quiz_dir = data_root / "workspaces" / "quiz" / "phantom-deck"
    deck = create_quiz_deck(
        db,
        title="Phantom Deck",
        slug="phantom-deck",
        workspace_path=quiz_dir,
        create_dir=False,
    )

    video_dir = data_root / "workspaces" / "video_notes" / "phantom-video"
    video = db.create_workspace(
        "video_notes", "phantom-video", "Phantom Video", "", video_dir, video_dir / "output"
    )

    kg_dir = data_root / "workspaces" / "knowledge" / "phantom-kg"
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO kg_workspaces (id, slug, title, subject, folder_id, sort_order, is_default, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("kg-ws-phantom", "phantom-kg", "Phantom KG", "AL-Chemistry", "", 0, 0, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )

    seeded_ids = {
        "textbook": ws["id"],
        "video_notes": video["id"],
        "syllabus": syl["id"],
        "quiz": deck["id"],
        "knowledge": "kg-ws-phantom",
    }
    for manifest in list_workspace_modules():
        item_id = seeded_ids[manifest.id]
        resolved = resolve_module_workspace_dir(db, manifest.id, item_id, create=False)
        assert resolved is None

    assert not ws_dir.exists() and not video_dir.exists()
    assert not quiz_dir.exists()
    assert not kg_dir.exists()
    assert not (data_root / "workspaces" / "syllabus" / "Phantom Syllabus").exists()
    assert _non_archive_dirs(data_root / "workspaces" / "syllabus") == []
    assert _non_archive_dirs(data_root / "workspaces" / "quiz") == []
    assert _non_archive_dirs(data_root / "workspaces" / "knowledge") == []

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            r_get = await c.get(f"/api/modules/syllabus/{syl['id']}")
            assert r_get.status_code == 200
            body = r_get.json()
            assert body["points"] == []
            assert body["has_raw_md"] is False
            assert body["has_toc_md"] is False
            assert body["has_points_md"] is False
            assert body["toc"] == []

            r_md = await c.get(f"/api/modules/syllabus/{syl['id']}/markdown?kind=raw")
            assert r_md.status_code == 200
            assert r_md.json() == {"kind": "raw", "exists": False, "markdown": ""}

            r_cov = await c.get(f"/api/modules/syllabus/{syl['id']}/coverage")
            assert r_cov.status_code == 200
            assert r_cov.json()["total"] == 0

            r_quiz = await c.get(f"/api/modules/quiz/decks/{deck['id']}")
            assert r_quiz.status_code == 200
            assert r_quiz.json()["workspace_exists"] is False

            r_video = await c.get(f"/api/modules/video_notes/workspaces/{video['id']}")
            assert r_video.status_code == 200
            assert r_video.json()["transcript"] is None

            r_kg = await c.get("/api/knowledge/graph")
            assert r_kg.status_code == 200

            r_tree = await c.get("/api/agent/tree?include_archived=false")
            assert r_tree.status_code == 200

    asyncio.run(_run())
    assert not ws_dir.exists() and not video_dir.exists()
    assert not quiz_dir.exists()
    assert not kg_dir.exists()
    assert not (data_root / "workspaces" / "syllabus" / "Phantom Syllabus").exists()
    assert _non_archive_dirs(data_root / "workspaces" / "syllabus") == []
    assert _non_archive_dirs(data_root / "workspaces" / "quiz") == []
    assert _non_archive_dirs(data_root / "workspaces" / "knowledge") == []


def test_syllabus_dir_writes_ownership_stub_and_prefers_exact_owner() -> None:
    db = _fresh_db("inv_syllabus_stub_and_owner")
    data_root = db.get_data_root()
    syllabi_root = data_root / "workspaces" / "syllabus"

    # Creating via syllabus_dir() immediately writes a lightweight syllabus.json stub.
    syl = store.create_syllabus(db, "Fresh Draft", "Physics")
    sdir = syllabus_dir(syl["id"], db)
    stub_path = sdir / "syllabus.json"
    assert stub_path.is_file()
    stub = json.loads(stub_path.read_text(encoding="utf-8"))
    assert stub == {
        "syllabus_id": syl["id"],
        "syllabus_title": "Fresh Draft",
        "subject": "Physics",
        "points": [],
    }
    assert find_syllabus_dir(syl["id"], db) == sdir

    # Returning an existing unowned dir via syllabus_dir() also writes the ownership stub.
    syl_unowned = store.create_syllabus(db, "Preexisting Unowned", "Chemistry")
    unowned_dir = syllabi_root / "Preexisting Unowned"
    unowned_dir.mkdir(parents=True, exist_ok=True)
    assert find_syllabus_dir(syl_unowned["id"], db) == unowned_dir
    resolved = syllabus_dir(syl_unowned["id"], db)
    assert resolved == unowned_dir
    unowned_stub = json.loads((unowned_dir / "syllabus.json").read_text(encoding="utf-8"))
    assert unowned_stub["syllabus_id"] == syl_unowned["id"]
    assert unowned_stub["points"] == []

    # Exact owner match in another dir MUST beat an unowned candidate matching the title.
    syl_renamed = store.create_syllabus(db, "Target Title", "Math")
    owned_dir = syllabi_root / "Moved Owner Folder"
    owned_dir.mkdir(parents=True, exist_ok=True)
    (owned_dir / "syllabus.json").write_text(
        json.dumps(
            {
                "syllabus_id": syl_renamed["id"],
                "syllabus_title": "Target Title",
                "subject": "Math",
                "points": [],
            }
        ),
        encoding="utf-8",
    )
    decoy_unowned = syllabi_root / "Target Title"
    decoy_unowned.mkdir(parents=True, exist_ok=True)
    assert find_syllabus_dir(syl_renamed["id"], db) == owned_dir

    # Must never fall back to the ARCHIVED directory even if a syllabus is literally named "ARCHIVED".
    archived_dir = syllabi_root / "ARCHIVED"
    archived_dir.mkdir(parents=True, exist_ok=True)
    syl_reserved = store.create_syllabus(db, "ARCHIVED", "Math")
    assert find_syllabus_dir(syl_reserved["id"], db) is None


@pytest.mark.parametrize(
    "case_name,via_syllabus_dir,files",
    [
        ("empty_without_meta", False, {}),
        ("raw_md_without_meta", False, {"raw.md": "# OCR Raw Content\n"}),
        ("sliced_without_meta", False, {"raw.md": "# Raw\n", "toc.json": '{"sections": []}'}),
        ("raw_md_with_stub_meta", True, {"raw.md": "# OCR With Stub\n"}),
    ],
)
def test_delete_partial_syllabus_archives_and_restores(
    case_name: str,
    via_syllabus_dir: bool,
    files: dict[str, str],
) -> None:
    db = _fresh_db(f"inv_syl_partial_{case_name}")
    data_root = db.get_data_root()
    syllabi_root = data_root / "workspaces" / "syllabus"
    archive_root = syllabi_root / "ARCHIVED"

    title = f"Partial {case_name}"
    syl = store.create_syllabus(db, title, "AL-Mathematics", status="ocr_done" if "raw.md" in files else "pending")
    if via_syllabus_dir:
        sdir = syllabus_dir(syl["id"], db)
        assert (sdir / "syllabus.json").is_file()
    else:
        sdir = syllabi_root / title
        sdir.mkdir(parents=True, exist_ok=True)
        assert not (sdir / "syllabus.json").exists()

    for rel, content in files.items():
        target = sdir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            r_del = await c.delete(f"/api/modules/syllabus/{syl['id']}")
            assert r_del.status_code == 200
            del_body = r_del.json()
            assert del_body["deleted"] is True
            assert del_body["archived_to"]

            archived = Path(del_body["archived_to"])
            assert archived.is_dir()
            assert archived.parent == archive_root
            assert not sdir.exists()
            assert _non_archive_dirs(syllabi_root) == []
            assert store.get_syllabus(db, syl["id"]) is None

            meta_file = archived / ARCHIVE_META_FILENAME
            assert meta_file.is_file()
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            assert meta["module_type"] == "syllabus"
            assert meta["original_id"] == syl["id"]
            assert meta["title"] == title
            for rel, content in files.items():
                assert (archived / rel).read_text(encoding="utf-8") == content

            # Listed in Module Manager API
            r_items = await c.get("/api/modules-manager/modules/syllabus/items")
            assert r_items.status_code == 200
            items_body = r_items.json()
            assert items_body["active"] == []
            entry = next(a for a in items_body["archived"] if a["archive_name"] == archived.name)
            assert entry["has_meta_file"] is True
            assert entry["original_id"] == syl["id"]

            # Restorable directly via Module Manager API
            r_restore = await c.post(
                f"/api/modules-manager/modules/syllabus/archives/{archived.name}/restore",
                json={"strategy": "direct"},
            )
            assert r_restore.status_code == 200
            restored = r_restore.json()
            assert restored["ok"] is True
            assert restored["preserved_original_id"] is True
            assert restored["restored_item"]["id"] == syl["id"]
            assert not archived.exists()
            assert sdir.is_dir()
            assert not (sdir / ARCHIVE_META_FILENAME).exists()
            assert (sdir / "syllabus.json").is_file()
            for rel, content in files.items():
                assert (sdir / rel).read_text(encoding="utf-8") == content

    asyncio.run(_run())


def test_delete_textbook_workspace_archives_and_restores() -> None:
    db = _fresh_db("inv_tb_archive_restore")
    data_root = db.get_data_root()
    tb_root = data_root / "workspaces" / "textbook"
    archive_root = tb_root / "ARCHIVED"

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            r_create = await c.post(
                "/api/modules/textbook/workspaces",
                json={"title": "Contract Pure 1", "subject": "AL-Mathematics"},
            )
            assert r_create.status_code == 200
            ws = r_create.json()
            ws_dir = Path(ws["workspace_path"])
            (ws_dir / "raw" / "note.md").write_text("chapter draft", encoding="utf-8")

            r_del = await c.delete(f"/api/modules/textbook/workspaces/{ws['id']}")
            assert r_del.status_code == 200
            del_body = r_del.json()
            assert del_body["deleted"] is True
            assert del_body["archived_to"]

            archived = Path(del_body["archived_to"])
            assert archived.is_dir()
            assert archived.parent == archive_root
            assert not ws_dir.exists()
            assert _non_archive_dirs(tb_root) == []
            assert db.get_workspace(ws["id"]) is None

            meta_file = archived / ARCHIVE_META_FILENAME
            assert meta_file.is_file()
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            assert meta["module_type"] == "textbook"
            assert meta["original_id"] == ws["id"]
            assert meta["title"] == "Contract Pure 1"
            assert meta["slug"] == ws["slug"]
            assert (archived / "raw" / "note.md").read_text(encoding="utf-8") == "chapter draft"

            r_items = await c.get("/api/modules-manager/modules/textbook/items")
            assert r_items.status_code == 200
            items_body = r_items.json()
            assert items_body["active"] == []
            entry = next(a for a in items_body["archived"] if a["archive_name"] == archived.name)
            assert entry["has_meta_file"] is True
            assert entry["original_id"] == ws["id"]

            r_restore = await c.post(
                f"/api/modules-manager/modules/textbook/archives/{archived.name}/restore",
                json={"strategy": "direct"},
            )
            assert r_restore.status_code == 200
            restored = r_restore.json()
            assert restored["ok"] is True
            assert restored["preserved_original_id"] is True
            assert restored["restored_item"]["id"] == ws["id"]
            assert not archived.exists()
            assert ws_dir.is_dir()
            assert not (ws_dir / ARCHIVE_META_FILENAME).exists()
            assert (ws_dir / "raw" / "note.md").read_text(encoding="utf-8") == "chapter draft"

    asyncio.run(_run())


def test_delete_quiz_deck_archives_and_restores() -> None:
    db = _fresh_db("inv_quiz_archive_restore")
    data_root = db.get_data_root()
    quiz_root = data_root / "workspaces" / "quiz"
    archive_root = quiz_root / "ARCHIVED"

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            r_create = await c.post(
                "/api/modules/quiz/decks",
                json={"title": "World Capitals", "description": "Map recall"},
            )
            assert r_create.status_code == 200
            deck = r_create.json()
            deck_dir = Path(deck["workspace_path"])
            assert (deck_dir / "deck.json").is_file()
            manifest_data = json.loads((deck_dir / "deck.json").read_text(encoding="utf-8"))
            assert manifest_data["deck_id"] == deck["id"]
            (deck_dir / "assets" / "map.svg").write_text("<svg/>", encoding="utf-8")

            r_del = await c.delete(f"/api/modules/quiz/decks/{deck['id']}")
            assert r_del.status_code == 200
            del_body = r_del.json()
            assert del_body["deleted"] is True
            assert del_body["archived_to"]

            archived = Path(del_body["archived_to"])
            assert archived.is_dir()
            assert archived.parent == archive_root
            assert not deck_dir.exists()
            assert _non_archive_dirs(quiz_root) == []
            assert get_quiz_deck(db, deck["id"]) is None

            meta_file = archived / ARCHIVE_META_FILENAME
            assert meta_file.is_file()
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            assert meta["module_type"] == "quiz"
            assert meta["original_id"] == deck["id"]
            assert meta["title"] == "World Capitals"
            assert meta["slug"] == deck["slug"]
            assert (archived / "assets" / "map.svg").read_text(encoding="utf-8") == "<svg/>"

            r_items = await c.get("/api/modules-manager/modules/quiz/items")
            assert r_items.status_code == 200
            items_body = r_items.json()
            assert items_body["active"] == []
            entry = next(a for a in items_body["archived"] if a["archive_name"] == archived.name)
            assert entry["has_meta_file"] is True
            assert entry["original_id"] == deck["id"]

            r_restore = await c.post(
                f"/api/modules-manager/modules/quiz/archives/{archived.name}/restore",
                json={"strategy": "direct"},
            )
            assert r_restore.status_code == 200
            restored = r_restore.json()
            assert restored["ok"] is True
            assert restored["preserved_original_id"] is True
            assert restored["restored_item"]["id"] == deck["id"]
            assert not archived.exists()
            assert deck_dir.is_dir()
            assert not (deck_dir / ARCHIVE_META_FILENAME).exists()
            assert (deck_dir / "deck.json").is_file()
            assert (deck_dir / "assets" / "map.svg").read_text(encoding="utf-8") == "<svg/>"

    asyncio.run(_run())


def test_delete_knowledge_workspace_archives_and_restores() -> None:
    db = _fresh_db("inv_kg_archive_restore")
    data_root = db.get_data_root()
    kg_root = data_root / "workspaces" / "knowledge"
    archive_root = kg_root / "ARCHIVED"

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            r_create = await c.post(
                "/api/knowledge/workspaces",
                json={"title": "Organic Chem", "subject": "AL-Chemistry"},
            )
            assert r_create.status_code == 200
            ws = r_create.json()
            ws_dir = kg_root / ws["slug"]
            assert (ws_dir / "workspace.json").is_file()

            # Create a card in this workspace
            r_card = await c.post(
                "/api/knowledge/cards",
                json={"title": "Benzene", "workspace_id": ws["id"]},
            )
            assert r_card.status_code == 200
            card_id = r_card.json()["card_id"]

            # Delete / archive workspace
            r_del = await c.delete(f"/api/knowledge/workspaces/{ws['id']}")
            assert r_del.status_code == 200
            del_body = r_del.json()
            assert del_body["deleted"] is True
            assert del_body["archived_to"]

            archived = Path(del_body["archived_to"])
            assert archived.is_dir()
            assert archived.parent == archive_root
            assert not ws_dir.exists()
            assert [d.name for d in _non_archive_dirs(kg_root)] == ["default"]

            meta_file = archived / ARCHIVE_META_FILENAME
            assert meta_file.is_file()
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            assert meta["module_type"] == "knowledge"
            assert meta["original_id"] == ws["id"]
            assert meta["title"] == "Organic Chem"
            assert meta["slug"] == ws["slug"]

            state_file = archived / ".heron_archive_state.json"
            assert state_file.is_file()
            state_data = json.loads(state_file.read_text(encoding="utf-8"))
            assert any(card["id"] == card_id for card in state_data["state"].get("cards", []))

            # Items listing shows it
            r_items = await c.get("/api/modules-manager/modules/knowledge/items")
            assert r_items.status_code == 200
            items_body = r_items.json()
            entry = next(a for a in items_body["archived"] if a["archive_name"] == archived.name)
            assert entry["has_meta_file"] is True
            assert entry["original_id"] == ws["id"]

            # Conflict check: create a card with the same name "Benzene" in default workspace
            r_conflict_card = await c.post(
                "/api/knowledge/cards",
                json={"title": "Benzene"},
            )
            assert r_conflict_card.status_code == 200
            conflict_id = r_conflict_card.json()["card_id"]

            # Restore attempt must fail with 409
            r_restore_fail = await c.post(
                f"/api/modules-manager/modules/knowledge/archives/{archived.name}/restore",
                json={"strategy": "direct"},
            )
            assert r_restore_fail.status_code == 409
            # Archive directory MUST be preserved intact
            assert archived.is_dir()
            assert (archived / ARCHIVE_META_FILENAME).is_file()
            assert (archived / ".heron_archive_state.json").is_file()

            # Remove the conflicting card
            r_del_card = await c.delete(f"/api/knowledge/cards/{conflict_id}")
            assert r_del_card.status_code == 200

            # Now restore should succeed
            r_restore = await c.post(
                f"/api/modules-manager/modules/knowledge/archives/{archived.name}/restore",
                json={"strategy": "direct"},
            )
            assert r_restore.status_code == 200
            restored = r_restore.json()
            assert restored["ok"] is True
            assert restored["preserved_original_id"] is True
            assert restored["restored_item"]["id"] == ws["id"]
            assert not archived.exists()
            assert ws_dir.is_dir()
            assert not (ws_dir / ARCHIVE_META_FILENAME).exists()
            assert (ws_dir / "workspace.json").is_file()

            # Verify card was restored
            r_graph = await c.get("/api/knowledge/graph")
            assert r_graph.status_code == 200
            assert any(c["id"] == card_id and c["title"] == "Benzene" for c in r_graph.json()["cards"])

    asyncio.run(_run())


def test_all_workspace_modules_use_unified_workspaces_layout() -> None:
    db = _fresh_db("inv_unified_layout")
    data_root = db.get_data_root()
    modules = list_workspace_modules()
    assert {"textbook", "syllabus", "quiz", "knowledge"} <= {m.id for m in modules}

    assert not (data_root / "syllabi").exists()
    assert (data_root / "assets" / "quiz").is_dir()
    for manifest in modules:
        expected_root = data_root / "workspaces" / manifest.id
        expected_archive_root = expected_root / "ARCHIVED"
        assert expected_root.is_dir()
        assert manifest.get_archive_root(db) == expected_archive_root

    ws_dir = data_root / "workspaces" / "textbook" / "layout-book"
    ws = db.create_workspace(
        "textbook", "layout-book", "Layout Book", "Math", ws_dir, ws_dir / "output"
    )
    syl = store.create_syllabus(db, "Layout Syllabus", "Math")
    deck = create_quiz_deck(db, title="Layout Deck", slug="layout-deck", create_dir=False)
    video_dir = data_root / "workspaces" / "video_notes" / "phantom-video"
    video = db.create_workspace(
        "video_notes", "phantom-video", "Phantom Video", "", video_dir, video_dir / "output"
    )
    with db.connect() as conn:
        conn.execute(
            """
            INSERT INTO kg_workspaces (id, slug, title, subject, folder_id, sort_order, is_default, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            ("kg-ws-layout", "layout-kg", "Layout KG", "Math", "", 0, 0, "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z"),
        )

    seeded_ids = {
        "textbook": ws["id"],
        "video_notes": video["id"],
        "syllabus": syl["id"],
        "quiz": deck["id"],
        "knowledge": "kg-ws-layout",
    }
    for manifest in modules:
        item_id = seeded_ids[manifest.id]
        created_dir = resolve_module_workspace_dir(db, manifest.id, item_id, create=True)
        assert created_dir is not None
        assert created_dir.parent == data_root / "workspaces" / manifest.id
    assert (data_root / "workspaces" / "quiz" / "layout-deck" / "deck.json").is_file()
    assert (data_root / "workspaces" / "knowledge" / "layout-kg" / "workspace.json").is_file()


def test_migrate_legacy_syllabi_dir_is_safe_and_idempotent() -> None:
    db = _fresh_db("inv_migrate_legacy_syllabi")
    data_root = db.get_data_root()
    legacy_root = data_root / "syllabi"
    new_root = data_root / "workspaces" / "syllabus"
    new_archive_root = new_root / "ARCHIVED"

    # Seed legacy active syllabus + colliding active dir + archived dir with collision
    legacy_active = legacy_root / "Edexcel 9MA0"
    legacy_active.mkdir(parents=True, exist_ok=True)
    legacy_pdf = legacy_active / "spec.pdf"
    legacy_pdf.write_bytes(b"%PDF-1.4")
    (legacy_active / "raw.md").write_text("legacy raw", encoding="utf-8")

    # Colliding active dir already in workspaces/syllabus
    legacy_dup = legacy_root / "Shared Name"
    legacy_dup.mkdir(parents=True, exist_ok=True)
    (legacy_dup / "origin.txt").write_text("from legacy", encoding="utf-8")
    existing_dup = new_root / "Shared Name"
    existing_dup.mkdir(parents=True, exist_ok=True)
    (existing_dup / "origin.txt").write_text("already new", encoding="utf-8")

    # Legacy ARCHIVED with both unique and colliding entries
    legacy_arch_unique = legacy_root / "ARCHIVED" / "Old Unique_20250101-000000"
    legacy_arch_unique.mkdir(parents=True, exist_ok=True)
    (legacy_arch_unique / "note.txt").write_text("unique archive", encoding="utf-8")

    legacy_arch_dup = legacy_root / "ARCHIVED" / "Old Dup_20250102-000000"
    legacy_arch_dup.mkdir(parents=True, exist_ok=True)
    (legacy_arch_dup / "note.txt").write_text("legacy archive", encoding="utf-8")
    existing_arch_dup = new_archive_root / "Old Dup_20250102-000000"
    existing_arch_dup.mkdir(parents=True, exist_ok=True)
    (existing_arch_dup / "note.txt").write_text("new archive", encoding="utf-8")

    # DB rows: one pointing into legacy syllabi (mixed slashes), one pointing into syllabi_backup (untouched)
    syl = store.create_syllabus(
        db,
        "Edexcel 9MA0",
        "AL-Mathematics",
        source_file=str(legacy_pdf).replace("\\", "/"),
    )
    syl_dup = store.create_syllabus(
        db,
        "Shared Name Legacy",
        "AL-Mathematics",
        source_file=str(legacy_dup / "origin.txt"),
    )
    unrelated_src = str(data_root / "syllabi_backup" / "keep.pdf")
    syl_keep = store.create_syllabus(db, "Unrelated", "Physics", source_file=unrelated_src)

    # Bound textbook workspace state.json pointing into legacy syllabi
    ws_dir = data_root / "workspaces" / "textbook" / "bound-book"
    ws_dir.mkdir(parents=True, exist_ok=True)
    state_path = ws_dir / "state.json"
    state_path.write_text(
        json.dumps(
            {
                "workspace_id": "ws-bound",
                "syllabus": {
                    "status": "done",
                    "syllabus_id": syl["id"],
                    "source_file": str(legacy_pdf),
                },
            }
        ),
        encoding="utf-8",
    )
    db.create_workspace(
        "textbook", "bound-book", "Bound Book", "AL-Mathematics", ws_dir, ws_dir / "output"
    )

    stats = migrate_legacy_syllabi_dir(db)
    assert stats == {
        "moved_items": 2,
        "moved_archives": 2,
        "rewritten_syllabi": 2,
        "rewritten_states": 1,
        "removed_legacy_root": 1,
    }
    assert not legacy_root.exists()

    # Active syllabus moved cleanly
    migrated_dir = new_root / "Edexcel 9MA0"
    assert (migrated_dir / "raw.md").read_text(encoding="utf-8") == "legacy raw"
    assert (migrated_dir / "spec.pdf").read_bytes() == b"%PDF-1.4"

    # Colliding active dir preserved both copies without clobbering
    assert (existing_dup / "origin.txt").read_text(encoding="utf-8") == "already new"
    assert (new_root / "Shared Name-2" / "origin.txt").read_text(encoding="utf-8") == "from legacy"

    # Archives merged without overwriting
    assert (new_archive_root / "Old Unique_20250101-000000" / "note.txt").read_text(
        encoding="utf-8"
    ) == "unique archive"
    assert (existing_arch_dup / "note.txt").read_text(encoding="utf-8") == "new archive"
    assert (new_archive_root / "Old Dup_20250102-000000-2" / "note.txt").read_text(
        encoding="utf-8"
    ) == "legacy archive"

    # DB source_file paths rewritten accurately (and unrelated prefix untouched)
    assert store.get_syllabus(db, syl["id"])["source_file"] == str(migrated_dir / "spec.pdf")
    assert store.get_syllabus(db, syl_dup["id"])["source_file"] == str(
        new_root / "Shared Name-2" / "origin.txt"
    )
    assert store.get_syllabus(db, syl_keep["id"])["source_file"] == unrelated_src

    # Bound textbook state.json rewritten accurately
    state_after = json.loads(state_path.read_text(encoding="utf-8"))
    assert state_after["syllabus"]["source_file"] == str(migrated_dir / "spec.pdf")

    # Second run is 100% idempotent
    stats_again = migrate_legacy_syllabi_dir(db)
    assert stats_again == {
        "moved_items": 0,
        "moved_archives": 0,
        "rewritten_syllabi": 0,
        "rewritten_states": 0,
        "removed_legacy_root": 0,
    }


def test_create_app_auto_migrates_legacy_syllabi() -> None:
    db = _fresh_db("inv_startup_auto_migrate")
    data_root = db.get_data_root()
    legacy_root = data_root / "syllabi"
    legacy_syl = legacy_root / "Startup Syl"
    legacy_syl.mkdir(parents=True, exist_ok=True)
    legacy_pdf = legacy_syl / "syllabus.pdf"
    legacy_pdf.write_bytes(b"%PDF")
    syl = store.create_syllabus(db, "Startup Syl", "Physics", source_file=str(legacy_pdf))

    create_app()

    assert not legacy_root.exists()
    expected = data_root / "workspaces" / "syllabus" / "Startup Syl" / "syllabus.pdf"
    assert expected.is_file()
    assert store.get_syllabus(db, syl["id"])["source_file"] == str(expected)


def test_migrate_data_root_unifies_legacy_syllabi(monkeypatch: pytest.MonkeyPatch) -> None:
    from backend.core.storage_migrator import migrate_data_root

    db = _fresh_db("inv_storage_migrator_legacy_syl")
    old_root = db.get_data_root()
    pointer_dir = old_root.parent / "pointer"
    pointer_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HERON_POINTER_DIR", str(pointer_dir))

    legacy_syl_dir = old_root / "syllabi" / "Legacy Move"
    legacy_syl_dir.mkdir(parents=True, exist_ok=True)
    legacy_pdf = legacy_syl_dir / "spec.pdf"
    legacy_pdf.write_bytes(b"%PDF-move")
    legacy_arch = old_root / "syllabi" / "ARCHIVED" / "Old Move_20250101-000000"
    legacy_arch.mkdir(parents=True, exist_ok=True)
    (legacy_arch / "marker.txt").write_text("archived move", encoding="utf-8")
    syl = store.create_syllabus(db, "Legacy Move", "Chemistry", source_file=str(legacy_pdf))

    target_root = old_root.parent / "heron_data_new"
    migrate_data_root(db, target_root)

    target_resolved = target_root.resolve()
    assert not (target_resolved / "syllabi").exists()
    expected_pdf = target_resolved / "workspaces" / "syllabus" / "Legacy Move" / "spec.pdf"
    expected_arch = (
        target_resolved
        / "workspaces"
        / "syllabus"
        / "ARCHIVED"
        / "Old Move_20250101-000000"
        / "marker.txt"
    )
    assert expected_pdf.is_file()
    assert expected_arch.read_text(encoding="utf-8") == "archived move"
    assert store.get_syllabus(db, syl["id"])["source_file"] == str(expected_pdf)
