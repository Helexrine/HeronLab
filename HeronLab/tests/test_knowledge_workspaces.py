"""Knowledge graph workspaces, legacy migration, global uniqueness, and archive/restore tests."""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from backend.core.archive import ARCHIVE_META_FILENAME, ARCHIVE_STATE_FILENAME
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.knowledge import workspaces as kg_ws

DUMP = Path(__file__).resolve().parent / "fixtures" / "knowledge_before_module.sql"


def _make_client(tmp_path: Path) -> tuple[HeronDB, TestClient]:
    data_root = tmp_path / "heron_data"
    db = HeronDB(db_path=tmp_path / "heron.db")
    db.set_global_setting("data_root", str(data_root))
    reset_db_singleton(db)
    return db, TestClient(create_app(), base_url="http://127.0.0.1")


def test_legacy_db_read_only_returns_virtual_default_without_writes(tmp_path: Path) -> None:
    db_path = tmp_path / "heron.db"
    conn = sqlite3.connect(db_path)
    dump = DUMP.read_text(encoding="utf-8").replace("/old_data", tmp_path.as_posix())
    conn.executescript(dump)
    conn.close()

    db = HeronDB(db_path=db_path)
    reset_db_singleton(db)
    try:
        client = TestClient(create_app(), base_url="http://127.0.0.1")
        r_graph = client.get("/api/knowledge/graph")
        r_list = client.get("/api/knowledge/workspaces")
        r_default = client.get(f"/api/knowledge/workspaces/{kg_ws.DEFAULT_WORKSPACE_ID}")
    finally:
        reset_db_singleton(None)

    assert r_graph.status_code == 200
    assert r_list.status_code == 200
    assert r_default.status_code == 200

    graph = r_graph.json()
    ws_list = r_list.json()
    assert len(ws_list) == 1
    assert ws_list[0]["id"] == kg_ws.DEFAULT_WORKSPACE_ID
    assert ws_list[0]["slug"] == kg_ws.DEFAULT_WORKSPACE_SLUG
    assert ws_list[0]["is_default"] == 1
    assert ws_list[0]["card_count"] == 6
    assert graph["workspaces"] == ws_list
    assert all(c["workspace_id"] == kg_ws.DEFAULT_WORKSPACE_ID for c in graph["cards"])
    assert r_default.json() == ws_list[0]

    # Zero DB writes and zero disk directories created
    with db.connect() as check:
        assert check.execute("SELECT COUNT(*) FROM kg_workspaces").fetchone()[0] == 0
        assert check.execute("SELECT COUNT(*) FROM kg_workspace_cards").fetchone()[0] == 0
    kg_root = db.get_data_root() / "workspaces" / "knowledge"
    assert not kg_root.exists() or list(kg_root.iterdir()) == []


def test_first_write_materializes_default_workspace_and_legacy_cards(tmp_path: Path) -> None:
    db_path = tmp_path / "heron.db"
    conn = sqlite3.connect(db_path)
    dump = DUMP.read_text(encoding="utf-8").replace("/old_data", tmp_path.as_posix())
    conn.executescript(dump)
    conn.close()

    data_root = tmp_path / "heron_data"
    db = HeronDB(db_path=db_path)
    db.set_global_setting("data_root", str(data_root))
    reset_db_singleton(db)
    try:
        client = TestClient(create_app(), base_url="http://127.0.0.1")
        r_ws = client.post("/api/knowledge/workspaces", json={"title": "Organic", "subject": "Chem"})
        assert r_ws.status_code == 200
        organic = r_ws.json()
    finally:
        reset_db_singleton(None)

    default_meta = data_root / "workspaces" / "knowledge" / "default" / "workspace.json"
    organic_meta = data_root / "workspaces" / "knowledge" / organic["slug"] / "workspace.json"
    assert default_meta.is_file()
    assert organic_meta.is_file()
    assert json.loads(default_meta.read_text(encoding="utf-8"))["workspace_id"] == kg_ws.DEFAULT_WORKSPACE_ID

    with db.connect() as check:
        ws_count = check.execute("SELECT COUNT(*) FROM kg_workspaces").fetchone()[0]
        assigned = check.execute(
            "SELECT COUNT(*) FROM kg_workspace_cards WHERE workspace_id = ?",
            (kg_ws.DEFAULT_WORKSPACE_ID,),
        ).fetchone()[0]
    assert ws_count == 2
    assert assigned == 6


def test_workspace_crud_global_uniqueness_and_card_moves(tmp_path: Path) -> None:
    db, client = _make_client(tmp_path)
    try:
        r_a = client.post("/api/knowledge/workspaces", json={"title": "Inorganic", "subject": "Chem"})
        r_b = client.post("/api/knowledge/workspaces", json={"title": "Organic", "subject": "Chem"})
        assert r_a.status_code == 200 and r_b.status_code == 200
        ws_a, ws_b = r_a.json(), r_b.json()

        # Rename and change slug -> moves directory and updates workspace.json
        r_upd = client.patch(
            f"/api/knowledge/workspaces/{ws_b['id']}",
            json={"title": "Organic Chem", "slug": "organic-chem", "subject": "AL-Chem"},
        )
        assert r_upd.status_code == 200
        ws_b_new = r_upd.json()
        assert ws_b_new["title"] == "Organic Chem"
        assert ws_b_new["slug"] == "organic-chem"
        kg_root = db.get_data_root() / "workspaces" / "knowledge"
        assert not (kg_root / ws_b["slug"]).exists()
        meta_path = kg_root / "organic-chem" / "workspace.json"
        assert meta_path.is_file()
        assert json.loads(meta_path.read_text(encoding="utf-8"))["title"] == "Organic Chem"

        # Set default switches default cleanly
        r_def = client.patch(f"/api/knowledge/workspaces/{ws_a['id']}", json={"is_default": True})
        assert r_def.status_code == 200 and r_def.json()["is_default"] == 1
        all_ws = {w["id"]: w for w in client.get("/api/knowledge/workspaces").json()}
        assert all_ws[ws_a["id"]]["is_default"] == 1
        assert all_ws[kg_ws.DEFAULT_WORKSPACE_ID]["is_default"] == 0

        # Global uniqueness across workspaces (title and alias)
        c1 = client.post("/api/knowledge/cards", json={"title": "Ammonia", "workspace_id": ws_a["id"]})
        assert c1.status_code == 200
        c1_id = c1.json()["card_id"]
        assert client.patch(
            f"/api/knowledge/cards/{c1_id}", json={"title": "Ammonia", "aliases": ["NH3"]}
        ).status_code == 200

        dup_title = client.post("/api/knowledge/cards", json={"title": "Ammonia", "workspace_id": ws_b["id"]})
        dup_alias = client.post("/api/knowledge/cards", json={"title": "nh3", "workspace_id": ws_b["id"]})
        assert dup_title.status_code == 409
        assert dup_alias.status_code == 409

        c2 = client.post("/api/knowledge/cards", json={"title": "Benzene", "workspace_id": ws_b["id"]})
        c3 = client.post("/api/knowledge/cards", json={"title": "Toluene", "workspace_id": ws_b["id"]})
        assert c2.status_code == 200 and c3.status_code == 200
        c2_id, c3_id = c2.json()["card_id"], c3.json()["card_id"]

        # Rename collision across workspaces returns 409
        assert client.patch(
            f"/api/knowledge/cards/{c2_id}", json={"title": "NH3", "aliases": []}
        ).status_code == 409

        # Single-card move
        r_move = client.post(
            f"/api/knowledge/cards/{c1_id}/move",
            json={"target_workspace_id": ws_b["id"]},
        )
        assert r_move.status_code == 200
        cards = {c["id"]: c for c in r_move.json()["cards"]}
        assert cards[c1_id]["workspace_id"] == ws_b["id"]

        # Bulk move
        r_bulk = client.post(
            f"/api/knowledge/workspaces/{ws_a['id']}/cards/move",
            json={"card_ids": [c2_id, c3_id]},
        )
        assert r_bulk.status_code == 200
        cards = {c["id"]: c for c in r_bulk.json()["cards"]}
        assert cards[c2_id]["workspace_id"] == ws_a["id"]
        assert cards[c3_id]["workspace_id"] == ws_a["id"]

        ws_counts = {w["id"]: w["card_count"] for w in r_bulk.json()["workspaces"]}
        assert ws_counts[ws_a["id"]] == 2
        assert ws_counts[ws_b["id"]] == 1
    finally:
        reset_db_singleton(None)


def test_cross_workspace_archive_restore_and_overwrite_and_default_promotion(tmp_path: Path) -> None:
    db, client = _make_client(tmp_path)
    try:
        ws_a = client.post("/api/knowledge/workspaces", json={"title": "Alpha"}).json()
        ws_b = client.post("/api/knowledge/workspaces", json={"title": "Beta"}).json()

        a_card = client.post(
            "/api/knowledge/cards", json={"title": "AcidBase", "workspace_id": ws_a["id"]}
        ).json()["card_id"]
        b_parent = client.post(
            "/api/knowledge/cards", json={"title": "Aromatic", "workspace_id": ws_b["id"]}
        ).json()["card_id"]
        b_child = client.post(
            "/api/knowledge/cards", json={"title": "Benzene", "workspace_id": ws_b["id"]}
        ).json()["card_id"]

        # Internal branch in Beta + cross-workspace reference from Alpha to Beta's child
        assert client.post(
            "/api/knowledge/placements",
            json={"owner_id": b_parent, "card_id": b_child, "branch_title": "Ring", "kind": "child"},
        ).status_code == 200
        assert client.post(
            "/api/knowledge/placements",
            json={"owner_id": a_card, "card_id": b_child, "branch_title": "Related", "kind": "related"},
        ).status_code == 200

        # Archive Beta (even if its directory was manually removed beforehand, recreate safely)
        r_del = client.delete(f"/api/knowledge/workspaces/{ws_b['id']}")
        assert r_del.status_code == 200
        archived = Path(r_del.json()["archived_to"])
        assert archived.is_dir()
        assert (archived / ARCHIVE_META_FILENAME).is_file()
        assert (archived / ARCHIVE_STATE_FILENAME).is_file()

        # Cross-workspace reference removed from active graph while Beta is archived
        mid_cards = {c["id"]: c for c in client.get("/api/knowledge/graph").json()["cards"]}
        assert b_child not in mid_cards
        assert all(b_child not in br["card_ids"] for br in mid_cards[a_card]["branches"])

        # Collision returns 409 and preserves archive intact
        dup = client.post(
            "/api/knowledge/cards", json={"title": "Benzene", "workspace_id": ws_a["id"]}
        ).json()["card_id"]
        r_fail = client.post(
            f"/api/modules-manager/modules/knowledge/archives/{archived.name}/restore",
            json={"strategy": "direct"},
        )
        assert r_fail.status_code == 409
        assert archived.is_dir()
        assert (archived / ARCHIVE_META_FILENAME).is_file()
        assert (archived / ARCHIVE_STATE_FILENAME).is_file()

        # Delete collision card -> restore succeeds with internal + external refs intact
        assert client.delete(f"/api/knowledge/cards/{dup}").status_code == 200
        r_ok = client.post(
            f"/api/modules-manager/modules/knowledge/archives/{archived.name}/restore",
            json={"strategy": "direct"},
        )
        assert r_ok.status_code == 200
        assert r_ok.json()["preserved_original_id"] is True

        restored_cards = {c["id"]: c for c in client.get("/api/knowledge/graph").json()["cards"]}
        assert b_parent in restored_cards and b_child in restored_cards
        assert any(b_child in br["card_ids"] for br in restored_cards[b_parent]["branches"])
        assert any(b_child in br["card_ids"] for br in restored_cards[a_card]["branches"])

        # Overwrite strategy displaces cleanly without double-archiving
        r_del2 = client.delete(f"/api/knowledge/workspaces/{ws_b['id']}")
        archived2 = Path(r_del2.json()["archived_to"])
        archive_root = db.get_data_root() / "workspaces" / "knowledge" / "ARCHIVED"
        ws_b_replacement = client.post(
            "/api/knowledge/workspaces", json={"title": "Beta", "slug": ws_b["slug"]}
        ).json()
        client.post(
            "/api/knowledge/cards",
            json={"title": "ReplacementCard", "workspace_id": ws_b_replacement["id"]},
        )
        before_archives = {p.name for p in archive_root.iterdir() if p.is_dir()}
        r_over = client.post(
            f"/api/modules-manager/modules/knowledge/archives/{archived2.name}/restore",
            json={"strategy": "archive_and_overwrite"},
        )
        assert r_over.status_code == 200
        after_archives = {p.name for p in archive_root.iterdir() if p.is_dir()}
        # Original archive restored (removed), exactly one displaced archive added
        assert len(after_archives - before_archives) == 1
        assert len(before_archives - after_archives) == 1

        # Deleting default workspace promotes next remaining workspace
        r_del_def = client.delete(f"/api/knowledge/workspaces/{kg_ws.DEFAULT_WORKSPACE_ID}")
        assert r_del_def.status_code == 200
        remaining = client.get("/api/knowledge/workspaces").json()
        assert len(remaining) >= 1
        assert sum(1 for w in remaining if w["is_default"] == 1) == 1
    finally:
        reset_db_singleton(None)
