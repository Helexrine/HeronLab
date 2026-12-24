"""M3-4 unit & FastAPI tests for SvgMapClickPlugin, deck_editor, and read-only asset routes."""
from __future__ import annotations

import ast
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core import config as core_config
from backend.core import db as core_db
from backend.modules.quiz.deck_editor import deck_editor_router
from backend.modules.quiz.plugins import register_question_type_plugin
from backend.modules.quiz.plugins.svg_map_click import (
    SvgMapClickPlugin,
    extract_item_region_ids,
    match_free_type_input,
)
from backend.modules.quiz.repository import create_deck
from backend.modules.quiz.router import router as quiz_router
from backend.modules.quiz.runtime import enqueue_review_items, list_deck_items
from backend.modules.quiz.schema import QuizItemInput
from backend.modules.quiz.storage import quiz_shared_assets_root


@pytest.fixture()
def map_test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_root = tmp_path / "heron_data"
    data_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HERON_DATA_ROOT", str(data_root))
    monkeypatch.setattr(core_config, "_data_root_override", None, raising=False)
    monkeypatch.setattr(core_db, "_db_singleton", None, raising=False)

    db = core_db.get_db()
    register_question_type_plugin(SvgMapClickPlugin())

    app = FastAPI()
    app.include_router(quiz_router, prefix="/api/modules/quiz")
    app.include_router(deck_editor_router, prefix="/api/modules/quiz")

    with TestClient(app) as client:
        yield client, db, data_root

    monkeypatch.setattr(core_db, "_db_singleton", None, raising=False)


# ---------------------------------------------------------------------------
# 1. SvgMapClickPlugin unit tests
# ---------------------------------------------------------------------------


def test_svg_map_plugin_metadata_and_validation() -> None:
    plugin = SvgMapClickPlugin()
    assert plugin.question_type == "svg_map_click"
    assert plugin.supported_quiz_modes == ("type_to_fill", "click_to_locate")
    assert plugin.default_quiz_mode == "type_to_fill"
    assert plugin.anki_mode == "region_recall"

    # Valid single region_id
    ok_single = QuizItemInput(
        prompt="France",
        answer_canonical="France",
        payload={"region_id": "FR", "map_asset_ref": "assets/europe.svg", "hint": "Hexagon"},
    )
    assert plugin.validate_item_payload(ok_single, 0) == []

    # Valid multiple region_ids
    ok_multi = QuizItemInput(
        prompt="United Kingdom",
        answer_canonical="United Kingdom",
        payload={"region_ids": ["GB-ENG", "GB-SCT"], "explanation": "Union"},
    )
    assert plugin.validate_item_payload(ok_multi, 0) == []

    # Missing both region_id and region_ids
    bad_missing = QuizItemInput(prompt="Nowhere", answer_canonical="Nowhere", payload={})
    issues = plugin.validate_item_payload(bad_missing, 0)
    assert any(i.code == "MISSING_SVG_REGION" for i in issues)

    # Empty string region_id and empty region_ids
    bad_empty = QuizItemInput(
        prompt="Blank",
        answer_canonical="Blank",
        payload={"region_id": "   ", "region_ids": []},
    )
    assert any(i.code == "MISSING_SVG_REGION" for i in plugin.validate_item_payload(bad_empty, 0))

    # Non-string entry in region_ids
    bad_type = QuizItemInput(
        prompt="BadList",
        answer_canonical="BadList",
        payload={"region_ids": ["FR", 123]},
    )
    assert any(i.code == "INVALID_FIELD_TYPE" for i in plugin.validate_item_payload(bad_type, 0))

    # Path traversal in map_asset_ref
    bad_asset = QuizItemInput(
        prompt="BadAsset",
        answer_canonical="BadAsset",
        payload={"region_id": "FR", "map_asset_ref": "../secrets.svg"},
    )
    assert any(i.code == "INVALID_ASSET_REF" for i in plugin.validate_item_payload(bad_asset, 0))

    # Invalid hint / explanation types
    bad_hint = QuizItemInput(
        prompt="BadHint",
        answer_canonical="BadHint",
        payload={"region_id": "FR", "hint": 42, "explanation": ["not", "str"]},
    )
    hint_issues = plugin.validate_item_payload(bad_hint, 0)
    assert len([i for i in hint_issues if i.code == "INVALID_FIELD_TYPE"]) == 2


def test_svg_map_plugin_check_answer_and_region_click() -> None:
    plugin = SvgMapClickPlugin()
    payload = {"region_id": "FR", "region_ids": ["FR-COR", "fr"]}

    assert extract_item_region_ids(payload) == ["FR", "FR-COR"]

    # Click-to-locate exact case-insensitive match
    click_ok = plugin.check_answer(
        "region:fr-cor",
        answer_canonical="France",
        aliases=["République française"],
        payload=payload,
    )
    assert click_ok.correct is True
    assert click_ok.match_type == "exact"
    assert click_ok.matched_answer == "FR-COR"
    assert click_ok.similarity == 1.0

    # Click-to-locate primary region uppercase/lowercase
    click_primary = plugin.check_answer(
        "region: fr ",
        answer_canonical="France",
        payload=payload,
    )
    assert click_primary.correct is True
    assert click_primary.match_type == "exact"

    # Click-to-locate wrong region
    click_wrong = plugin.check_answer(
        "region:DE",
        answer_canonical="France",
        payload=payload,
    )
    assert click_wrong.correct is False
    assert click_wrong.match_type == "none"

    # Text recall: diacritic folding, punctuation, NFKC, case-insensitive
    txt_exact = plugin.check_answer(
        "  Côté d’Ivoire! ",
        answer_canonical="Cote d’Ivoire",
        payload={"region_id": "CI"},
    )
    assert txt_exact.correct is True
    assert txt_exact.match_type == "exact"

    # Alias match
    txt_alias = plugin.check_answer(
        "Republique francaise",
        answer_canonical="France",
        aliases=["République française"],
        payload={"region_id": "FR"},
    )
    assert txt_alias.correct is True
    assert txt_alias.match_type == "alias"

    # Fuzzy match (minor typo on >= 5 chars)
    txt_fuzzy = plugin.check_answer(
        "Germnay",
        answer_canonical="Germany",
        payload={"region_id": "DE"},
    )
    assert txt_fuzzy.correct is True
    assert txt_fuzzy.match_type == "fuzzy"

    # Short name (<5 chars) should not fuzzy-match
    txt_short = plugin.check_answer(
        "Chil",
        answer_canonical="Peru",
        payload={"region_id": "PE"},
    )
    assert txt_short.correct is False


def test_match_free_type_input_skips_answered_and_prefers_exact() -> None:
    plugin = SvgMapClickPlugin()
    items = [
        {
            "id": "it-1",
            "answer_canonical": "Slovakia",
            "aliases": ["Slovak Republic"],
            "payload": {"region_id": "SK"},
            "card_id": "card-sk",
        },
        {
            "id": "it-2",
            "answer_canonical": "Slovenia",
            "aliases": [],
            "payload": {"region_ids": ["SI"]},
            "card_id": "card-si",
        },
    ]

    # Exact match wins over fuzzy match on earlier item
    hit_si = match_free_type_input(plugin, "slovenia", items)
    assert hit_si is not None
    assert hit_si["item_id"] == "it-2"
    assert hit_si["match_type"] == "exact"
    assert hit_si["region_ids"] == ["SI"]
    assert hit_si["card_id"] == "card-si"

    # Already-answered item is skipped
    assert match_free_type_input(plugin, "slovenia", items, answered_item_ids={"it-2"}) is None

    # Alias match
    hit_sk = match_free_type_input(plugin, "slovak republic", items)
    assert hit_sk is not None
    assert hit_sk["item_id"] == "it-1"
    assert hit_sk["match_type"] == "alias"

    # region: input ignored by free-type matcher
    assert match_free_type_input(plugin, "region:SK", items) is None


# ---------------------------------------------------------------------------
# 2. Deck editor CRUD & match-input API tests
# ---------------------------------------------------------------------------


def test_deck_editor_create_edit_delete_and_match_input(map_test_env) -> None:
    client, db, _ = map_test_env
    deck = create_deck(
        db,
        title="Europe Map",
        slug="europe-map",
        question_type="svg_map_click",
        source_type="manual",
    )
    deck_id = deck["id"]

    # Reject invalid payload (missing region_id / region_ids)
    bad_create = client.post(
        f"/api/modules/quiz/decks/{deck_id}/items",
        json={
            "prompt": "Invalid",
            "answer_canonical": "Invalid",
            "payload": {},
        },
    )
    assert bad_create.status_code == 422

    # Create valid item
    created_res = client.post(
        f"/api/modules/quiz/decks/{deck_id}/items",
        json={
            "prompt": "Find France",
            "answer_canonical": "France",
            "aliases": ["Republique Francaise"],
            "payload": {"region_id": "FR", "map_asset_ref": "assets/europe.svg"},
            "section_title": "Western Europe",
            "section_order": 0,
            "card_id": "card-fr",
        },
    )
    assert created_res.status_code == 200, created_res.text
    item = created_res.json()
    item_id = item["id"]
    assert item["answer_canonical"] == "France"
    assert item["payload"]["region_id"] == "FR"
    assert item["has_card"] is True

    # Reject PATCH with invalid region payload
    bad_patch = client.patch(
        f"/api/modules/quiz/decks/{deck_id}/items/{item_id}",
        json={"payload": {"region_id": ""}},
    )
    assert bad_patch.status_code == 422

    # Valid PATCH updates fields and preserves untouched fields
    patched_res = client.patch(
        f"/api/modules/quiz/decks/{deck_id}/items/{item_id}",
        json={
            "aliases": ["FR", "Hexagon"],
            "payload": {"region_id": "FR", "region_ids": ["FR-COR"], "hint": "West"},
        },
    )
    assert patched_res.status_code == 200, patched_res.text
    patched = patched_res.json()
    assert patched["answer_canonical"] == "France"
    assert patched["aliases"] == ["FR", "Hexagon"]
    assert patched["payload"]["region_ids"] == ["FR-COR"]
    assert patched["payload"]["hint"] == "West"

    # Match input (unanswered -> hit, answered -> miss)
    match_hit = client.post(
        f"/api/modules/quiz/decks/{deck_id}/match-input",
        json={"user_input": "hexagon", "answered_item_ids": []},
    )
    assert match_hit.status_code == 200
    assert match_hit.json() == {
        "matched": True,
        "item_id": item_id,
        "answer_canonical": "France",
        "region_ids": ["FR", "FR-COR"],
        "card_id": "card-fr",
        "match_type": "alias",
        "similarity": 1.0,
    }

    match_skip = client.post(
        f"/api/modules/quiz/decks/{deck_id}/match-input",
        json={"user_input": "hexagon", "answered_item_ids": [item_id]},
    )
    assert match_skip.status_code == 200
    assert match_skip.json()["matched"] is False
    assert match_skip.json()["region_ids"] == []

    # Enqueue review_card, then delete item -> review_card deleted too
    enqueue_review_items(db, deck_id, item_ids=[item_id])
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM review_cards WHERE item_id = ?", (item_id,)).fetchone()[0] == 1

    del_res = client.delete(f"/api/modules/quiz/decks/{deck_id}/items/{item_id}")
    assert del_res.status_code == 200
    body = del_res.json()
    assert body.pop("undo_token")
    assert body == {"deleted": True, "item_id": item_id, "deck_id": deck_id}
    assert list_deck_items(db, deck_id) == []
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM review_cards WHERE item_id = ?", (item_id,)).fetchone()[0] == 0


# ---------------------------------------------------------------------------
# 3. Read-only asset serving & path traversal rejection
# ---------------------------------------------------------------------------


def test_deck_and_shared_assets_read_only_and_traversal_guards(map_test_env) -> None:
    client, db, data_root = map_test_env

    # Deck created with create_dir=False to prove GET never creates directories
    ghost_deck = create_deck(
        db,
        title="Ghost Map",
        slug="ghost-map",
        question_type="svg_map_click",
        create_dir=False,
    )
    ghost_dir = Path(ghost_deck["workspace_path"])
    assert not ghost_dir.exists()

    # Read-only GET on missing deck dir -> 404 and directory still does NOT exist
    res_ghost = client.get(f"/api/modules/quiz/decks/{ghost_deck['id']}/assets/map.svg")
    assert res_ghost.status_code == 404
    assert not ghost_dir.exists()

    # Shared assets root also does not exist yet; GET returns 404 without creating it
    shared_root = quiz_shared_assets_root(db)
    if shared_root.exists():
        # Clean just in case db init created parent only
        for child in list(shared_root.iterdir()):
            assert False, f"Unexpected file in shared_root: {child}"
    existed_before = shared_root.exists()
    res_shared_missing = client.get("/api/modules/quiz/shared-assets/flags/fr.svg")
    assert res_shared_missing.status_code == 404
    assert shared_root.exists() == existed_before

    # Real deck with an SVG asset + markdown note
    deck = create_deck(
        db,
        title="Real Map",
        slug="real-map",
        question_type="svg_map_click",
        create_dir=True,
    )
    deck_assets = Path(deck["workspace_path"]) / "assets"
    (deck_assets / "map.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8")
    (deck_assets / "notes.md").write_text("# Map Notes\n", encoding="utf-8")

    svg_res = client.get(f"/api/modules/quiz/decks/{deck['id']}/assets/map.svg")
    assert svg_res.status_code == 200
    assert svg_res.headers["content-type"].startswith("image/svg+xml")
    assert "<svg" in svg_res.text

    md_res = client.get(f"/api/modules/quiz/decks/{deck['id']}/assets/notes.md")
    assert md_res.status_code == 200
    assert "text/markdown" in md_res.headers["content-type"]

    # Shared asset serving
    flags_dir = shared_root / "flags"
    flags_dir.mkdir(parents=True, exist_ok=True)
    (flags_dir / "fr.svg").write_text('<svg id="fr"></svg>', encoding="utf-8")
    flag_res = client.get("/api/modules/quiz/shared-assets/flags/fr.svg")
    assert flag_res.status_code == 200
    assert flag_res.headers["content-type"].startswith("image/svg+xml")
    assert 'id="fr"' in flag_res.text

    # Path traversal & cross-scope guards return 400
    secret = data_root / "secret.txt"
    secret.write_text("top-secret", encoding="utf-8")

    for bad_path in (
        "%2e%2e/deck.json",
        "%2e%2e/%2e%2e/%2e%2e/secret.txt",
        "shared:flags/fr.svg",
        "sub\\file.svg",
    ):
        r = client.get(f"/api/modules/quiz/decks/{deck['id']}/assets/{bad_path}")
        assert r.status_code == 400, f"Expected 400 for {bad_path}, got {r.status_code}"

    for bad_shared in (
        "%2e%2e/%2e%2e/secret.txt",
        "deck:map.svg",
        "sub\\flag.svg",
    ):
        r = client.get(f"/api/modules/quiz/shared-assets/{bad_shared}")
        assert r.status_code == 400, f"Expected 400 for shared {bad_shared}, got {r.status_code}"


def test_new_files_do_not_import_importers() -> None:
    quiz_dir = Path(__file__).resolve().parents[1] / "backend" / "modules" / "quiz"
    for path in (quiz_dir / "plugins" / "svg_map_click.py", quiz_dir / "deck_editor.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert "importers" not in alias.name, f"{path} imports {alias.name}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert "importers" not in mod, f"{path} imports from {mod}"
