"""Unit tests for M1-4 three-layer syllabus schema, idempotent migrations, DB CRUD, and Pydantic models."""
from __future__ import annotations

import json
import shutil
import sqlite3
from pathlib import Path

import pytest
from pydantic import ValidationError

from backend.core.db import HeronDB
from backend.modules.syllabus import store
from backend.modules.syllabus.schemas import (
    PageRangeSchema,
    SyllabusAnalyzePartsPayload,
    SyllabusExtractPartPayload,
    SyllabusPartInput,
    SyllabusPartsSavePayload,
    SyllabusRoutePayload,
)

TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp"


def _fresh_tmp_dir(name: str) -> Path:
    d = TMP_ROOT / name
    if d.exists():
        shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True, exist_ok=True)
    return d


def test_fresh_db_creates_v2_tables_and_columns() -> None:
    tmp = _fresh_tmp_dir("syl_v2_fresh")
    db = HeronDB(db_path=tmp / "heron.db")

    with db.connect() as conn:
        tables = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        assert {"syllabi", "syllabus_parts", "syllabus_library_points", "syllabus_routes"} <= tables

        indexes = {
            r["name"]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='index'").fetchall()
        }
        assert "idx_slp_syllabus_part" in indexes

        syl_cols = {r["name"] for r in conn.execute("PRAGMA table_info(syllabi)").fetchall()}
        assert {
            "exam_board",
            "spec_code",
            "spec_version",
            "route_rules_json",
            "schema_version",
        } <= syl_cols

    syl = store.create_syllabus(db, "Edexcel 9FM0", "Further Mathematics")
    assert syl["exam_board"] == ""
    assert syl["spec_code"] == ""
    assert syl["spec_version"] == ""
    assert syl["route_rules_json"] == "{}"
    assert syl["route_rules"] == {}
    assert syl["schema_version"] == 1


def test_legacy_db_idempotent_migration() -> None:
    tmp = _fresh_tmp_dir("syl_v2_legacy_migrate")
    db_path = tmp / "heron.db"

    # Simulate an older schema without the 5 new syllabi columns or the 3 new tables
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE syllabi (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            subject TEXT NOT NULL,
            source_file TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            point_count INTEGER NOT NULL DEFAULT 0,
            folder_id TEXT NOT NULL DEFAULT '',
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        INSERT INTO syllabi (id, title, subject, source_file, status, point_count, folder_id, sort_order, created_at, updated_at)
        VALUES ('syl-old01', 'Legacy Syllabus', 'Mathematics', 'old.pdf', 'ready', 12, '', 0, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00');
        """
    )
    conn.commit()
    conn.close()

    # Initialize twice to verify idempotency
    db = HeronDB(db_path=db_path)
    db2 = HeronDB(db_path=db_path)

    syl = store.get_syllabus(db2, "syl-old01")
    assert syl is not None
    assert syl["title"] == "Legacy Syllabus"
    assert syl["point_count"] == 12
    assert syl["exam_board"] == ""
    assert syl["spec_code"] == ""
    assert syl["spec_version"] == ""
    assert syl["route_rules_json"] == "{}"
    assert syl["route_rules"] == {}
    assert syl["schema_version"] == 1

    listed = store.list_syllabi(db)
    assert len(listed) == 1
    assert listed[0]["id"] == "syl-old01"
    assert listed[0]["route_rules"] == {}


def test_update_syllabus_meta_roundtrip() -> None:
    tmp = _fresh_tmp_dir("syl_v2_meta")
    db = HeronDB(db_path=tmp / "heron.db")
    syl = store.create_syllabus(db, "Further Maths", "Mathematics")

    rules = {"min_optional": 2, "recommended_optional": 2, "allow_extra": True}
    updated = store.update_syllabus_meta(
        db,
        syl["id"],
        exam_board="Edexcel",
        spec_code="9FM0",
        spec_version="Issue 3",
        route_rules=rules,
        schema_version=2,
    )
    assert updated is not None
    assert updated["exam_board"] == "Edexcel"
    assert updated["spec_code"] == "9FM0"
    assert updated["spec_version"] == "Issue 3"
    assert updated["route_rules"] == rules
    assert json.loads(updated["route_rules_json"]) == rules
    assert updated["schema_version"] == 2

    # Partial update leaves untouched fields intact
    updated2 = store.update_syllabus_meta(db, syl["id"], spec_version="Issue 4")
    assert updated2 is not None
    assert updated2["exam_board"] == "Edexcel"
    assert updated2["spec_code"] == "9FM0"
    assert updated2["spec_version"] == "Issue 4"
    assert updated2["route_rules"] == rules
    assert updated2["schema_version"] == 2

    # No-op update returns current row
    assert store.update_syllabus_meta(db, syl["id"]) == updated2


def test_parts_crud_id_preservation_swap_and_cleanup() -> None:
    tmp = _fresh_tmp_dir("syl_v2_parts")
    db = HeronDB(db_path=tmp / "heron.db")
    syl = store.create_syllabus(db, "9FM0", "Further Maths")
    sid = syl["id"]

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
                "page_ranges": [{"start_pdf_page": 26, "end_pdf_page": 40, "role": "content"}],
                "sort_order": 1,
            },
            {
                "part_code": "D1",
                "title": "Decision Maths 1",
                "paper_codes": ["3D", "4D"],
                "requirement": "optional",
                "option_group": "opt",
                "page_ranges": [
                    {"start_pdf_page": 60, "end_pdf_page": 70, "role": "content"},
                    {"start_pdf_page": 71, "end_pdf_page": 74, "role": "glossary"},
                ],
                "sort_order": 2,
            },
        ],
    )
    assert len(parts) == 3
    assert [p["part_code"] for p in parts] == ["CP", "FP1", "D1"]
    assert all(p["id"].startswith("sp-") and len(p["id"]) == 11 for p in parts)

    cp_id, fp1_id, d1_id = parts[0]["id"], parts[1]["id"], parts[2]["id"]
    fetched_cp = store.get_syllabus_part(db, cp_id)
    assert fetched_cp is not None
    assert fetched_cp["paper_codes"] == ["1", "2"]
    assert fetched_cp["extract_status"] == "pending"
    assert fetched_cp["extract_warnings"] == []

    # Update status and warnings
    updated_cp = store.update_syllabus_part_status(db, cp_id, "done", ["minor ocr fix"])
    assert updated_cp is not None
    assert updated_cp["extract_status"] == "done"
    assert updated_cp["extract_warnings"] == ["minor ocr fix"]
    updated_cp2 = store.update_syllabus_part_status(db, cp_id, "running")
    assert updated_cp2 is not None
    assert updated_cp2["extract_warnings"] == ["minor ocr fix"]
    assert store.update_syllabus_part_status(db, "sp-missing", "done") is None

    # Attach points to CP and D1
    store.replace_part_library_points(
        db,
        sid, cp_id, [{"code": "1.1", "title": "Complex numbers"}]
    )
    store.replace_part_library_points(
        db,
        sid, d1_id, [{"code": "1.1", "title": "Algorithms"}]
    )
    assert (store.get_syllabus(db, sid) or {})["point_count"] == 2

    # Swap codes between CP and FP1, remove D1 -> D1's points must be cleaned up, CP ID/status preserved
    parts_after = store.replace_syllabus_parts(
        db,
        sid,
        [
            {
                "id": cp_id,
                "part_code": "FP1",
                "title": "Renamed CP",
                "paper_codes": ["1", "2"],
                "requirement": "compulsory",
                "sort_order": 0,
            },
            {
                "id": fp1_id,
                "part_code": "CP",
                "title": "Renamed FP1",
                "paper_codes": ["3A"],
                "requirement": "optional",
                "sort_order": 1,
            },
        ],
    )
    assert [p["id"] for p in parts_after] == [cp_id, fp1_id]
    assert parts_after[0]["part_code"] == "FP1"
    assert parts_after[0]["extract_status"] == "running"
    assert parts_after[0]["extract_warnings"] == ["minor ocr fix"]
    assert parts_after[1]["part_code"] == "CP"

    assert store.get_syllabus_part(db, d1_id) is None
    assert store.list_syllabus_library_points(db, sid, part_id=d1_id) == []
    assert len(store.list_syllabus_library_points(db, sid)) == 1
    assert (store.get_syllabus(db, sid) or {})["point_count"] == 1


def test_library_points_part_namespace_id_reuse_and_unique_constraint() -> None:
    tmp = _fresh_tmp_dir("syl_v2_points")
    db = HeronDB(db_path=tmp / "heron.db")
    syl = store.create_syllabus(db, "9FM0", "Further Maths")
    sid = syl["id"]

    parts = store.replace_syllabus_parts(
        db,
        sid,
        [
            {"part_code": "CP", "title": "Core Pure", "sort_order": 0},
            {"part_code": "FP1", "title": "Further Pure 1", "sort_order": 1},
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
                "title": "Mathematical induction",
                "description": "Construct proofs",
                "guidance": "Series and divisibility",
                "pdf_pages": [10, 11],
            },
            {
                "topic_code": "1",
                "topic_title": "Proof",
                "code": "1.2",
                "parent_code": "1.1",
                "title": "Matrices",
                "pdf_pages": [12],
            },
        ],
    )
    fp1_pts = store.replace_part_library_points(
        db,
        sid,
        fp1_id,
        [
            {
                "topic_code": "1",
                "topic_title": "Vectors",
                "code": "1.1",
                "title": "Vector product",
                "pdf_pages": [30],
            }
        ],
    )
    # Cross-part same code="1.1" is allowed and receives distinct point_ids
    assert cp_pts[0]["code"] == "1.1"
    assert fp1_pts[0]["code"] == "1.1"
    assert cp_pts[0]["point_id"] != fp1_pts[0]["point_id"]
    assert cp_pts[0]["point_id"].startswith("spt-") and len(cp_pts[0]["point_id"]) == 12
    assert cp_pts[0]["pdf_pages"] == [10, 11]
    assert (store.get_syllabus(db, sid) or {})["point_count"] == 3

    # Re-replacing CP points preserves point_id for code="1.1" and generates a new one for code="1.3"
    orig_11_id = cp_pts[0]["point_id"]
    cp_pts_v2 = store.replace_part_library_points(
        db,
        sid,
        cp_id,
        [
            {
                "topic_code": "1",
                "topic_title": "Proof",
                "code": "1.1",
                "title": "Mathematical induction (updated)",
                "pdf_pages": [10, 11, 12],
            },
            {
                "topic_code": "1",
                "topic_title": "Proof",
                "code": "1.3",
                "title": "Complex numbers",
                "pdf_pages": [13],
            },
        ],
    )
    by_code = {p["code"]: p for p in cp_pts_v2}
    assert by_code["1.1"]["point_id"] == orig_11_id
    assert by_code["1.1"]["title"] == "Mathematical induction (updated)"
    assert by_code["1.1"]["pdf_pages"] == [10, 11, 12]
    assert by_code["1.3"]["point_id"].startswith("spt-")
    assert by_code["1.3"]["point_id"] != cp_pts[1]["point_id"]

    # Filtering by part_ids
    assert len(store.list_syllabus_library_points(db, sid, part_ids=[])) == 0
    assert len(store.list_syllabus_library_points(db, sid, part_ids=[fp1_id])) == 1
    assert len(store.list_syllabus_library_points(db, sid, part_ids=[cp_id, fp1_id])) == 3

    # Duplicate code within the same part violates UNIQUE(part_id, code) and rolls back
    with pytest.raises(sqlite3.IntegrityError):
        store.replace_part_library_points(
            db,
            sid,
            fp1_id,
            [
                {"code": "1.1", "title": "A"},
                {"code": "1.1", "title": "B"},
            ],
        )
    assert len(store.list_syllabus_library_points(db, sid, part_id=fp1_id)) == 1

    # Full syllabus replace preserves existing (part_id, code) point_ids and updates point_count
    fp1_11_id = fp1_pts[0]["point_id"]
    replaced_all = store.replace_syllabus_library_points(
        db,
        sid,
        [
            {"part_id": cp_id, "code": "1.1", "title": "Induction keep"},
            {"part_id": fp1_id, "code": "1.1", "title": "Vector keep"},
            {"part_id": fp1_id, "code": "2.1", "title": "Conic sections"},
        ],
    )
    assert len(replaced_all) == 3
    assert (store.get_syllabus(db, sid) or {})["point_count"] == 3
    assert replaced_all[0]["point_id"] == orig_11_id
    assert replaced_all[1]["point_id"] == fp1_11_id


def test_routes_active_uniqueness_and_delete_cascade() -> None:
    tmp = _fresh_tmp_dir("syl_v2_routes_cascade")
    db = HeronDB(db_path=tmp / "heron.db")
    syl = store.create_syllabus(db, "9FM0", "Further Maths")
    other = store.create_syllabus(db, "9MA0", "Maths")
    sid = syl["id"]

    parts = store.replace_syllabus_parts(
        db,
        sid,
        [
            {"part_code": "CP", "title": "Core Pure", "sort_order": 0},
            {"part_code": "FM1", "title": "Further Mech 1", "sort_order": 1},
            {"part_code": "D1", "title": "Decision 1", "sort_order": 2},
        ],
    )
    store.replace_part_library_points(db, sid, parts[0]["id"], [{"code": "1.1", "title": "P"}])
    store.replace_syllabus_parts(db, other["id"], [{"part_code": "P1", "title": "Pure 1"}])
    other_route = store.upsert_syllabus_route(
        db,
        other["id"], name="Default", part_ids=[], is_active=True
    )

    r1 = store.upsert_syllabus_route(
        db,
        sid, name="FM1+D1", part_ids=[parts[0]["id"], parts[1]["id"], parts[2]["id"]], is_active=True
    )
    assert r1["is_active"] is True
    assert r1["part_ids"] == [parts[0]["id"], parts[1]["id"], parts[2]["id"]]

    r2 = store.upsert_syllabus_route(
        db,
        sid, name="FM1 only", part_ids=[parts[0]["id"], parts[1]["id"]], is_active=True
    )
    assert r2["is_active"] is True
    assert (store.get_syllabus_route(db, r1["id"]) or {})["is_active"] is False
    active = store.get_active_syllabus_route(db, sid)
    assert active is not None and active["id"] == r2["id"]
    # Other syllabus's active route is untouched
    assert (store.get_syllabus_route(db, other_route["id"]) or {})["is_active"] is True

    # Switching active route via set_active_syllabus_route
    switched = store.set_active_syllabus_route(db, sid, r1["id"])
    assert switched is not None and switched["is_active"] is True
    assert (store.get_syllabus_route(db, r2["id"]) or {})["is_active"] is False
    assert store.set_active_syllabus_route(db, sid, other_route["id"]) is None

    # Update existing route without stealing active state when False
    r2_upd = store.upsert_syllabus_route(
        db,
        sid, route_id=r2["id"], name="FM1 updated", part_ids=[parts[1]["id"]], is_active=False
    )
    assert r2_upd["name"] == "FM1 updated"
    assert r2_upd["part_ids"] == [parts[1]["id"]]
    assert r2_upd["is_active"] is False
    assert (store.get_syllabus_route(db, r1["id"]) or {})["is_active"] is True

    # Delete single route
    assert store.delete_syllabus_route(db, sid, r2["id"]) is True
    assert store.delete_syllabus_route(db, sid, r2["id"]) is False
    assert len(store.list_syllabus_routes(db, sid)) == 1

    # Cascade delete syllabus removes parts, library points, and routes only for that syllabus
    assert store.delete_syllabus(db, sid) is True
    assert store.get_syllabus(db, sid) is None
    assert store.list_syllabus_parts(db, sid) == []
    assert store.list_syllabus_library_points(db, sid) == []
    assert store.list_syllabus_routes(db, sid) == []

    # Unrelated syllabus data remains intact
    assert store.get_syllabus(db, other["id"]) is not None
    assert len(store.list_syllabus_parts(db, other["id"])) == 1
    assert store.get_syllabus_route(db, other_route["id"]) is not None


def test_pydantic_v2_schemas() -> None:
    pr = PageRangeSchema(start_pdf_page=10, end_pdf_page=20)
    assert pr.role == "content"
    with pytest.raises(ValidationError):
        PageRangeSchema(start_pdf_page=1, end_pdf_page=2, role="invalid")  # type: ignore[arg-type]

    part = SyllabusPartInput(part_code="CP", title="Core Pure", page_ranges=[pr])
    assert part.id == ""
    assert part.requirement == "compulsory"
    assert part.paper_codes == []
    assert part.requires_part_ids == []

    save_payload = SyllabusPartsSavePayload(
        exam_board="Edexcel",
        spec_code="9FM0",
        spec_version="Issue 3",
        route_rules={"min_optional": 2},
        parts=[part],
    )
    assert len(save_payload.parts) == 1

    analyze = SyllabusAnalyzePartsPayload()
    assert analyze.llm_profile_id == ""
    assert analyze.use_llm is True

    route = SyllabusRoutePayload(name="Default", part_ids=["sp-12345678"])
    assert route.is_active is False

    extract = SyllabusExtractPartPayload()
    assert extract.llm_profile_id == ""


def test_replace_syllabus_parts_prunes_stale_route_part_ids() -> None:
    tmp = _fresh_tmp_dir("v2_prune_routes")
    db = HeronDB(db_path=tmp / "heron.db")
    syl = store.create_syllabus(db, "Prune Route Spec", "AL-Math")
    sid = syl["id"]
    parts = store.replace_syllabus_parts(
        db,
        sid,
        [
            {"part_code": "CP", "title": "Core Pure", "requirement": "compulsory"},
            {"part_code": "FP1", "title": "Further Pure 1", "requirement": "optional"},
            {"part_code": "D1", "title": "Decision 1", "requirement": "optional"},
        ],
    )
    cp_id, fp1_id, d1_id = parts[0]["id"], parts[1]["id"], parts[2]["id"]
    route = store.upsert_syllabus_route(
        db,
        sid, name="My Route", part_ids=[cp_id, fp1_id, d1_id], is_active=True
    )
    assert route["part_ids"] == [cp_id, fp1_id, d1_id]

    # Remove D1 and keep CP + FP1
    store.replace_syllabus_parts(
        db,
        sid,
        [
            {"id": cp_id, "part_code": "CP", "title": "Core Pure", "requirement": "compulsory"},
            {"id": fp1_id, "part_code": "FP1", "title": "Further Pure 1", "requirement": "optional"},
        ],
    )
    refreshed = store.get_syllabus_route(db, route["id"])
    assert refreshed is not None
    assert refreshed["part_ids"] == [cp_id, fp1_id]
