"""Tests for knowledge card assets (upload/crop) and card splitting (preview/apply)."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.core import mapping_store, material_items, review
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.knowledge import split as kg_split, store, updates, workspaces as kg_workspaces
from backend.modules.knowledge import runs as kg_runs


@pytest.fixture
def env(tmp_path: Path):
    db = HeronDB(db_path=tmp_path / "heron.db")
    data_root = tmp_path / "data"
    db.set_global_setting("data_root", str(data_root))
    reset_db_singleton(db)
    yield TestClient(create_app(), base_url="http://127.0.0.1"), db, data_root, tmp_path
    reset_db_singleton(None)


# 1x1 transparent PNG in base64
TINY_PNG_B64 = (
    "data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
)
TINY_PNG_BYTES = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def test_card_asset_upload_and_get(env) -> None:
    client, db, data_root, _ = env
    card_id = store.create_card(db, "Test Element")

    # 1. Upload base64 image
    res = client.post(
        f"/api/knowledge/cards/{card_id}/assets",
        json={"image_data": TINY_PNG_B64, "caption": "Micro Structure"},
    )
    assert res.status_code == 200
    data = res.json()
    assert "asset_url" in data
    assert "filename" in data
    assert data["filename"].endswith(".png")
    assert "![Micro Structure]" in data["markdown"]

    # 2. Verify file saved on disk
    asset_file = data_root / "assets" / "knowledge" / card_id / data["filename"]
    assert asset_file.exists()
    assert asset_file.read_bytes() == TINY_PNG_BYTES

    # 3. GET asset via endpoint
    get_res = client.get(data["asset_url"])
    assert get_res.status_code == 200
    assert get_res.headers["content-type"].startswith("image/png")
    assert get_res.content == TINY_PNG_BYTES

    # 4. GET non-existent asset -> 404
    missing_res = client.get(f"/api/knowledge/cards/{card_id}/assets/non_existent.png")
    assert missing_res.status_code == 404


def test_card_asset_crop_mock(env) -> None:
    client, db, data_root, tmp_path = env
    card_id = store.create_card(db, "Cropped Card")

    # Setup mock workspace
    ws_dir = tmp_path / "ws-chem"
    ws_dir.mkdir(parents=True, exist_ok=True)
    pdf_file = ws_dir / "book.pdf"
    pdf_file.touch()
    state_file = ws_dir / "state.json"
    state_file.write_text(
        json.dumps({
            "book": {
                "short_name": "chem_book",
                "source_file": str(pdf_file),
            },
            "page_offset": 0,
        }),
        encoding="utf-8",
    )

    with db.connect() as conn:
        conn.execute(
            "INSERT INTO workspaces (id, module_type, slug, title, subject, workspace_path, output_path, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("ws-chem", "textbook", "ws-chem", "Chemistry Workspace", "chemistry", str(ws_dir), str(ws_dir / "output"), "2026-12-26T00:00:00Z", "2026-12-26T00:00:00Z"),
        )

    # Mock _crop_workspace_page to return our tiny png bytes
    with patch(
        "backend.modules.knowledge.router._crop_workspace_page",
        return_value=TINY_PNG_BYTES,
    ):
        res = client.post(
            f"/api/knowledge/cards/{card_id}/assets",
            json={
                "crop": {
                    "workspace_id": "ws-chem",
                    "page": 42,
                    "box": [0.1, 0.2, 0.8, 0.9],
                },
                "caption": "Reversible Reaction",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert "asset_url" in data
        assert "[chem_book p.42](#src/ws-chem/42)" in data["markdown"]

        # Verify on disk
        asset_file = data_root / "assets" / "knowledge" / card_id / data["filename"]
        assert asset_file.exists()
        assert asset_file.read_bytes() == TINY_PNG_BYTES


def test_split_preview_headings(env) -> None:
    client, db, _, _ = env
    card_id = store.create_card(db, "Halogens")

    body = (
        "General introduction to halogens.\n\n"
        "## Chlorine\nChlorine is a yellow-green gas.\n\n"
        "## Bromine\nBromine is a reddish-brown liquid.\n"
    )
    store.save_card_body(db, card_id, body)

    res = client.post(
        f"/api/knowledge/cards/{card_id}/split/preview",
        json={"mode": "headings"},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["card_id"] == card_id
    assert data["parent_summary"] == "General introduction to halogens."
    assert len(data["children"]) == 2
    assert data["children"][0]["title"] == "Chlorine"
    assert "yellow-green gas" in data["children"][0]["body"]
    assert data["children"][1]["title"] == "Bromine"
    assert "reddish-brown liquid" in data["children"][1]["body"]


def test_split_preview_headings_error_no_headings(env) -> None:
    client, db, _, _ = env
    card_id = store.create_card(db, "Plain Card")
    store.save_card_body(db, card_id, "No subheadings in this card at all.")

    res = client.post(
        f"/api/knowledge/cards/{card_id}/split/preview",
        json={"mode": "headings"},
    )
    assert res.status_code == 400
    assert "No '## ' headings" in res.json()["detail"]


def test_split_preview_ai_mode(env) -> None:
    client, db, _, _ = env
    card_id = store.create_card(db, "AI Target")
    store.save_card_body(db, card_id, "Long undivided article...")

    ai_return = {
        "parent_summary": "Summary overview of AI Target",
        "parent_items": [],
        "children": [
            {
                "title": "Subtopic 1",
                "body": "Subtopic 1 content",
                "items": [],
            },
            {
                "title": "Subtopic 2",
                "body": "Subtopic 2 content",
                "items": [],
            },
        ],
    }

    with patch("backend.core.text_models.TextClient.chat_json", new_callable=AsyncMock, return_value=ai_return):
        res = client.post(
            f"/api/knowledge/cards/{card_id}/split/preview",
            json={"mode": "ai"},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["parent_summary"] == "Summary overview of AI Target"
        assert len(data["children"]) == 2
        assert data["children"][0]["title"] == "Subtopic 1"


def test_split_apply_creates_children_and_saves_versions(env) -> None:
    client, db, _, _ = env
    card_id = store.create_card(db, "Parent Substance")
    original_body = "Old parent full text"
    store.save_card_body(db, card_id, original_body)

    # Apply split into 2 children
    res = client.post(
        f"/api/knowledge/cards/{card_id}/split/apply",
        json={
            "mode": "headings",
            "parent_summary": "Updated parent summary overview",
            "parent_items": [],
            "children": [
                {
                    "title": "Child Substance A",
                    "body_md": "Content A",
                    "items": [],
                },
                {
                    "title": "Child Substance B",
                    "body_md": "Content B",
                    "items": [],
                },
            ],
        },
    )
    assert res.status_code == 200
    data = res.json()
    assert data["card_id"] == card_id
    assert len(data["children"]) == 2

    # 1. Verify parent card body updated
    updated_card = store.get_card(db, card_id)
    assert updated_card is not None
    assert updated_card["body"] == "Updated parent summary overview"

    # 2. Verify kg_card_versions saved the old body
    versions = store.list_versions(db, card_id)
    assert len(versions) >= 1
    assert any(v["body"] == original_body for v in versions)

    # 3. Verify children were created and attached under "child" branch
    child_a = store.get_card(db, data["children"][0]["id"])
    child_b = store.get_card(db, data["children"][1]["id"])
    assert child_a is not None and child_a["body"] == "Content A"
    assert child_b is not None and child_b["body"] == "Content B"

    # Check parent's branches
    graph = store.get_graph(db)
    parent_in_graph = next(c for c in graph["cards"] if c["id"] == card_id)
    child_branch_card_ids = [
        cid
        for b in parent_in_graph["branches"]
        if b.get("kind") == "child"
        for cid in b["card_ids"]
    ]
    assert child_a["id"] in child_branch_card_ids
    assert child_b["id"] in child_branch_card_ids


def test_split_apply_conflict_check(env) -> None:
    client, db, _, _ = env
    store.create_card(db, "Existing Title")
    target_id = store.create_card(db, "Target Card")

    # Trying to split with a child named "Existing Title" must fail with 409
    res = client.post(
        f"/api/knowledge/cards/{target_id}/split/apply",
        json={
            "mode": "headings",
            "parent_summary": "Summary",
            "parent_items": [],
            "children": [
                {
                    "title": "Existing Title",
                    "body_md": "Body",
                    "items": [],
                }
            ],
        },
    )
    assert res.status_code == 409
    assert "Existing Title" in res.json()["detail"]


def test_rename_card_in_run_and_conflict(env) -> None:
    client, db, _, _ = env
    store.create_card(db, "Global Existing Card")

    # Create a mapping run with a card
    run_dict = {
        "sections": [],
        "chat": [],
        "confirmed": False,
        "assigned": False,
        "assignments": {},
        "duplicates": [],
        "drafts": {},
        "items": [],
        "others": [],
        "update_of": "",
        "missing": 0,
        "by_rule": 0,
        "cards": [
            {
                "cid": "cid-1",
                "title": "Original Run Card",
                "aliases": [],
                "parent": "",
                "existing_id": "",
                "existing_title": "",
                "as_new": True,
                "covers": "",
                "ns": [1, 2],
                "include": True,
                "card_id": "",
            }
        ],
    }
    run = kg_runs._STORE.create(db, run_dict)
    run_id = run["id"]

    # 1. Rename to a new unique title -> 200 OK
    res = client.post(
        f"/api/knowledge/mapping/runs/{run_id}/cards/cid-1/rename",
        json={"title": "Renamed Card Title"},
    )
    assert res.status_code == 200
    saved_run = kg_runs._STORE.get(db, run_id)
    assert saved_run["cards"][0]["title"] == "Renamed Card Title"

    # 2. Rename to an existing title in graph -> 409 Conflict
    conflict_res = client.post(
        f"/api/knowledge/mapping/runs/{run_id}/cards/cid-1/rename",
        json={"title": "Global Existing Card"},
    )
    assert conflict_res.status_code == 409
    assert "Global Existing Card" in conflict_res.json()["detail"]


def test_split_preview_manual_mode(env) -> None:
    client, db, _, _ = env

    # Card without '##' headings returns 200 with source_body and empty children
    plain_id = store.create_card(db, "Plain Manual")
    plain_body = "Paragraph one.\n\nParagraph two."
    store.save_card_body(db, plain_id, plain_body)
    res_plain = client.post(
        f"/api/knowledge/cards/{plain_id}/split/preview",
        json={"mode": "manual"},
    )
    assert res_plain.status_code == 200
    data_plain = res_plain.json()
    assert data_plain["source_body"] == plain_body
    assert data_plain["parent_summary"] == plain_body
    assert data_plain["children"] == []

    # Card with '##' headings pre-populates children and keeps source_body
    headed_id = store.create_card(db, "Headed Manual")
    headed_body = "Intro\n\n## Part A\nBody A\n\n## Part B\nBody B"
    store.save_card_body(db, headed_id, headed_body)
    res_headed = client.post(
        f"/api/knowledge/cards/{headed_id}/split/preview",
        json={"mode": "manual"},
    )
    assert res_headed.status_code == 200
    data_headed = res_headed.json()
    assert data_headed["source_body"] == headed_body
    assert [c["title"] for c in data_headed["children"]] == ["Part A", "Part B"]


def _seed_mapped_parent(
    db: HeronDB,
    tmp_path: Path,
    *,
    title: str = "Parent Topic",
    book_title: str = "Greenwood",
) -> tuple[str, str, str, list[dict]]:
    """Create a textbook workspace with two confirmed items mapped to a new card."""
    ws_dir = tmp_path / book_title
    (ws_dir / "parsed").mkdir(parents=True, exist_ok=True)
    (ws_dir / "parsed" / "book_full.md").write_text(
        "<a id=\"p0513\"></a>\n<!-- pdf_page 12 printed_page 513 -->\n\n"
        "## 15.5 Hydrides\n\n"
        "Ammonia boils at 239.7 K.\n\n"
        "Ammonia is a weak base.\n",
        encoding="utf-8",
    )
    ws = db.create_workspace(
        module_type="textbook",
        slug=book_title.lower(),
        title=book_title,
        subject="Chemistry",
        workspace_path=ws_dir,
        output_path=ws_dir / "output",
    )
    section = material_items.read_sections(ws_dir)[0]
    items = [
        {"id": "it-1", "kind": "fact", "text": "Ammonia boils at 239.7 K.", "page": 513},
        {"id": "it-2", "kind": "fact", "text": "Ammonia is a weak base.", "page": 513},
    ]
    material_items.save(
        ws_dir,
        {
            "key": section["key"],
            "rules": material_items.CHECK_RULES,
            "items": items,
            "corrections": [],
        },
    )
    card_id = store.create_card(db, title)
    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": ws["id"],
                "source_id": it["id"],
                "target_type": "kg_entry",
                "target_id": card_id,
                "match_level": "direct",
                "status": "confirmed",
                "evidence": {"unit": section["key"]},
            }
            for it in items
        ],
    )
    return card_id, ws["id"], section["key"], items


def test_split_apply_rejects_child_matching_parent_title_or_alias(env) -> None:
    client, db, _, _ = env
    parent_id = store.create_card(db, "Halogens")
    store.rename_card(db, parent_id, "Halogens", ["Group 17"])
    original_body = "Overview text.\n\n## group 17\nAlias heading.\n\n## Halogens\nTitle heading."
    store.save_card_body(db, parent_id, original_body)

    # Preview must flag collisions with the parent's own title and alias
    preview = client.post(
        f"/api/knowledge/cards/{parent_id}/split/preview",
        json={"mode": "headings"},
    )
    assert preview.status_code == 200
    assert all(c["name_conflict"] is True for c in preview.json()["children"])

    # Applying with child matching parent title (case/spacing folded) or alias must fail before writing
    for conflicting_title in ("halogens", "Group 17"):
        res = client.post(
            f"/api/knowledge/cards/{parent_id}/split/apply",
            json={
                "parent_summary": "Mutated summary",
                "parent_items": [],
                "children": [{"title": conflicting_title, "body": "Child body", "items": []}],
            },
        )
        assert res.status_code == 409
        assert store.get_card_body(db, parent_id) == original_body
        assert store.list_versions(db, parent_id) == []
        graph = store.get_graph(db)
        assert len(graph["cards"]) == 1
        assert graph["cards"][0]["branches"] == []


def test_split_apply_rejects_existing_card_without_attaching(env) -> None:
    client, db, _, _ = env
    existing_id = store.create_card(db, "Chlorine")
    store.rename_card(db, existing_id, "Chlorine", ["Cl2"])
    store.save_card_body(db, existing_id, "Original chlorine text")

    parent_id = store.create_card(db, "Halogens")
    store.save_card_body(db, parent_id, "Original parent text")

    for conflicting_title in ("Chlorine", "cl2"):
        res = client.post(
            f"/api/knowledge/cards/{parent_id}/split/apply",
            json={
                "parent_summary": "Should not overwrite",
                "parent_items": [],
                "children": [{"title": conflicting_title, "body": "New body", "items": []}],
            },
        )
        assert res.status_code == 409
        assert store.get_card_body(db, parent_id) == "Original parent text"
        assert store.get_card_body(db, existing_id) == "Original chlorine text"
        assert store.list_versions(db, parent_id) == []
        parent_graph = next(c for c in store.get_graph(db)["cards"] if c["id"] == parent_id)
        assert parent_graph["branches"] == []


def test_split_apply_rolls_back_atomically_on_midway_failure(env) -> None:
    client, db, _, tmp_path = env
    parent_id, ws_id, _, _ = _seed_mapped_parent(db, tmp_path, title="Atomic Parent")
    original_body = "Original atomic body"
    store.save_card_body(db, parent_id, original_body)

    # Case A: simulated failure on child 2 after parent write + child 1 create/place/write/mapping transfer
    real_write_text_conn = store.write_text_conn
    calls = 0

    def fail_on_third(*args, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 3:
            raise RuntimeError("boom on child 2")
        return real_write_text_conn(*args, **kwargs)

    with patch("backend.modules.knowledge.store.write_text_conn", side_effect=fail_on_third):
        with pytest.raises(RuntimeError, match="boom on child 2"):
            kg_split.split_apply(
                db,
                parent_id,
                {
                    "parent_summary": "New summary [#1]",
                    "parent_items": [],
                    "children": [
                        {"title": "Child One", "body": "Body 1 [#1]", "items": [1]},
                        {"title": "Child Two", "body": "Body 2 [#2]", "items": [2]},
                    ],
                },
            )

    assert store.get_card_body(db, parent_id) == original_body
    assert store.list_versions(db, parent_id) == []
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM kg_cards").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM kg_card_names").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM kg_branches").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM kg_branch_items").fetchone()[0] == 0
    mappings = mapping_store.list_by_target(db, target_type="kg_entry")
    assert len(mappings) == 2
    assert all(m["target_id"] == parent_id and m["source_workspace_id"] == ws_id for m in mappings)

    # Case B: real validation error when branch_title already exists as 'related'
    store.create_branch(db, parent_id, "相关", kind="related")
    res = client.post(
        f"/api/knowledge/cards/{parent_id}/split/apply",
        json={
            "branch_title": "相关",
            "parent_summary": "Should roll back",
            "parent_items": [],
            "children": [{"title": "Child X", "body": "Body X", "items": [1]}],
        },
    )
    assert res.status_code == 400
    assert store.get_card_body(db, parent_id) == original_body
    assert store.list_versions(db, parent_id) == []
    assert len(store.get_graph(db)["cards"]) == 1


def test_split_apply_preserves_hand_locked_paragraphs_on_parent_and_children(env) -> None:
    _, db, _, tmp_path = env
    parent_id, _, _, _ = _seed_mapped_parent(db, tmp_path, title="Hand Lock Parent")
    ai_parent = "AI intro paragraph."
    hand_parent = "User handwritten parent note."
    hand_child = "User handwritten child note."
    ai_child = "AI generated child paragraph."
    single_newline_hand = "Single newline user note."

    store.write_text(
        db,
        parent_id,
        f"{ai_parent}\n\n{hand_parent}\n\n{hand_child}\n\n## Topic\n{single_newline_hand}",
        {"items": [], "hand": []},
        before={},
    )
    # Simulate user adding/editing paragraphs manually (no version update, so they differ from AI version)
    store.save_card_body(
        db,
        parent_id,
        f"{ai_parent}\n\n{hand_parent}\n\n{hand_child}\n\n## Topic\n{single_newline_hand}",
    )
    # Rewrite AI baseline without the hand paragraphs so Material.text marks them as hand
    store.write_text(db, parent_id, ai_parent, {"items": [], "hand": []}, before={})
    store.save_card_body(
        db,
        parent_id,
        f"{ai_parent}\n\n{hand_parent}\n\n{hand_child}\n\n## Topic\n{single_newline_hand}",
    )

    result = kg_split.split_apply(
        db,
        parent_id,
        {
            "parent_summary": f"{ai_parent}\n\n{hand_parent}",
            "parent_items": [],
            "children": [
                {"title": "Child One", "body": f"{hand_child}\n\n{ai_child}", "items": []},
                {"title": "Topic", "body": single_newline_hand, "items": []},
            ],
        },
    )
    child_one_id = result["children"][0]["id"]
    topic_id = result["children"][1]["id"]

    mat = kg_runs.material_of(db)
    parent_blocks = {b.markdown.strip(): b.locked for b in updates.split(mat.text(parent_id))}
    assert parent_blocks[ai_parent] is False
    assert parent_blocks[hand_parent] is True

    child_one_blocks = {b.markdown.strip(): b.locked for b in updates.split(mat.text(child_one_id))}
    assert child_one_blocks[hand_child] is True
    assert child_one_blocks[ai_child] is False

    topic_blocks = {b.markdown.strip(): b.locked for b in updates.split(mat.text(topic_id))}
    assert topic_blocks[single_newline_hand] is True


def test_split_apply_renders_citations_and_records_valid_source_entries(env) -> None:
    _, db, _, tmp_path = env
    parent_id, ws_id, unit_key, items = _seed_mapped_parent(db, tmp_path, title="Cited Parent")
    store.save_card_body(db, parent_id, "Original text with facts.")

    result = kg_split.split_apply(
        db,
        parent_id,
        {
            "parent_summary": "Overview boiling point [#1].",
            "parent_items": [1],
            "children": [
                {"title": "Basicity", "body": "Weak base behavior [#2].", "items": [2]},
            ],
        },
    )
    child_id = result["children"][0]["id"]

    parent_body = store.get_card_body(db, parent_id) or ""
    child_body = store.get_card_body(db, child_id) or ""
    assert "[#1]" not in parent_body and f"(#src/{ws_id}/513/" in parent_body
    assert "[#2]" not in child_body and f"(#src/{ws_id}/513/" in child_body

    latest = store.latest_versions(db)
    for cid, expected_item_id in ((parent_id, items[0]["id"]), (child_id, items[1]["id"])):
        src_items = latest[cid]["sources"]["items"]
        assert len(src_items) == 1
        entry = src_items[0]
        assert entry["key"] == f"{ws_id}/{expected_item_id}"
        assert entry["module"] == "textbook"
        assert entry["kind"] == "text_item"
        assert entry["unit"] == unit_key
        assert entry["book"] == "Greenwood"
        assert entry["item_kind"] == "fact"
        assert entry["page"] == 513
        assert entry["cited"] is True

    mat = kg_runs.material_of(db)
    parent_mat = mat.card(parent_id)
    child_mat = mat.card(child_id)
    assert [i["id"] for i in parent_mat["items"]] == [items[0]["id"]]
    assert [i["id"] for i in child_mat["items"]] == [items[1]["id"]]
    assert all(i["state"] == "written" for i in parent_mat["items"] + child_mat["items"])
    assert mat.changes() == {}

    child_mappings = mapping_store.list_by_target(db, target_type="kg_entry", target_id=child_id)
    parent_mappings = mapping_store.list_by_target(db, target_type="kg_entry", target_id=parent_id)
    assert [m["source_id"] for m in parent_mappings] == [items[0]["id"]]
    assert [m["source_id"] for m in child_mappings] == [items[1]["id"]]


def test_split_apply_run_sync_failure_keeps_committed_graph_and_warns(env) -> None:
    _, db, _, _ = env
    parent_id = store.create_card(db, "Sync Warn Parent")
    store.save_card_body(db, parent_id, "Original text")

    with patch("backend.modules.knowledge.runs.list_runs", side_effect=RuntimeError("sync failed")):
        res = kg_split.split_apply(
            db,
            parent_id,
            {
                "parent_summary": "Updated summary",
                "parent_items": [],
                "children": [{"title": "Synced Child", "body": "Child text", "items": []}],
            },
        )

    assert res["ok"] is True
    assert res.get("warnings")
    assert "sync failed" in res["warnings"][0]
    assert store.get_card_body(db, parent_id) == "Updated summary"
    assert store.get_card(db, res["children"][0]["id"]) is not None


def test_knowledge_conn_helpers_share_single_begin_immediate_transaction(env) -> None:
    _, db, _, _ = env
    ws1 = kg_workspaces.create_workspace(db, "WS One")["id"]
    ws2 = kg_workspaces.create_workspace(db, "WS Two")["id"]
    extra_id = store.create_card(db, "Extra Card", workspace_id=ws1)
    store.save_card_body(db, extra_id, "Extra body")
    review.add(db, store.REVIEW_ID, [extra_id])
    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": "bk-1",
                "source_id": "kp-1",
                "target_type": "kg_entry",
                "target_id": extra_id,
                "match_level": "refined",
                "status": "confirmed",
            }
        ],
    )

    undo_before = len(store._DELETED_CARDS)
    with pytest.raises(RuntimeError, match="rollback check"):
        with db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            a_id = store.create_card_conn(conn, "Card A", workspace_id=ws1)
            b_id = store.create_card_conn(conn, "Card B", workspace_id=ws1)
            store.rename_card_conn(conn, b_id, "Card B2", ["Alias B"])
            br1 = store.create_branch_conn(conn, a_id, "Branch 1", kind="child")
            br2 = store.create_branch_conn(conn, a_id, "Branch 2", kind="related")
            store.update_branch_conn(conn, br2, title="Branch 2R")
            store.reorder_branches_conn(conn, a_id, [br2, br1])
            store.place_card_conn(conn, a_id, card_id=b_id, branch_id=br1)
            store.remove_from_branch_conn(conn, br1, b_id)
            store.delete_branch_conn(conn, br2)
            store.write_text_conn(conn, a_id, "Text A", {"items": [], "hand": []}, before={})
            kg_workspaces.move_card_conn(conn, a_id, ws2)
            mapping_store.transfer_mappings_conn(conn, "kg_entry", extra_id, a_id, ["kp-1"])
            store.merge_cards_conn(conn, extra_id, a_id, db=db)
            store.delete_card_conn(conn, b_id, db=db)
            raise RuntimeError("rollback check")

    # Rollback left original state intact and did not leak undo tokens
    assert len(store._DELETED_CARDS) == undo_before
    assert store.get_card(db, extra_id) is not None
    assert [m["target_id"] for m in mapping_store.list_by_target(db, target_type="kg_entry")] == [extra_id]

    # Commit path succeeds with zero locking and register_deleted_card enables undo
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        a_id = store.create_card_conn(conn, "Card A", workspace_id=ws1)
        b_id = store.create_card_conn(conn, "Card B", workspace_id=ws1)
        store.write_text_conn(conn, a_id, "Text A", {"items": [], "hand": []}, before={})
        kg_workspaces.move_card_conn(conn, a_id, ws2)
        store.merge_cards_conn(conn, extra_id, a_id, db=db)
        saved = store.delete_card_conn(conn, b_id, db=db)

    assert store.get_card(db, extra_id) is None
    assert store.get_card(db, b_id) is None
    assert kg_workspaces.get_card_workspace_id(db, a_id) == ws2
    assert [m["target_id"] for m in mapping_store.list_by_target(db, target_type="kg_entry")] == [a_id]
    assert a_id in review.statuses(db, store.REVIEW_ID, [a_id])

    token = store.register_deleted_card(saved)
    assert store.restore_card(db, token) == b_id
    assert store.get_card(db, b_id) is not None


def test_split_apply_blocks_byte_exact_shared_mappings_and_receipt(env) -> None:
    _, db, _, tmp_path = env
    parent_id, ws_id, unit_key, items = _seed_mapped_parent(db, tmp_path, title="Lossless Parent")
    # Seed a 3rd confirmed item
    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_kp",
                "source_workspace_id": ws_id,
                "source_id": "it-extra-3",
                "target_type": "kg_entry",
                "target_id": parent_id,
                "match_level": "direct",
                "status": "confirmed",
                "evidence": {"unit": unit_key},
            }
        ],
    )
    k1 = f"{ws_id}/{items[0]['id']}"
    k2 = f"{ws_id}/{items[1]['id']}"
    intro = "Parent intro paragraph (handwritten)."
    tbl = "| Col A | Col B |\n| --- | --- |\n| 1 | 2 |"
    eq = f"$$\nE = mc^2\n$$\nRef [G p. 513](#src/{ws_id}/513/{items[0]['id']})"
    fact2 = f"Detail fact [G p. 513](#src/{ws_id}/513/{items[1]['id']})"
    body = f"{intro}\n\n{tbl}\n\n{eq}\n\n{fact2}"
    # Mark intro as handwritten by setting baseline without intro, then saving full body
    store.write_text(db, parent_id, f"{tbl}\n\n{eq}\n\n{fact2}", {"items": [], "hand": []}, before={})
    store.save_card_body(db, parent_id, body)

    res = kg_split.split_apply(
        db,
        parent_id,
        {
            "parent_summary": "Overview line.",
            "parent_blocks": [1],
            "parent_item_keys": [k1],
            "children": [
                {"title": "Table & Eq", "blocks": [2, 3], "item_keys": [k1, k2]},
                {"title": "Fact Two", "blocks": [4], "item_keys": [k2]},
            ],
        },
    )
    assert res["ok"] is True
    assert res["parent"]["block_count"] == 2
    assert res["parent"]["locked_blocks"] == [2]
    assert k1 in res["parent"]["item_keys"]
    assert res["mapping_stats"]["copied"] >= 2

    c1_id, c2_id = res["children"][0]["id"], res["children"][1]["id"]
    c1_body = store.get_card_body(db, c1_id) or ""
    assert tbl in c1_body and eq in c1_body
    assert res["children"][0]["block_count"] == 2
    assert res["children"][0]["material_count"] == 2
    assert res["children"][1]["block_count"] == 1
    assert set(res["children"][1]["item_keys"]) == {k2}
    # Parent retains k1 (shared with c1) and unassigned it-extra-3; c1 & c2 share k2 (deleted from parent)
    assert set(res["parent"]["item_keys"]) == {k1, f"{ws_id}/it-extra-3"}
    assert set(res["children"][0]["item_keys"]) == {k1, k2}


def test_sync_runs_on_split_uses_exact_item_key_when_run_n_differs(env) -> None:
    _, db, _, tmp_path = env
    parent_id, ws_id, unit_key, items = _seed_mapped_parent(db, tmp_path, title="RunSync Parent")
    k1 = f"{ws_id}/{items[0]['id']}"
    k2 = f"{ws_id}/{items[1]['id']}"
    store.write_text(db, parent_id, "Block A\n\nBlock B", {"items": [], "hand": []}, before={})

    # Create a run where item numbers are shifted (n=10, n=20) and k2 is in `others`
    run = kg_runs.create_run(db, [{"module": "textbook", "workspace_id": ws_id, "key": unit_key}])
    kg_runs.update_run(
        db,
        run["id"],
        lambda r: r.update(
            {
                "items": [
                    {"n": 10, "module": "textbook", "kind": "text_item", "workspace_id": ws_id, "key": unit_key, "item_id": items[0]["id"]},
                    {"n": 1, "module": "textbook", "kind": "text_item", "workspace_id": ws_id, "key": unit_key, "item_id": "unrelated"},
                ],
                "others": [
                    {"n": 20, "module": "textbook", "kind": "text_item", "workspace_id": ws_id, "key": unit_key, "item_id": items[1]["id"]},
                ],
                "cards": [
                    {
                        "cid": "c_parent",
                        "title": "RunSync Parent",
                        "aliases": [],
                        "parent": "",
                        "existing_id": parent_id,
                        "existing_title": "RunSync Parent",
                        "as_new": False,
                        "covers": "",
                        "ns": [10, 20, 1],
                        "include": True,
                        "card_id": parent_id,
                    }
                ],
                "assignments": {
                    "1": {"cids": ["c_parent"], "approved": True, "dropped": False},
                    "10": {"cids": ["c_parent"], "approved": True, "dropped": False},
                    "20": {"cids": ["c_parent"], "approved": True, "dropped": False},
                },
            }
        ),
    )

    res = kg_split.split_apply(
        db,
        parent_id,
        {
            "parent_blocks": [1],
            "parent_item_keys": [k1],  # shared with child 1
            "children": [
                {"title": "Split Child", "blocks": [2], "item_keys": [k1, k2]},
            ],
        },
        run_id=run["id"],
    )
    assert res["ok"] is True
    updated_run = kg_runs.get_run(db, run["id"])
    p_card = next(c for c in updated_run["cards"] if c["cid"] == "c_parent")
    c_card = next(c for c in updated_run["cards"] if c["card_id"] == res["children"][0]["id"])
    # Unrelated n=1 untouched; shared k1 (n=10) kept on both; exclusive k2 (n=20) moved to child
    assert updated_run["assignments"]["1"]["cids"] == ["c_parent"]
    assert set(updated_run["assignments"]["10"]["cids"]) == {"c_parent", c_card["cid"]}
    assert updated_run["assignments"]["20"]["cids"] == [c_card["cid"]]
    assert 10 in p_card["ns"] and 20 not in p_card["ns"]
    assert set(c_card["ns"]) == {10, 20}


def test_r1_indent_preservation_and_broken_boundary_rejection(env) -> None:
    _, db, _, _ = env
    parent_id = store.create_card(db, "Indent Parent")
    body = "- item one\n\n  continuation line\n\n    code_line = 1"
    store.write_text(db, parent_id, body, {"items": [], "hand": ["continuation line", "code_line = 1"]}, before={})

    # Moving indented list continuation (B2) and indented code block (B3) to position 0 keeps exact indent & lock
    res = kg_split.split_apply(
        db,
        parent_id,
        {
            "parent_blocks": [1],
            "children": [{"title": "Indented Child", "blocks": [2, 3]}],
        },
    )
    child_id = res["children"][0]["id"]
    child_body = store.get_card_body(db, child_id) or ""
    assert child_body.startswith("  continuation line")
    assert "\n\n    code_line = 1" in child_body
    child_blocks = updates.split(kg_runs.material_of(db).text(child_id))
    assert all(b.locked for b in child_blocks if b.markdown.strip())

    # Unclosed code fence / unclosed $$ rejected with BlockBoundaryBrokenError and zero DB write
    bad_fence_id = store.create_card(db, "Bad Fence")
    bad_body = "```python\nx = 1\n\nsecond paragraph"
    store.write_text(db, bad_fence_id, bad_body, {"items": [], "hand": []}, before={})
    # Force two pieces with an unclosed fence directly on join_moved_blocks
    p1 = kg_split.BlockPiece("```python\nx = 1", "", "\n\n", "source", 0, False, "B1")
    p2 = kg_split.BlockPiece("after text", "", "", "source", 1, False, "B2")
    with pytest.raises(kg_split.BlockBoundaryBrokenError) as exc_fence:
        kg_split.join_moved_blocks([p1, p2])
    assert "B1" in exc_fence.value.blocks

    # Unclosed $$ tested via resolve_block_numbers: zero DB write
    bad_math_id = store.create_card(db, "Bad Math")
    store.write_text(db, bad_math_id, "para one\n\npara two", {"items": [], "hand": []}, before={})
    vers_before = len(store.list_versions(db, bad_math_id))
    broken_block = [
        updates.Block("$$\nx = 1", "\n\n", False),
        updates.Block("tail", "", False),
    ]
    with pytest.raises(kg_split.BlockBoundaryBrokenError) as exc_math:
        kg_split.resolve_block_numbers(broken_block, [1, 2], label="test")
    assert "B1" in exc_math.value.blocks
    assert store.get_card_body(db, bad_math_id) == "para one\n\npara two"
    assert len(store.list_versions(db, bad_math_id)) == vers_before

