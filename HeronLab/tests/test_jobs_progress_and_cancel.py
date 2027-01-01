"""Unit tests for real job progress reporting, cooperative cancellation, and syllabus mapping rollback."""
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
from backend.core.jobs import JobManager, JobRecord, job_manager
from backend.main import create_app
from backend.modules.syllabus import mapper as syl_mapper
from backend.modules.syllabus import store

TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp_jobs_cancel"


def _fresh_db(name: str) -> HeronDB:
    tmp = TMP_ROOT / name
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "heron_data"))
    reset_db_singleton(db)
    return db


def _make_llm(db: HeronDB, name: str = "test-llm") -> dict[str, Any]:
    return db.create_llm_profile(
        {
            "name": name,
            "base_url": "http://127.0.0.1:9999/v1",
            "api_key": "sk-test",
            "model": f"model-{name}",
        }
    )


def _make_textbook_two_chapters(db: HeronDB, slug: str = "tb-cancel") -> dict[str, Any]:
    ws_dir = db.get_data_root() / "workspaces" / "textbook" / slug
    for sub in ("raw", "ocr", "parsed", "parsed/kp", "output"):
        os.makedirs(ws_dir / sub, exist_ok=True)
    (ws_dir / "parsed" / "toc.json").write_text(
        json.dumps(
            {
                "chapters": [
                    {"chapter_no": "1", "title": "Limits", "start_page": 1, "end_page": 10},
                    {"chapter_no": "2", "title": "Derivatives", "start_page": 11, "end_page": 20},
                ]
            }
        ),
        encoding="utf-8",
    )
    for ch_no, title, kp_id in (("1", "Limits", "KP-1"), ("2", "Derivatives", "KP-2")):
        padded = ch_no.zfill(2)
        (ws_dir / "parsed" / "kp" / f"ch{padded}.json").write_text(
            json.dumps(
                {
                    "chapter_no": ch_no,
                    "title": title,
                    "version": 1,
                    "source_version": "v1",
                    "knowledge_points": [
                        {
                            "id": kp_id,
                            "title": f"{title} Core",
                            "section": f"§{ch_no}.1",
                            "core_statement": f"Core of {title}",
                            "pages": [1],
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
    (ws_dir / "state.json").write_text(
        json.dumps(
            {
                "chapters": {
                    "1": {"status": "done", "version": 1, "title": "Limits"},
                    "2": {"status": "done", "version": 1, "title": "Derivatives"},
                }
            }
        ),
        encoding="utf-8",
    )
    return db.create_workspace("textbook", slug, "Calculus", "Mathematics", ws_dir, ws_dir / "output")


def _make_syllabus(db: HeronDB) -> tuple[str, list[dict[str, Any]]]:
    syl = store.create_syllabus(db, "Calc Syllabus", "Mathematics", status="ready")
    sid = syl["id"]
    store.update_syllabus_meta(db, sid, exam_board="Test", spec_code="CALC", schema_version=2)
    parts = store.replace_syllabus_parts(
        db,
        sid, [{"part_code": "P1", "title": "Core", "requirement": "compulsory", "sort_order": 0}]
    )
    pts = store.replace_part_library_points(
        db,
        sid,
        parts[0]["id"],
        [
            {"code": "1.1", "title": "Limit definition"},
            {"code": "1.2", "title": "Derivative definition"},
        ],
    )
    return sid, pts


def test_job_record_indeterminate_and_ratio_progress() -> None:
    mgr = JobManager()
    rec = JobRecord(id="job-test1", kind="book_ingest", workspace_id="ws-1", title="Ingest")

    mgr.log(rec, "Transcribing pages...", stage="recognizing", current=3, total=12, unit="pages")
    d = rec.to_dict()
    assert d["indeterminate"] is False
    assert d["progress_current"] == 3
    assert d["progress_total"] == 12
    assert d["progress_unit"] == "pages"
    assert d["progress"] == pytest.approx(0.25, abs=1e-3)
    assert d["cancellable"] is True
    assert d["supports_rollback"] is False

    mgr.log(rec, "Waiting on remote LLM...", stage="toc", indeterminate=True)
    d2 = rec.to_dict()
    assert d2["indeterminate"] is True
    assert d2["progress_current"] is None
    assert d2["progress_total"] is None
    assert d2["progress_unit"] == ""
    assert d2["stage"] == "toc"

    mgr.log(rec, "Refining chapters...", stage="refining", current=5, total=4, unit="chapters")
    d3 = rec.to_dict()
    assert d3["indeterminate"] is False
    assert d3["progress"] == 1.0


def test_cancel_endpoint_transitions_running_job_to_cancelled() -> None:
    _fresh_db("cancel_endpoint")

    async def _scenario() -> None:
        started = asyncio.Event()
        gate = asyncio.Event()

        async def _slow_coro(_rec: JobRecord) -> dict[str, Any]:
            started.set()
            await gate.wait()
            return {"ok": True}

        rec = job_manager.submit("slow_test", "ws-cancel", "Slow task", _slow_coro)
        await started.wait()

        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.post(f"/api/jobs/{rec.id}/cancel", json={"rollback": False})
            assert resp.status_code == 200
            body = resp.json()
            assert body["status"] in ("cancelling", "cancelled")

            await asyncio.sleep(0.05)
            after = await client.get(f"/api/jobs/{rec.id}")
            assert after.status_code == 200
            assert after.json()["status"] == "cancelled"
            assert after.json()["error"] is None

            # Idempotent on already-terminal job
            again = await client.post(f"/api/jobs/{rec.id}/cancel", json={"rollback": False})
            assert again.status_code == 200
            assert again.json()["status"] == "cancelled"

            missing = await client.post("/api/jobs/job-does-not-exist/cancel", json={"rollback": False})
            assert missing.status_code == 404

    asyncio.run(_scenario())


def test_syllabus_mapping_cancel_keep_vs_rollback() -> None:
    db = _fresh_db("mapping_cancel_rollback")
    llm = _make_llm(db)
    ws = _make_textbook_two_chapters(db)
    sid, pts = _make_syllabus(db)
    pt1, pt2 = pts[0]["point_id"], pts[1]["point_id"]

    # Seed pre-existing mapping that must survive both keep & rollback
    mapping_store.upsert_mappings(
        db,
        [
            {
                "id": "km-seed-1",
                "source_type": "textbook_toc",
                "source_workspace_id": ws["id"],
                "source_id": f"tbtoc-{ws['id']}-1",
                "source_version": "",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": pt1,
                "match_level": "coarse",
                "role": "primary",
                "status": "confirmed",
                "evidence": {"chapter_title": "Limits"},
            }
        ],
    )

    class _CancelAfterFirstChapterLLM:
        def __init__(self, event: asyncio.Event) -> None:
            self.event = event
            self.calls = 0

        async def chat_json(self, **kwargs: Any) -> dict[str, Any]:
            self.calls += 1
            if self.calls == 1:
                self.event.set()
                return {
                    "alignments": [
                        {"point_id": pt1, "kp_id": "KP-1", "role": "primary", "note": "Ch1 hit"}
                    ]
                }
            return {
                "alignments": [
                    {"point_id": pt2, "kp_id": "KP-2", "role": "primary", "note": "Ch2 hit"}
                ]
            }

    async def _run_case(rollback: bool) -> list[dict[str, Any]]:
        cancel_ev = asyncio.Event()
        logs: list[str] = []
        client = _CancelAfterFirstChapterLLM(cancel_ev)
        with pytest.raises(asyncio.CancelledError):
            await syl_mapper.run_mappings_for_syllabus(
                sid,
                [ws["id"]],
                mode="refined",
                profile_id=llm["id"],
                llm_client=client,  # type: ignore[arg-type]
                db=db,
                on_progress=lambda msg, *_args, **_kw: logs.append(msg),
                cancel_event=cancel_ev,
                should_rollback=lambda: rollback,
            )
        assert client.calls == 1
        assert any(("Rolled back" if rollback else "kept completed") in m for m in logs)
        return mapping_store.list_by_target(db, target_type="syllabus_point", target_scope_id=sid)

    # Case 1: rollback=False keeps Ch.1 refined mapping + seeded confirmed mapping
    kept = asyncio.run(_run_case(rollback=False))
    assert len(kept) == 2
    assert any(r["source_type"] == "textbook_kp" and r["source_chapter_no"] == "1" for r in kept)

    # Reset Ch.1 refined mapping to test rollback from clean seed state
    mapping_store.delete_by_source(
        db, source_type="textbook_kp", source_workspace_id=ws["id"], target_type="syllabus_point", target_scope_id=sid
    )
    baseline = mapping_store.list_by_target(db, target_type="syllabus_point", target_scope_id=sid)
    assert len(baseline) == 1
    assert baseline[0]["id"] == "km-seed-1"
    assert baseline[0]["status"] == "confirmed"

    # Case 2: rollback=True discards Ch.1 mapping and restores exact pre-run snapshot
    restored = asyncio.run(_run_case(rollback=True))
    assert len(restored) == 1
    assert restored[0]["id"] == "km-seed-1"
    assert restored[0]["status"] == "confirmed"
    assert restored[0]["evidence"] == {"chapter_title": "Limits"}


def test_recompute_stale_cancel_with_rollback_restores_stale_status() -> None:
    db = _fresh_db("stale_cancel_rollback")
    llm = _make_llm(db)
    ws = _make_textbook_two_chapters(db)
    sid, pts = _make_syllabus(db)
    pt1, pt2 = pts[0]["point_id"], pts[1]["point_id"]

    mapping_store.upsert_mappings(
        db,
        [
            {
                "id": "km-stale-1",
                "source_type": "textbook_kp",
                "source_workspace_id": ws["id"],
                "source_id": f"tbkp-{ws['id']}-1-KP-1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": pt1,
                "match_level": "refined",
                "role": "primary",
                "status": "stale",
                "evidence": {"kp_id": "KP-1"},
            },
            {
                "id": "km-stale-2",
                "source_type": "textbook_kp",
                "source_workspace_id": ws["id"],
                "source_id": f"tbkp-{ws['id']}-2-KP-2",
                "source_version": "v1",
                "source_chapter_no": "2",
                "target_type": "syllabus_point",
                "target_scope_id": sid,
                "target_id": pt2,
                "match_level": "refined",
                "role": "primary",
                "status": "stale",
                "evidence": {"kp_id": "KP-2"},
            },
        ],
    )

    class _CancelAfterOneGroupLLM:
        def __init__(self, event: asyncio.Event) -> None:
            self.event = event

        async def chat_json(self, **kwargs: Any) -> dict[str, Any]:
            self.event.set()
            return {
                "alignments": [
                    {"point_id": pt1, "kp_id": "KP-1", "role": "primary", "note": "updated"}
                ]
            }

    async def _run() -> None:
        cancel_ev = asyncio.Event()
        with pytest.raises(asyncio.CancelledError):
            await syl_mapper.recompute_stale_mappings(
                sid,
                workspace_ids=[ws["id"]],
                profile_id=llm["id"],
                llm_client=_CancelAfterOneGroupLLM(cancel_ev),  # type: ignore[arg-type]
                db=db,
                cancel_event=cancel_ev,
                should_rollback=lambda: True,
            )

    asyncio.run(_run())
    rows = mapping_store.list_by_target(db, target_type="syllabus_point", target_scope_id=sid)
    assert len(rows) == 2
    assert {r["status"] for r in rows} == {"stale"}
    assert {r["id"] for r in rows} == {"km-stale-1", "km-stale-2"}
