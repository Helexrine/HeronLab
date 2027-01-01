"""In-process ASGI integration tests for FastAPI global, textbook, and static frontend routes."""
from __future__ import annotations

import asyncio
import os
import re
import shutil
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from backend.core import archive as archive_mod
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.syllabus import store


def _fresh_db(name: str) -> HeronDB:
    tmp = Path(__file__).resolve().parent / ".test_tmp" / name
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


def test_http_api_and_frontend_bundle() -> None:
    tmp = Path(__file__).resolve().parent / ".test_tmp" / "api_routes"
    if tmp.exists():
        shutil.rmtree(tmp)
    os.makedirs(tmp, exist_ok=True)

    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "heron_data"))
    reset_db_singleton(db)

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as client:
            # 1. Health & registered modules
            r_health = await client.get("/api/health")
            assert r_health.status_code == 200
            body = r_health.json()
            assert body["ok"] is True
            assert any(m["id"] == "textbook" for m in body["modules"])

            # 2. Global LLM profiles
            r_add = await client.post(
                "/api/global/llm-profiles",
                json={
                    "name": "Test-Model",
                    "base_url": "https://api.example.com/v1",
                    "api_key": "sk-test-1234567890",
                    "model": "test-chat",
                    "max_concurrency": 3,
                    "supports_vision": True,
                },
            )
            assert r_add.status_code == 200
            pid = r_add.json()["id"]

            # 3. Textbook tool settings & presets
            r_cfg = await client.put(
                "/api/modules/textbook/settings",
                json={"toc_profile_id": pid, "chapter_profile_id": pid, "mapping_profile_id": pid},
            )
            assert r_cfg.status_code == 200
            assert r_cfg.json()["chapter_profile_id"] == pid

            r_presets = await client.get("/api/modules/textbook/presets")
            assert r_presets.status_code == 200
            assert len(r_presets.json()) >= 2

            # 4. Create textbook workspace
            r_ws = await client.post(
                "/api/modules/textbook/workspaces",
                json={"title": "Pure Math Year 2", "subject": "AL-Mathematics"},
            )
            assert r_ws.status_code == 200
            ws_id = r_ws.json()["id"]

            r_detail = await client.get(f"/api/modules/textbook/workspaces/{ws_id}")
            assert r_detail.status_code == 200
            assert r_detail.json()["slug"] == "pure-math-year-2"

            # 5. Built React frontend index.html served at /
            r_root = await client.get("/")
            assert r_root.status_code == 200
            assert "Heron" in r_root.text

    try:
        asyncio.run(_run())
    finally:
        reset_db_singleton(None)


def test_delete_workspace_archives_directory_and_keeps_chat_and_syllabus() -> None:
    db = _fresh_db("api_ws_delete")
    data_root = db.get_data_root()

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as client:
            ws = (
                await client.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Archive Me", "subject": "AL-Mathematics"},
                )
            ).json()
            ws_dir = Path(ws["workspace_path"])
            (ws_dir / "parsed" / "notes.md").write_text("archived content", encoding="utf-8")

            r_syl = await client.post(
                "/api/modules/syllabus",
                json={"title": "Keep Me", "subject": "AL-Mathematics"},
            )
            assert r_syl.status_code == 200
            syl_id = r_syl.json()["id"]
            r_put = await client.put(
                f"/api/modules/syllabus/{syl_id}",
                json={"title": "Keep Me", "points": [{"code": "1", "title": "Algebra"}]},
            )
            assert r_put.status_code == 200

            # Deprecated textbook binding & rebuild routes are removed in M2-5
            assert (
                await client.post(
                    f"/api/modules/textbook/workspaces/{ws['id']}/syllabus/bind",
                    json={"syllabus_id": syl_id},
                )
            ).status_code in (404, 405)
            assert (
                await client.post(f"/api/modules/textbook/workspaces/{ws['id']}/mapping/rebuild")
            ).status_code in (404, 405)

            session = db.create_chat_session("textbook", ws["id"], "Workspace Chat")
            message = db.add_chat_message(session["id"], "user", "still here?")

            r_del = await client.delete(f"/api/modules/textbook/workspaces/{ws['id']}")
            assert r_del.status_code == 200
            body = r_del.json()
            assert body["deleted"] is True
            archived = Path(body["archived_to"])
            assert archived.is_dir()
            assert archived.parent == data_root / "workspaces" / "textbook" / "ARCHIVED"
            assert re.match(rf"^{re.escape(ws['slug'])}_\d{{8}}-\d{{6}}(-\d+)?$", archived.name)
            assert not ws_dir.exists()
            assert (archived / "parsed" / "notes.md").read_text(encoding="utf-8") == "archived content"

            assert db.get_workspace(ws["id"]) is None
            with db.connect() as conn:
                for table in ("syllabus_points", "knowledge_points", "syllabus_kp_links", "vault_documents"):
                    assert (
                        conn.execute(
                            f"SELECT COUNT(*) FROM {table} WHERE workspace_id = ?", (ws["id"],)
                        ).fetchone()[0]
                        == 0
                    )
            # Chat history is intentionally preserved.
            assert db.get_chat_session(session["id"]) is not None
            assert db.get_chat_message(message["id"]) is not None
            assert db.list_chat_messages(session["id"])[0]["content"] == "still here?"
            # The syllabus library entry and its folder remain untouched.
            assert store.get_syllabus(db, syl_id) is not None
            assert (data_root / "workspaces" / "syllabus" / "Keep Me" / "syllabus.json").is_file()
            summaries = (await client.get("/api/modules/syllabus")).json()
            assert [s["id"] for s in summaries] == [syl_id]
            assert summaries[0]["books"] == []

    asyncio.run(_run())


def test_delete_workspace_archive_collision_uses_suffix(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("api_ws_archive_collision")
    data_root = db.get_data_root()

    class FixedDateTime:
        @classmethod
        def now(cls) -> datetime:
            return datetime(2026, 1, 2, 3, 4, 5)

    monkeypatch.setattr(archive_mod, "datetime", FixedDateTime)
    archive_root = data_root / "workspaces" / "textbook" / "ARCHIVED"
    # Two workspace directories that share a basename make the archive names collide.
    ws_dirs = [
        data_root / "workspaces" / "textbook" / "group-a" / "dup",
        data_root / "workspaces" / "textbook" / "group-b" / "dup",
    ]
    for index, ws_dir in enumerate(ws_dirs, start=1):
        ws_dir.mkdir(parents=True, exist_ok=True)
        (ws_dir / "marker.txt").write_text(f"workspace {index}", encoding="utf-8")
    ws_a = db.create_workspace(
        "textbook", "dup-a", "Dup A", "AL-Mathematics", ws_dirs[0], ws_dirs[0] / "output"
    )
    ws_b = db.create_workspace(
        "textbook", "dup-b", "Dup B", "AL-Mathematics", ws_dirs[1], ws_dirs[1] / "output"
    )

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as client:
            r_a = await client.delete(f"/api/modules/textbook/workspaces/{ws_a['id']}")
            r_b = await client.delete(f"/api/modules/textbook/workspaces/{ws_b['id']}")
            assert r_a.status_code == 200 and r_b.status_code == 200
            archived_a = Path(r_a.json()["archived_to"])
            archived_b = Path(r_b.json()["archived_to"])
            assert archived_a != archived_b
            assert archived_a.name == "dup_20260102-030405"
            assert archived_b.name == "dup_20260102-030405-2"
            assert archived_a.parent == archive_root and archived_b.parent == archive_root
            assert (archived_a / "marker.txt").read_text(encoding="utf-8") == "workspace 1"
            assert (archived_b / "marker.txt").read_text(encoding="utf-8") == "workspace 2"
            assert not ws_dirs[0].exists() and not ws_dirs[1].exists()
            assert db.get_workspace(ws_a["id"]) is None and db.get_workspace(ws_b["id"]) is None

    asyncio.run(_run())


def test_delete_workspace_move_failure_keeps_db_row(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("api_ws_move_fail")

    def _boom(*_args, **_kwargs):
        raise OSError("simulated move failure")

    monkeypatch.setattr(archive_mod.shutil, "move", _boom)

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as client:
            ws = (
                await client.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Sticky", "subject": "AL-Mathematics"},
                )
            ).json()
            ws_dir = Path(ws["workspace_path"])
            (ws_dir / "raw" / "keep.txt").write_text("must stay", encoding="utf-8")
            r = await client.delete(f"/api/modules/textbook/workspaces/{ws['id']}")
            assert r.status_code == 500
            assert "archive" in r.json()["detail"].lower()
            assert db.get_workspace(ws["id"]) is not None
            assert (ws_dir / "raw" / "keep.txt").read_text(encoding="utf-8") == "must stay"
            archive_root = db.get_data_root() / "workspaces" / "textbook" / "ARCHIVED"
            assert not archive_root.exists() or not any(archive_root.iterdir())

    asyncio.run(_run())


def test_delete_workspace_with_missing_directory_deletes_db_row() -> None:
    db = _fresh_db("api_ws_missing_dir")

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as client:
            ws = (
                await client.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Ghost", "subject": "AL-Mathematics"},
                )
            ).json()
            ws_dir = Path(ws["workspace_path"])
            assert ws_dir.is_dir()
            shutil.rmtree(ws_dir)
            r = await client.delete(f"/api/modules/textbook/workspaces/{ws['id']}")
            assert r.status_code == 200
            assert r.json() == {"deleted": True, "archived_to": ""}
            assert db.get_workspace(ws["id"]) is None
            archive_root = db.get_data_root() / "workspaces" / "textbook" / "ARCHIVED"
            assert not archive_root.exists()

    asyncio.run(_run())


def test_delete_workspace_db_failure_restores_archive(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("api_ws_db_fail")

    def _boom(*_args, **_kwargs):
        raise RuntimeError("simulated db delete failure")

    monkeypatch.setattr(db, "delete_workspace", _boom)

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as client:
            ws = (
                await client.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Rollback Me", "subject": "AL-Mathematics"},
                )
            ).json()
            ws_dir = Path(ws["workspace_path"])
            (ws_dir / "raw" / "keep.txt").write_text("must stay", encoding="utf-8")

            r = await client.delete(f"/api/modules/textbook/workspaces/{ws['id']}")
            assert r.status_code == 500
            assert "delete" in r.json()["detail"].lower()
            assert db.get_workspace(ws["id"]) is not None
            assert (ws_dir / "raw" / "keep.txt").read_text(encoding="utf-8") == "must stay"
            archive_root = db.get_data_root() / "workspaces" / "textbook" / "ARCHIVED"
            assert not archive_root.exists()

    asyncio.run(_run())


def test_rename_workspace_moves_dir_rejects_duplicate_and_rolls_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _fresh_db("api_ws_rename")

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as client:
            ws1 = (
                await client.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Pure Math 1", "subject": "AL-Mathematics"},
                )
            ).json()
            ws2 = (
                await client.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Mechanics 1", "subject": "AL-Mathematics"},
                )
            ).json()
            old_dir = Path(ws1["workspace_path"])
            (old_dir / "raw" / "marker.txt").write_text("ok", encoding="utf-8")

            # Duplicate title rejected with 409
            dup = await client.put(
                f"/api/modules/textbook/workspaces/{ws1['id']}",
                json={"title": "  mechanics 1  "},
            )
            assert dup.status_code == 409

            # Valid rename moves dir & updates DB + state.json
            ok = await client.put(
                f"/api/modules/textbook/workspaces/{ws1['id']}",
                json={"title": "Pure Math Revised"},
            )
            assert ok.status_code == 200
            renamed = ok.json()
            assert renamed["title"] == "Pure Math Revised"
            assert renamed["state"]["title"] == "Pure Math Revised"
            new_dir = Path(renamed["workspace_path"])
            assert new_dir != old_dir and new_dir.exists() and not old_dir.exists()
            assert (new_dir / "raw" / "marker.txt").read_text(encoding="utf-8") == "ok"

            # Simulated DB failure rolls back folder move
            def _boom(*_a, **_kw):
                raise RuntimeError("simulated db failure")

            monkeypatch.setattr(db, "rename_workspace", _boom)
            fail = await client.put(
                f"/api/modules/textbook/workspaces/{ws1['id']}",
                json={"title": "Should Rollback"},
            )
            assert fail.status_code == 500
            assert new_dir.exists()
            assert (new_dir / "raw" / "marker.txt").read_text(encoding="utf-8") == "ok"
            assert ws2["id"] != ws1["id"]

    asyncio.run(_run())
