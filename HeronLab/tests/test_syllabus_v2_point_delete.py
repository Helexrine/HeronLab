"""Tests for M1-5a: syllabus point reference lookup, unbind delete, migrate with dedup, and rollback."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.syllabus import library as syl_library
from backend.modules.textbook.mapper import load_mapping, save_mapping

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


def _make_ws(db: HeronDB, slug: str, title: str = "", chapters: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    ws_dir = db.get_data_root() / "workspaces" / "textbook" / slug
    for sub in ("raw", "ocr", "parsed", "output"):
        os.makedirs(ws_dir / sub, exist_ok=True)
    if chapters is not None:
        (ws_dir / "parsed" / "toc.json").write_text(
            json.dumps({"chapters": chapters}, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return db.create_workspace(
        "textbook", slug, title or slug, "Further Mathematics", ws_dir, ws_dir / "output"
    )


def _setup_multipart_syllabus(db: HeronDB, title: str = "Edexcel 9FM0") -> tuple[dict[str, Any], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    syl = db.create_syllabus(title, "Further Mathematics", status="ready")
    sid = syl["id"]
    db.update_syllabus_meta(sid, exam_board="Edexcel", spec_code="9FM0", spec_version="2017", schema_version=2)
    parts = db.replace_syllabus_parts(
        sid,
        [
            {"part_code": "CP", "title": "Core Pure", "requirement": "compulsory", "sort_order": 0},
            {"part_code": "FP1", "title": "Further Pure 1", "requirement": "optional", "sort_order": 1},
        ],
    )
    parts_by_code = {p["part_code"]: p for p in parts}
    cp_pts = db.replace_part_library_points(
        sid,
        parts_by_code["CP"]["id"],
        [
            {"code": "1.1", "title": "Proof by induction", "description": "Series and divisibility"},
            {"code": "1.2", "title": "Complex numbers", "description": "Argand diagrams"},
            {"code": "2.1", "title": "Matrices", "description": "Inverses and determinants"},
        ],
    )
    fp1_pts = db.replace_part_library_points(
        sid,
        parts_by_code["FP1"]["id"],
        [
            {"code": "1.1", "title": "Vectors in FP1", "description": "Scalar triple product"},
        ],
    )
    pts_map = {
        "CP:1.1": cp_pts[0],
        "CP:1.2": cp_pts[1],
        "CP:2.1": cp_pts[2],
        "FP1:1.1": fp1_pts[0],
    }
    db.upsert_syllabus_route(
        sid, name="CP+FP1", part_ids=[parts_by_code["CP"]["id"], parts_by_code["FP1"]["id"]], is_active=True
    )
    syl_library.sync_syllabus_json_v2(sid, db)
    sdir = syl_library.syllabus_dir(sid, db)
    (sdir / "Syllabus_Points.md").write_text("# Original Syllabus\n- CP 1.1 Proof by induction\n", encoding="utf-8")
    return db.get_syllabus(sid) or syl, parts_by_code, pts_map


def _get_kp_links(db: HeronDB, ws_id: str) -> list[dict[str, Any]]:
    with db.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM syllabus_kp_links WHERE workspace_id = ? ORDER BY rowid ASC", (ws_id,)
            ).fetchall()
        ]


def _get_ws_syllabus_points(db: HeronDB, ws_id: str) -> list[dict[str, Any]]:
    with db.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                "SELECT * FROM syllabus_points WHERE workspace_id = ? ORDER BY sort_order ASC", (ws_id,)
            ).fetchall()
        ]


@pytest.fixture(autouse=True)
def _reset_singleton():
    yield
    reset_db_singleton(None)


def test_references_readonly_no_dir_and_404() -> None:
    db = _fresh_db("pt_del_refs_readonly")
    syl = db.create_syllabus("No Dir Yet", "Mathematics", status="ready")
    sid = syl["id"]
    db.update_syllabus_meta(sid, schema_version=2)
    parts = db.replace_syllabus_parts(sid, [{"part_code": "P1", "title": "Pure 1", "requirement": "compulsory"}])
    pts = db.replace_part_library_points(sid, parts[0]["id"], [{"code": "1.1", "title": "Algebra"}])
    pid = pts[0]["point_id"]

    other_syl = db.create_syllabus("Other", "Physics", status="ready")
    other_parts = db.replace_syllabus_parts(other_syl["id"], [{"part_code": "P1", "title": "Mech"}])
    other_pts = db.replace_part_library_points(other_syl["id"], other_parts[0]["id"], [{"code": "1.1", "title": "Forces"}])

    syl_root = db.get_data_root() / "workspaces" / "syllabus"
    before_entries = sorted(p.relative_to(syl_root).as_posix() for p in syl_root.rglob("*")) if syl_root.exists() else []
    assert before_entries == []

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            r = await c.get(f"/api/modules/syllabus/{sid}/points/{pid}/references")
            assert r.status_code == 200
            data = r.json()
            assert data == {
                "syllabus_id": sid,
                "point_id": pid,
                "part_id": parts[0]["id"],
                "part_code": "P1",
                "code": "1.1",
                "title": "Algebra",
                "total_references": 0,
                "workspaces": [],
            }
            # Strictly read-only: no syllabus directory or file created!
            after_entries = sorted(p.relative_to(syl_root).as_posix() for p in syl_root.rglob("*")) if syl_root.exists() else []
            assert after_entries == before_entries

            # 404 cases
            assert (await c.get(f"/api/modules/syllabus/nonexistent/points/{pid}/references")).status_code == 404
            assert (await c.get(f"/api/modules/syllabus/{sid}/points/spt-missing/references")).status_code == 404
            assert (await c.get(f"/api/modules/syllabus/{sid}/points/{other_pts[0]['point_id']}/references")).status_code == 404

    asyncio.run(_run())


def test_delete_unreferenced_point_empty_body() -> None:
    db = _fresh_db("pt_del_unref_empty")
    syl, _parts, pts = _setup_multipart_syllabus(db)
    sid = syl["id"]
    target_pid = pts["CP:2.1"]["point_id"]

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            r = await c.delete(f"/api/modules/syllabus/{sid}/points/{target_pid}")
            assert r.status_code == 200
            assert r.json() == {
                "deleted": True,
                "mode": "unbind",
                "point_id": target_pid,
                "target_point_id": "",
                "affected_workspaces": 0,
                "updated_links": 0,
            }

    asyncio.run(_run())
    remaining = db.list_syllabus_library_points(sid)
    assert all(p["point_id"] != target_pid for p in remaining)
    assert (db.get_syllabus(sid) or {})["point_count"] == len(remaining)
    sdir = syl_library.syllabus_dir(sid, db)
    disk = json.loads((sdir / "syllabus.json").read_text(encoding="utf-8"))
    assert all(p["point_id"] != target_pid for p in disk["points"])


def test_references_and_unbind_multipart_no_collision() -> None:
    db = _fresh_db("pt_del_unbind_multi")
    syl, _parts, pts = _setup_multipart_syllabus(db)
    sid = syl["id"]
    cp11 = pts["CP:1.1"]
    fp11 = pts["FP1:1.1"]

    ws = _make_ws(
        db,
        "cp-book-1",
        "Edexcel Core Pure 1",
        chapters=[
            {"chapter_no": "1", "title": "Proof"},
            {"chapter_no": "2", "title": "Complex Numbers"},
            {"chapter_no": "3", "title": "Vectors"},
        ],
    )
    syl_library.bind_workspace(ws, sid, db)
    ws_dir = Path(ws["workspace_path"])

    save_mapping(
        ws_dir,
        {
            "coarse_by_syllabus": {
                "CP:1.1": [
                    {"chapter_no": "1", "section_label": "§1.1 Induction", "note": "Intro"},
                    {"chapter_no": "2", "section_label": "§2.3 Review", "note": "Extra"},
                ],
                "FP1:1.1": [{"chapter_no": "3", "section_label": "§3.1 Triple", "note": "FP1 only"}],
                "1.1": [{"chapter_no": "3", "section_label": "Legacy bare", "note": "Should not match multi-part"}],
            },
            "refined_by_chapter": {
                "1": {
                    "alignments": [
                        {
                            "syllabus_code": "CP:1.1",
                            "point_id": cp11["point_id"],
                            "kp_id": "KP-1",
                            "title": "Induction principle",
                        },
                        {
                            "syllabus_code": "FP1:1.1",
                            "point_id": fp11["point_id"],
                            "kp_id": "KP-FP1",
                            "title": "Vector product",
                        },
                    ],
                    "beyond_syllabus": [],
                }
            },
        },
    )
    db.replace_syllabus_links(
        ws["id"],
        [
            {"syllabus_point_id": f"sp-{ws['id']}-CP:1.1", "kp_id": "KP-1", "chapter_no": "1", "match_level": "refined_kp", "note": ""},
            {"syllabus_point_id": f"sp-{ws['id']}-FP1:1.1", "kp_id": "KP-FP1", "chapter_no": "3", "match_level": "coarse_toc", "note": ""},
        ],
    )

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            r_ref = await c.get(f"/api/modules/syllabus/{sid}/points/{cp11['point_id']}/references")
            assert r_ref.status_code == 200
            ref = r_ref.json()
            assert ref["part_code"] == "CP"
            assert ref["code"] == "1.1"
            assert ref["total_references"] == 3
            assert ref["workspaces"] == [
                {
                    "workspace_id": ws["id"],
                    "title": "Edexcel Core Pure 1",
                    "mapping_chapter_count": 2,
                    "kp_link_count": 1,
                    "chapter_titles": ["Chapter 1: Proof", "Chapter 2: Complex Numbers"],
                }
            ]

            r_del = await c.request(
                "DELETE",
                f"/api/modules/syllabus/{sid}/points/{cp11['point_id']}",
                json={"mode": "unbind"},
            )
            assert r_del.status_code == 200
            res = r_del.json()
            assert res["deleted"] is True
            assert res["mode"] == "unbind"
            assert res["point_id"] == cp11["point_id"]
            assert res["target_point_id"] == ""
            assert res["affected_workspaces"] == 1
            assert res["updated_links"] >= 1

    asyncio.run(_run())

    # Verify DB & disk cleaned for CP:1.1, while FP1:1.1 and bare 1.1 remain untouched
    rem_ids = {p["point_id"] for p in db.list_syllabus_library_points(sid)}
    assert cp11["point_id"] not in rem_ids
    assert fp11["point_id"] in rem_ids

    updated_map = load_mapping(ws_dir)
    assert "CP:1.1" not in updated_map["coarse_by_syllabus"]
    assert "FP1:1.1" in updated_map["coarse_by_syllabus"]
    assert "1.1" in updated_map["coarse_by_syllabus"]
    ch1_als = updated_map["refined_by_chapter"]["1"]["alignments"]
    assert [a["syllabus_code"] for a in ch1_als] == ["FP1:1.1"]

    links = _get_kp_links(db, ws["id"])
    assert [lk["syllabus_point_id"] for lk in links] == [f"sp-{ws['id']}-FP1:1.1"]

    ws_syl_json = json.loads((ws_dir / "parsed" / "syllabus.json").read_text(encoding="utf-8"))
    assert all(p["point_id"] != cp11["point_id"] for p in ws_syl_json["points"])
    assert all(p["code"] != "CP:1.1" for p in _get_ws_syllabus_points(db, ws["id"]))

    sdir = syl_library.syllabus_dir(sid, db)
    disk_syl = json.loads((sdir / "syllabus.json").read_text(encoding="utf-8"))
    assert all(p["point_id"] != cp11["point_id"] for p in disk_syl["points"])
    assert "Proof by induction" not in (sdir / "Syllabus_Points.md").read_text(encoding="utf-8")


def test_migrate_across_workspaces_with_dedup() -> None:
    db = _fresh_db("pt_del_migrate_dedup")
    syl, _parts, pts = _setup_multipart_syllabus(db)
    sid = syl["id"]
    src = pts["CP:1.1"]
    tgt = pts["CP:1.2"]

    ws1 = _make_ws(db, "tb-1", "Book 1", chapters=[{"chapter_no": "1", "title": "Ch1"}])
    ws2 = _make_ws(db, "tb-2", "Book 2", chapters=[{"chapter_no": "4", "title": "Ch4"}])
    syl_library.bind_workspace(ws1, sid, db)
    syl_library.bind_workspace(ws2, sid, db)

    # ws1 has overlapping coarse + refined + kp_link references for both src and tgt
    save_mapping(
        Path(ws1["workspace_path"]),
        {
            "coarse_by_syllabus": {
                "CP:1.1": [
                    {"chapter_no": "1", "section_label": "§1.1", "note": "from src"},
                    {"chapter_no": "2", "section_label": "§2.1", "note": "unique from src"},
                ],
                "CP:1.2": [{"chapter_no": "1", "section_label": "§1.1", "note": ""}],
            },
            "refined_by_chapter": {
                "1": {
                    "alignments": [
                        {"syllabus_code": "CP:1.2", "point_id": tgt["point_id"], "kp_id": "KP-SHARED", "title": "Shared", "note": ""},
                        {"syllabus_code": "CP:1.1", "point_id": src["point_id"], "kp_id": "KP-SHARED", "title": "Shared", "note": "src note"},
                        {"syllabus_code": "CP:1.1", "point_id": src["point_id"], "kp_id": "KP-ONLY-SRC", "title": "Only src", "note": "moved"},
                    ],
                    "beyond_syllabus": [],
                }
            },
        },
    )
    db.replace_syllabus_links(
        ws1["id"],
        [
            {"syllabus_point_id": f"sp-{ws1['id']}-CP:1.2", "kp_id": "KP-SHARED", "chapter_no": "1", "match_level": "refined_kp", "note": ""},
            {"syllabus_point_id": f"sp-{ws1['id']}-CP:1.1", "kp_id": "KP-SHARED", "chapter_no": "1", "match_level": "refined_kp", "note": "merged note"},
            {"syllabus_point_id": f"sp-{ws1['id']}-CP:1.1", "kp_id": "KP-ONLY-SRC", "chapter_no": "1", "match_level": "refined_kp", "note": ""},
        ],
    )

    # ws2 references src via point_id only
    save_mapping(
        Path(ws2["workspace_path"]),
        {
            "coarse_by_syllabus": {
                src["point_id"]: [{"chapter_no": "4", "section_label": "§4.2", "note": "by id"}],
            },
            "refined_by_chapter": {},
        },
    )
    db.replace_syllabus_links(
        ws2["id"],
        [
            {"syllabus_point_id": src["point_id"], "kp_id": "", "chapter_no": "4", "match_level": "coarse_toc", "note": "by id"},
        ],
    )

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            r = await c.request(
                "DELETE",
                f"/api/modules/syllabus/{sid}/points/{src['point_id']}",
                json={"mode": "migrate", "target_point_id": tgt["point_id"]},
            )
            assert r.status_code == 200
            body = r.json()
            assert body["deleted"] is True
            assert body["mode"] == "migrate"
            assert body["point_id"] == src["point_id"]
            assert body["target_point_id"] == tgt["point_id"]
            assert body["affected_workspaces"] == 2
            assert body["updated_links"] >= 4

    asyncio.run(_run())

    # Check ws1 deduplication
    m1 = load_mapping(Path(ws1["workspace_path"]))
    assert "CP:1.1" not in m1["coarse_by_syllabus"]
    c12 = m1["coarse_by_syllabus"]["CP:1.2"]
    assert len(c12) == 2
    assert c12[0]["chapter_no"] == "1" and c12[0]["note"] == "from src"
    assert c12[1]["chapter_no"] == "2"

    als1 = m1["refined_by_chapter"]["1"]["alignments"]
    assert len(als1) == 2
    by_kp = {a["kp_id"]: a for a in als1}
    assert by_kp["KP-SHARED"]["syllabus_code"] == "CP:1.2"
    assert by_kp["KP-SHARED"]["point_id"] == tgt["point_id"]
    assert by_kp["KP-SHARED"]["note"] == "src note"
    assert by_kp["KP-ONLY-SRC"]["syllabus_code"] == "CP:1.2"
    assert by_kp["KP-ONLY-SRC"]["point_id"] == tgt["point_id"]

    lks1 = _get_kp_links(db, ws1["id"])
    assert len(lks1) == 2
    lk_by_kp = {l["kp_id"]: l for l in lks1}
    assert lk_by_kp["KP-SHARED"]["syllabus_point_id"] == f"sp-{ws1['id']}-CP:1.2"
    assert lk_by_kp["KP-SHARED"]["note"] == "merged note"
    assert lk_by_kp["KP-ONLY-SRC"]["syllabus_point_id"] == f"sp-{ws1['id']}-CP:1.2"

    # Check ws2 migrated to display code CP:1.2
    m2 = load_mapping(Path(ws2["workspace_path"]))
    assert src["point_id"] not in m2["coarse_by_syllabus"]
    assert m2["coarse_by_syllabus"]["CP:1.2"] == [{"chapter_no": "4", "section_label": "§4.2", "note": "by id"}]
    lks2 = _get_kp_links(db, ws2["id"])
    assert len(lks2) == 1
    assert lks2[0]["syllabus_point_id"] == f"sp-{ws2['id']}-CP:1.2"


def test_migrate_validation_400_cases() -> None:
    db = _fresh_db("pt_del_migrate_400")
    syl, _parts, pts = _setup_multipart_syllabus(db)
    sid = syl["id"]
    src_pid = pts["CP:1.1"]["point_id"]

    other = db.create_syllabus("Other Syl", "Physics", status="ready")
    oparts = db.replace_syllabus_parts(other["id"], [{"part_code": "P1", "title": "Optics"}])
    opts = db.replace_part_library_points(other["id"], oparts[0]["id"], [{"code": "1.1", "title": "Waves"}])

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            for bad_target in ("", src_pid, "spt-does-not-exist", opts[0]["point_id"]):
                r = await c.request(
                    "DELETE",
                    f"/api/modules/syllabus/{sid}/points/{src_pid}",
                    json={"mode": "migrate", "target_point_id": bad_target},
                )
                assert r.status_code == 400, f"Expected 400 for target={bad_target!r}, got {r.status_code}"

    asyncio.run(_run())
    # Source point remains intact
    assert any(p["point_id"] == src_pid for p in db.list_syllabus_library_points(sid))


def test_rollback_on_materialize_and_sync_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("pt_del_rollback")
    syl, _parts, pts = _setup_multipart_syllabus(db)
    sid = syl["id"]
    src = pts["CP:1.1"]

    ws = _make_ws(db, "rb-book", "Rollback Book", chapters=[{"chapter_no": "1", "title": "Proof"}])
    syl_library.bind_workspace(ws, sid, db)
    ws_dir = Path(ws["workspace_path"])
    save_mapping(
        ws_dir,
        {
            "coarse_by_syllabus": {"CP:1.1": [{"chapter_no": "1", "section_label": "§1.1", "note": "orig"}]},
            "refined_by_chapter": {
                "1": {
                    "alignments": [{"syllabus_code": "CP:1.1", "point_id": src["point_id"], "kp_id": "KP-1", "title": "T"}],
                    "beyond_syllabus": [],
                }
            },
        },
    )
    db.replace_syllabus_links(
        ws["id"],
        [{"syllabus_point_id": f"sp-{ws['id']}-CP:1.1", "kp_id": "KP-1", "chapter_no": "1", "match_level": "refined_kp", "note": "orig"}],
    )

    sdir = syl_library.syllabus_dir(sid, db)
    orig_syl_json = (sdir / "syllabus.json").read_bytes()
    orig_syl_md = (sdir / "Syllabus_Points.md").read_bytes()
    orig_map = (ws_dir / "parsed" / "mapping.json").read_bytes()
    orig_ws_syl = (ws_dir / "parsed" / "syllabus.json").read_bytes()
    orig_state = (ws_dir / "state.json").read_bytes()
    orig_lib_pts = db.list_syllabus_library_points(sid)
    orig_links = _get_kp_links(db, ws["id"])
    orig_ws_sp = _get_ws_syllabus_points(db, ws["id"])

    def _assert_all_restored() -> None:
        assert db.list_syllabus_library_points(sid) == orig_lib_pts
        assert (db.get_syllabus(sid) or {})["point_count"] == len(orig_lib_pts)
        assert _get_kp_links(db, ws["id"]) == orig_links
        assert _get_ws_syllabus_points(db, ws["id"]) == orig_ws_sp
        assert (sdir / "syllabus.json").read_bytes() == orig_syl_json
        assert (sdir / "Syllabus_Points.md").read_bytes() == orig_syl_md
        assert (ws_dir / "parsed" / "mapping.json").read_bytes() == orig_map
        assert (ws_dir / "parsed" / "syllabus.json").read_bytes() == orig_ws_syl
        assert (ws_dir / "state.json").read_bytes() == orig_state

    # Case 1: materialize_to_workspace fails after DB delete, mapping.json rewrite & kp_links rewrite
    def _boom_mat(*_a: Any, **_kw: Any) -> None:
        raise RuntimeError("materialize failed")

    with monkeypatch.context() as m:
        m.setattr(syl_library, "materialize_to_workspace", _boom_mat)
        async def _call_mat() -> None:
            app = create_app()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
                r = await c.request(
                    "DELETE",
                    f"/api/modules/syllabus/{sid}/points/{src['point_id']}",
                    json={"mode": "unbind"},
                )
                assert r.status_code == 500
        asyncio.run(_call_mat())
    _assert_all_restored()

    # Case 2: sync_syllabus_json_v2 fails after materialize & Syllabus_Points.md write
    def _boom_sync(*_a: Any, **_kw: Any) -> None:
        raise RuntimeError("sync failed")

    with monkeypatch.context() as m:
        m.setattr(syl_library, "sync_syllabus_json_v2", _boom_sync)
        async def _call_sync() -> None:
            app = create_app()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
                r = await c.request(
                    "DELETE",
                    f"/api/modules/syllabus/{sid}/points/{src['point_id']}",
                    json={"mode": "migrate", "target_point_id": pts["CP:1.2"]["point_id"]},
                )
                assert r.status_code == 500
        asyncio.run(_call_sync())
    _assert_all_restored()


def test_legacy_router_compatibility() -> None:
    db = _fresh_db("pt_del_legacy_router")
    syl, _parts, pts = _setup_multipart_syllabus(db)
    sid = syl["id"]
    src_pid = pts["CP:1.1"]["point_id"]
    tgt_pid = pts["CP:1.2"]["point_id"]

    ws = _make_ws(db, "leg-book", "Legacy Route Book", chapters=[{"chapter_no": "1", "title": "Intro"}])
    syl_library.bind_workspace(ws, sid, db)
    save_mapping(
        Path(ws["workspace_path"]),
        {"coarse_by_syllabus": {"CP:1.1": [{"chapter_no": "1", "section_label": "§1.1", "note": ""}]}, "refined_by_chapter": {}},
    )

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as c:
            r_ref = await c.get(f"/api/modules/textbook/syllabi/{sid}/points/{src_pid}/references")
            assert r_ref.status_code == 200
            assert r_ref.json()["total_references"] == 1

            r_del = await c.request(
                "DELETE",
                f"/api/modules/textbook/syllabi/{sid}/points/{src_pid}",
                json={"mode": "migrate", "target_point_id": tgt_pid},
            )
            assert r_del.status_code == 200
            assert r_del.json()["deleted"] is True
            assert r_del.json()["mode"] == "migrate"
            assert r_del.json()["target_point_id"] == tgt_pid

    asyncio.run(_run())
    m = load_mapping(Path(ws["workspace_path"]))
    assert "CP:1.1" not in m["coarse_by_syllabus"]
    assert "CP:1.2" in m["coarse_by_syllabus"]
