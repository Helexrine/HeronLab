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
from backend.modules.textbook.syllabus_library import find_syllabus_dir, syllabus_dir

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
    assert len(modules) >= 2
    module_ids = {m.id for m in modules}
    assert {"textbook", "syllabus"} <= module_ids

    for manifest in modules:
        assert manifest.supports_workspaces is True
        assert manifest.id
        assert manifest.name
        assert manifest.api_prefix.startswith("/")
        assert callable(manifest.list_workspaces)
        assert callable(manifest.resolve_workspace_dir)
        assert callable(manifest.get_archive_root)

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
    syl = db.create_syllabus("Phantom Syllabus", "AL-Mathematics")

    for manifest in list_workspace_modules():
        item_id = ws["id"] if manifest.id == "textbook" else syl["id"]
        resolved = resolve_module_workspace_dir(db, manifest.id, item_id, create=False)
        assert resolved is None

    assert not ws_dir.exists()
    assert not (data_root / "syllabi" / "Phantom Syllabus").exists()
    assert _non_archive_dirs(data_root / "syllabi") == []

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            r_get = await c.get(f"/api/modules/textbook/syllabi/{syl['id']}")
            assert r_get.status_code == 200
            body = r_get.json()
            assert body["points"] == []
            assert body["has_raw_md"] is False
            assert body["has_toc_md"] is False
            assert body["has_points_md"] is False
            assert body["toc"] == []

            r_md = await c.get(f"/api/modules/textbook/syllabi/{syl['id']}/markdown?kind=raw")
            assert r_md.status_code == 200
            assert r_md.json() == {"kind": "raw", "exists": False, "markdown": ""}

            r_cov = await c.get(f"/api/modules/textbook/syllabi/{syl['id']}/coverage")
            assert r_cov.status_code == 200
            assert r_cov.json()["total"] == 0

            r_tree = await c.get("/api/agent/tree?include_archived=false")
            assert r_tree.status_code == 200

    asyncio.run(_run())
    assert not ws_dir.exists()
    assert not (data_root / "syllabi" / "Phantom Syllabus").exists()
    assert _non_archive_dirs(data_root / "syllabi") == []


def test_syllabus_dir_writes_ownership_stub_and_prefers_exact_owner() -> None:
    db = _fresh_db("inv_syllabus_stub_and_owner")
    data_root = db.get_data_root()
    syllabi_root = data_root / "syllabi"

    # Creating via syllabus_dir() immediately writes a lightweight syllabus.json stub.
    syl = db.create_syllabus("Fresh Draft", "Physics")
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
    syl_unowned = db.create_syllabus("Preexisting Unowned", "Chemistry")
    unowned_dir = syllabi_root / "Preexisting Unowned"
    unowned_dir.mkdir(parents=True, exist_ok=True)
    assert find_syllabus_dir(syl_unowned["id"], db) == unowned_dir
    resolved = syllabus_dir(syl_unowned["id"], db)
    assert resolved == unowned_dir
    unowned_stub = json.loads((unowned_dir / "syllabus.json").read_text(encoding="utf-8"))
    assert unowned_stub["syllabus_id"] == syl_unowned["id"]
    assert unowned_stub["points"] == []

    # Exact owner match in another dir MUST beat an unowned candidate matching the title.
    syl_renamed = db.create_syllabus("Target Title", "Math")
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
    syl_reserved = db.create_syllabus("ARCHIVED", "Math")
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
    syllabi_root = data_root / "syllabi"
    archive_root = syllabi_root / "ARCHIVED"

    title = f"Partial {case_name}"
    syl = db.create_syllabus(title, "AL-Mathematics", status="ocr_done" if "raw.md" in files else "pending")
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
            r_del = await c.delete(f"/api/modules/textbook/syllabi/{syl['id']}")
            assert r_del.status_code == 200
            del_body = r_del.json()
            assert del_body["deleted"] is True
            assert del_body["archived_to"]

            archived = Path(del_body["archived_to"])
            assert archived.is_dir()
            assert archived.parent == archive_root
            assert not sdir.exists()
            assert _non_archive_dirs(syllabi_root) == []
            assert db.get_syllabus(syl["id"]) is None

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
