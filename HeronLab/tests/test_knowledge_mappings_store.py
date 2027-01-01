"""Unit and contract tests for the shared knowledge_mappings table and mapping_store (ADR-007)."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from backend.core import mapping_store
from backend.core.db import HeronDB, reset_db_singleton
from backend.modules.syllabus import store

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


def test_schema_idempotent_indexes_and_no_legacy_migration() -> None:
    db = _fresh_db("km_schema_indexes")
    with db.connect() as conn:
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(knowledge_mappings)").fetchall()}
        expected_cols = {
            "id",
            "source_type",
            "source_workspace_id",
            "source_id",
            "source_version",
            "source_chapter_no",
            "target_type",
            "target_scope_id",
            "target_id",
            "match_level",
            "role",
            "status",
            "evidence_json",
            "created_at",
            "updated_at",
        }
        assert expected_cols <= cols

        index_names = {
            r["name"] for r in conn.execute("PRAGMA index_list(knowledge_mappings)").fetchall()
        }
        assert {"idx_km_target", "idx_km_source", "idx_km_status"} <= index_names

        # Seed a legacy syllabus_kp_links row and re-initialize HeronDB: must NOT auto-migrate.
        conn.execute(
            """
            INSERT INTO syllabus_kp_links (id, workspace_id, syllabus_point_id, kp_id, chapter_no, match_level, note)
            VALUES ('legacy-1', 'ws-old', 'sp-old', 'kp-old', '1', 'refined', 'old')
            """
        )

    reopened = HeronDB(db_path=db.db_path)
    assert mapping_store.list_by_source(reopened) == []


def test_upsert_natural_key_and_status_preservation() -> None:
    db = _fresh_db("km_upsert_status")
    res = mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-book1",
                "source_id": "tbkp-ws-book1-1-1.1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-9ma0",
                "target_id": "pt-p1-1.1",
                "match_level": "refined",
                "role": "primary",
                "status": "suggested",
                "evidence": {"pages": [12, 13], "excerpt": "Binomial expansion"},
            },
            {
                "source_type": "textbook_toc",
                "source_workspace_id": "ws-book1",
                "source_id": "tbtoc-ws-book1-1",
                "source_version": "",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-9ma0",
                "target_id": "pt-p1-1.1",
                "match_level": "coarse",
                "evidence": {"chapter_title": "Algebraic methods"},
            },
            {
                "source_type": "question_part",
                "source_workspace_id": "ws-paper1",
                "source_id": "qp-2024-q1a",
                "target_type": "kg_entry",
                "target_scope_id": "kg-math",
                "target_id": "kge-binomial",
                "match_level": "direct",
                "role": "example",
            },
        ],
    )
    assert res["created"] == 3
    assert res["updated"] == 0
    assert res["total"] == 3
    kp_row = res["items"][0]
    assert kp_row["id"].startswith("km-")
    assert kp_row["evidence"] == {"pages": [12, 13], "excerpt": "Binomial expansion"}

    # Confirm the KP mapping; re-upserting with same v1 must preserve confirmed status & ID.
    confirmed = mapping_store.update_status(db, kp_row["id"], "confirmed")
    assert confirmed is not None and confirmed["status"] == "confirmed"

    res_same_ver = mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-book1",
                "source_id": "tbkp-ws-book1-1-1.1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-9ma0",
                "target_id": "pt-p1-1.1",
                "match_level": "refined",
                "status": "suggested",
                "evidence": {"pages": [12, 13, 14]},
            }
        ],
    )
    assert res_same_ver["created"] == 0
    assert res_same_ver["updated"] == 1
    assert res_same_ver["items"][0]["id"] == kp_row["id"]
    assert res_same_ver["items"][0]["status"] == "confirmed"
    assert res_same_ver["items"][0]["evidence"] == {"pages": [12, 13, 14]}

    # Re-upserting with new version v2 resets confirmed -> suggested for review.
    res_new_ver = mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-book1",
                "source_id": "tbkp-ws-book1-1-1.1",
                "source_version": "v2",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-9ma0",
                "target_id": "pt-p1-1.1",
                "match_level": "refined",
                "status": "suggested",
            }
        ],
    )
    assert res_new_ver["items"][0]["status"] == "suggested"
    assert res_new_ver["items"][0]["source_version"] == "v2"

    # Reject the mapping; re-upserting with preserve_rejected=True must NOT revive it.
    mapping_store.update_status(db, kp_row["id"], "rejected")
    res_rejected = mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-book1",
                "source_id": "tbkp-ws-book1-1-1.1",
                "source_version": "v3",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-9ma0",
                "target_id": "pt-p1-1.1",
                "match_level": "refined",
                "status": "suggested",
            }
        ],
    )
    assert res_rejected["items"][0]["status"] == "rejected"

    # Validation checks
    with pytest.raises(ValueError, match="source_type"):
        mapping_store.upsert_mappings(
            db,
            [
                {
                    "source_type": "invalid",
                    "source_workspace_id": "ws-1",
                    "source_id": "s-1",
                    "target_type": "syllabus_point",
                    "target_id": "t-1",
                    "match_level": "coarse",
                }
            ],
        )


def test_list_by_target_and_list_by_source_filters() -> None:
    db = _fresh_db("km_list_filters")
    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-a",
                "source_id": "tbkp-ws-a-1-1.1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-1",
                "match_level": "refined",
                "status": "confirmed",
            },
            {
                "source_type": "textbook_toc",
                "source_workspace_id": "ws-b",
                "source_id": "tbtoc-ws-b-2",
                "source_chapter_no": "2",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-1",
                "match_level": "coarse",
                "status": "suggested",
            },
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-a",
                "source_id": "tbkp-ws-a-2-2.1",
                "source_version": "v1",
                "source_chapter_no": "2",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-2",
                "target_id": "pt-2",
                "match_level": "refined",
                "status": "rejected",
            },
        ],
    )

    by_syl1 = mapping_store.list_by_target(db, target_type="syllabus_point", target_scope_id="syl-1")
    assert len(by_syl1) == 2
    assert {r["source_workspace_id"] for r in by_syl1} == {"ws-a", "ws-b"}

    refined_only = mapping_store.list_by_target(
        db,
        target_type="syllabus_point",
        target_ids=["pt-1", "pt-2"],
        match_level="refined",
        exclude_statuses=["rejected"],
    )
    assert len(refined_only) == 1
    assert refined_only[0]["source_id"] == "tbkp-ws-a-1-1.1"

    ws_a_ch2 = mapping_store.list_by_source(
        db,
        source_workspace_id="ws-a",
        source_chapter_no=2,
    )
    assert len(ws_a_ch2) == 1
    assert ws_a_ch2[0]["target_scope_id"] == "syl-2"


def test_update_status_and_evidence_patch() -> None:
    db = _fresh_db("km_update_status")
    saved = mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-1",
                "source_id": "tbkp-ws-1-1-1.1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-1",
                "match_level": "refined",
                "evidence": {"pages": [5]},
            }
        ],
    )["items"][0]

    updated = mapping_store.update_status(
        db,
        saved["id"],
        "confirmed",
        role="secondary",
        evidence_patch={"reviewed_by": "user"},
    )
    assert updated is not None
    assert updated["status"] == "confirmed"
    assert updated["role"] == "secondary"
    assert updated["evidence"] == {"pages": [5], "reviewed_by": "user"}
    assert mapping_store.get_mapping(db, saved["id"]) == updated
    assert mapping_store.update_status(db, "km-nonexistent", "confirmed") is None

    with pytest.raises(ValueError, match="status"):
        mapping_store.update_status(db, saved["id"], "unknown")


def test_mark_chapter_mappings_stale_isolation_and_no_revive() -> None:
    db = _fresh_db("km_mark_stale")
    res = mapping_store.upsert_mappings(
        db,
        [
            {
                "id": "km-ch1-sug-v1",
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-1",
                "source_id": "tbkp-ws-1-1-1.1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-1",
                "match_level": "refined",
                "status": "suggested",
            },
            {
                "id": "km-ch1-conf-v1",
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-1",
                "source_id": "tbkp-ws-1-1-1.2",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-2",
                "match_level": "refined",
                "status": "confirmed",
            },
            {
                "id": "km-ch1-rej-v1",
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-1",
                "source_id": "tbkp-ws-1-1-1.3",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-3",
                "match_level": "refined",
                "status": "rejected",
            },
            {
                "id": "km-ch1-conf-v2",
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-1",
                "source_id": "tbkp-ws-1-1-1.4",
                "source_version": "v2",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-4",
                "match_level": "refined",
                "status": "confirmed",
            },
            {
                "id": "km-ch1-toc",
                "source_type": "textbook_toc",
                "source_workspace_id": "ws-1",
                "source_id": "tbtoc-ws-1-1",
                "source_version": "",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-1",
                "match_level": "coarse",
                "status": "suggested",
            },
            {
                "id": "km-ch2-conf-v1",
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-1",
                "source_id": "tbkp-ws-1-2-2.1",
                "source_version": "v1",
                "source_chapter_no": "2",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-5",
                "match_level": "refined",
                "status": "confirmed",
            },
        ],
    )
    assert res["created"] == 6

    # Re-refining ch1 to v2 marks only ch1 non-v2 non-rejected textbook_kp rows stale.
    affected = mapping_store.mark_chapter_mappings_stale(
        db,
        "ws-1",
        "1",
        current_version="v2",
    )
    assert affected == 2
    assert mapping_store.get_mapping(db, "km-ch1-sug-v1")["status"] == "stale"
    assert mapping_store.get_mapping(db, "km-ch1-conf-v1")["status"] == "stale"
    assert mapping_store.get_mapping(db, "km-ch1-rej-v1")["status"] == "rejected"
    assert mapping_store.get_mapping(db, "km-ch1-conf-v2")["status"] == "confirmed"
    assert mapping_store.get_mapping(db, "km-ch1-toc")["status"] == "suggested"
    assert mapping_store.get_mapping(db, "km-ch2-conf-v1")["status"] == "confirmed"

    # Activating historical v1 marks the v2 confirmed row stale.
    affected_back = mapping_store.mark_chapter_mappings_stale(
        db,
        "ws-1",
        1,
        current_version="v1",
    )
    assert affected_back == 1
    assert mapping_store.get_mapping(db, "km-ch1-conf-v2")["status"] == "stale"


def test_delete_by_target_and_source_and_migrate_target_dedup() -> None:
    db = _fresh_db("km_delete_migrate")
    mapping_store.upsert_mappings(
        db,
        [
            # Moves cleanly from pt-old -> pt-new
            {
                "id": "km-move",
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-1",
                "source_id": "tbkp-ws-1-1-1.1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-old",
                "match_level": "refined",
                "status": "suggested",
            },
            # Conflicts with existing pt-new (old is confirmed, dest is suggested -> dest upgrades)
            {
                "id": "km-dup-old-confirmed",
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-1",
                "source_id": "tbkp-ws-1-1-1.2",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-old",
                "match_level": "refined",
                "status": "confirmed",
            },
            {
                "id": "km-dup-new-suggested",
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-1",
                "source_id": "tbkp-ws-1-1-1.2",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-new",
                "match_level": "refined",
                "status": "suggested",
            },
            # Unrelated point to test delete_by_target
            {
                "id": "km-del-pt",
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-2",
                "source_id": "tbkp-ws-2-1-1.1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": "syl-1",
                "target_id": "pt-drop",
                "match_level": "refined",
                "status": "suggested",
            },
        ],
    )

    stats = mapping_store.migrate_target(db, "syllabus_point", "pt-old", "pt-new")
    assert stats == {"migrated": 1, "deduplicated": 1, "total": 2}
    assert mapping_store.list_by_target(db, target_type="syllabus_point", target_id="pt-old") == []
    assert mapping_store.get_mapping(db, "km-move")["target_id"] == "pt-new"
    assert mapping_store.get_mapping(db, "km-dup-old-confirmed") is None
    assert mapping_store.get_mapping(db, "km-dup-new-suggested")["status"] == "confirmed"

    # delete_by_target safety & execution
    with pytest.raises(ValueError, match="requires"):
        mapping_store.delete_by_target(db, "syllabus_point")

    deleted = mapping_store.delete_by_target(db, "syllabus_point", target_id="pt-drop")
    assert deleted == 1
    assert mapping_store.get_mapping(db, "km-del-pt") is None

    # delete_by_source safety & execution
    with pytest.raises(ValueError, match="requires"):
        mapping_store.delete_by_source(db, source_type="textbook_kp")

    deleted_src = mapping_store.delete_by_source(db, source_workspace_id="ws-1")
    assert deleted_src == 2
    assert mapping_store.list_by_source(db, source_workspace_id="ws-1") == []


def test_summarize_source_references() -> None:
    db = _fresh_db("km_summarize_refs")
    syl_a = store.create_syllabus(db, "Edexcel 9MA0", "AL-Mathematics")
    syl_b = store.create_syllabus(db, "CIE 9709", "AL-Mathematics")

    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-pure1",
                "source_id": "tbkp-ws-pure1-1-1.1",
                "source_version": "v1",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": syl_a["id"],
                "target_id": "pt-a1",
                "match_level": "refined",
                "status": "confirmed",
            },
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-pure1",
                "source_id": "tbkp-ws-pure1-10-10.1",
                "source_version": "v1",
                "source_chapter_no": "10",
                "target_type": "syllabus_point",
                "target_scope_id": syl_a["id"],
                "target_id": "pt-a2",
                "match_level": "refined",
                "status": "stale",
            },
            {
                "source_type": "textbook_toc",
                "source_workspace_id": "ws-pure1",
                "source_id": "tbtoc-ws-pure1-2",
                "source_chapter_no": "2",
                "target_type": "syllabus_point",
                "target_scope_id": syl_a["id"],
                "target_id": "pt-a1",
                "match_level": "coarse",
                "status": "rejected",
            },
            {
                "source_type": "textbook_toc",
                "source_workspace_id": "ws-pure1",
                "source_id": "tbtoc-ws-pure1-2",
                "source_chapter_no": "2",
                "target_type": "syllabus_point",
                "target_scope_id": syl_b["id"],
                "target_id": "pt-b1",
                "match_level": "coarse",
                "status": "suggested",
            },
        ],
    )

    summary = mapping_store.summarize_source_references(db, "ws-pure1")
    assert summary["source_workspace_id"] == "ws-pure1"
    assert summary["total_mappings"] == 3
    assert summary["stale_count"] == 1
    assert summary["reference_count"] == 2

    by_scope = {ref["target_scope_id"]: ref for ref in summary["references"]}
    ref_a = by_scope[syl_a["id"]]
    assert ref_a["target_title"] == "Edexcel 9MA0"
    assert ref_a["target_subject"] == "AL-Mathematics"
    assert ref_a["total_mappings"] == 2
    assert ref_a["distinct_targets"] == 2
    assert ref_a["stale_count"] == 1
    assert ref_a["chapters"] == ["1", "10"]
    assert ref_a["status_counts"] == {
        "suggested": 0,
        "confirmed": 1,
        "stale": 1,
        "rejected": 0,
    }

    summary_with_rej = mapping_store.summarize_source_references(
        db, "ws-pure1", include_rejected=True
    )
    assert summary_with_rej["total_mappings"] == 4
    ref_a_rej = next(r for r in summary_with_rej["references"] if r["target_scope_id"] == syl_a["id"])
    assert ref_a_rej["chapters"] == ["1", "2", "10"]
    assert ref_a_rej["status_counts"]["rejected"] == 1


def test_count_by_targets_empty_status_filter_and_chunking() -> None:
    db = _fresh_db("km_count_by_targets")
    assert mapping_store.count_by_targets(db, "kg_entry", []) == {}
    assert mapping_store.count_by_targets(db, "kg_entry", ["c1"], statuses=[]) == {}

    rows = []
    for i in range(520):
        rows.append(
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-b1",
                "source_id": f"it-{i}",
                "target_type": "kg_entry",
                "target_id": f"card-{i}",
                "match_level": "direct",
                "status": "confirmed" if i % 2 == 0 else "suggested",
            }
        )
    rows.append(
        {
            "source_type": "textbook_kp",
            "source_workspace_id": "ws-b1",
            "source_id": "it-extra",
            "target_type": "kg_entry",
            "target_id": "card-0",
            "match_level": "direct",
            "status": "confirmed",
        }
    )
    mapping_store.upsert_mappings(db, rows)
    ids = [f"card-{i}" for i in range(525)]  # includes 5 missing targets & crosses 500 chunk boundary

    all_counts = mapping_store.count_by_targets(db, "kg_entry", ids)
    assert all_counts["card-0"] == 2
    assert all_counts["card-1"] == 1
    assert all_counts["card-519"] == 1
    assert "card-520" not in all_counts
    assert len(all_counts) == 520

    confirmed_counts = mapping_store.count_by_targets(db, "kg_entry", ids, statuses=["confirmed"])
    assert confirmed_counts["card-0"] == 2
    assert "card-1" not in confirmed_counts
    assert len(confirmed_counts) == 260


def test_distribute_mappings_conn_exclusive_shared_status_and_priority() -> None:
    db = _fresh_db("km_distribute_conn")
    seeded = mapping_store.upsert_mappings(
        db,
        [
            # Exclusive key -> moved in place (preserves id & created_at)
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-b1",
                "source_id": "it-excl",
                "target_type": "kg_entry",
                "target_id": "card-src",
                "match_level": "direct",
                "status": "confirmed",
            },
            # Parent-child shared -> copied with fresh km-* id, source kept
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-b1",
                "source_id": "it-pc",
                "target_type": "kg_entry",
                "target_id": "card-src",
                "match_level": "direct",
                "status": "confirmed",
            },
            # Multi-child shared (not kept on source) -> copied to c1 & c2, source deleted
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-b1",
                "source_id": "it-multi",
                "target_type": "kg_entry",
                "target_id": "card-src",
                "match_level": "direct",
                "status": "confirmed",
            },
            # Non-confirmed statuses -> skipped by default
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-b1",
                "source_id": "it-rej",
                "target_type": "kg_entry",
                "target_id": "card-src",
                "match_level": "direct",
                "status": "rejected",
            },
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-b1",
                "source_id": "it-sug",
                "target_type": "kg_entry",
                "target_id": "card-src",
                "match_level": "direct",
                "status": "suggested",
            },
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-b1",
                "source_id": "it-stale",
                "target_type": "kg_entry",
                "target_id": "card-src",
                "match_level": "direct",
                "status": "stale",
            },
            # Conflict priority upgrade: source is confirmed (human), target is confirmed (auto)
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-b1",
                "source_id": "it-prio",
                "target_type": "kg_entry",
                "target_id": "card-src",
                "match_level": "direct",
                "status": "confirmed",
                "evidence": {},
            },
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "ws-b1",
                "source_id": "it-prio",
                "target_type": "kg_entry",
                "target_id": "card-c1",
                "match_level": "direct",
                "status": "confirmed",
                "evidence": {"confirmed_by": mapping_store.AUTO},
            },
        ],
    )
    by_src_tgt = {(r["source_id"], r["target_id"]): r for r in seeded["items"]}
    excl_orig = by_src_tgt[("it-excl", "card-src")]
    pc_orig = by_src_tgt[("it-pc", "card-src")]

    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        stats = mapping_store.distribute_mappings_conn(
            conn,
            "kg_entry",
            "card-src",
            keep_keys_on_source=["ws-b1/it-pc"],
            assignments={
                "card-c1": [
                    "ws-b1/it-excl",
                    "ws-b1/it-pc",
                    "ws-b1/it-multi",
                    "ws-b1/it-rej",
                    "ws-b1/it-sug",
                    "ws-b1/it-stale",
                    "ws-b1/it-prio",
                ],
                "card-c2": ["ws-b1/it-multi"],
            },
        )

    assert stats == {"migrated": 1, "copied": 3, "deduplicated": 1, "total": 5}

    src_rows = {r["source_id"]: r for r in mapping_store.list_by_target(db, target_type="kg_entry", target_id="card-src")}
    assert set(src_rows.keys()) == {"it-pc", "it-rej", "it-sug", "it-stale"}

    c1_rows = {r["source_id"]: r for r in mapping_store.list_by_target(db, target_type="kg_entry", target_id="card-c1")}
    c2_rows = {r["source_id"]: r for r in mapping_store.list_by_target(db, target_type="kg_entry", target_id="card-c2")}

    # Exclusive key updated in place preserving id and created_at
    assert c1_rows["it-excl"]["id"] == excl_orig["id"]
    assert c1_rows["it-excl"]["created_at"] == excl_orig["created_at"]
    # Parent-child shared copied with new id
    assert c1_rows["it-pc"]["id"] != pc_orig["id"]
    assert c1_rows["it-pc"]["id"].startswith("km-")
    assert src_rows["it-pc"]["id"] == pc_orig["id"]
    # Multi-child shared copied to both, source deleted
    assert "it-multi" in c1_rows and "it-multi" in c2_rows and "it-multi" not in src_rows
    # Conflict priority upgraded: human confirmed beat auto confirmed
    assert "confirmed_by" not in c1_rows["it-prio"]["evidence"]
    # Non-confirmed never migrated
    assert not ({"it-rej", "it-sug", "it-stale"} & set(c1_rows.keys()))

