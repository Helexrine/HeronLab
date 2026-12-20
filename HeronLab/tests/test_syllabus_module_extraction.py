"""Tests for M1-3: physically extracted syllabus module, flat routes, legacy aliases, and settings."""
from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

import httpx

from backend.core.agent_tools import resolve_workspace_root
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.module_registry import get_module, resolve_module_workspace_dir
from backend.main import create_app
from backend.modules.syllabus import library as syl_library
from backend.modules.syllabus import parser as syl_parser
from backend.modules.syllabus.settings import get_syllabus_settings, save_syllabus_settings
from backend.modules.textbook import syllabus_library as shim_library
from backend.modules.textbook import syllabus_parser as shim_parser
from backend.modules.textbook.settings import save_textbook_settings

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


def test_reexport_shims_match_canonical_module() -> None:
    for sym in shim_library.__all__:
        assert getattr(shim_library, sym) is getattr(syl_library, sym), f"library shim mismatch: {sym}"
    for sym in shim_parser.__all__:
        assert getattr(shim_parser, sym) is getattr(syl_parser, sym), f"parser shim mismatch: {sym}"


def test_syllabus_settings_first_read_fallback_and_persistence() -> None:
    db = _fresh_db("syl_settings_fallback")

    # 1. No syllabus settings saved yet -> fall back to textbook default_ocr + toc_profile_id
    save_textbook_settings(
        {
            "default_ocr_profile_id": "ocr-tb-1",
            "toc_profile_id": "llm-toc-1",
            "chapter_profile_id": "llm-ch-1",
        },
        db,
    )
    assert get_syllabus_settings(db) == {
        "default_ocr_profile_id": "ocr-tb-1",
        "extract_profile_id": "llm-toc-1",
        "mapping_profile_id": "",
    }

    # 2. If toc_profile_id is empty, fall back to chapter_profile_id
    save_textbook_settings({"toc_profile_id": ""}, db)
    assert get_syllabus_settings(db) == {
        "default_ocr_profile_id": "ocr-tb-1",
        "extract_profile_id": "llm-ch-1",
        "mapping_profile_id": "",
    }

    # 3. Once explicitly saved (even with empty strings), no longer falls back to textbook
    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r_get = await c.get("/api/modules/syllabus/settings")
            assert r_get.status_code == 200
            assert r_get.json() == {
                "default_ocr_profile_id": "ocr-tb-1",
                "extract_profile_id": "llm-ch-1",
                "mapping_profile_id": "",
            }

            r_put = await c.put(
                "/api/modules/syllabus/settings",
                json={"default_ocr_profile_id": "ocr-syl-9", "extract_profile_id": "llm-syl-9"},
            )
            assert r_put.status_code == 200
            assert r_put.json() == {
                "default_ocr_profile_id": "ocr-syl-9",
                "extract_profile_id": "llm-syl-9",
                "mapping_profile_id": "",
            }

            save_textbook_settings(
                {"default_ocr_profile_id": "ocr-tb-changed", "toc_profile_id": "llm-tb-changed"},
                db,
            )
            r_after = await c.get("/api/modules/syllabus/settings")
            assert r_after.json() == {
                "default_ocr_profile_id": "ocr-syl-9",
                "extract_profile_id": "llm-syl-9",
                "mapping_profile_id": "",
            }

            # Explicitly clearing values persists and still does NOT fall back
            r_clear = await c.put(
                "/api/modules/syllabus/settings",
                json={"default_ocr_profile_id": "", "extract_profile_id": ""},
            )
            assert r_clear.status_code == 200
            assert r_clear.json() == {
                "default_ocr_profile_id": "",
                "extract_profile_id": "",
                "mapping_profile_id": "",
            }

    asyncio.run(_run())
    assert save_syllabus_settings({"extract_profile_id": "llm-final"}, db) == {
        "default_ocr_profile_id": "",
        "extract_profile_id": "llm-final",
        "mapping_profile_id": "",
    }


def test_flat_and_legacy_routes_parity_and_no_shadowing() -> None:
    db = _fresh_db("syl_flat_legacy_routes")

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            # Static routes must not be swallowed by /{syllabus_id}
            assert (await c.get("/api/modules/syllabus/settings")).status_code == 200

            r_up = await c.post(
                "/api/modules/syllabus/upload",
                files={"file": ("s.pdf", b"%PDF-1.4", "application/pdf")},
                data={"subject": "Math", "ocr_profile_id": "missing-ocr"},
            )
            assert r_up.status_code == 400
            assert "missing-ocr" in r_up.json()["detail"].lower()

            r_imp = await c.post(
                "/api/modules/syllabus/import-local",
                json={"file_path": str(TMP_ROOT / "does-not-exist.pdf"), "subject": "Math"},
            )
            assert r_imp.status_code == 400
            assert "file not found" in r_imp.json()["detail"].lower()

            r_leg_imp = await c.post(
                "/api/modules/textbook/syllabi/import-local",
                json={"file_path": str(TMP_ROOT / "does-not-exist.pdf"), "subject": "Math"},
            )
            assert r_leg_imp.status_code == 400
            assert "file not found" in r_leg_imp.json()["detail"].lower()

            # Create via flat route
            r_create = await c.post(
                "/api/modules/syllabus",
                json={"title": "Flat Syllabus", "subject": "Physics"},
            )
            assert r_create.status_code == 200
            syl_id = r_create.json()["id"]

            # Visible from both flat and legacy list/detail
            flat_list = (await c.get("/api/modules/syllabus")).json()
            legacy_list = (await c.get("/api/modules/textbook/syllabi")).json()
            assert [x["id"] for x in flat_list] == [syl_id]
            assert [x["id"] for x in legacy_list] == [syl_id]

            assert (await c.get(f"/api/modules/syllabus/{syl_id}")).json()["title"] == "Flat Syllabus"
            assert (await c.get(f"/api/modules/textbook/syllabi/{syl_id}")).json()["title"] == "Flat Syllabus"

            # Update via flat route, inspect via legacy route
            r_put = await c.put(
                f"/api/modules/syllabus/{syl_id}",
                json={
                    "title": "Flat Syllabus",
                    "subject": "Physics",
                    "points": [{"code": "1.1", "title": "Kinematics", "description": "SUVAT"}],
                },
            )
            assert r_put.status_code == 200
            assert r_put.json()["point_count"] == 1
            assert (await c.get(f"/api/modules/textbook/syllabi/{syl_id}")).json()["point_count"] == 1

            # Coverage & markdown on flat route
            r_cov = await c.get(f"/api/modules/syllabus/{syl_id}/coverage")
            assert r_cov.status_code == 200
            assert r_cov.json()["total"] == 1

            r_md = await c.get(f"/api/modules/syllabus/{syl_id}/markdown?kind=raw")
            assert r_md.status_code == 200
            assert r_md.json()["kind"] == "raw"

            # Pipeline endpoints exist and reach handlers (not 404/405)
            r_slice = await c.post(f"/api/modules/syllabus/{syl_id}/slice", json={"sections": []})
            assert r_slice.status_code == 400
            assert "raw.md" in r_slice.json()["detail"].lower()

            r_extract = await c.post(f"/api/modules/syllabus/{syl_id}/extract", json={})
            assert r_extract.status_code == 400
            assert "raw.md" in r_extract.json()["detail"].lower()

            r_dig_loc = await c.post(
                f"/api/modules/syllabus/{syl_id}/digitize-local",
                json={"file_path": str(TMP_ROOT / "does-not-exist.pdf")},
            )
            assert r_dig_loc.status_code == 400
            assert "file not found" in r_dig_loc.json()["detail"].lower()

            r_dig_up = await c.post(
                f"/api/modules/syllabus/{syl_id}/digitize-upload",
                files={"file": ("s.pdf", b"%PDF-1.4", "application/pdf")},
                data={"ocr_profile_id": "missing-ocr"},
            )
            assert r_dig_up.status_code == 400
            assert "missing-ocr" in r_dig_up.json()["detail"].lower()

            # Delete via legacy route and confirm gone on flat route
            r_del = await c.delete(f"/api/modules/textbook/syllabi/{syl_id}")
            assert r_del.status_code == 200
            assert r_del.json()["deleted"] is True
            assert (await c.get(f"/api/modules/syllabus/{syl_id}")).status_code == 404

    asyncio.run(_run())
    assert db.list_syllabi() == []


def test_module_registry_and_agent_tree_readonly_after_extraction() -> None:
    db = _fresh_db("syl_readonly_probe")
    manifest = get_module("syllabus")
    assert manifest is not None
    assert manifest.api_prefix == "/api/modules/syllabus"
    assert manifest.has_module_settings is True

    syl = db.create_syllabus(title="Probe Only Syllabus", subject="Chemistry")
    syl_root = db.get_data_root() / "workspaces" / "syllabus"
    assert not (syl_root / "Probe Only Syllabus").exists()

    # Read-only resolver must NOT create directory
    assert resolve_module_workspace_dir(db, "syllabus", syl["id"], create=False) is None
    assert not (syl_root / "Probe Only Syllabus").exists()

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r_tree = await c.get("/api/agent/tree")
            assert r_tree.status_code == 200
            syl_entry = next(m for m in r_tree.json() if m["module_type"] == "syllabus")
            assert [w["id"] for w in syl_entry["ungrouped_workspaces"]] == [syl["id"]]
            assert syl_entry["ungrouped_workspaces"][0]["has_agents_md"] is False

    asyncio.run(_run())
    assert not (syl_root / "Probe Only Syllabus").exists()

    # Write resolver (create=True) creates directory and stub syllabus.json
    created_dir = resolve_workspace_root(db, "syllabus", syl["id"])
    assert created_dir.is_dir()
    assert (created_dir / "syllabus.json").is_file()
