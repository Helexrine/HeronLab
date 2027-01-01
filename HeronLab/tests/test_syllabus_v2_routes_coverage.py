"""Tests for M1-4 Phase 2: syllabus.json v2 sync, route validation, route-scoped coverage, M1 materialization, and v2 API routes."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.core import mapping_store
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.jobs import job_manager
from backend.main import create_app
from backend.modules.syllabus import library as syl_library
from backend.modules.syllabus import parser as syl_parser
from backend.modules.syllabus import store
from backend.modules.syllabus.settings import save_syllabus_settings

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


def _make_ws(db: HeronDB, slug: str, title: str = "") -> dict[str, Any]:
    ws_dir = db.get_data_root() / "workspaces" / "textbook" / slug
    for sub in ("raw", "ocr", "parsed", "output"):
        os.makedirs(ws_dir / sub, exist_ok=True)
    return db.create_workspace(
        "textbook", slug, title or slug, "Further Mathematics", ws_dir, ws_dir / "output"
    )


def _create_dummy_llm_profile(db: HeronDB, name: str = "Test LLM") -> dict[str, Any]:
    return db.create_llm_profile(
        {
            "name": name,
            "base_url": "http://127.0.0.1:9999/v1",
            "api_key": "sk-test",
            "model": "test-model",
        }
    )


async def _wait_job(job_id: str) -> dict[str, Any]:
    task = job_manager._tasks.get(job_id)
    if task is not None:
        await task
    rec = job_manager.get(job_id)
    assert rec is not None
    return rec


@pytest.fixture(autouse=True)
def _reset_singleton():
    yield
    reset_db_singleton(None)


def test_syllabus_json_v2_sync_and_v1_compat() -> None:
    db = _fresh_db("syl_v2_json_sync")

    # Legacy v1 syllabus remains readable with default v2 fields
    v1 = store.create_syllabus(db, "Legacy 9MA0", "Mathematics")
    syl_library.save_library_syllabus(
        v1["id"],
        v1["title"],
        "Mathematics",
        [{"code": "1.1", "title": "Proof", "description": "Induction"}],
        "legacy.pdf",
        "done",
        db,
    )
    loaded_v1 = syl_library.load_library_syllabus(v1["id"], db)
    assert loaded_v1 is not None
    assert loaded_v1["schema_version"] == 1
    assert loaded_v1["parts"] == []
    assert loaded_v1["routes"] == []
    assert loaded_v1["active_route"] is None
    assert loaded_v1["route_validation"] is None
    assert len(loaded_v1["points"]) == 1

    # v2 syllabus sync writes authoritative schema_version=2 JSON atomically
    v2 = store.create_syllabus(db, "Edexcel 9FM0", "Further Mathematics")
    sid = v2["id"]
    store.update_syllabus_meta(
        db,
        sid,
        exam_board="Edexcel",
        spec_code="9FM0",
        spec_version="Issue 3",
        route_rules={"min_optional": 2, "max_recommended_optional": 2, "allow_extra_optional": True},
        schema_version=2,
    )
    parts = store.replace_syllabus_parts(
        db,
        sid,
        [
            {
                "part_code": "CP",
                "title": "Core Pure",
                "paper_codes": ["1", "2"],
                "requirement": "compulsory",
                "page_ranges": [{"start_pdf_page": 10, "end_pdf_page": 25, "role": "content"}],
                "sort_order": 0,
            },
            {
                "part_code": "FP1",
                "title": "Further Pure 1",
                "paper_codes": ["3A", "4A"],
                "requirement": "optional",
                "option_group": "opt",
                "page_ranges": [{"start_pdf_page": 26, "end_pdf_page": 35, "role": "content"}],
                "sort_order": 1,
            },
        ],
    )
    cp_id, fp1_id = parts[0]["id"], parts[1]["id"]
    cp_pts = store.replace_part_library_points(
        db,
        sid,
        cp_id,
        [
            {
                "topic_code": "1",
                "topic_title": "Proof",
                "code": "1.1",
                "parent_code": "1",
                "title": "Induction",
                "description": "Construct proofs",
                "guidance": "Series",
                "pdf_pages": [10, 11],
            }
        ],
    )
    store.replace_part_library_points(
        db,
        sid,
        fp1_id,
        [
            {
                "topic_code": "1",
                "topic_title": "Vectors",
                "code": "1.1",
                "title": "Vector product",
                "pdf_pages": [26],
            }
        ],
    )
    route = store.upsert_syllabus_route(db, sid, name="CP+FP1", part_ids=[cp_id, fp1_id], is_active=True)

    # Read-only load_library_syllabus must NOT create directory before sync writes it
    syl_root = db.get_data_root() / "workspaces" / "syllabus"
    assert not (syl_root / "Edexcel 9FM0").exists()
    loaded_before_sync = syl_library.load_library_syllabus(sid, db)
    assert not (syl_root / "Edexcel 9FM0").exists()
    assert loaded_before_sync is not None
    assert loaded_before_sync["schema_version"] == 2
    assert len(loaded_before_sync["points"]) == 2
    assert loaded_before_sync["points"][0]["point_id"] == cp_pts[0]["point_id"]
    assert loaded_before_sync["points"][0]["part_code"] == "CP"

    # Sync writes syllabus.json v2 atomically
    synced = syl_library.sync_syllabus_json_v2(sid, db)
    assert synced["schema_version"] == 2
    assert synced["exam_board"] == "Edexcel"
    assert synced["spec_code"] == "9FM0"
    assert synced["active_route_id"] == route["id"]
    assert len(synced["parts"]) == 2
    assert len(synced["points"]) == 2

    disk_path = syl_library.find_syllabus_dir(sid, db)
    assert disk_path is not None
    disk_json = json.loads((disk_path / "syllabus.json").read_text(encoding="utf-8"))
    assert disk_json["schema_version"] == 2
    assert disk_json["points"][0]["topic_code"] == "1"
    assert disk_json["points"][0]["guidance"] == "Series"
    assert disk_json["points"][0]["pdf_pages"] == [10, 11]
    assert disk_json["points"][0]["part_code"] == "CP"

    # save_library_syllabus rename on v2 keeps schema_version=2 and preserves point_id
    syl_library.save_library_syllabus(
        sid,
        "Edexcel 9FM0 Renamed",
        "Further Mathematics",
        loaded_before_sync["points"],
        None,
        "ready",
        db,
    )
    reloaded = syl_library.load_library_syllabus(sid, db)
    assert reloaded is not None
    assert reloaded["schema_version"] == 2
    assert reloaded["syllabus_title"] == "Edexcel 9FM0 Renamed"
    assert len(reloaded["parts"]) == 2
    assert {p["point_id"] for p in reloaded["points"]} == {p["point_id"] for p in synced["points"]}


def test_route_validation_non_blocking_rules() -> None:
    syllabus = {
        "route_rules": {
            "min_optional": 2,
            "max_recommended_optional": 2,
            "allow_extra_optional": True,
        }
    }
    parts = [
        {"id": "sp-cp", "part_code": "CP", "title": "Core Pure", "requirement": "compulsory"},
        {"id": "sp-fp1", "part_code": "FP1", "title": "Further Pure 1", "requirement": "optional"},
        {
            "id": "sp-fp2",
            "part_code": "FP2",
            "title": "Further Pure 2",
            "requirement": "optional",
            "requires_part_ids": ["sp-fp1"],
        },
        {"id": "sp-fm1", "part_code": "FM1", "title": "Further Mechanics 1", "requirement": "optional"},
        {"id": "sp-d1", "part_code": "D1", "title": "Decision 1", "requirement": "optional"},
    ]

    # Missing compulsory + missing prerequisite (FP2 without FP1) + below min_optional
    res_bad = syl_library.validate_syllabus_route(syllabus, parts, ["sp-fp2"])
    assert res_bad["valid"] is False
    assert res_bad["missing_compulsory"] == ["CP"]
    assert res_bad["missing_prerequisites"] == [
        {
            "part_id": "sp-fp2",
            "part_code": "FP2",
            "requires_part_id": "sp-fp1",
            "requires_part_code": "FP1",
        }
    ]
    assert res_bad["optional_count"] == 1
    assert res_bad["is_over_selected"] is False
    warning_codes = {w["code"] for w in res_bad["warnings"]}
    assert {"missing_compulsory", "missing_prerequisite", "below_min_optional"} <= warning_codes

    # Standard valid route (CP + FP1 + FM1)
    res_ok = syl_library.validate_syllabus_route(syllabus, parts, ["sp-cp", "sp-fp1", "sp-fm1"])
    assert res_ok["valid"] is True
    assert res_ok["warnings"] == []
    assert res_ok["optional_count"] == 2
    assert res_ok["is_over_selected"] is False

    # Over-selected (> 2 optional parts) is non-blocking when allow_extra_optional=True
    res_over = syl_library.validate_syllabus_route(
        syllabus, parts, ["sp-cp", "sp-fp1", "sp-fp2", "sp-fm1"]
    )
    assert res_over["valid"] is True
    assert res_over["is_over_selected"] is True
    assert res_over["optional_count"] == 3
    assert any(
        w["code"] == "over_selected" and w.get("allow_extra_optional") is True
        for w in res_over["warnings"]
    )


def test_dynamic_route_coverage_and_m1_materialization() -> None:
    db = _fresh_db("syl_v2_cov_mat")

    # ---- Multi-part syllabus ----
    syl = store.create_syllabus(db, "Edexcel 9FM0", "Further Mathematics")
    sid = syl["id"]
    store.update_syllabus_meta(
        db,
        sid,
        exam_board="Edexcel",
        spec_code="9FM0",
        route_rules={"min_optional": 2, "max_recommended_optional": 2, "allow_extra_optional": True},
        schema_version=2,
    )
    parts = store.replace_syllabus_parts(
        db,
        sid,
        [
            {"part_code": "CP", "title": "Core Pure", "requirement": "compulsory", "sort_order": 0},
            {"part_code": "FP1", "title": "Further Pure 1", "requirement": "optional", "sort_order": 1},
            {"part_code": "D1", "title": "Decision 1", "requirement": "optional", "sort_order": 2},
        ],
    )
    cp_id, fp1_id, d1_id = parts[0]["id"], parts[1]["id"], parts[2]["id"]
    cp_pts = store.replace_part_library_points(
        db,
        sid,
        cp_id,
        [
            {"code": "1", "title": "Proof"},
            {"code": "1.1", "parent_code": "1", "title": "Induction"},
        ],
    )
    fp1_pts = store.replace_part_library_points(
        db,
        sid,
        fp1_id,
        [{"code": "1.1", "title": "Vectors"}],
    )
    d1_pts = store.replace_part_library_points(
        db,
        sid,
        d1_id,
        [
            {"code": "1.1", "title": "Algorithms"},
            {"code": "1.2", "title": "Graphs"},
        ],
    )
    r_fp1 = store.upsert_syllabus_route(db, sid, name="CP+FP1", part_ids=[cp_id, fp1_id], is_active=True)
    r_d1 = store.upsert_syllabus_route(db, sid, name="CP+D1", part_ids=[cp_id, d1_id], is_active=False)
    syl_library.sync_syllabus_json_v2(sid, db)

    ws = _make_ws(db, "fm-book", "FM Book")
    bind_res = syl_library.bind_workspace(ws, sid, db)
    assert bind_res["point_count"] == 3  # active route CP (2) + FP1 (1)

    local = json.loads((Path(ws["workspace_path"]) / "parsed" / "syllabus.json").read_text(encoding="utf-8"))
    assert local["schema_version"] == 2
    assert local["route_id"] == r_fp1["id"]
    by_code_local = {p["code"]: p for p in local["points"]}
    assert set(by_code_local.keys()) == {"CP:1", "CP:1.1", "FP1:1.1"}
    assert by_code_local["CP:1.1"]["parent_code"] == "CP:1"
    assert by_code_local["CP:1.1"]["point_id"] == cp_pts[1]["point_id"]
    assert by_code_local["FP1:1.1"]["point_id"] == fp1_pts[0]["point_id"]
    assert by_code_local["FP1:1.1"]["part_id"] == fp1_id
    assert by_code_local["FP1:1.1"]["part_code"] == "FP1"

    # Record authoritative knowledge_mappings using immutable point_id (ADR-007)
    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_toc",
                "source_workspace_id": ws["id"],
                "source_id": f"tbtoc-{ws['id']}-3",
                "source_version": "",
                "source_chapter_no": "3",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": fp1_pts[0]["point_id"],
                "match_level": "coarse",
                "role": "primary",
                "status": "suggested",
                "evidence": {"workspace_title": ws["title"], "chapter_no": "3"},
            },
            {
                "source_type": "textbook_kp",
                "source_workspace_id": ws["id"],
                "source_id": f"tbkp-{ws['id']}-1-kp-1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": cp_pts[1]["point_id"],
                "match_level": "refined",
                "role": "primary",
                "status": "confirmed",
                "evidence": {"workspace_title": ws["title"], "chapter_no": "1", "kp_id": "kp-1"},
            },
            {
                "source_type": "textbook_kp",
                "source_workspace_id": ws["id"],
                "source_id": f"tbkp-{ws['id']}-1-kp-d1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": d1_pts[0]["point_id"],
                "match_level": "refined",
                "role": "primary",
                "status": "suggested",
                "evidence": {"workspace_title": ws["title"], "chapter_no": "1", "kp_id": "kp-d1"},
            },
            # Legacy bare code must NOT match multi-part points
            {
                "source_type": "textbook_toc",
                "source_workspace_id": ws["id"],
                "source_id": f"tbtoc-{ws['id']}-9",
                "source_version": "",
                "source_chapter_no": "9",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": "1.1",
                "match_level": "coarse",
                "role": "primary",
                "status": "suggested",
                "evidence": {"workspace_title": ws["title"], "chapter_no": "9"},
            },
        ],
    )

    cov_fp1 = syl_library.compute_cross_book_coverage(sid, db)
    assert cov_fp1["route_id"] == r_fp1["id"]
    assert cov_fp1["total"] == 3
    assert cov_fp1["refined"] == 1
    assert cov_fp1["coarse"] == 1
    assert cov_fp1["covered"] == 2
    assert cov_fp1["uncovered"] == 1
    assert [p["part_code"] for p in cov_fp1["parts"]] == ["CP", "FP1"]

    cov_d1 = syl_library.compute_cross_book_coverage(sid, db, route_id=r_d1["id"])
    assert cov_d1["route_id"] == r_d1["id"]
    assert cov_d1["total"] == 4  # CP (2) + D1 (2)
    assert cov_d1["refined"] == 2  # CP:1.1 + D1:1.1
    assert cov_d1["coarse"] == 0
    assert cov_d1["uncovered"] == 2
    d1_part_cov = next(p for p in cov_d1["parts"] if p["part_code"] == "D1")
    assert d1_part_cov["points"][0]["point_id"] == d1_pts[0]["point_id"]
    assert d1_part_cov["points"][0]["status"] == "refined"
    assert d1_part_cov["points"][1]["status"] == "uncovered"

    # ---- Single-part v2 syllabus keeps raw code and matches bare code ----
    single = store.create_syllabus(db, "Single Part V2", "Physics")
    sp_parts = store.replace_syllabus_parts(
        db,
        single["id"],
        [{"part_code": "P1", "title": "Paper 1", "requirement": "compulsory", "sort_order": 0}],
    )
    single_pts = store.replace_part_library_points(
        db,
        single["id"], sp_parts[0]["id"], [{"code": "1.1", "title": "Kinematics"}]
    )
    syl_library.sync_syllabus_json_v2(single["id"], db)
    ws_single = _make_ws(db, "phys-book", "Phys Book")
    syl_library.bind_workspace(ws_single, single["id"], db)
    single_local = json.loads(
        (Path(ws_single["workspace_path"]) / "parsed" / "syllabus.json").read_text(encoding="utf-8")
    )
    assert single_local["points"][0]["code"] == "1.1"
    assert single_local["points"][0]["point_id"].startswith("spt-")

    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_toc",
                "source_workspace_id": ws_single["id"],
                "source_id": f"tbtoc-{ws_single['id']}-1",
                "source_version": "",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": single["id"],
                "target_id": single_pts[0]["point_id"],
                "match_level": "coarse",
                "role": "primary",
                "status": "suggested",
                "evidence": {"workspace_title": ws_single["title"], "chapter_no": "1"},
            }
        ],
    )
    single_cov = syl_library.compute_cross_book_coverage(single["id"], db)
    assert single_cov["total"] == 1
    assert single_cov["coarse"] == 1
    assert single_cov["refined"] == 0
    assert single_cov["uncovered"] == 0


def test_v2_api_endpoints_and_partial_part_extract(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("syl_v2_api")
    llm = _create_dummy_llm_profile(db)
    save_syllabus_settings({"extract_profile_id": llm["id"]}, db)

    syl = store.create_syllabus(db, "Edexcel 9FM0 API", "Further Mathematics")
    sid = syl["id"]

    async def fake_analyze(
        raw_md: str,
        pdf_path: Path | None = None,
        llm_profile: Any = None,
        use_llm: bool = True,
        on_progress: Any = None,
    ) -> dict[str, Any]:
        # Intentionally unsorted order to verify requires_part_codes mapping by part_code
        return {
            "exam_board": "Edexcel",
            "spec_code": "9FM0",
            "spec_version": "Issue 3",
            "route_rules": {"min_optional": 2, "max_recommended_optional": 2, "allow_extra_optional": True},
            "parts": [
                {
                    "part_code": "FP2",
                    "title": "Further Pure 2",
                    "paper_codes": ["4A"],
                    "requirement": "optional",
                    "option_group": "opt",
                    "requires_part_codes": ["FP1"],
                    "page_ranges": [{"start_pdf_page": 41, "end_pdf_page": 50, "role": "content"}],
                    "preview_text": "FP2 preview",
                    "sort_order": 2,
                },
                {
                    "part_code": "CP",
                    "title": "Core Pure",
                    "paper_codes": ["1", "2"],
                    "requirement": "compulsory",
                    "option_group": "",
                    "requires_part_codes": [],
                    "page_ranges": [{"start_pdf_page": 10, "end_pdf_page": 25, "role": "content"}],
                    "preview_text": "CP preview",
                    "sort_order": 0,
                },
                {
                    "part_code": "FP1",
                    "title": "Further Pure 1",
                    "paper_codes": ["3A"],
                    "requirement": "optional",
                    "option_group": "opt",
                    "requires_part_codes": [],
                    "page_ranges": [{"start_pdf_page": 26, "end_pdf_page": 40, "role": "content"}],
                    "preview_text": "FP1 preview",
                    "sort_order": 1,
                },
            ],
            "excluded_sections": [{"title": "Appendix 2: Notation"}],
            "warnings": ["Offset +4 detected"],
        }

    extract_calls: list[str] = []
    cp_runs = 0

    async def fake_extract_part(
        raw_md: str,
        part: dict[str, Any],
        llm_profile: Any = None,
        on_progress: Any = None,
    ) -> dict[str, Any]:
        nonlocal cp_runs
        pcode = part["part_code"]
        extract_calls.append(pcode)
        if pcode == "CP":
            cp_runs += 1
            return {
                "part_id": part["id"],
                "part_code": pcode,
                "points": [
                    {
                        "topic_code": "1",
                        "topic_title": "Proof",
                        "code": "1.1",
                        "title": "Induction",
                        "description": "Updated" if cp_runs > 1 else "Initial",
                        "guidance": "",
                        "pdf_pages": [10],
                    }
                ],
                "cleaned_markdown": f"## {pcode}\n- 1.1 Induction",
                "appendix_markdown": "",
                "warnings": ["cp warn"] if cp_runs > 1 else [],
            }
        return {
            "part_id": part["id"],
            "part_code": pcode,
            "points": [
                {
                    "topic_code": "1",
                    "topic_title": pcode,
                    "code": "1.1",
                    "title": f"{pcode} Topic",
                    "description": "Desc",
                    "guidance": "",
                    "pdf_pages": [26],
                }
            ],
            "cleaned_markdown": f"## {pcode}\n- 1.1 {pcode} Topic",
            "appendix_markdown": "### Glossary\n- Graph",
            "warnings": [],
        }

    def fake_render_md(
        syllabus: dict[str, Any],
        parts: list[dict[str, Any]],
        points: list[dict[str, Any]],
        part_markdowns: dict[str, dict[str, str]] | None = None,
    ) -> str:
        sections = [f"# {syllabus.get('title', '')}"]
        for p in parts:
            pm = (part_markdowns or {}).get(p["id"]) or {}
            sections.append(pm.get("cleaned_markdown") or f"## {p['part_code']}")
            if pm.get("appendix_markdown"):
                sections.append(pm["appendix_markdown"])
        return "\n\n".join(sections)

    def fake_preview(raw_md: str, pdf_page: int, max_chars: int = 1200) -> dict[str, Any]:
        return {"pdf_page": pdf_page, "exists": pdf_page == 10, "text": "Page 10 text"[:max_chars]}

    monkeypatch.setattr(syl_parser, "analyze_syllabus_parts", fake_analyze, raising=False)
    monkeypatch.setattr(syl_parser, "extract_part_points", fake_extract_part, raising=False)
    monkeypatch.setattr(syl_parser, "render_syllabus_v2_markdown", fake_render_md, raising=False)
    monkeypatch.setattr(syl_parser, "get_pdf_page_preview", fake_preview, raising=False)

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://heron.local"
        ) as c:
            # page-preview before raw.md exists -> 400 and does NOT create directory
            syl_root = db.get_data_root() / "workspaces" / "syllabus"
            r_prev_missing = await c.get(f"/api/modules/syllabus/{sid}/page-preview?pdf_page=10")
            assert r_prev_missing.status_code == 400
            assert not (syl_root / "Edexcel 9FM0 API").exists()

            # Write raw.md
            sdir = syl_library.syllabus_dir(sid, db)
            (sdir / "raw.md").write_text('<a id="p0010"></a>\nPage 10 text', encoding="utf-8")

            # page-preview
            r_prev = await c.get(f"/api/modules/syllabus/{sid}/page-preview?pdf_page=10")
            assert r_prev.status_code == 200
            assert r_prev.json() == {"pdf_page": 10, "exists": True, "text": "Page 10 text"}

            # analyze-parts maps requires_part_codes -> requires_part_ids and creates default route
            r_an = await c.post(f"/api/modules/syllabus/{sid}/analyze-parts", json={})
            assert r_an.status_code == 200
            an_data = r_an.json()
            assert an_data["meta"]["schema_version"] == 2
            assert an_data["excluded_sections"] == [{"title": "Appendix 2: Notation"}]
            assert an_data["warnings"] == ["Offset +4 detected"]
            parts_by_code = {p["part_code"]: p for p in an_data["parts"]}
            assert parts_by_code["FP2"]["requires_part_ids"] == [parts_by_code["FP1"]["id"]]
            assert parts_by_code["CP"]["preview_text"] == "CP preview"
            assert len(an_data["routes"]) == 1
            assert an_data["routes"][0]["is_active"] is True

            # GET /parts & PUT /parts
            r_gp = await c.get(f"/api/modules/syllabus/{sid}/parts")
            assert r_gp.status_code == 200
            assert len(r_gp.json()["parts"]) == 3

            edited_parts = [
                {
                    "id": p["id"],
                    "part_code": p["part_code"],
                    "title": p["title"],
                    "paper_codes": p["paper_codes"],
                    "requirement": p["requirement"],
                    "option_group": p["option_group"],
                    "requires_part_ids": p["requires_part_ids"],
                    "page_ranges": p["page_ranges"],
                    "sort_order": p["sort_order"],
                }
                for p in an_data["parts"]
            ]
            r_pp = await c.put(
                f"/api/modules/syllabus/{sid}/parts",
                json={
                    "exam_board": "Edexcel",
                    "spec_code": "9FM0",
                    "spec_version": "Issue 4",
                    "route_rules": an_data["meta"]["route_rules"],
                    "parts": edited_parts,
                },
            )
            assert r_pp.status_code == 200
            assert r_pp.json()["meta"]["spec_version"] == "Issue 4"

            # Full v2 extract via POST /extract
            r_ext_all = await c.post(f"/api/modules/syllabus/{sid}/extract", json={})
            assert r_ext_all.status_code == 200
            job_all = await _wait_job(r_ext_all.json()["id"])
            assert job_all["status"] == "done"
            assert (store.get_syllabus(db, sid) or {})["status"] == "ready"
            assert job_all["result"]["point_count"] == 3

            cp_id = parts_by_code["CP"]["id"]
            fp1_id = parts_by_code["FP1"]["id"]
            fp2_id = parts_by_code["FP2"]["id"]
            cp_pid_before = store.list_syllabus_library_points(db, sid, part_id=cp_id)[0]["point_id"]
            fp1_pid_before = store.list_syllabus_library_points(db, sid, part_id=fp1_id)[0]["point_id"]

            # Partial rerun of CP only -> preserves CP point_id and leaves FP1/FP2 untouched
            extract_calls.clear()
            r_ext_cp = await c.post(f"/api/modules/syllabus/{sid}/parts/{cp_id}/extract", json={})
            assert r_ext_cp.status_code == 200
            job_cp = await _wait_job(r_ext_cp.json()["id"])
            assert job_cp["status"] == "done"
            assert extract_calls == ["CP"]
            assert job_cp["result"]["warnings"] == ["cp warn"]
            cp_pt_after = store.list_syllabus_library_points(db, sid, part_id=cp_id)[0]
            assert cp_pt_after["point_id"] == cp_pid_before
            assert cp_pt_after["description"] == "Updated"
            assert store.list_syllabus_library_points(db, sid, part_id=fp1_id)[0]["point_id"] == fp1_pid_before

            # Rendered Syllabus_Points.md retains other parts' appendix markdown
            rendered_md = (sdir / "Syllabus_Points.md").read_text(encoding="utf-8")
            assert "## CP" in rendered_md
            assert "### Glossary" in rendered_md

            # Routes CRUD + activate + non-blocking prerequisite warning
            r_rt_create = await c.post(
                f"/api/modules/syllabus/{sid}/routes",
                json={"name": "Invalid FP2 Route", "part_ids": [cp_id, fp2_id], "is_active": False},
            )
            assert r_rt_create.status_code == 200
            rt_bad = r_rt_create.json()
            assert rt_bad["validation"]["valid"] is False
            assert rt_bad["validation"]["missing_prerequisites"][0]["requires_part_code"] == "FP1"
            rt_bad_id = rt_bad["route"]["id"]

            r_rt_upd = await c.put(
                f"/api/modules/syllabus/{sid}/routes/{rt_bad_id}",
                json={"name": "Valid CP+FP1+FP2", "part_ids": [cp_id, fp1_id, fp2_id], "is_active": False},
            )
            assert r_rt_upd.status_code == 200
            assert r_rt_upd.json()["validation"]["valid"] is True

            r_rt_act = await c.post(f"/api/modules/syllabus/{sid}/routes/{rt_bad_id}/activate")
            assert r_rt_act.status_code == 200
            assert r_rt_act.json()["route"]["is_active"] is True

            r_rt_list = await c.get(f"/api/modules/syllabus/{sid}/routes")
            assert r_rt_list.status_code == 200
            assert r_rt_list.json()["active_route_id"] == rt_bad_id

            # Coverage with explicit invalid route_id -> 404
            assert (await c.get(f"/api/modules/syllabus/{sid}/coverage?route_id=srt-missing")).status_code == 404
            r_cov = await c.get(f"/api/modules/syllabus/{sid}/coverage?route_id={rt_bad_id}")
            assert r_cov.status_code == 200
            assert r_cov.json()["route_id"] == rt_bad_id
            assert r_cov.json()["total"] == 3

            # Delete route
            r_rt_del = await c.delete(f"/api/modules/syllabus/{sid}/routes/{rt_bad_id}")
            assert r_rt_del.status_code == 200
            assert r_rt_del.json()["deleted"] is True

    asyncio.run(_run())
