"""Unit and API tests for JetPunk map quiz importer (M3-4)."""
from __future__ import annotations

import json
import sys
from pathlib import Path
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core import db as db_module
from backend.modules.quiz.cards import list_cards
from backend.modules.quiz.drafts import commit_draft, get_draft
from backend.modules.quiz.importers import jetpunk as jetpunk_mod
from backend.modules.quiz.importers.jetpunk import (
    JetPunkAntiBotError,
    JetPunkImporter,
    jetpunk_router,
)
from backend.modules.quiz.ingestion import ingest_payload, validate_payload
from backend.modules.quiz.schema import QuizValidationError

REALISTIC_JETPUNK_HTML = """<!DOCTYPE html>
<html>
<head><title>Countries of Western Europe - JetPunk</title></head>
<body>
  <h1>Countries of Western Europe</h1>
  <div class="tiny-icon">
    <svg viewBox="0 0 10 10"><circle cx="5" cy="5" r="4" /></svg>
  </div>
  <div id="map-container">
    <svg id="map-svg" viewBox="0 0 800 600" xmlns="http://www.w3.org/2000/svg" onload="alert('xss')">
      <script>alert("pwned")</script>
      <foreignObject x="0" y="0" width="100" height="100"><div>evil</div></foreignObject>
      <g id="regions" transform="translate(10,10)">
        <path id="FR" class="country" d="M10 10 L40 10 L40 40 Z" fill="#ccc" stroke="#333" onclick="evil()" data-code="FR" />
        <path id="DE" class="country" d="M50 10 L80 10 L80 40 Z" fill="#ccc" stroke="#333" onmouseover="bad()" data-code="DE" />
        <polygon id="GB-main" points="0,0 10,0 10,10" fill="#eee" data-name="United Kingdom" />
        <polygon id="GB-ni" points="12,0 15,0 15,5" fill="#eee" data-name="United Kingdom" />
        <a href="javascript:alert(1)"><rect id="ES" x="10" y="50" width="20" height="20" fill="#ddd" /></a>
      </g>
    </svg>
  </div>
  <script>
    var _page = {};
    _page.data = {
      quiz: {
        answers: [
          {"id": 1, "display": "France", "typeins": ["French Republic", "^france$", "fr"], "code": "FR", "hint": "Capital: Paris"},
          {"id": 2, "display": "Germany", "typeins": ["Deutschland", "Germany"], "svg_id": "DE", "iso": "de"},
          {"id": 3, "display": "United Kingdom", "typeins": ["UK", "Britain", "Great Britain"], "region_ids": ["GB-main", "GB-ni"], "code": "GB"},
          {"id": 4, "display": "Spain", "typeins": ["Espana", "Kingdom of Spain"], "region_id": "ES", "code": "ES"}
        ]
      }
    };
  </script>
</body>
</html>
"""

TABLE_FALLBACK_HTML = """<!DOCTYPE html>
<html>
<head><title>Nordic Map Quiz</title></head>
<body>
  <svg viewBox="0 0 200 200">
    <path id="SE" d="M1 1 L10 10" />
    <path id="NO" d="M12 1 L20 10" />
    <path id="FI" d="M22 1 L30 10" />
  </svg>
  <table>
    <tr><th>Country</th><th>ISO</th><th>Hint</th><th>Aliases</th></tr>
    <tr data-id="SE"><td>Sweden</td><td>SE</td><td>Capital: Stockholm</td><td>Sverige</td></tr>
    <tr><td>Norway</td><td>NO</td><td>Capital: Oslo</td><td>Norge</td></tr>
    <tr data-svg-id="FI"><td>Finland</td><td>FI</td><td>Capital: Helsinki</td><td>Suomi</td></tr>
  </table>
</body>
</html>
"""

SVG_ONLY_FALLBACK_HTML = """<!DOCTYPE html>
<html>
<head><title>Mini Island Map</title></head>
<body>
  <svg id="map" viewBox="0 0 300 200">
    <g id="bg"><rect x="0" y="0" width="300" height="200" fill="#eef" /></g>
    <path id="is-a" d="M10 10 L30 30" data-name="Alpha Island" data-code="AA" />
    <path id="is-a2" d="M35 10 L40 20" data-name="Alpha Island" />
    <path id="is-b" d="M50 10 L70 30" aria-label="Beta Atoll" />
    <path id="is-c" d="M80 10 L95 30"><title>Gamma Cay</title></path>
  </svg>
</body>
</html>
"""


@pytest.fixture()
def isolated_db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data_root = tmp_path / "heron_data"
    data_root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("HERON_DATA_ROOT", str(data_root))
    db_path = data_root / "heron.db"
    db = db_module.HeronDB(db_path)
    db.rebind_data_root(data_root)
    monkeypatch.setattr("backend.modules.quiz.importers.jetpunk.get_db", lambda: db)
    yield db


@pytest.fixture()
def client(isolated_db):
    app = FastAPI()
    app.include_router(jetpunk_router)
    return TestClient(app)


def test_sanitize_svg_strips_xss_and_preserves_geometry():
    importer = JetPunkImporter()
    dirty = (
        '<svg viewBox="0 0 100 100" onload="alert(1)">'
        '<script type="text/javascript">steal()</script>'
        '<foreignObject width="10" height="10"><b>x</b></foreignObject>'
        '<g id="grp" transform="scale(2)">'
        '<a href="javascript:alert(2)" xlink:href="JavaScript:bad()">'
        '<path id="p1" class="reg" d="M0 0 L10 10" fill="#fff" stroke="#000" '
        'data-name="Testland" onclick="hack()" onmouseover=evil() />'
        "</a>"
        '<polygon id="p2" points="0,0 5,5 0,5" />'
        '<circle id="c1" cx="5" cy="5" r="2" />'
        '<rect id="r1" x="1" y="1" width="3" height="3" />'
        "</g></svg>"
    )
    clean = importer.sanitize_svg(dirty)
    lower = clean.lower()

    assert "<script" not in lower
    assert "foreignobject" not in lower
    assert "onload=" not in lower
    assert "onclick=" not in lower
    assert "onmouseover=" not in lower
    assert "javascript:" not in lower

    assert 'viewBox="0 0 100 100"' in clean
    assert "<path" in clean
    assert "<polygon" in clean
    assert "<circle" in clean
    assert "<rect" in clean
    assert 'id="p1"' in clean
    assert 'class="reg"' in clean
    assert 'd="M0 0 L10 10"' in clean
    assert 'points="0,0 5,5 0,5"' in clean
    assert 'transform="scale(2)"' in clean
    assert 'fill="#fff"' in clean
    assert 'stroke="#000"' in clean
    assert 'data-name="Testland"' in clean


def test_parse_stage_and_commit_realistic_jetpunk_html(isolated_db):
    importer = JetPunkImporter()
    source_url = "https://www.jetpunk.com/quizzes/countries-of-western-europe"
    payload, warnings = importer.parse_html(REALISTIC_JETPUNK_HTML, source_ref=source_url)

    assert payload.deck.title == "Countries of Western Europe"
    assert payload.deck.question_type == "svg_map_click"
    assert payload.deck.source_type == "jetpunk"
    assert payload.deck.source_ref == source_url
    assert len(payload.items) == 4
    assert len(payload.cards) == 4
    assert len(payload.assets) == 1
    assert payload.assets[0].ref == "assets/map.svg"
    assert payload.assets[0].mime_type == "image/svg+xml"
    assert warnings == []

    # Sanitized SVG check
    svg_text = payload.assets[0].content_text or ""
    assert 'viewBox="0 0 800 600"' in svg_text
    assert "<script" not in svg_text.lower()
    assert "foreignobject" not in svg_text.lower()
    assert "onclick=" not in svg_text.lower()
    assert "onload=" not in svg_text.lower()
    assert "javascript:" not in svg_text.lower()

    by_name = {it.answer_canonical: it for it in payload.items}
    assert by_name["France"].prompt == "Capital: Paris"
    assert by_name["France"].payload["region_id"] == "FR"
    assert by_name["France"].payload["country_code"] == "FR"
    assert by_name["France"].payload["map_asset_ref"] == "assets/map.svg"
    assert "French Republic" in by_name["France"].aliases
    assert "fr" in by_name["France"].aliases
    assert "France" not in by_name["France"].aliases
    assert by_name["United Kingdom"].payload["region_ids"] == ["GB-main", "GB-ni"]

    # Validate, stage as draft, and commit
    validation = validate_payload(isolated_db, payload)
    assert validation.valid, validation.errors

    draft_res = ingest_payload(
        isolated_db,
        payload,
        mode="draft",
        channel="importer:jetpunk",
        tool_name="test_jetpunk",
    )
    assert draft_res.draft_id

    commit_res = commit_draft(isolated_db, draft_res.draft_id, conflict_policy="reject")
    assert commit_res.status == "committed"
    assert commit_res.items_imported == 4
    assert commit_res.cards_linked == 4

    with isolated_db.connect() as conn:
        deck_row = conn.execute(
            "SELECT * FROM quiz_decks WHERE id = ?", (commit_res.deck_id,)
        ).fetchone()
        assert deck_row is not None
        deck_dir = Path(deck_row["workspace_path"])
        item_rows = conn.execute(
            "SELECT * FROM quiz_items WHERE deck_id = ? ORDER BY item_order ASC",
            (commit_res.deck_id,),
        ).fetchall()

    assert len(item_rows) == 4
    assert all(str(r["card_id"]).startswith("card-") for r in item_rows)
    assert (deck_dir / "deck.json").is_file()
    deck_manifest = json.loads((deck_dir / "deck.json").read_text(encoding="utf-8"))
    assert deck_manifest["source_type"] == "jetpunk"
    assert (deck_dir / "assets" / "map.svg").is_file()
    saved_svg = (deck_dir / "assets" / "map.svg").read_text(encoding="utf-8")
    assert "<script" not in saved_svg.lower()

    country_cards = list_cards(isolated_db, card_type="country")
    assert len(country_cards) == 4
    fr_card = next(c for c in country_cards if c["canonical_name"] == "France")
    assert fr_card["structured"]["iso_code"] == "FR"
    assert fr_card["structured"]["facts"][0]["source"] == "jetpunk"


def test_table_fallback_extraction(isolated_db):
    importer = JetPunkImporter()
    payload, warnings = importer.parse_html(TABLE_FALLBACK_HTML)
    assert payload.deck.title == "Nordic Map Quiz"
    assert payload.deck.meta["strategy"] == "html_table"
    assert len(payload.items) == 3
    by_name = {it.answer_canonical: it for it in payload.items}
    assert by_name["Sweden"].payload["region_id"] == "SE"
    assert by_name["Sweden"].prompt == "Capital: Stockholm"
    assert by_name["Sweden"].aliases == ["Sverige"]
    assert by_name["Norway"].payload["region_id"] == "NO"
    assert by_name["Finland"].payload["region_id"] == "FI"
    assert any("table" in w.lower() for w in warnings)
    assert validate_payload(isolated_db, payload).valid


def test_svg_only_fallback_extraction(isolated_db):
    importer = JetPunkImporter()
    payload, warnings = importer.parse_html(SVG_ONLY_FALLBACK_HTML)
    assert payload.deck.title == "Mini Island Map"
    assert payload.deck.meta["strategy"] == "svg_attributes"
    assert len(payload.items) == 3
    by_name = {it.answer_canonical: it for it in payload.items}
    assert by_name["Alpha Island"].payload["region_ids"] == ["is-a", "is-a2"]
    assert by_name["Alpha Island"].payload["country_code"] == "AA"
    assert by_name["Beta Atoll"].payload["region_id"] == "is-b"
    assert by_name["Gamma Cay"].payload["region_id"] == "is-c"
    assert any("svg" in w.lower() for w in warnings)
    assert validate_payload(isolated_db, payload).valid


def test_fetch_url_get_only_and_antibot_detection(monkeypatch: pytest.MonkeyPatch):
    importer = JetPunkImporter()
    url = "https://www.jetpunk.com/quizzes/test-map"

    mock_get = MagicMock()
    mock_ok = MagicMock(spec=httpx.Response)
    mock_ok.status_code = 200
    mock_ok.text = REALISTIC_JETPUNK_HTML
    mock_get.return_value = mock_ok

    mock_post = MagicMock(side_effect=AssertionError("POST must never be called"))
    monkeypatch.setattr(httpx, "get", mock_get)
    monkeypatch.setattr(httpx, "post", mock_post)

    html_out = importer.fetch_url(url)
    assert "Countries of Western Europe" in html_out
    mock_get.assert_called_once()
    assert mock_get.call_args.args[0] == url
    mock_post.assert_not_called()

    # HTTP 403 -> ANTIBOT_BLOCKED
    mock_403 = MagicMock(spec=httpx.Response)
    mock_403.status_code = 403
    mock_403.text = "<html><body>Forbidden</body></html>"
    mock_get.return_value = mock_403
    with pytest.raises(JetPunkAntiBotError) as exc_info:
        importer.fetch_url(url)
    assert exc_info.value.code == "ANTIBOT_BLOCKED"
    assert "本地 HTML" in exc_info.value.details["hint_zh"]
    assert "Local HTML Import" in exc_info.value.details["hint_en"]

    # Cloudflare challenge body on HTTP 200 -> ANTIBOT_BLOCKED
    mock_cf = MagicMock(spec=httpx.Response)
    mock_cf.status_code = 200
    mock_cf.text = (
        "<html><head><title>Just a moment...</title></head>"
        "<body>Please verify you are human (cf-turnstile)</body></html>"
    )
    mock_get.return_value = mock_cf
    with pytest.raises(JetPunkAntiBotError) as exc_info2:
        importer.fetch_url(url)
    assert exc_info2.value.code == "ANTIBOT_BLOCKED"
    assert exc_info2.value.details["fallback_action"] == "local_html_import"

    # Invalid URL scheme
    with pytest.raises(QuizValidationError):
        importer.fetch_url("file:///etc/passwd")


def test_produce_accepts_html_and_local_path(tmp_path: Path):
    importer = JetPunkImporter()
    p = tmp_path / "saved_quiz.html"
    p.write_text(TABLE_FALLBACK_HTML, encoding="utf-8")

    from_path = importer.produce(p, title="Override Title", tags=["geo", "europe"])
    assert from_path.deck.title == "Override Title"
    assert from_path.deck.tags == ["geo", "europe"]
    assert from_path.deck.source_ref == str(p)

    from_html = importer.produce(SVG_ONLY_FALLBACK_HTML)
    assert from_html.deck.title == "Mini Island Map"


def test_jetpunk_router_endpoints(client: TestClient, isolated_db, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    url = "https://www.jetpunk.com/quizzes/countries-of-western-europe"
    mock_ok = MagicMock(spec=httpx.Response)
    mock_ok.status_code = 200
    mock_ok.text = REALISTIC_JETPUNK_HTML
    monkeypatch.setattr(httpx, "get", MagicMock(return_value=mock_ok))

    # 1. fetch-url success -> draft created
    resp = client.post(
        "/importers/jetpunk/fetch-url",
        json={"url": url, "title": "EU West Map", "tags": ["europe"]},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["draft_id"].startswith("draft-")
    assert data["title"] == "EU West Map"
    assert data["items_count"] == 4
    assert data["cards_count"] == 4
    assert data["source_ref"] == url
    draft = get_draft(isolated_db, data["draft_id"])
    assert draft is not None and draft["status"] == "pending"

    # 2. fetch-url anti-bot -> 422 ANTIBOT_BLOCKED
    mock_blocked = MagicMock(spec=httpx.Response)
    mock_blocked.status_code = 403
    mock_blocked.text = "<html><title>Attention Required!</title></html>"
    monkeypatch.setattr(jetpunk_mod.httpx, "get", MagicMock(return_value=mock_blocked))
    resp_blocked = client.post("/importers/jetpunk/fetch-url", json={"url": url})
    assert resp_blocked.status_code == 422
    detail = resp_blocked.json()["detail"]
    assert detail["code"] == "ANTIBOT_BLOCKED"
    assert detail["fallback_action"] == "local_html_import"

    # 3. import-local via file_path
    local_file = tmp_path / "nordic.html"
    local_file.write_text(TABLE_FALLBACK_HTML, encoding="utf-8")
    resp_local = client.post(
        "/importers/jetpunk/import-local",
        json={"file_path": str(local_file), "tags": ["nordic"]},
    )
    assert resp_local.status_code == 200, resp_local.text
    local_data = resp_local.json()
    assert local_data["items_count"] == 3
    assert local_data["cards_count"] == 3
    assert local_data["source_ref"] == str(local_file)

    # 4. import-local rejects non-html extension
    bad_file = tmp_path / "notes.txt"
    bad_file.write_text("not html", encoding="utf-8")
    resp_bad = client.post(
        "/importers/jetpunk/import-local",
        json={"file_path": str(bad_file)},
    )
    assert resp_bad.status_code == 422

    # 5. import-local via html_content
    resp_inline = client.post(
        "/importers/jetpunk/import-local",
        json={"html_content": SVG_ONLY_FALLBACK_HTML, "title": "Inline Map"},
    )
    assert resp_inline.status_code == 200, resp_inline.text
    assert resp_inline.json()["title"] == "Inline Map"
    assert resp_inline.json()["items_count"] == 3
