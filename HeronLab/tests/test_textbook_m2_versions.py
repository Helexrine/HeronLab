"""Tests for M2-2: unbound textbook refinement, stable source_id, version activation, stale propagation, and references API."""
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
from backend.main import create_app
from backend.modules.syllabus import store
from backend.modules.textbook.chapter_harness import (
    activate_chapter_version,
    build_kp_source_id,
    run_chapter_refinement,
)
from backend.modules.textbook.state import load_state, save_state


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


class _FakeLLMClient:
    """Minimal stub returning scripted JSON payloads per call."""

    def __init__(self, payloads: list[dict[str, Any]]) -> None:
        self._payloads = list(payloads)
        self.calls = 0

    async def chat_json(self, **_kwargs: Any) -> dict[str, Any]:
        idx = min(self.calls, len(self._payloads) - 1)
        self.calls += 1
        return json.loads(json.dumps(self._payloads[idx]))


def _make_chapter_payload(
    chapter_no: str,
    title: str,
    kp_id: str,
    kp_title: str,
    core_statement: str,
    *,
    block_id: str = "b0001-1",
) -> dict[str, Any]:
    return {
        "chapter_no": chapter_no,
        "chapter_title": title,
        "overview": f"Overview for {title}.",
        "glossary": [],
        "themes": [],
        "knowledge_points": [
            {
                "id": kp_id,
                "section": f"{chapter_no}.1",
                "title": kp_title,
                "pages": ["1"],
                "block_ids": [block_id],
                "core_statement": core_statement,
                "derivation_or_proof": "Step 1: verify definition.",
                "formulas_with_examples": [],
                "pitfalls": [],
                "prereq_notes": "",
                "is_beyond_syllabus": True,  # Should be stripped from refined block JSON
            }
        ],
    }


SAMPLE_BOOK_MD = """<a id="p0001"></a>
<!-- blk b0001-0 -->
## Chapter 1: Limits
<!-- blk b0001-1 -->
A limit describes the value a function approaches.

<a id="p0010"></a>
<!-- blk b0010-0 -->
## Chapter 2: Derivatives
<!-- blk b0010-1 -->
A derivative measures instantaneous rate of change.
"""


def test_unbound_slice_refine_stale_activate_and_references() -> None:
    db = _fresh_db("textbook_m2_versions")

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as client:
            # 1. Create unbound textbook workspace & seed full book markdown
            r_ws = await client.post(
                "/api/modules/textbook/workspaces",
                json={"title": "Calculus Reader", "subject": "Mathematics"},
            )
            assert r_ws.status_code == 200
            ws = r_ws.json()
            ws_id = ws["id"]
            ws_dir = Path(ws["workspace_path"])
            assert not (ws.get("meta") or {}).get("syllabus_id")

            (ws_dir / "parsed" / "book_full.md").write_text(SAMPLE_BOOK_MD, encoding="utf-8")

            # 2. Slice TOC cleanly without any bound syllabus
            r_slice = await client.post(
                f"/api/modules/textbook/workspaces/{ws_id}/book/slice-toc",
                json={
                    "chapters": [
                        {"chapter_no": "1", "title": "Limits", "start_page": 1, "end_page": 5, "sections": []},
                        {"chapter_no": "2", "title": "Derivatives", "start_page": 10, "end_page": 15, "sections": []},
                    ],
                    "trigger_coarse_mapping": True,
                },
            )
            assert r_slice.status_code == 200
            slice_body = r_slice.json()
            assert len(slice_body["chapters"]) == 2
            assert slice_body["mapping_job"] is None
            ch1_meta, ch2_meta = slice_body["chapters"]

            # 3. Refine Ch 1 (v1) and Ch 2 (v1) with fake LLM
            llm_v1 = _FakeLLMClient(
                [
                    _make_chapter_payload(
                        "1",
                        "Limits",
                        "KP-CALC-1.1-1",
                        "Epsilon-Delta Limit",
                        "Limit definition v1: $L = \\lim_{x\\to a} f(x)$.",
                        block_id="b0001-1",
                    ),
                    _make_chapter_payload(
                        "2",
                        "Derivatives",
                        "KP-CALC-2.1-1",
                        "First Principles",
                        "Derivative definition v1.",
                        block_id="b0010-1",
                    ),
                ]
            )
            res_ch1_v1 = await run_chapter_refinement(
                ws,
                ch1_meta,
                preset_id="pure_math_derivation",
                profile_id="fake",
                llm_client=llm_v1,  # type: ignore[arg-type]
                db=db,
            )
            res_ch2_v1 = await run_chapter_refinement(
                ws,
                ch2_meta,
                preset_id="pure_math_derivation",
                profile_id="fake",
                llm_client=llm_v1,  # type: ignore[arg-type]
                db=db,
            )
            assert res_ch1_v1["version"] == 1
            assert res_ch1_v1["source_version"] == "v1"
            assert res_ch1_v1["stale_mappings_count"] == 0
            assert res_ch2_v1["version"] == 1

            expected_ch1_sid = build_kp_source_id(ws_id, "1", "KP-CALC-1.1-1")
            expected_ch2_sid = build_kp_source_id(ws_id, "2", "KP-CALC-2.1-1")
            assert expected_ch1_sid == f"tbkp-{ws_id}-1-KP-CALC-1.1-1"

            ch1_kp_json = json.loads((ws_dir / "parsed" / "kp" / "ch01.json").read_text(encoding="utf-8"))
            assert ch1_kp_json["version"] == 1
            assert ch1_kp_json["source_version"] == "v1"
            kp1 = ch1_kp_json["knowledge_points"][0]
            assert kp1["source_id"] == expected_ch1_sid
            assert kp1["source_version"] == "v1"
            assert "is_beyond_syllabus" not in kp1

            ch1_md_v1 = (ws_dir / "output" / res_ch1_v1["output_rel_path"]).read_text(encoding="utf-8")
            assert "syllabus_id:" not in ch1_md_v1
            assert f'syl-{ws_id}' not in ch1_md_v1
            assert 'source_version: "v1"' in ch1_md_v1
            assert "Epsilon-Delta Limit" in ch1_md_v1

            # Verify DB compat field is_beyond_syllabus remains False
            with db.connect() as conn:
                kp_row = conn.execute(
                    "SELECT id, is_beyond_syllabus FROM knowledge_points WHERE workspace_id = ? AND chapter_no = '1'",
                    (ws_id,),
                ).fetchone()
            assert kp_row is not None
            assert kp_row["id"] == "KP-CALC-1.1-1"
            assert kp_row["is_beyond_syllabus"] == 0

            # 4. Seed mappings in knowledge_mappings for a syllabus referencing Ch 1 & Ch 2
            syl = store.create_syllabus(db, title="Pure Math Spec", subject="Mathematics", status="done")
            syl_id = syl["id"]
            mapping_store.upsert_mappings(
                db,
                [
                    {
                        "source_type": "textbook_kp",
                        "source_workspace_id": ws_id,
                        "source_id": expected_ch1_sid,
                        "source_version": "v1",
                        "source_chapter_no": "1",
                        "target_type": "syllabus_point",
                        "target_scope_id": syl_id,
                        "target_id": "pt-1",
                        "match_level": "refined",
                        "role": "primary",
                        "status": "confirmed",
                    },
                    {
                        "source_type": "textbook_kp",
                        "source_workspace_id": ws_id,
                        "source_id": expected_ch1_sid,
                        "source_version": "v1",
                        "source_chapter_no": "1",
                        "target_type": "syllabus_point",
                        "target_scope_id": syl_id,
                        "target_id": "pt-2",
                        "match_level": "refined",
                        "role": "secondary",
                        "status": "suggested",
                    },
                    {
                        "source_type": "textbook_kp",
                        "source_workspace_id": ws_id,
                        "source_id": expected_ch1_sid,
                        "source_version": "v1",
                        "source_chapter_no": "1",
                        "target_type": "syllabus_point",
                        "target_scope_id": syl_id,
                        "target_id": "pt-3",
                        "match_level": "refined",
                        "role": "example",
                        "status": "rejected",
                    },
                    {
                        "source_type": "textbook_kp",
                        "source_workspace_id": ws_id,
                        "source_id": expected_ch2_sid,
                        "source_version": "v1",
                        "source_chapter_no": "2",
                        "target_type": "syllabus_point",
                        "target_scope_id": syl_id,
                        "target_id": "pt-4",
                        "match_level": "refined",
                        "role": "primary",
                        "status": "confirmed",
                    },
                ],
            )

            # 5. Refine Ch 1 to v2 -> marks ONLY Ch 1 non-rejected mappings stale
            llm_v2 = _FakeLLMClient(
                [
                    _make_chapter_payload(
                        "1",
                        "Limits",
                        "KP-CALC-1.1-2",
                        "Squeeze Theorem",
                        "Limit definition v2: squeeze theorem.",
                        block_id="b0001-1",
                    )
                ]
            )
            res_ch1_v2 = await run_chapter_refinement(
                ws,
                ch1_meta,
                preset_id="pure_math_derivation",
                profile_id="fake",
                llm_client=llm_v2,  # type: ignore[arg-type]
                db=db,
            )
            assert res_ch1_v2["version"] == 2
            assert res_ch1_v2["source_version"] == "v2"
            assert res_ch1_v2["stale_mappings_count"] == 2

            state_after_v2 = load_state(ws_dir, ws_id, ws["slug"], ws["title"], ws["subject"])
            ch1_versions = state_after_v2["chapters"]["1"]["versions"]
            assert len(ch1_versions) == 1
            assert ch1_versions[0]["version"] == 1
            assert ch1_versions[0]["kp_archive_rel_path"].startswith("kp/archive/ch01_v1")
            assert (ws_dir / "parsed" / ch1_versions[0]["kp_archive_rel_path"]).exists()

            by_target = {
                m["target_id"]: m["status"]
                for m in mapping_store.list_by_source(db, source_workspace_id=ws_id)
            }
            assert by_target == {
                "pt-1": "stale",
                "pt-2": "stale",
                "pt-3": "rejected",  # never revived
                "pt-4": "confirmed",  # other chapter untouched
            }

            # Add a v2 mapping on Ch 1 so we can verify activating v1 marks v2 mappings stale
            ch1_v2_sid = build_kp_source_id(ws_id, "1", "KP-CALC-1.1-2")
            mapping_store.upsert_mappings(
                db,
                [
                    {
                        "source_type": "textbook_kp",
                        "source_workspace_id": ws_id,
                        "source_id": ch1_v2_sid,
                        "source_version": "v2",
                        "source_chapter_no": "1",
                        "target_type": "syllabus_point",
                        "target_scope_id": syl_id,
                        "target_id": "pt-5",
                        "match_level": "refined",
                        "role": "primary",
                        "status": "confirmed",
                    }
                ],
            )

            # 6. Check GET /workspaces/{id}/references (read-only, excludes rejected)
            r_refs = await client.get(f"/api/modules/textbook/workspaces/{ws_id}/references")
            assert r_refs.status_code == 200
            refs_body = r_refs.json()
            assert refs_body["source_workspace_id"] == ws_id
            assert refs_body["total_mappings"] == 4  # pt-1, pt-2, pt-4, pt-5 (pt-3 rejected excluded)
            assert refs_body["stale_count"] == 2
            assert refs_body["reference_count"] == 1
            ref0 = refs_body["references"][0]
            assert ref0["target_scope_id"] == syl_id
            assert ref0["target_title"] == "Pure Math Spec"
            assert ref0["chapters"] == ["1", "2"]
            assert ref0["status_counts"]["stale"] == 2
            assert ref0["status_counts"]["confirmed"] == 2
            assert ref0["status_counts"]["rejected"] == 0

            # 7. Idempotent activate on already-active v2
            r_idem = await client.post(
                f"/api/modules/textbook/workspaces/{ws_id}/chapters/1/versions/2/activate"
            )
            assert r_idem.status_code == 200
            assert r_idem.json()["active_version"] == 2
            assert r_idem.json()["stale_mappings_count"] == 0

            # 404 cases
            assert (
                await client.post(
                    f"/api/modules/textbook/workspaces/missing-ws/chapters/1/versions/1/activate"
                )
            ).status_code == 404
            assert (
                await client.post(
                    f"/api/modules/textbook/workspaces/{ws_id}/chapters/99/versions/1/activate"
                )
            ).status_code == 404
            assert (
                await client.post(
                    f"/api/modules/textbook/workspaces/{ws_id}/chapters/1/versions/99/activate"
                )
            ).status_code == 404

            # 8. Activate v1 -> restores v1 files/KPs, archives v2, marks v2 mappings stale
            r_act = await client.post(
                f"/api/modules/textbook/workspaces/{ws_id}/chapters/1/versions/1/activate"
            )
            assert r_act.status_code == 200
            act_body = r_act.json()
            assert act_body["chapter_no"] == "1"
            assert act_body["active_version"] == 1
            assert act_body["source_version"] == "v1"
            assert act_body["kp_count"] == 1
            assert act_body["stale_mappings_count"] == 1  # pt-5 (v2) marked stale

            # Restored active markdown and KP JSON reflect v1
            active_md = (ws_dir / "output" / res_ch1_v1["output_rel_path"]).read_text(encoding="utf-8")
            assert "Epsilon-Delta Limit" in active_md
            assert "Squeeze Theorem" not in active_md
            active_kp = json.loads((ws_dir / "parsed" / "kp" / "ch01.json").read_text(encoding="utf-8"))
            assert active_kp["version"] == 1
            assert active_kp["source_version"] == "v1"
            assert active_kp["knowledge_points"][0]["id"] == "KP-CALC-1.1-1"
            assert active_kp["knowledge_points"][0]["source_id"] == expected_ch1_sid

            # SQLite knowledge_points refreshed to v1 KP
            with db.connect() as conn:
                rows = conn.execute(
                    "SELECT id FROM knowledge_points WHERE workspace_id = ? AND chapter_no = '1'",
                    (ws_id,),
                ).fetchall()
            assert [r["id"] for r in rows] == ["KP-CALC-1.1-1"]

            # state.json versions now contains archived v2 only (v1 removed)
            state_after_act = load_state(ws_dir, ws_id, ws["slug"], ws["title"], ws["subject"])
            ch1_after = state_after_act["chapters"]["1"]
            assert ch1_after["version"] == 1
            assert ch1_after["source_version"] == "v1"
            assert [v["version"] for v in ch1_after["versions"]] == [2]
            assert (ws_dir / "parsed" / ch1_after["versions"][0]["kp_archive_rel_path"]).exists()
            assert (ws_dir / "output" / ch1_after["versions"][0]["output_rel_path"]).exists()

            # Mapping statuses: pt-5 (v2) is now stale; pt-3 stays rejected; pt-4 stays confirmed
            by_target_after = {
                m["target_id"]: m["status"]
                for m in mapping_store.list_by_source(db, source_workspace_id=ws_id)
            }
            assert by_target_after == {
                "pt-1": "stale",
                "pt-2": "stale",
                "pt-3": "rejected",
                "pt-4": "confirmed",
                "pt-5": "stale",
            }

            # 9. Re-refining after rollback allocates v3 (no collision with archived v2)
            llm_v3 = _FakeLLMClient(
                [
                    _make_chapter_payload(
                        "1",
                        "Limits",
                        "KP-CALC-1.1-3",
                        "L'Hopital's Rule",
                        "Limit definition v3.",
                        block_id="b0001-1",
                    )
                ]
            )
            res_ch1_v3 = await run_chapter_refinement(
                ws,
                ch1_meta,
                preset_id="pure_math_derivation",
                profile_id="fake",
                llm_client=llm_v3,  # type: ignore[arg-type]
                db=db,
            )
            assert res_ch1_v3["version"] == 3
            assert res_ch1_v3["source_version"] == "v3"
            state_v3 = load_state(ws_dir, ws_id, ws["slug"], ws["title"], ws["subject"])
            archived_vers = sorted(v["version"] for v in state_v3["chapters"]["1"]["versions"])
            assert archived_vers == [1, 2]

    asyncio.run(_run())


def test_activate_version_direct_helper_legacy_archive_fallback() -> None:
    """If an older archive entry lacks kp_archive_rel_path, fallback to parsed/kp/archive/chNN_vX.json."""
    db = _fresh_db("textbook_m2_legacy_fallback")
    ws_dir = db.get_data_root() / "workspaces" / "textbook" / "legacy-book"
    (ws_dir / "output" / "chapters" / "ch03" / "archive").mkdir(parents=True, exist_ok=True)
    (ws_dir / "parsed" / "kp" / "archive").mkdir(parents=True, exist_ok=True)
    ws = db.create_workspace(
        module_type="textbook",
        slug="legacy-book",
        title="Legacy Book",
        subject="Physics",
        workspace_path=ws_dir,
        output_path=ws_dir / "output",
    )

    md_name = "Chapter03_Optics_Refinement.md"
    (ws_dir / "output" / "chapters" / "ch03" / md_name).write_text("# v2 active", encoding="utf-8")
    (ws_dir / "output" / "chapters" / "ch03" / "archive" / f"v1_{md_name}").write_text(
        "# v1 archived", encoding="utf-8"
    )
    (ws_dir / "parsed" / "kp" / "ch03.json").write_text(
        json.dumps(
            {
                "knowledge_points": [
                    {"id": "KP-2", "title": "Snell V2", "pages": ["1"], "block_ids": [], "core_statement": "v2"}
                ]
            }
        ),
        encoding="utf-8",
    )
    (ws_dir / "parsed" / "kp" / "archive" / "ch03_v1.json").write_text(
        json.dumps(
            {
                "knowledge_points": [
                    {"id": "KP-1", "title": "Snell V1", "pages": ["1"], "block_ids": [], "core_statement": "v1"}
                ]
            }
        ),
        encoding="utf-8",
    )
    state = load_state(ws_dir, ws["id"], ws["slug"], ws["title"], ws["subject"])
    state["chapters"]["3"] = {
        "status": "done",
        "version": 2,
        "preset_id": "pure_math_derivation",
        "kp_count": 1,
        "output_rel_path": f"chapters/ch03/{md_name}",
        "versions": [
            {
                "version": 1,
                "preset_id": "pure_math_derivation",
                "kp_count": 1,
                "output_rel_path": f"chapters/ch03/archive/v1_{md_name}",
                # Intentionally omit kp_archive_rel_path
            }
        ],
    }
    save_state(ws_dir, state)

    res = activate_chapter_version(ws, "3", 1, db=db)
    assert res["active_version"] == 1
    assert res["source_version"] == "v1"
    assert (ws_dir / "output" / "chapters" / "ch03" / md_name).read_text(encoding="utf-8") == "# v1 archived"
    kp_active = json.loads((ws_dir / "parsed" / "kp" / "ch03.json").read_text(encoding="utf-8"))
    assert kp_active["knowledge_points"][0]["source_id"] == f"tbkp-{ws['id']}-3-KP-1"
