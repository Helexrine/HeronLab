"""Tests for ADR-005 module registry, archive metadata/restore, and module manager API."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.core import archive as archive_mod
from backend.core.archive import (
    ARCHIVE_META_FILENAME,
    list_archives,
    move_to_archive,
    read_archive_metadata,
    safe_resolve_archive_dir,
)
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.module_registry import (
    get_module,
    list_modules,
    list_public_modules,
    list_workspace_modules,
    resolve_module_workspace_dir,
)
from backend.core.agent_tools import resolve_workspace_root
from backend.modules.textbook import state as textbook_state
from backend.modules.syllabus.library import (
    find_syllabus_dir,
    save_library_syllabus,
    syllabus_dir,
)
from backend.main import create_app
from backend.modules.syllabus import store
from backend.modules.textbook.store import replace_chapter_kps

_TEST_TMP = Path(__file__).resolve().parent / ".test_tmp"


def _fresh_db(name: str) -> HeronDB:
    tmp = _TEST_TMP / name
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


def _run(coro):
    return asyncio.run(coro)


def test_registry_metadata_health_modules_and_items() -> None:
    db = _fresh_db("mm_registry")
    # Registry order and metadata
    assert [m.id for m in list_modules()] == [
        "textbook",
        "video_notes",
        "syllabus",
        "quiz",
        "past_papers",
        "review",
        "knowledge",
        "sessions",
        "modules",
    ]
    assert [m.id for m in list_workspace_modules()] == [
        "textbook", "video_notes", "syllabus", "quiz", "knowledge"
    ]
    tb = get_module("textbook")
    assert tb is not None
    assert tb.name == "Textbook Deconstruction"
    assert tb.role == "source"
    assert tb.api_prefix == "/api/modules/textbook"
    assert tb.supports_workspaces and tb.supports_agent_dock and tb.supports_directory_sidebar
    assert tb.has_module_settings and tb.togglable
    syl = get_module("syllabus")
    assert syl is not None and syl.role == "target" and syl.name == "Syllabus Library"
    assert syl.api_prefix == "/api/modules/syllabus"
    kg = get_module("knowledge")
    assert kg is not None and kg.role == "target" and kg.togglable
    assert kg.api_prefix == "/api/knowledge" and kg.supports_workspaces
    for fid in ("sessions", "modules"):
        m = get_module(fid)
        assert m is not None
        assert m.role == "framework"
        assert not m.supports_workspaces and not m.togglable
        assert not m.has_module_settings
    public = list_public_modules()
    assert set(public[0]) == {
        "id",
        "name",
        "description",
        "role",
        "api_prefix",
        "status",
        "uses",
        "materials",
        "mapping_target",
        "supports_workspaces",
        "supports_agent_dock",
        "supports_directory_sidebar",
        "has_module_settings",
        "togglable",
        "has_mcp",
        "has_ai_tools",
        "supported_engines",
    }
    by_id = {m["id"]: m for m in public}
    assert by_id["quiz"]["has_mcp"] is True and by_id["quiz"]["has_ai_tools"] is True
    assert by_id["past_papers"]["has_mcp"] is True and by_id["past_papers"]["has_ai_tools"] is True
    assert by_id["textbook"]["has_mcp"] is False and by_id["textbook"]["has_ai_tools"] is True
    assert by_id["modules"]["has_mcp"] is False and by_id["modules"]["has_ai_tools"] is False
    assert by_id["knowledge"]["supports_agent_dock"] is True
    assert by_id["knowledge"]["supported_engines"] is None

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            health = await c.get("/api/health")
            assert health.status_code == 200
            body = health.json()
            assert body["ok"] is True
            assert [m["id"] for m in body["modules"]] == [
                "textbook",
                "video_notes",
                "syllabus",
                "quiz",
                "past_papers",
                "review",
                "knowledge",
                "sessions",
                "modules",
            ]

            r_mods = await c.get("/api/modules-manager/modules")
            assert r_mods.status_code == 200
            mods = r_mods.json()
            assert [m["id"] for m in mods] == [
                "textbook",
                "video_notes",
                "syllabus",
                "quiz",
                "past_papers",
                "review",
                "knowledge",
                "sessions",
                "modules",
            ]
            by_id = {m["id"]: m for m in mods}
            assert by_id["textbook"]["active_count"] == 0
            assert by_id["textbook"]["archived_count"] == 0
            assert by_id["sessions"]["active_count"] == 0
            assert "active_count" in by_id["modules"]

            ws = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Intro Book", "subject": "Math"},
                )
            ).json()
            db.create_chat_session("textbook", ws["id"], "Chat 1")
            syl_row = store.create_syllabus(db, "Pure Syllabus", "Math", status="done")
            save_library_syllabus(syl_row["id"], "Pure Syllabus", "Math", [], "", "done", db)

            tb_items = (await c.get("/api/modules-manager/modules/textbook/items")).json()
            assert tb_items["module_id"] == "textbook"
            assert len(tb_items["active"]) == 1
            active = tb_items["active"][0]
            assert set(active) == {
                "id",
                "title",
                "slug",
                "subject",
                "status",
                "updated_at",
                "session_count",
            }
            assert active["id"] == ws["id"]
            assert active["title"] == "Intro Book"
            assert active["slug"] == "intro-book"
            assert active["session_count"] == 1
            assert tb_items["archived"] == []

            syl_items = (await c.get("/api/modules-manager/modules/syllabus/items")).json()
            assert len(syl_items["active"]) == 1
            assert syl_items["active"][0]["id"] == syl_row["id"]
            assert syl_items["active"][0]["slug"] == ""
            assert (await c.get("/api/modules-manager/modules/unknown/items")).status_code == 404
            assert (await c.get("/api/modules-manager/modules/sessions/items")).status_code == 400

            mods2 = (await c.get("/api/modules-manager/modules")).json()
            by_id2 = {m["id"]: m for m in mods2}
            assert by_id2["textbook"]["active_count"] == 1
            assert by_id2["syllabus"]["active_count"] == 1

    asyncio.run(_run_api())


def test_read_only_agent_tree_never_creates_syllabus_dirs_and_finds_agents_md() -> None:
    db = _fresh_db("mm_readonly_tree")
    data_root = db.get_data_root()
    syl_missing = store.create_syllabus(db, "No Folder Yet", "Math")
    syl_named = store.create_syllabus(db, "Named Folder", "Math")
    named_dir = data_root / "workspaces" / "syllabus" / "Named Folder"
    named_dir.mkdir(parents=True, exist_ok=True)
    (named_dir / "Agents.md").write_text("rule named", encoding="utf-8")
    (named_dir / "syllabus.json").write_text(
        json.dumps({"syllabus_id": syl_named["id"], "title": "Named Folder", "points": []}),
        encoding="utf-8",
    )

    # Read-only resolver must not create anything
    assert resolve_module_workspace_dir(db, "syllabus", syl_missing["id"], create=False) is None
    assert not (data_root / "workspaces" / "syllabus" / "No Folder Yet").exists()
    found = resolve_module_workspace_dir(db, "syllabus", syl_named["id"], create=False)
    assert found == named_dir

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            tree = (await c.get("/api/agent/tree?include_archived=false")).json()
            syl_mod = next(m for m in tree if m["module_type"] == "syllabus")
            entries = {w["id"]: w for w in syl_mod["ungrouped_workspaces"]}
            assert entries[syl_missing["id"]]["has_agents_md"] is False
            assert entries[syl_named["id"]]["has_agents_md"] is True
            assert not (data_root / "workspaces" / "syllabus" / "No Folder Yet").exists()
            # Only the manually created named folder exists
            children = [p.name for p in (data_root / "workspaces" / "syllabus").iterdir() if p.is_dir()]
            assert children == ["Named Folder"]

            # Agents.md API does create dirs when explicitly writing
            r_put = await c.put(
                "/api/agent/agents-md",
                json={
                    "module_type": "syllabus",
                    "workspace_id": syl_missing["id"],
                    "content": "syllabus rule",
                },
            )
            assert r_put.status_code == 200
            # Pitfall #8: create=True resolves via syllabus_dir (title-named), not legacy id
            assert Path(r_put.json()["path"]).parent.name == "No Folder Yet"
            assert (data_root / "workspaces" / "syllabus" / "No Folder Yet" / "Agents.md").is_file()
            assert resolve_workspace_root(db, "syllabus", syl_missing["id"]) == (
                data_root / "workspaces" / "syllabus" / "No Folder Yet"
            )

    asyncio.run(_run_api())


def test_delete_workspace_and_syllabus_write_archive_metadata() -> None:
    db = _fresh_db("mm_delete_meta")
    data_root = db.get_data_root()

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            ws = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Meta Book", "subject": "Physics"},
                )
            ).json()
            r_del = await c.delete(f"/api/modules/textbook/workspaces/{ws['id']}")
            assert r_del.status_code == 200
            archived = Path(r_del.json()["archived_to"])
            meta_file = archived / ARCHIVE_META_FILENAME
            assert meta_file.is_file()
            payload = json.loads(meta_file.read_text(encoding="utf-8"))
            assert payload["module_type"] == "textbook"
            assert payload["original_id"] == ws["id"]
            assert payload["title"] == "Meta Book"
            assert payload["slug"] == "meta-book"
            assert payload["subject"] == "Physics"
            assert payload["archived_at"]
            assert payload["status"] == "created"
            assert payload["meta"] == {}
            info = read_archive_metadata(archived, "textbook")
            assert info["has_meta_file"] is True
            assert info["original_id"] == ws["id"]

            syl_row = store.create_syllabus(db, "Meta Syllabus", "Physics")
            save_library_syllabus(
                syl_row["id"],
                "Meta Syllabus",
                "Physics",
                [{"code": "1", "title": "Kinematics"}],
                "source.pdf",
                "done",
                db,
            )
            sdir = syllabus_dir(syl_row["id"], db)
            r_syl = await c.delete(f"/api/modules/syllabus/{syl_row['id']}")
            assert r_syl.status_code == 200
            archived_syl = Path(r_syl.json()["archived_to"])
            syl_meta = json.loads(
                (archived_syl / ARCHIVE_META_FILENAME).read_text(encoding="utf-8")
            )
            assert syl_meta["module_type"] == "syllabus"
            assert syl_meta["original_id"] == syl_row["id"]
            assert syl_meta["title"] == "Meta Syllabus"
            assert syl_meta["subject"] == "Physics"
            assert syl_meta["source_file"] == "source.pdf"
            assert syl_meta["status"] == "done"
            assert syl_meta["point_count"] == 1
            assert not sdir.exists()

    asyncio.run(_run_api())
    # Direct calls backward compatible when metadata is None
    src = data_root / "legacy-src"
    src.mkdir(parents=True, exist_ok=True)
    (src / "a.txt").write_text("legacy", encoding="utf-8")
    moved = move_to_archive(src, data_root / "legacy_archives")
    assert moved is not None and (moved / "a.txt").is_file()
    assert not (moved / ARCHIVE_META_FILENAME).exists()


def test_legacy_archive_metadata_fallback_and_listing() -> None:
    db = _fresh_db("mm_legacy_meta")
    data_root = db.get_data_root()
    root = data_root / "workspaces" / "textbook" / "ARCHIVED"
    root.mkdir(parents=True, exist_ok=True)

    # Legacy textbook archive with state.json
    with_state = root / "legacy-book_20250102-030405"
    with_state.mkdir()
    (with_state / "state.json").write_text(
        json.dumps(
            {
                "workspace_id": "ws-legacy",
                "title": "Legacy Book",
                "slug": "legacy-book",
                "subject": "Math",
                "meta": {"syllabus_id": "syl-1"},
            }
        ),
        encoding="utf-8",
    )
    info = read_archive_metadata(with_state, "textbook")
    assert info["has_meta_file"] is False
    assert info["original_id"] == "ws-legacy"
    assert info["title"] == "Legacy Book"
    assert info["slug"] == "legacy-book"
    assert info["subject"] == "Math"
    assert info["archived_at"] == "2025-01-02T03:04:05"
    assert info["extra"]["meta"] == {"syllabus_id": "syl-1"}

    # Legacy textbook archive without state.json -> inferred from dir name
    bare = root / "Bare Book_20250103-040506-2"
    bare.mkdir()
    info_bare = read_archive_metadata(bare, "textbook")
    assert info_bare["has_meta_file"] is False
    assert info_bare["slug"] == "Bare Book"
    assert info_bare["title"] == "Bare Book"
    assert info_bare["original_id"] == ""
    assert info_bare["archived_at"] == "2025-01-03T04:05:06"

    # Legacy syllabus archive with syllabus.json
    syl_root = data_root / "workspaces" / "syllabus" / "ARCHIVED"
    syl_root.mkdir(parents=True, exist_ok=True)
    old_syl = syl_root / "Old Syl_20250202-030405"
    old_syl.mkdir()
    (old_syl / "syllabus.json").write_text(
        json.dumps(
            {
                "syllabus_id": "syl-legacy",
                "title": "Old Syl",
                "subject": "Physics",
                "source_file": "old.pdf",
                "status": "done",
                "points": [],
            }
        ),
        encoding="utf-8",
    )
    info_syl = read_archive_metadata(old_syl, "syllabus")
    assert info_syl["has_meta_file"] is False
    assert info_syl["original_id"] == "syl-legacy"
    assert info_syl["title"] == "Old Syl"
    assert info_syl["subject"] == "Physics"
    assert info_syl["extra"]["source_file"] == "old.pdf"
    assert info_syl["extra"]["status"] == "done"

    bare_syl = syl_root / "Bare Syllabus_20250203-040506"
    bare_syl.mkdir()
    info_bare_syl = read_archive_metadata(bare_syl, "syllabus")
    assert info_bare_syl["title"] == "Bare Syllabus"
    assert info_bare_syl["original_id"] == ""

    listed = list_archives(root, "textbook")
    assert [i["archive_name"] for i in listed] == [
        "Bare Book_20250103-040506-2",
        "legacy-book_20250102-030405",
    ]
    assert list_archives(data_root / "does-not-exist", "textbook") == []

    # Invalid meta file falls back cleanly
    bad_meta = root / "bad-meta_20250104-050607"
    bad_meta.mkdir()
    (bad_meta / ARCHIVE_META_FILENAME).write_text("not json", encoding="utf-8")
    info_bad = read_archive_metadata(bad_meta, "textbook")
    assert info_bad["has_meta_file"] is False
    assert info_bad["title"] == "bad-meta"

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            items = (await c.get("/api/modules-manager/modules/textbook/items")).json()
            archived_names = [a["archive_name"] for a in items["archived"]]
            assert "legacy-book_20250102-030405" in archived_names
            legacy_item = next(
                a for a in items["archived"] if a["archive_name"] == "legacy-book_20250102-030405"
            )
            assert legacy_item["has_meta_file"] is False
            assert legacy_item["original_id"] == "ws-legacy"
            assert legacy_item["session_count"] == 0
            assert all(set(a) == {
                "archive_name",
                "module_type",
                "original_id",
                "title",
                "slug",
                "subject",
                "archived_at",
                "has_meta_file",
                "session_count",
            } for a in items["archived"])

    asyncio.run(_run_api())


def test_direct_restore_preserves_id_reconnects_sessions_and_updates_state() -> None:
    db = _fresh_db("mm_direct_restore")
    data_root = db.get_data_root()

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            ws = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Reconnect Book", "subject": "Math"},
                )
            ).json()
            ws_dir = Path(ws["workspace_path"])
            (ws_dir / "raw" / "keep.md").write_text("keep", encoding="utf-8")
            session = db.create_chat_session("textbook", ws["id"], "History Chat")
            db.add_chat_message(session["id"], "user", "hello")
            db.add_chat_message(session["id"], "assistant", "hi")

            r_del = await c.delete(f"/api/modules/textbook/workspaces/{ws['id']}")
            archive_name = Path(r_del.json()["archived_to"]).name
            archived_dir = data_root / "workspaces" / "textbook" / "ARCHIVED" / archive_name

            preview = (
                await c.get(
                    f"/api/modules-manager/modules/textbook/archives/{archive_name}/sessions"
                )
            ).json()
            assert preview["original_id"] == ws["id"]
            assert len(preview["sessions"]) == 1
            assert preview["sessions"][0]["message_count"] == 2
            assert preview["sessions"][0]["title"] == "History Chat"

            check = (
                await c.post(
                    f"/api/modules-manager/modules/textbook/archives/{archive_name}/check-restore"
                )
            ).json()
            assert check["can_restore_directly"] is True
            assert check["has_conflict"] is False
            assert check["conflict_reason"] is None
            assert check["conflicting_active_item"] is None
            assert check["will_preserve_id"] is True
            assert check["linked_session_count"] == 1
            assert check["suggested_title"] == "Reconnect Book (Restored)"
            assert check["suggested_slug"] == "reconnect-book-restored"

            restored = (
                await c.post(
                    f"/api/modules-manager/modules/textbook/archives/{archive_name}/restore",
                    json={"strategy": "direct"},
                )
            ).json()
            assert restored["ok"] is True
            assert restored["module_id"] == "textbook"
            assert restored["preserved_original_id"] is True
            assert restored["displaced_archive_name"] is None
            assert restored["restored_item"] == {
                "id": ws["id"],
                "title": "Reconnect Book",
                "slug": "reconnect-book",
                "subject": "Math",
                "status": "created",
            }
            assert not archived_dir.exists()
            assert not (ws_dir / ARCHIVE_META_FILENAME).exists()
            assert (ws_dir / "raw" / "keep.md").read_text(encoding="utf-8") == "keep"
            state = json.loads((ws_dir / "state.json").read_text(encoding="utf-8"))
            assert state["workspace_id"] == ws["id"]
            assert state["title"] == "Reconnect Book"
            assert state["slug"] == "reconnect-book"
            assert state["workspace_path"] == str(ws_dir)
            assert state["output_path"] == str(ws_dir / "output")
            row = db.get_workspace(ws["id"])
            assert row is not None and row["slug"] == "reconnect-book"
            # Historical sessions automatically reconnect to the preserved id
            assert len(db.list_chat_sessions("textbook", ws["id"], include_archived=True)) == 1
            tree = (await c.get("/api/agent/tree?include_archived=true")).json()
            tb_mod = next(m for m in tree if m["module_type"] == "textbook")
            entry = tb_mod["ungrouped_workspaces"][0]
            assert entry["id"] == ws["id"]
            assert len(entry["sessions"]) == 1

            # Syllabus direct restore
            syl_row = store.create_syllabus(db, "Restore Syllabus", "Math")
            save_library_syllabus(
                syl_row["id"],
                "Restore Syllabus",
                "Math",
                [{"code": "1", "title": "A"}, {"code": "2", "title": "B"}],
                "syl.pdf",
                "done",
                db,
            )
            sdir = syllabus_dir(syl_row["id"], db)
            (sdir / "raw.md").write_text("raw content", encoding="utf-8")
            syl_session = db.create_chat_session("syllabus", syl_row["id"], "Syl Chat")
            db.add_chat_message(syl_session["id"], "user", "syllabus question")
            r_del_syl = await c.delete(f"/api/modules/syllabus/{syl_row['id']}")
            arch_syl_name = Path(r_del_syl.json()["archived_to"]).name
            assert not sdir.exists()

            check_syl = (
                await c.post(
                    f"/api/modules-manager/modules/syllabus/archives/{arch_syl_name}/check-restore"
                )
            ).json()
            assert check_syl["has_conflict"] is False
            assert check_syl["linked_session_count"] == 1
            assert check_syl["suggested_slug"] == ""
            restored_syl = (
                await c.post(
                    f"/api/modules-manager/modules/syllabus/archives/{arch_syl_name}/restore",
                    json={"strategy": "direct"},
                )
            ).json()
            assert restored_syl["ok"] is True
            assert restored_syl["preserved_original_id"] is True
            assert restored_syl["restored_item"]["id"] == syl_row["id"]
            assert restored_syl["restored_item"]["title"] == "Restore Syllabus"
            assert restored_syl["restored_item"]["slug"] == ""
            assert restored_syl["restored_item"]["status"] == "done"
            row_syl = store.get_syllabus(db, syl_row["id"])
            assert row_syl is not None and row_syl["point_count"] == 2
            target = data_root / "workspaces" / "syllabus" / "Restore Syllabus"
            assert target.is_dir()
            assert (target / "raw.md").read_text(encoding="utf-8") == "raw content"
            assert not (target / ARCHIVE_META_FILENAME).exists()
            meta = json.loads((target / "syllabus.json").read_text(encoding="utf-8"))
            assert meta["syllabus_id"] == syl_row["id"]
            assert meta["title"] == "Restore Syllabus"
            assert meta["subject"] == "Math"
            assert find_syllabus_dir(syl_row["id"], db) == target
            assert len(db.list_chat_sessions("syllabus", syl_row["id"], include_archived=True)) == 1

    asyncio.run(_run_api())


def test_conflict_check_and_restore_strategies() -> None:
    db = _fresh_db("mm_conflict_strategies")
    data_root = db.get_data_root()

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            # --- Conflict: slug/title exists -> direct 409, rename succeeds ---
            ws_a = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Alpha", "subject": "Math"},
                )
            ).json()
            arch_dir_a = Path(
                (
                    await c.delete(f"/api/modules/textbook/workspaces/{ws_a['id']}")
                ).json()["archived_to"]
            )
            arch_a = arch_dir_a.name
            sess_a = db.create_chat_session("textbook", ws_a["id"], "Alpha old chat")
            db.add_chat_message(sess_a["id"], "user", "old")

            active_a = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Alpha", "subject": "Math"},
                )
            ).json()
            check = (
                await c.post(
                    f"/api/modules-manager/modules/textbook/archives/{arch_a}/check-restore"
                )
            ).json()
            assert check["has_conflict"] is True
            assert check["can_restore_directly"] is False
            assert check["conflict_reason"] == "slug_exists"
            assert check["conflicting_active_item"] == {
                "id": active_a["id"],
                "title": "Alpha",
                "slug": "alpha",
            }
            assert check["will_preserve_id"] is True
            assert check["linked_session_count"] == 1

            r_direct = await c.post(
                f"/api/modules-manager/modules/textbook/archives/{arch_a}/restore",
                json={"strategy": "direct"},
            )
            assert r_direct.status_code == 409

            r_rename_bad = await c.post(
                f"/api/modules-manager/modules/textbook/archives/{arch_a}/restore",
                json={"strategy": "rename", "new_title": "   "},
            )
            assert r_rename_bad.status_code == 400

            r_rename = await c.post(
                f"/api/modules-manager/modules/textbook/archives/{arch_a}/restore",
                json={"strategy": "rename", "new_title": "Alpha Renamed", "new_slug": "alpha-renamed"},
            )
            assert r_rename.status_code == 200
            renamed = r_rename.json()
            assert renamed["ok"] is True
            assert renamed["preserved_original_id"] is True
            assert renamed["restored_item"]["id"] == ws_a["id"]
            assert renamed["restored_item"]["title"] == "Alpha Renamed"
            assert renamed["restored_item"]["slug"] == "alpha-renamed"
            assert not arch_dir_a.exists()
            assert (data_root / "workspaces" / "textbook" / "alpha-renamed" / "state.json").is_file()
            assert db.get_workspace(active_a["id"]) is not None
            assert len(db.list_chat_sessions("textbook", ws_a["id"], include_archived=True)) == 1

            # rename still conflicts -> 409
            ws_c = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Gamma", "subject": "Math"},
                )
            ).json()
            arch_g = Path(
                (
                    await c.delete(f"/api/modules/textbook/workspaces/{ws_c['id']}")
                ).json()["archived_to"]
            ).name
            active_g = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Gamma", "subject": "Math"},
                )
            ).json()
            r_rename_conflict = await c.post(
                f"/api/modules-manager/modules/textbook/archives/{arch_g}/restore",
                json={"strategy": "rename", "new_title": "Gamma"},
            )
            assert r_rename_conflict.status_code == 409
            assert db.get_workspace(active_g["id"]) is not None

            # --- auto_suffix: preserves original_id when free ---
            check_g = (
                await c.post(
                    f"/api/modules-manager/modules/textbook/archives/{arch_g}/check-restore"
                )
            ).json()
            assert check_g["suggested_title"] == "Gamma (Restored)"
            assert check_g["suggested_slug"] == "gamma-restored"
            r_auto = await c.post(
                f"/api/modules-manager/modules/textbook/archives/{arch_g}/restore",
                json={"strategy": "auto_suffix"},
            )
            assert r_auto.status_code == 200
            auto = r_auto.json()
            assert auto["preserved_original_id"] is True
            assert auto["restored_item"]["id"] == ws_c["id"]
            assert auto["restored_item"]["title"] == "Gamma (Restored)"
            assert auto["restored_item"]["slug"] == "gamma-restored"

            # --- auto_suffix allocates new id when original_id is active ---
            ws_d = db.create_workspace(
                "textbook",
                "delta",
                "Delta",
                "Math",
                data_root / "workspaces" / "textbook" / "delta",
                data_root / "workspaces" / "textbook" / "delta" / "output",
            )
            d_dir = Path(ws_d["workspace_path"])
            d_dir.mkdir(parents=True, exist_ok=True)
            (d_dir / "state.json").write_text(
                json.dumps(
                    {
                        "workspace_id": ws_d["id"],
                        "slug": "delta",
                        "title": "Delta",
                        "subject": "Math",
                    }
                ),
                encoding="utf-8",
            )
            arch_d = Path(
                (
                    await c.delete(f"/api/modules/textbook/workspaces/{ws_d['id']}")
                ).json()["archived_to"]
            ).name
            # Re-create an active row that reuses the archived original_id
            db.create_workspace(
                "textbook",
                "delta-active",
                "Delta Active",
                "Math",
                data_root / "workspaces" / "textbook" / "delta-active",
                data_root / "workspaces" / "textbook" / "delta-active" / "output",
                workspace_id=ws_d["id"],
            )
            check_d = (
                await c.post(
                    f"/api/modules-manager/modules/textbook/archives/{arch_d}/check-restore"
                )
            ).json()
            assert check_d["conflict_reason"] == "id_exists"
            assert check_d["conflicting_active_item"]["id"] == ws_d["id"]
            assert check_d["will_preserve_id"] is False
            r_auto_d = await c.post(
                f"/api/modules-manager/modules/textbook/archives/{arch_d}/restore",
                json={"strategy": "auto_suffix"},
            )
            assert r_auto_d.status_code == 200
            auto_d = r_auto_d.json()
            assert auto_d["preserved_original_id"] is False
            assert auto_d["restored_item"]["id"] != ws_d["id"]
            assert auto_d["restored_item"]["title"] == "Delta (Restored)"
            assert db.get_workspace(ws_d["id"])["slug"] == "delta-active"

            # --- archive_and_overwrite: displaced active item archived, sessions intact ---
            ws_o = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Omega", "subject": "Math"},
                )
            ).json()
            old_o_dir = Path(ws_o["workspace_path"])
            (old_o_dir / "marker.txt").write_text("old omega", encoding="utf-8")
            sess_o = db.create_chat_session("textbook", ws_o["id"], "Omega old")
            db.add_chat_message(sess_o["id"], "user", "omega history")
            arch_o = Path(
                (
                    await c.delete(f"/api/modules/textbook/workspaces/{ws_o['id']}")
                ).json()["archived_to"]
            ).name
            new_o = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Omega", "subject": "Math"},
                )
            ).json()
            new_o_dir = Path(new_o["workspace_path"])
            (new_o_dir / "marker.txt").write_text("new omega", encoding="utf-8")
            sess_new_o = db.create_chat_session("textbook", new_o["id"], "Omega new")
            db.add_chat_message(sess_new_o["id"], "user", "new omega history")

            check_o = (
                await c.post(
                    f"/api/modules-manager/modules/textbook/archives/{arch_o}/check-restore"
                )
            ).json()
            assert check_o["conflict_reason"] == "slug_exists"
            assert check_o["will_preserve_id"] is True

            r_over = await c.post(
                f"/api/modules-manager/modules/textbook/archives/{arch_o}/restore",
                json={"strategy": "archive_and_overwrite"},
            )
            assert r_over.status_code == 200
            over = r_over.json()
            assert over["ok"] is True
            assert over["preserved_original_id"] is True
            assert over["restored_item"]["id"] == ws_o["id"]
            assert over["restored_item"]["slug"] == "omega"
            displaced_name = over["displaced_archive_name"]
            assert displaced_name
            displaced_dir = data_root / "workspaces" / "textbook" / "ARCHIVED" / displaced_name
            assert displaced_dir.is_dir()
            assert (displaced_dir / "marker.txt").read_text(encoding="utf-8") == "new omega"
            displaced_meta = read_archive_metadata(displaced_dir, "textbook")
            assert displaced_meta["has_meta_file"] is True
            assert displaced_meta["original_id"] == new_o["id"]
            assert displaced_meta["title"] == "Omega"
            assert db.get_workspace(new_o["id"]) is None
            active_dir = data_root / "workspaces" / "textbook" / "omega"
            assert (active_dir / "marker.txt").read_text(encoding="utf-8") == "old omega"
            assert not (active_dir / ARCHIVE_META_FILENAME).exists()
            # Old sessions reconnect; displaced active sessions are preserved (not deleted)
            assert len(db.list_chat_sessions("textbook", ws_o["id"], include_archived=True)) == 1
            displaced_sessions = (
                await c.get(
                    f"/api/modules-manager/modules/textbook/archives/{displaced_name}/sessions"
                )
            ).json()
            assert displaced_sessions["original_id"] == new_o["id"]
            assert [s["id"] for s in displaced_sessions["sessions"]] == [sess_new_o["id"]]
            assert displaced_sessions["sessions"][0]["message_count"] == 1

            # --- orphan target directory conflict + archive_and_overwrite ---
            ws_p = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Orphan Target", "subject": "Math"},
                )
            ).json()
            arch_p = Path(
                (
                    await c.delete(f"/api/modules/textbook/workspaces/{ws_p['id']}")
                ).json()["archived_to"]
            ).name
            orphan_dir = data_root / "workspaces" / "textbook" / "orphan-target"
            orphan_dir.mkdir(parents=True, exist_ok=True)
            (orphan_dir / "orphan.txt").write_text("orphan data", encoding="utf-8")
            check_p = (
                await c.post(
                    f"/api/modules-manager/modules/textbook/archives/{arch_p}/check-restore"
                )
            ).json()
            assert check_p["conflict_reason"] == "dir_exists"
            assert check_p["conflicting_active_item"] is None
            r_p = await c.post(
                f"/api/modules-manager/modules/textbook/archives/{arch_p}/restore",
                json={"strategy": "archive_and_overwrite"},
            )
            assert r_p.status_code == 200
            p_body = r_p.json()
            assert p_body["displaced_archive_name"]
            orphan_arch = (
                data_root / "workspaces" / "textbook" / "ARCHIVED" / p_body["displaced_archive_name"]
            )
            assert orphan_arch.is_dir()
            assert (orphan_arch / "orphan.txt").read_text(encoding="utf-8") == "orphan data"
            assert db.get_workspace(ws_p["id"]) is not None

            # --- syllabus conflict/rename/auto_suffix ---
            syl1 = store.create_syllabus(db, "Physics Syl", "Physics")
            save_library_syllabus(
                syl1["id"],
                "Physics Syl",
                "Physics",
                [{"code": "1", "title": "Motion"}],
                "p.pdf",
                "done",
                db,
            )
            arch_s1 = Path(
                (
                    await c.delete(f"/api/modules/syllabus/{syl1['id']}")
                ).json()["archived_to"]
            ).name
            active_syl = store.create_syllabus(db, "Physics Syl", "Physics", status="pending")
            check_s = (
                await c.post(
                    f"/api/modules-manager/modules/syllabus/archives/{arch_s1}/check-restore"
                )
            ).json()
            assert check_s["has_conflict"] is True
            assert check_s["conflict_reason"] == "title_exists"
            assert check_s["conflicting_active_item"]["id"] == active_syl["id"]
            assert check_s["suggested_title"] == "Physics Syl (Restored)"
            assert check_s["suggested_slug"] == ""
            assert (
                await c.post(
                    f"/api/modules-manager/modules/syllabus/archives/{arch_s1}/restore",
                    json={"strategy": "direct"},
                )
            ).status_code == 409
            restored_s = await c.post(
                f"/api/modules-manager/modules/syllabus/archives/{arch_s1}/restore",
                json={"strategy": "auto_suffix"},
            )
            assert restored_s.status_code == 200
            rs = restored_s.json()
            assert rs["preserved_original_id"] is True
            assert rs["restored_item"]["id"] == syl1["id"]
            assert rs["restored_item"]["title"] == "Physics Syl (Restored)"
            assert (data_root / "workspaces" / "syllabus" / "Physics Syl (Restored)" / "syllabus.json").is_file()

    asyncio.run(_run_api())


def test_archive_overwrite_rolls_back_when_restore_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _fresh_db("mm_restore_rollback")
    data_root = db.get_data_root()

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            ws = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Sigma", "subject": "Math"},
                )
            ).json()
            orig_dir = Path(ws["workspace_path"])
            (orig_dir / "marker.txt").write_text("archived sigma", encoding="utf-8")
            orig_session = db.create_chat_session("textbook", ws["id"], "Sigma history")
            db.add_chat_message(orig_session["id"], "user", "sigma history")
            arch_sigma_path = Path(
                (
                    await c.delete(f"/api/modules/textbook/workspaces/{ws['id']}")
                ).json()["archived_to"]
            )
            arch_sigma = arch_sigma_path.name

            active = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Sigma", "subject": "Math"},
                )
            ).json()
            active_dir = Path(active["workspace_path"])
            (active_dir / "marker.txt").write_text("active sigma", encoding="utf-8")
            active_session = db.create_chat_session("textbook", active["id"], "Active Sigma")
            db.add_chat_message(active_session["id"], "user", "active sigma history")

            def _boom(*_args: Any, **_kwargs: Any) -> Any:
                raise RuntimeError("simulated save_state failure")

            monkeypatch.setattr(textbook_state, "save_state", _boom)

            r = await c.post(
                f"/api/modules-manager/modules/textbook/archives/{arch_sigma}/restore",
                json={"strategy": "archive_and_overwrite"},
            )
            assert r.status_code == 500
            assert "restore" in r.json()["detail"].lower()

            # Original archive is restored untouched with its sidecar metadata
            assert arch_sigma_path.is_dir()
            assert (arch_sigma_path / "marker.txt").read_text(encoding="utf-8") == "archived sigma"
            assert (arch_sigma_path / ARCHIVE_META_FILENAME).is_file()
            assert read_archive_metadata(arch_sigma_path, "textbook")["original_id"] == ws["id"]

            # Displaced active workspace and its DB row are back in place
            assert [
                p.name for p in (data_root / "workspaces" / "textbook" / "ARCHIVED").iterdir()
            ] == [arch_sigma]
            assert active_dir.is_dir()
            assert (active_dir / "marker.txt").read_text(encoding="utf-8") == "active sigma"
            assert not (active_dir / ARCHIVE_META_FILENAME).exists()
            active_row = db.get_workspace(active["id"])
            assert active_row is not None
            assert active_row["id"] == active["id"]
            assert active_row["slug"] == "sigma"
            assert active_row["title"] == "Sigma"
            assert active_row["workspace_path"] == str(active_dir)
            assert len(db.list_chat_sessions("textbook", active["id"], include_archived=True)) == 1
            # Restored archive id was not left behind as an active row
            assert db.get_workspace(ws["id"]) is None

    asyncio.run(_run_api())


def test_archive_sessions_preview_and_purge() -> None:
    db = _fresh_db("mm_sessions_purge")
    data_root = db.get_data_root()

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            ws1 = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Purge Keep", "subject": "Math"},
                )
            ).json()
            s1 = db.create_chat_session("textbook", ws1["id"], "Keep Session")
            db.add_chat_message(s1["id"], "user", "m1")
            db.add_chat_message(s1["id"], "assistant", "m2")
            s2 = db.create_chat_session("textbook", ws1["id"], "Archived Session")
            db.update_chat_session(s2["id"], archived=True)
            db.add_chat_message(s2["id"], "user", "m3")
            arch1_name = Path(
                (
                    await c.delete(f"/api/modules/textbook/workspaces/{ws1['id']}")
                ).json()["archived_to"]
            ).name

            preview = (
                await c.get(
                    f"/api/modules-manager/modules/textbook/archives/{arch1_name}/sessions"
                )
            ).json()
            assert preview["archive_name"] == arch1_name
            assert preview["module_id"] == "textbook"
            assert preview["original_id"] == ws1["id"]
            by_id = {s["id"]: s for s in preview["sessions"]}
            assert set(by_id) == {s1["id"], s2["id"]}
            assert by_id[s1["id"]]["message_count"] == 2
            assert by_id[s1["id"]]["archived"] is False
            assert by_id[s2["id"]]["message_count"] == 1
            assert by_id[s2["id"]]["archived"] is True
            assert all(
                set(s) == {"id", "title", "archived", "message_count", "updated_at"}
                for s in preview["sessions"]
            )

            # Purge without deleting sessions keeps both sessions and messages
            r_purge1 = await c.delete(
                f"/api/modules-manager/modules/textbook/archives/{arch1_name}"
            )
            assert r_purge1.status_code == 200
            assert r_purge1.json() == {
                "ok": True,
                "archive_name": arch1_name,
                "deleted_sessions_count": 0,
            }
            assert not (data_root / "workspaces" / "textbook" / "ARCHIVED" / arch1_name).exists()
            assert db.get_chat_session(s1["id"]) is not None
            assert db.get_chat_session(s2["id"]) is not None
            assert len(db.list_chat_messages(s1["id"])) == 2
            assert len(db.list_chat_messages(s2["id"])) == 1

            # Another workspace to purge with delete_sessions=true
            ws2 = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Purge Delete", "subject": "Math"},
                )
            ).json()
            s3 = db.create_chat_session("textbook", ws2["id"], "Delete Session")
            db.add_chat_message(s3["id"], "user", "bye")
            s4 = db.create_chat_session("textbook", ws2["id"], "Delete Session 2")
            db.add_chat_message(s4["id"], "user", "bye2")
            arch2_name = Path(
                (
                    await c.delete(f"/api/modules/textbook/workspaces/{ws2['id']}")
                ).json()["archived_to"]
            ).name

            r_purge2 = await c.delete(
                f"/api/modules-manager/modules/textbook/archives/{arch2_name}"
                "?delete_sessions=true"
            )
            assert r_purge2.status_code == 200
            assert r_purge2.json() == {
                "ok": True,
                "archive_name": arch2_name,
                "deleted_sessions_count": 2,
            }
            assert not (data_root / "workspaces" / "textbook" / "ARCHIVED" / arch2_name).exists()
            assert db.get_chat_session(s3["id"]) is None
            assert db.get_chat_session(s4["id"]) is None
            assert db.list_chat_messages(s3["id"]) == []
            assert db.list_chat_messages(s4["id"]) == []
            with db.connect() as conn:
                left = conn.execute(
                    "SELECT COUNT(*) FROM chat_messages WHERE session_id IN (?, ?)",
                    (s3["id"], s4["id"]),
                ).fetchone()[0]
            assert left == 0
            # Earlier workspace sessions untouched
            assert db.get_chat_session(s1["id"]) is not None

            # Legacy archive without original_id: purge with delete_sessions=true is safe
            legacy_root = data_root / "workspaces" / "syllabus" / "ARCHIVED"
            legacy_root.mkdir(parents=True, exist_ok=True)
            legacy_dir = legacy_root / "Bare_20250101-000000"
            legacy_dir.mkdir()
            r_legacy = await c.delete(
                "/api/modules-manager/modules/syllabus/archives/Bare_20250101-000000"
                "?delete_sessions=true"
            )
            assert r_legacy.status_code == 200
            assert r_legacy.json()["deleted_sessions_count"] == 0
            assert not legacy_dir.exists()

    asyncio.run(_run_api())


def test_archive_path_traversal_and_missing_archive_rejection() -> None:
    db = _fresh_db("mm_traversal")
    data_root = db.get_data_root()
    archive_root = data_root / "workspaces" / "textbook" / "ARCHIVED"
    archive_root.mkdir(parents=True, exist_ok=True)
    outside = data_root / "workspaces" / "textbook" / "outside"
    outside.mkdir(parents=True, exist_ok=True)
    (outside / "precious.txt").write_text("safe", encoding="utf-8")

    for bad in (
        "",
        ".",
        "..",
        "a/b",
        "a\\b",
        "../outside",
        "..\\outside",
        str(outside),
        "C:foo",
        "foo:bar",
        "x\x00y",
    ):
        try:
            safe_resolve_archive_dir(archive_root, bad)
            raise AssertionError(f"Expected ValueError for {bad!r}")
        except ValueError:
            pass
    valid = safe_resolve_archive_dir(archive_root, "good_20250101-000000")
    assert valid.parent == archive_root.resolve()

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            # Backslash traversal reaches the handler and is rejected with 400
            r_bs = await c.post(
                "/api/modules-manager/modules/textbook/archives/bad%5Cname/check-restore"
            )
            assert r_bs.status_code == 400
            r_bs_restore = await c.post(
                "/api/modules-manager/modules/textbook/archives/bad%5Cname/restore",
                json={"strategy": "direct"},
            )
            assert r_bs_restore.status_code == 400
            r_bs_del = await c.delete(
                "/api/modules-manager/modules/textbook/archives/bad%5Cname?delete_sessions=true"
            )
            assert r_bs_del.status_code == 400
            r_bs_sess = await c.get(
                "/api/modules-manager/modules/textbook/archives/bad%5Cname/sessions"
            )
            assert r_bs_sess.status_code == 400

            # Dot-dot / encoded slash must never escape (400, or route-level 404/405 when StaticFiles is mounted)
            for encoded in ("..", "%2e%2e", "..%2Foutside", "a%2Fb"):
                for path in (
                    f"/api/modules-manager/modules/textbook/archives/{encoded}/check-restore",
                    f"/api/modules-manager/modules/textbook/archives/{encoded}/restore",
                ):
                    resp = await c.post(
                        path,
                        json={"strategy": "direct"} if path.endswith("/restore") else None,
                    )
                    assert resp.status_code in (400, 404, 405)
            assert (outside / "precious.txt").read_text(encoding="utf-8") == "safe"

            # Missing archive valid name -> 404
            r_missing = await c.post(
                "/api/modules-manager/modules/textbook/archives/nope_20250101-000000/check-restore"
            )
            assert r_missing.status_code == 404
            r_missing_del = await c.delete(
                "/api/modules-manager/modules/textbook/archives/nope_20250101-000000"
            )
            assert r_missing_del.status_code == 404

    asyncio.run(_run_api())


def test_check_restore_payload_and_auto_suffix_increment() -> None:
    db = _fresh_db("mm_check_payload")

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            ws = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Calc", "subject": "Math"},
                )
            ).json()
            arch_name = Path(
                (await c.delete(f"/api/modules/textbook/workspaces/{ws['id']}")).json()[
                    "archived_to"
                ]
            ).name

            # Occupy both base title and first auto-suffix candidate
            await c.post(
                "/api/modules/textbook/workspaces",
                json={"title": "Calc", "subject": "Math"},
            )
            await c.post(
                "/api/modules/textbook/workspaces",
                json={"title": "Calc (Restored)", "subject": "Math"},
            )

            chk_conflict = (
                await c.post(
                    f"/api/modules-manager/modules/textbook/archives/{arch_name}/check-restore",
                    json={"new_title": "Calc"},
                )
            ).json()
            assert chk_conflict["has_conflict"] is True
            assert chk_conflict["can_restore_directly"] is False
            assert chk_conflict["conflict_reason"] == "slug_exists"
            assert chk_conflict["suggested_title"] == "Calc (Restored 2)"
            assert chk_conflict["suggested_slug"] == "calc-restored-2"

            chk_ok = (
                await c.post(
                    f"/api/modules-manager/modules/textbook/archives/{arch_name}/check-restore",
                    json={"new_title": "Calc Fresh", "new_slug": "calc-fresh"},
                )
            ).json()
            assert chk_ok["has_conflict"] is False
            assert chk_ok["can_restore_directly"] is True

            restored = (
                await c.post(
                    f"/api/modules-manager/modules/textbook/archives/{arch_name}/restore",
                    json={"strategy": "auto_suffix"},
                )
            ).json()
            assert restored["restored_item"]["title"] == "Calc (Restored 2)"
            assert restored["restored_item"]["slug"] == "calc-restored-2"
            assert restored["preserved_original_id"] is True

    asyncio.run(_run_api())


def test_textbook_overwrite_db_failure_restores_state_bytes_and_child_tables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _fresh_db("mm_tb_overwrite_db_fail")
    data_root = db.get_data_root()

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            ws_old = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Vector", "subject": "Physics"},
                )
            ).json()
            old_state_bytes = (Path(ws_old["workspace_path"]) / "state.json").read_bytes()
            arch_path = Path(
                (
                    await c.delete(f"/api/modules/textbook/workspaces/{ws_old['id']}")
                ).json()["archived_to"]
            )
            arch_name = arch_path.name

            ws_active = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Vector", "subject": "Physics"},
                )
            ).json()
            aid = ws_active["id"]
            store.replace_syllabus_points(
                db,
                aid, "syl-v", "Physics", [{"code": "1.1", "title": "Dot Product"}]
            )
            replace_chapter_kps(
                db, aid, "1", [{"id": "kp-v1", "title": "Inner Product", "pages": [1]}]
            )
            with db.connect() as conn:
                conn.execute(
                    "INSERT INTO syllabus_kp_links (id, workspace_id, syllabus_point_id, kp_id, match_level)"
                    " VALUES ('lnk-v1', ?, ?, 'kp-v1', 'full')",
                    (aid, f"sp-{aid}-1.1"),
                )
            db.upsert_vault_document(
                "doc-v1", aid, "textbook", "Physics", "Physics/vector.md", "hash-1"
            )

            orig_create = db.create_workspace

            def _fail_create(*args: Any, **kwargs: Any) -> Any:
                raise RuntimeError("simulated db insert failure")

            monkeypatch.setattr(db, "create_workspace", _fail_create)

            r = await c.post(
                f"/api/modules-manager/modules/textbook/archives/{arch_name}/restore",
                json={"strategy": "archive_and_overwrite"},
            )
            assert r.status_code == 500
            monkeypatch.setattr(db, "create_workspace", orig_create)

            # state.json bytes from the archived workspace were NOT left mutated
            assert arch_path.is_dir()
            assert (arch_path / "state.json").read_bytes() == old_state_bytes
            assert (arch_path / ARCHIVE_META_FILENAME).is_file()

            # Displaced active workspace and all 4 child tables are intact
            assert db.get_workspace(aid) is not None
            assert db.get_workspace(ws_old["id"]) is None
            with db.connect() as conn:
                assert (
                    conn.execute(
                        "SELECT COUNT(*) FROM syllabus_points WHERE workspace_id = ?", (aid,)
                    ).fetchone()[0]
                    == 1
                )
                assert (
                    conn.execute(
                        "SELECT COUNT(*) FROM knowledge_points WHERE workspace_id = ?", (aid,)
                    ).fetchone()[0]
                    == 1
                )
                assert (
                    conn.execute(
                        "SELECT COUNT(*) FROM syllabus_kp_links WHERE workspace_id = ?", (aid,)
                    ).fetchone()[0]
                    == 1
                )
                assert (
                    conn.execute(
                        "SELECT COUNT(*) FROM vault_documents WHERE workspace_id = ?", (aid,)
                    ).fetchone()[0]
                    == 1
                )
            assert [
                p.name for p in (data_root / "workspaces" / "textbook" / "ARCHIVED").iterdir()
            ] == [arch_name]

    asyncio.run(_run_api())


def test_syllabus_rename_overwrite_and_rollback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _fresh_db("mm_syl_overwrite_rollback")
    data_root = db.get_data_root()

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            syl_old = store.create_syllabus(db, "Chem Syl", "Chemistry")
            save_library_syllabus(
                syl_old["id"],
                "Chem Syl",
                "Chemistry",
                [{"code": "1", "title": "Atoms"}, {"code": "2", "title": "Bonds"}],
                "chem-old.pdf",
                "done",
                db,
            )
            old_sess = db.create_chat_session("syllabus", syl_old["id"], "Old Chem Chat")
            db.add_chat_message(old_sess["id"], "user", "old chem q")
            arch_path = Path(
                (
                    await c.delete(f"/api/modules/syllabus/{syl_old['id']}")
                ).json()["archived_to"]
            )
            arch_name = arch_path.name

            syl_active = store.create_syllabus(db, "Chem Syl", "Chemistry")
            save_library_syllabus(
                syl_active["id"],
                "Chem Syl",
                "Chemistry",
                [{"code": "1", "title": "Active Atoms"}],
                "chem-active.pdf",
                "done",
                db,
            )
            active_dir = syllabus_dir(syl_active["id"], db)
            (active_dir / "marker.txt").write_text("active chem", encoding="utf-8")
            active_sess = db.create_chat_session("syllabus", syl_active["id"], "Active Chem Chat")
            db.add_chat_message(active_sess["id"], "user", "active chem q")

            # Rename validation: blank -> 400, conflicting -> 409
            assert (
                await c.post(
                    f"/api/modules-manager/modules/syllabus/archives/{arch_name}/restore",
                    json={"strategy": "rename", "new_title": "   "},
                )
            ).status_code == 400
            assert (
                await c.post(
                    f"/api/modules-manager/modules/syllabus/archives/{arch_name}/restore",
                    json={"strategy": "rename", "new_title": "Chem Syl"},
                )
            ).status_code == 409

            # Mid-restore failure during archive_and_overwrite rolls back cleanly
            orig_create = store.create_syllabus

            def _fail_create(*args: Any, **kwargs: Any) -> Any:
                raise RuntimeError("simulated syllabus db failure")

            monkeypatch.setattr(store, "create_syllabus", _fail_create)
            r_fail = await c.post(
                f"/api/modules-manager/modules/syllabus/archives/{arch_name}/restore",
                json={"strategy": "archive_and_overwrite"},
            )
            assert r_fail.status_code == 500
            monkeypatch.setattr(store, "create_syllabus", orig_create)

            assert arch_path.is_dir()
            assert (arch_path / ARCHIVE_META_FILENAME).is_file()
            assert active_dir.is_dir()
            assert (active_dir / "marker.txt").read_text(encoding="utf-8") == "active chem"
            assert not (active_dir / ARCHIVE_META_FILENAME).exists()
            assert store.get_syllabus(db, syl_active["id"]) is not None
            assert store.get_syllabus(db, syl_old["id"]) is None
            assert [
                p.name for p in (data_root / "workspaces" / "syllabus" / "ARCHIVED").iterdir()
            ] == [arch_name]

            # Successful archive_and_overwrite displaces active syllabus and reconnects old session
            r_ok = await c.post(
                f"/api/modules-manager/modules/syllabus/archives/{arch_name}/restore",
                json={"strategy": "archive_and_overwrite"},
            )
            assert r_ok.status_code == 200
            body = r_ok.json()
            assert body["preserved_original_id"] is True
            assert body["restored_item"]["id"] == syl_old["id"]
            displaced_name = body["displaced_archive_name"]
            assert displaced_name
            displaced_dir = data_root / "workspaces" / "syllabus" / "ARCHIVED" / displaced_name
            assert (displaced_dir / "marker.txt").read_text(encoding="utf-8") == "active chem"
            assert read_archive_metadata(displaced_dir, "syllabus")["original_id"] == syl_active["id"]
            assert store.get_syllabus(db, syl_active["id"]) is None
            restored_row = store.get_syllabus(db, syl_old["id"])
            assert restored_row is not None and restored_row["point_count"] == 2
            assert len(db.list_chat_sessions("syllabus", syl_old["id"], include_archived=True)) == 1
            assert len(db.list_chat_sessions("syllabus", syl_active["id"], include_archived=True)) == 1

            # Syllabus rename strategy succeeds on a second archive
            syl_ren = store.create_syllabus(db, "Bio Syl", "Biology")
            save_library_syllabus(
                syl_ren["id"], "Bio Syl", "Biology", [], "bio.pdf", "pending", db
            )
            ren_sess = db.create_chat_session("syllabus", syl_ren["id"], "Bio Chat")
            db.add_chat_message(ren_sess["id"], "user", "bio q")
            arch_bio = Path(
                (await c.delete(f"/api/modules/syllabus/{syl_ren['id']}")).json()[
                    "archived_to"
                ]
            ).name
            store.create_syllabus(db, "Bio Syl", "Biology")
            r_ren = await c.post(
                f"/api/modules-manager/modules/syllabus/archives/{arch_bio}/restore",
                json={"strategy": "rename", "new_title": "Bio Syl Restored"},
            )
            assert r_ren.status_code == 200
            ren_body = r_ren.json()
            assert ren_body["preserved_original_id"] is True
            assert ren_body["restored_item"]["id"] == syl_ren["id"]
            assert ren_body["restored_item"]["title"] == "Bio Syl Restored"
            assert (data_root / "workspaces" / "syllabus" / "Bio Syl Restored" / "syllabus.json").is_file()
            assert len(db.list_chat_sessions("syllabus", syl_ren["id"], include_archived=True)) == 1

    asyncio.run(_run_api())


def test_legacy_archive_restore_and_syllabus_session_purge() -> None:
    db = _fresh_db("mm_legacy_restore_purge")
    data_root = db.get_data_root()

    # Legacy textbook archive (no .heron_archive.json, state.json present)
    tb_arch_root = data_root / "workspaces" / "textbook" / "ARCHIVED"
    tb_arch_root.mkdir(parents=True, exist_ok=True)
    legacy_tb = tb_arch_root / "legacy-phys_20250110-120000"
    legacy_tb.mkdir()
    (legacy_tb / "state.json").write_text(
        json.dumps(
            {
                "workspace_id": "ws-leg-tb",
                "title": "Legacy Physics",
                "slug": "legacy-phys",
                "subject": "Physics",
                "status": "parsed",
                "meta": {"syllabus_id": "syl-x"},
            }
        ),
        encoding="utf-8",
    )
    leg_tb_sess = db.create_chat_session("textbook", "ws-leg-tb", "Legacy TB Chat")
    db.add_chat_message(leg_tb_sess["id"], "user", "legacy tb q")

    # Legacy syllabus archive (no .heron_archive.json, syllabus.json with points & no point_count)
    syl_arch_root = data_root / "workspaces" / "syllabus" / "ARCHIVED"
    syl_arch_root.mkdir(parents=True, exist_ok=True)
    legacy_syl = syl_arch_root / "Legacy Econ_20250111-120000"
    legacy_syl.mkdir()
    (legacy_syl / "syllabus.json").write_text(
        json.dumps(
            {
                "syllabus_id": "syl-leg-1",
                "title": "Legacy Econ",
                "subject": "Economics",
                "source_file": "econ.pdf",
                "points": [{"code": "1", "title": "Supply"}, {"code": "2", "title": "Demand"}],
            }
        ),
        encoding="utf-8",
    )
    leg_syl_sess = db.create_chat_session("syllabus", "syl-leg-1", "Legacy Syl Chat")
    db.add_chat_message(leg_syl_sess["id"], "user", "legacy syl q")

    # Bare legacy syllabus archive (no meta, no syllabus.json)
    bare_syl = syl_arch_root / "Bare Topic_20250112-120000"
    bare_syl.mkdir()

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            # Restore legacy textbook archive -> preserves id, meta, status, reconnects session
            r_tb = await c.post(
                "/api/modules-manager/modules/textbook/archives/"
                "legacy-phys_20250110-120000/restore",
                json={"strategy": "direct"},
            )
            assert r_tb.status_code == 200
            tb_body = r_tb.json()
            assert tb_body["preserved_original_id"] is True
            assert tb_body["restored_item"]["id"] == "ws-leg-tb"
            assert tb_body["restored_item"]["status"] == "parsed"
            tb_row = db.get_workspace("ws-leg-tb")
            assert tb_row is not None and tb_row["meta"] == {"syllabus_id": "syl-x"}
            assert len(db.list_chat_sessions("textbook", "ws-leg-tb", include_archived=True)) == 1

            # Restore legacy syllabus archive -> infers point_count=2, preserves id, reconnects session
            r_syl = await c.post(
                "/api/modules-manager/modules/syllabus/archives/"
                "Legacy Econ_20250111-120000/restore",
                json={"strategy": "direct"},
            )
            assert r_syl.status_code == 200
            syl_body = r_syl.json()
            assert syl_body["preserved_original_id"] is True
            assert syl_body["restored_item"]["id"] == "syl-leg-1"
            assert syl_body["restored_item"]["status"] == "done"
            syl_row = store.get_syllabus(db, "syl-leg-1")
            assert syl_row is not None and syl_row["point_count"] == 2
            assert len(db.list_chat_sessions("syllabus", "syl-leg-1", include_archived=True)) == 1

            # Restore bare legacy archive -> generates fresh id
            r_bare = await c.post(
                "/api/modules-manager/modules/syllabus/archives/"
                "Bare Topic_20250112-120000/restore",
                json={"strategy": "direct"},
            )
            assert r_bare.status_code == 200
            bare_body = r_bare.json()
            assert bare_body["preserved_original_id"] is False
            assert bare_body["restored_item"]["title"] == "Bare Topic"
            assert (data_root / "workspaces" / "syllabus" / "Bare Topic" / "syllabus.json").is_file()

            # Explicit delete_sessions=false vs true for syllabus archives
            s_keep = store.create_syllabus(db, "Syl Keep", "Math")
            save_library_syllabus(s_keep["id"], "Syl Keep", "Math", [], "", "pending", db)
            sk_ses = db.create_chat_session("syllabus", s_keep["id"], "Keep Syl Chat")
            db.add_chat_message(sk_ses["id"], "user", "keep me")
            arch_keep = Path(
                (await c.delete(f"/api/modules/syllabus/{s_keep['id']}")).json()[
                    "archived_to"
                ]
            ).name
            r_keep = await c.delete(
                f"/api/modules-manager/modules/syllabus/archives/{arch_keep}"
                "?delete_sessions=false"
            )
            assert r_keep.status_code == 200
            assert r_keep.json()["deleted_sessions_count"] == 0
            assert db.get_chat_session(sk_ses["id"]) is not None
            assert len(db.list_chat_messages(sk_ses["id"])) == 1

            s_drop = store.create_syllabus(db, "Syl Drop", "Math")
            save_library_syllabus(s_drop["id"], "Syl Drop", "Math", [], "", "pending", db)
            sd_ses = db.create_chat_session("syllabus", s_drop["id"], "Drop Syl Chat")
            db.add_chat_message(sd_ses["id"], "user", "drop me")
            arch_drop = Path(
                (await c.delete(f"/api/modules/syllabus/{s_drop['id']}")).json()[
                    "archived_to"
                ]
            ).name
            r_drop = await c.delete(
                f"/api/modules-manager/modules/syllabus/archives/{arch_drop}"
                "?delete_sessions=true"
            )
            assert r_drop.status_code == 200
            assert r_drop.json()["deleted_sessions_count"] == 1
            assert db.get_chat_session(sd_ses["id"]) is None
            assert db.list_chat_messages(sd_ses["id"]) == []

    asyncio.run(_run_api())


def test_legacy_syllabus_archive_rollback_without_meta_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _fresh_db("mm_legacy_syl_rollback")
    syl_arch_root = db.get_data_root() / "workspaces" / "syllabus" / "ARCHIVED"
    syl_arch_root.mkdir(parents=True, exist_ok=True)
    bare_dir = syl_arch_root / "NoMeta_20250115-120000"
    bare_dir.mkdir()
    (bare_dir / "note.txt").write_text("keep note", encoding="utf-8")

    async def _run_api() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            def _boom(*_args: Any, **_kwargs: Any) -> Any:
                raise RuntimeError("boom")

            monkeypatch.setattr(store, "create_syllabus", _boom)
            r = await c.post(
                "/api/modules-manager/modules/syllabus/archives/"
                "NoMeta_20250115-120000/restore",
                json={"strategy": "direct"},
            )
            assert r.status_code == 500
            # Legacy archive restored cleanly without stray syllabus.json or .heron_archive.json
            assert bare_dir.is_dir()
            assert (bare_dir / "note.txt").read_text(encoding="utf-8") == "keep note"
            assert not (bare_dir / "syllabus.json").exists()
            assert not (bare_dir / ARCHIVE_META_FILENAME).exists()

    asyncio.run(_run_api())
