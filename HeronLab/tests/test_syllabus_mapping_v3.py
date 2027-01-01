"""Tests for M2-3: syllabus mapping engine, per-book coverage, status patching, stale recompute, and outline publish."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.core import llm_client as llm_mod
from backend.core import mapping_store
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.jobs import job_manager
from backend.main import create_app
from backend.modules.syllabus import library as syl_library
from backend.modules.syllabus import mapper as syl_mapper
from backend.modules.syllabus import store
from backend.modules.syllabus.settings import (
    get_syllabus_settings,
    resolve_mapping_profile_id,
    save_syllabus_settings,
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


def _make_llm(db: HeronDB, name: str) -> dict[str, Any]:
    return db.create_llm_profile(
        {
            "name": name,
            "base_url": "http://127.0.0.1:9999/v1",
            "api_key": "sk-test",
            "model": f"model-{name}",
        }
    )


def _make_textbook(
    db: HeronDB,
    slug: str,
    title: str,
    *,
    toc: list[dict[str, Any]] | None = None,
    refined_chapters: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    ws_dir = db.get_data_root() / "workspaces" / "textbook" / slug
    for sub in ("raw", "ocr", "parsed", "parsed/kp", "output"):
        os.makedirs(ws_dir / sub, exist_ok=True)
    if toc is not None:
        (ws_dir / "parsed" / "toc.json").write_text(
            json.dumps({"chapters": toc}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    chapters_state: dict[str, Any] = {}
    if refined_chapters:
        for ch_no, payload in refined_chapters.items():
            padded = ch_no.zfill(2) if ch_no.isdigit() else ch_no
            (ws_dir / "parsed" / "kp" / f"ch{padded}.json").write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            chapters_state[ch_no] = {
                "status": "done",
                "version": int(payload.get("version") or 1),
                "output_rel_path": f"chapters/ch{padded}/Chapter{padded}_Refinement.md",
                "title": payload.get("title") or f"Chapter {ch_no}",
            }
    (ws_dir / "state.json").write_text(
        json.dumps({"chapters": chapters_state}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return db.create_workspace(
        "textbook", slug, title, "Further Mathematics", ws_dir, ws_dir / "output"
    )


def _make_v2_syllabus(db: HeronDB, title: str = "Edexcel 9FM0") -> tuple[str, dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    syl = store.create_syllabus(db, title, "Further Mathematics", status="ready")
    sid = syl["id"]
    store.update_syllabus_meta(db, sid, exam_board="Edexcel", spec_code="9FM0", schema_version=2)
    parts = store.replace_syllabus_parts(
        db,
        sid,
        [
            {"part_code": "CP", "title": "Core Pure", "requirement": "compulsory", "sort_order": 0},
            {"part_code": "FP1", "title": "Further Pure 1", "requirement": "optional", "sort_order": 1},
        ],
    )
    parts_by_code = {p["part_code"]: p for p in parts}
    cp_pts = store.replace_part_library_points(
        db,
        sid,
        parts_by_code["CP"]["id"],
        [
            {"code": "1.1", "title": "Proof by induction", "description": "Series proofs"},
            {"code": "1.2", "title": "Complex numbers", "description": "Argand plane"},
        ],
    )
    fp1_pts = store.replace_part_library_points(
        db,
        sid,
        parts_by_code["FP1"]["id"],
        [
            {"code": "1.1", "title": "Vector product", "description": "Cross product"},
        ],
    )
    pts_map = {
        "CP:1.1": cp_pts[0],
        "CP:1.2": cp_pts[1],
        "FP1:1.1": fp1_pts[0],
    }
    store.upsert_syllabus_route(
        db,
        sid, name="CP+FP1", part_ids=[parts_by_code["CP"]["id"], parts_by_code["FP1"]["id"]], is_active=True
    )
    syl_library.sync_syllabus_json_v2(sid, db)
    return sid, parts_by_code, pts_map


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


def test_mapping_profile_settings_fallback_and_independence() -> None:
    db = _fresh_db("m2_syl_settings")
    p_tb = _make_llm(db, "tb-default")
    p_ext = _make_llm(db, "ext")
    p_map = _make_llm(db, "map")
    p_exp = _make_llm(db, "exp")

    # Never saved syllabus settings -> falls back to textbook defaults, mapping_profile_id is ""
    db.save_tool_settings("textbook", {"default_ocr_profile_id": "ocr-tb", "toc_profile_id": p_tb["id"]})
    cfg0 = get_syllabus_settings(db)
    assert cfg0 == {
        "default_ocr_profile_id": "ocr-tb",
        "extract_profile_id": p_tb["id"],
        "mapping_profile_id": "",
        "auto_confirm": "on",
    }
    assert resolve_mapping_profile_id("", db) == p_tb["id"]
    assert resolve_mapping_profile_id(p_exp["id"], db) == p_exp["id"]

    # After first save with explicit empty mapping_profile_id -> independent from textbook, falls back to extract
    save_syllabus_settings({"default_ocr_profile_id": "", "extract_profile_id": p_ext["id"], "mapping_profile_id": ""}, db)
    db.save_tool_settings("textbook", {"default_ocr_profile_id": "ocr-new", "toc_profile_id": "other"})
    cfg1 = get_syllabus_settings(db)
    assert cfg1["default_ocr_profile_id"] == ""
    assert cfg1["extract_profile_id"] == p_ext["id"]
    assert cfg1["mapping_profile_id"] == ""
    assert resolve_mapping_profile_id("", db) == p_ext["id"]

    # Dedicated mapping_profile_id takes precedence over extract_profile_id; explicit wins over all
    save_syllabus_settings({"mapping_profile_id": p_map["id"]}, db)
    assert resolve_mapping_profile_id("", db) == p_map["id"]
    assert resolve_mapping_profile_id(p_exp["id"], db) == p_exp["id"]

    # Legacy saved settings row without mapping_profile_id key still works cleanly
    db.save_tool_settings("syllabus", {"default_ocr_profile_id": "ocr-x", "extract_profile_id": p_ext["id"]})
    cfg_legacy = get_syllabus_settings(db)
    assert cfg_legacy["mapping_profile_id"] == ""
    assert resolve_mapping_profile_id("", db) == p_ext["id"]


def test_available_books_multibook_mapping_coverage_and_patch(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("m2_syl_map_cov")
    llm = _make_llm(db, "mapper")
    save_syllabus_settings({"extract_profile_id": llm["id"], "mapping_profile_id": llm["id"]}, db)

    sid, _parts, pts = _make_v2_syllabus(db)
    cp11 = pts["CP:1.1"]["point_id"]
    cp12 = pts["CP:1.2"]["point_id"]
    fp11 = pts["FP1:1.1"]["point_id"]

    # Two unbound textbook workspaces (ADR-007: no syllabus_id binding required)
    ws1 = _make_textbook(
        db,
        "book-a",
        "Core Pure Book A",
        toc=[
            {"chapter_no": "1", "title": "Proof", "start_page": 1, "end_page": 20, "sections": ["1.1 Induction"]},
            {"chapter_no": "2", "title": "Complex Numbers", "start_page": 21, "end_page": 45, "sections": ["2.1 Argand"]},
        ],
        refined_chapters={
            "1": {
                "version": 1,
                "source_version": "v1",
                "title": "Proof",
                "knowledge_points": [
                    {
                        "id": "KP-A-1.1",
                        "source_id": "tbkp-booka-1-KP-A-1.1",
                        "source_version": "v1",
                        "title": "Mathematical Induction",
                        "pages": ["5", "6"],
                        "core_statement": "Prove P(n) by induction.",
                    }
                ],
            }
        },
    )
    ws2 = _make_textbook(
        db,
        "book-b",
        "Vectors Book B",
        toc=[
            {"chapter_no": "3", "title": "Vectors & Induction", "start_page": 50, "end_page": 80, "sections": ["3.1 Cross"]},
        ],
        refined_chapters={
            "3": {
                "version": 2,
                "title": "Vectors & Induction",
                "knowledge_points": [
                    {
                        "id": "KP-B-3.1",
                        "title": "Cross Product",
                        "pages": ["55"],
                        "core_statement": "Vector cross product.",
                    }
                ],
            }
        },
    )

    llm_calls: list[str] = []

    async def fake_chat_json(self, **kwargs):
        label = str(kwargs.get("label") or "")
        llm_calls.append(label)
        if "Coarse Map (Core Pure Book A)" in label:
            return {
                "matches": [
                    {"point_id": cp11, "chapter_no": "1", "section_label": "§1.1 Induction", "role": "primary", "note": "A ch1"},
                    {"point_id": cp12, "chapter_no": "2", "section_label": "§2.1 Argand", "role": "primary", "note": "A ch2"},
                ]
            }
        if "Refine Map (Core Pure Book A Ch.1)" in label:
            return {
                "alignments": [
                    {"point_id": cp11, "kp_id": "KP-A-1.1", "role": "primary", "note": "Exact induction proof"},
                ]
            }
        if "Coarse Map (Vectors Book B)" in label:
            return {
                "matches": [
                    {"point_id": cp11, "chapter_no": "3", "section_label": "§3.0 Intro", "role": "secondary", "note": "B recap"},
                ]
            }
        if "Refine Map (Vectors Book B Ch.3)" in label:
            return {
                "alignments": [
                    {"point_id": fp11, "kp_id": "KP-B-3.1", "role": "primary", "note": "Exact cross product"},
                ]
            }
        return {}

    monkeypatch.setattr(llm_mod.LLMClient, "chat_json", fake_chat_json)

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            # 1. both unbound books offer their contents and refined chapters as material
            r_books = await c.get("/api/materials/textbook/chapter_point/containers")
            assert {b["id"] for b in r_books.json()["containers"]} == {ws1["id"], ws2["id"]}
            r_units = await c.get(f"/api/materials/textbook/chapter_point/containers/{ws1['id']}/units")
            assert [(u["key"], u["state"], u["item_count"]) for u in r_units.json()] == [
                ("1", "ready", 1), ("", "unavailable", 0),
            ]
            r_toc = await c.get(f"/api/materials/textbook/chapter/containers/{ws1['id']}/units")
            assert [(u["key"], u["item_count"]) for u in r_toc.json()] == [("toc", 2)]
            r_sum = await c.get(f"/api/modules/syllabus/{sid}/mapping/summary")
            assert r_sum.json()["total"] == 0 and not any(u["asked"] for u in r_sum.json()["units"])

            # 2. Run multi-book mapping (mode="both")
            r_run = await c.post(
                f"/api/modules/syllabus/{sid}/mappings/run",
                json={"workspace_ids": [ws1["id"], ws2["id"]], "mode": "both"},
            )
            assert r_run.status_code == 200
            job = await _wait_job(r_run.json()["id"])
            assert job["status"] == "done"
            assert job["result"]["total_created"] == 5

            # 3. Verify stable IDs & rich evidence stored in knowledge_mappings
            r_maps = await c.get(f"/api/modules/syllabus/{sid}/mappings")
            assert r_maps.status_code == 200
            all_items = r_maps.json()["items"]
            assert len(all_items) == 5

            coarse_a_cp12 = next(m for m in all_items if m["source_id"] == f"tbtoc-{ws1['id']}-2" and m["target_id"] == cp12)
            assert coarse_a_cp12["source_type"] == "textbook_toc"
            assert coarse_a_cp12["source_version"] == ""
            assert coarse_a_cp12["match_level"] == "coarse"

            ref_a_cp11 = next(m for m in all_items if m["source_id"] == "tbkp-booka-1-KP-A-1.1")
            assert ref_a_cp11["source_type"] == "textbook_kp"
            assert ref_a_cp11["source_version"] == "v1"
            assert ref_a_cp11["match_level"] == "refined"
            assert ref_a_cp11["evidence"]["workspace_title"] == "Core Pure Book A"
            assert ref_a_cp11["evidence"]["book_code"] == "BOOK-A"
            assert ref_a_cp11["evidence"]["chapter_no"] == "1"
            assert ref_a_cp11["evidence"]["chapter_title"] == "Proof"
            assert ref_a_cp11["evidence"]["kp_id"] == "KP-A-1.1"
            assert ref_a_cp11["evidence"]["kp_title"] == "Mathematical Induction"
            assert ref_a_cp11["evidence"]["pages"] == ["5", "6"]
            assert "[[Chapter01_Refinement#Mathematical Induction|" in ref_a_cp11["evidence"]["obsidian_link"]
            assert ref_a_cp11["evidence"]["note"] == "Exact induction proof"

            # Fallback stable ID when KP JSON omits source_id / source_version
            ref_b_fp11 = next(m for m in all_items if m["target_id"] == fp11)
            assert ref_b_fp11["source_id"] == f"tbkp-{ws2['id']}-3-KP-B-3.1"
            assert ref_b_fp11["source_version"] == "v2"

            # 4. PATCH single mapping status & role (plus 404 cross-syllabus guard)
            r_patch = await c.patch(
                f"/api/modules/syllabus/{sid}/mappings/{ref_a_cp11['id']}",
                json={"status": "confirmed", "role": "primary"},
            )
            assert r_patch.status_code == 200
            assert r_patch.json()["status"] == "confirmed"

            # Reject coarse_a_cp12 -> should be excluded from covered counts!
            r_rej = await c.patch(
                f"/api/modules/syllabus/{sid}/mappings/{coarse_a_cp12['id']}",
                json={"status": "rejected", "role": "example"},
            )
            assert r_rej.status_code == 200
            assert r_rej.json()["status"] == "rejected"
            assert r_rej.json()["role"] == "example"

            other_syl = store.create_syllabus(db, "Other", "Physics")
            assert (
                await c.patch(
                    f"/api/modules/syllabus/{other_syl['id']}/mappings/{ref_a_cp11['id']}",
                    json={"status": "suggested"},
                )
            ).status_code == 404

            # 5. Query filters on GET /mappings
            assert (await c.get(f"/api/modules/syllabus/{sid}/mappings?status=bad")).status_code == 400
            assert (await c.get(f"/api/modules/syllabus/{sid}/mappings?match_level=bad")).status_code == 400
            assert (await c.get(f"/api/modules/syllabus/{sid}/mappings?route_id=srt-missing")).status_code == 404
            r_filt = await c.get(
                f"/api/modules/syllabus/{sid}/mappings?workspace_id={ws1['id']}&status=confirmed&match_level=refined"
            )
            assert r_filt.status_code == 200
            assert [m["id"] for m in r_filt.json()["items"]] == [ref_a_cp11["id"]]

            # 6. Per-book independent coverage & rejected exclusion
            r_cov = await c.get(f"/api/modules/syllabus/{sid}/coverage")
            assert r_cov.status_code == 200
            cov = r_cov.json()
            assert cov["total"] == 3
            assert cov["refined"] == 2  # CP:1.1 & FP1:1.1
            assert cov["coarse"] == 0
            assert cov["covered"] == 2
            assert cov["uncovered"] == 1  # CP:1.2 only has a rejected mapping!
            assert cov["status_counts"] == {"suggested": 3, "confirmed": 1, "stale": 0, "rejected": 1}
            assert cov["stale_count"] == 0

            cp_part = next(p for p in cov["parts"] if p["part_code"] == "CP")
            assert cp_part["status_counts"] == {"suggested": 2, "confirmed": 1, "stale": 0, "rejected": 1}
            by_pid = {p["point_id"]: p for p in cov["points"]}
            # CP:1.1 has independent entries from both Book A (confirmed refined + suggested coarse) and Book B (suggested coarse)
            cp11_ev = by_pid[cp11]["books_evidence"]
            assert len(cp11_ev) == 3
            statuses_by_ws = {(e["workspace_id"], e["match_level"]): e["status"] for e in cp11_ev}
            assert statuses_by_ws[(ws1["id"], "refined")] == "confirmed"
            assert statuses_by_ws[(ws1["id"], "coarse")] == "suggested"
            assert statuses_by_ws[(ws2["id"], "coarse")] == "suggested"
            # CP:1.2 is uncovered, covered_by excludes rejected, books_evidence retains rejected for review
            assert by_pid[cp12]["status"] == "uncovered"
            assert by_pid[cp12]["covered_by"] == []
            assert len(by_pid[cp12]["books_evidence"]) == 1
            assert by_pid[cp12]["books_evidence"][0]["status"] == "rejected"

    asyncio.run(_run())


def test_recompute_stale_never_revives_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("m2_syl_stale")
    llm = _make_llm(db, "mapper")
    save_syllabus_settings({"mapping_profile_id": llm["id"]}, db)

    sid, _parts, pts = _make_v2_syllabus(db)
    cp11 = pts["CP:1.1"]["point_id"]
    cp12 = pts["CP:1.2"]["point_id"]

    ws = _make_textbook(
        db,
        "stale-book",
        "Stale Book",
        toc=[
            {"chapter_no": "1", "title": "Ch1"},
            {"chapter_no": "2", "title": "Ch2"},
        ],
        refined_chapters={
            "1": {
                "version": 2,
                "source_version": "v2",
                "title": "Ch1 Updated",
                "knowledge_points": [
                    {
                        "id": "KP-1",
                        "source_id": "tbkp-stale-1-KP-1",
                        "source_version": "v2",
                        "title": "Induction v2",
                        "pages": ["10"],
                    },
                    {
                        "id": "KP-2",
                        "source_id": "tbkp-stale-1-KP-2",
                        "source_version": "v2",
                        "title": "Rejected KP",
                        "pages": ["12"],
                    },
                ],
            },
            "2": {
                "version": 1,
                "source_version": "v1",
                "title": "Ch2 Untouched",
                "knowledge_points": [
                    {
                        "id": "KP-3",
                        "source_id": "tbkp-stale-2-KP-3",
                        "source_version": "v1",
                        "title": "Complex v1",
                        "pages": ["30"],
                    }
                ],
            },
        },
    )

    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": ws["id"],
                "source_id": "tbkp-stale-1-KP-1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": cp11,
                "match_level": "refined",
                "role": "primary",
                "status": "confirmed",
                "evidence": {},
            },
            {
                "source_type": "textbook_kp",
                "source_workspace_id": ws["id"],
                "source_id": "tbkp-stale-1-KP-2",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": cp11,
                "match_level": "refined",
                "role": "secondary",
                "status": "rejected",
                "evidence": {},
            },
            {
                "source_type": "textbook_kp",
                "source_workspace_id": ws["id"],
                "source_id": "tbkp-stale-2-KP-3",
                "source_version": "v1",
                "source_chapter_no": "2",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": cp12,
                "match_level": "refined",
                "role": "primary",
                "status": "confirmed",
                "evidence": {},
            },
        ],
    )
    stale_n = mapping_store.mark_chapter_mappings_stale(
        db, ws["id"], "1", current_version="v2", source_types=("textbook_kp",)
    )
    assert stale_n == 1

    called_labels: list[str] = []

    async def fake_chat_json(self, **kwargs):
        called_labels.append(str(kwargs.get("label") or ""))
        return {
            "alignments": [
                {"point_id": cp11, "kp_id": "KP-1", "role": "primary", "note": "v2 refresh"},
                {"point_id": cp11, "kp_id": "KP-2", "role": "secondary", "note": "should stay rejected"},
            ]
        }

    monkeypatch.setattr(llm_mod.LLMClient, "chat_json", fake_chat_json)

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r = await c.post(f"/api/modules/syllabus/{sid}/mappings/recompute-stale", json={})
            assert r.status_code == 200
            job = await _wait_job(r.json()["id"])
            assert job["status"] == "done"
            assert job["result"]["recomputed_groups"] == 1
            assert job["result"]["remaining_stale"] == 0

    asyncio.run(_run())
    assert called_labels == ["Refine Map (Stale Book Ch.1)"]

    rows = {
        r["source_id"]: r
        for r in mapping_store.list_by_target(db, target_type="syllabus_point", target_scope_id=sid)
    }
    assert rows["tbkp-stale-1-KP-1"]["source_version"] == "v2"
    assert rows["tbkp-stale-1-KP-1"]["status"] == "suggested"
    assert rows["tbkp-stale-1-KP-2"]["status"] == "rejected"  # NEVER revived!
    assert rows["tbkp-stale-2-KP-3"]["status"] == "confirmed"  # Untouched chapter!


def test_publish_syllabus_outline_manifest_and_vault() -> None:
    db = _fresh_db("m2_syl_publish")
    vault_dir = TMP_ROOT / "m2_syl_publish" / "obsidian_vault"
    os.makedirs(vault_dir, exist_ok=True)
    db.set_global_setting("obsidian_vault_path", str(vault_dir))

    sid, _parts, pts = _make_v2_syllabus(db, title="Edexcel 9FM0 Publish")
    ws = _make_textbook(db, "pub-book", "Publish Book")

    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": ws["id"],
                "source_id": f"tbkp-{ws['id']}-1-KP1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": pts["CP:1.1"]["point_id"],
                "match_level": "refined",
                "role": "primary",
                "status": "confirmed",
                "evidence": {
                    "workspace_title": "Publish Book",
                    "kp_title": "Induction Core",
                    "obsidian_link": "[[Chapter01_Refinement#Induction Core|Induction Core]]",
                    "pages_str": "pp. 3–7",
                    "note": "Key theorem",
                },
            },
            {
                "source_type": "textbook_toc",
                "source_workspace_id": ws["id"],
                "source_id": f"tbtoc-{ws['id']}-2",
                "source_version": "",
                "source_chapter_no": "2",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": pts["CP:1.2"]["point_id"],
                "match_level": "coarse",
                "role": "primary",
                "status": "suggested",
                "evidence": {"workspace_title": "Publish Book", "section_label": "§2.1 Argand"},
            },
            {
                "source_type": "textbook_toc",
                "source_workspace_id": ws["id"],
                "source_id": f"tbtoc-{ws['id']}-3",
                "source_version": "",
                "source_chapter_no": "3",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": pts["FP1:1.1"]["point_id"],
                "match_level": "coarse",
                "role": "primary",
                "status": "rejected",
                "evidence": {"workspace_title": "Publish Book", "section_label": "Should not appear"},
            },
        ],
    )

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r = await c.post(
                f"/api/modules/syllabus/{sid}/publish-outline",
                json={"include_unconfirmed": True},
            )
            assert r.status_code == 200
            body = r.json()
            assert body["publish"]["published"] is True
            assert body["publish"]["synced_count"] == 1
            assert body["stats"]["covered_points"] == 2
            assert body["stats"]["uncovered_points"] == 1

            outline_path = Path(body["output_path"])
            manifest_path = Path(body["manifest_path"])
            assert outline_path.is_file()
            assert manifest_path.is_file()

            md = outline_path.read_text(encoding="utf-8")
            assert "heron_managed: true" in md
            assert "[[Chapter01_Refinement#Induction Core|Induction Core]]" in md
            assert "§2.1 Argand" in md
            assert "Should not appear" not in md

            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            assert manifest["schema"] == 1
            assert manifest["workspace_id"] == sid
            assert manifest["documents"][0]["doc_type"] == "syllabus_map"
            assert manifest["documents"][0]["source_rel_path"] == "Syllabus_Mapping_Outline.md"

            vault_rel = manifest["documents"][0]["vault_rel_path"]
            vault_file = vault_dir / vault_rel
            assert vault_file.is_file()
            assert vault_file.read_text(encoding="utf-8") == md

            # include_unconfirmed=False keeps only confirmed mappings
            r_conf = await c.post(
                f"/api/modules/syllabus/{sid}/publish-outline",
                json={"include_unconfirmed": False},
            )
            assert r_conf.status_code == 200
            md_conf = Path(r_conf.json()["output_path"]).read_text(encoding="utf-8")
            assert "Induction Core" in md_conf
            assert "§2.1 Argand" not in md_conf

    asyncio.run(_run())


def test_delete_library_syllabus_rolls_back_mappings(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("m2_syl_del_km_rb")
    sid, _parts, pts = _make_v2_syllabus(db)
    ws = _make_textbook(db, "rb-book-km", "Rollback KM Book")
    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_toc",
                "source_workspace_id": ws["id"],
                "source_id": f"tbtoc-{ws['id']}-1",
                "source_version": "",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": pts["CP:1.1"]["point_id"],
                "match_level": "coarse",
                "role": "primary",
                "status": "confirmed",
                "evidence": {},
            }
        ],
    )
    orig_rows = mapping_store.list_by_target(db, target_type="syllabus_point", target_scope_id=sid)
    assert len(orig_rows) == 1

    def _boom(*_a: Any, **_kw: Any) -> None:
        raise RuntimeError("simulated db delete failure")

    monkeypatch.setattr(store, "delete_syllabus", _boom)
    with pytest.raises(RuntimeError, match="simulated db delete failure"):
        syl_library.delete_library_syllabus(sid, db)

    restored = mapping_store.list_by_target(db, target_type="syllabus_point", target_scope_id=sid)
    assert restored == orig_rows
    assert store.get_syllabus(db, sid) is not None
