"""Tests for knowledge card assets (upload/crop) and card splitting (preview/apply)."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from backend.core import mapping_store
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.knowledge import store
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
