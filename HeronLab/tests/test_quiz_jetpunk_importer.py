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
    JetPunkSvgMissingError,
    jetpunk_router,
)
from backend.modules.quiz.importers.polite_fetch import PoliteFetcher, RobotsRules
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


@pytest.fixture(autouse=True)
def offline_polite_fetcher(monkeypatch: pytest.MonkeyPatch):
    """Never touch the real site: unmocked GETs fail, robots.txt is pre-approved, no waiting."""
    fetcher = PoliteFetcher(sleep=lambda _seconds: None)
    now = fetcher._clock()
    for host in ("www.jetpunk.com", "jetpunk.com"):
        fetcher._robots[host] = (now, RobotsRules(""))
    monkeypatch.setattr(jetpunk_mod, "shared_fetcher", fetcher)
    monkeypatch.setattr(
        httpx, "get", MagicMock(side_effect=AssertionError("Unexpected real network request"))
    )
    return fetcher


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


def test_fetch_url_get_only_and_antibot_detection(
    offline_polite_fetcher, monkeypatch: pytest.MonkeyPatch
):
    importer = JetPunkImporter()
    url = "https://www.jetpunk.com/quizzes/test-map"

    mock_get = MagicMock()
    mock_ok = MagicMock(spec=httpx.Response, headers={}, content=b"")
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
    offline_polite_fetcher._cache.clear()
    offline_polite_fetcher._blocked_until = 0.0
    mock_403 = MagicMock(spec=httpx.Response, headers={}, content=b"")
    mock_403.status_code = 403
    mock_403.text = "<html><body>Forbidden</body></html>"
    mock_get.return_value = mock_403
    with pytest.raises(JetPunkAntiBotError) as exc_info:
        importer.fetch_url(url)
    assert exc_info.value.code == "ANTIBOT_BLOCKED"
    assert "本地 HTML" in exc_info.value.details["hint_zh"]
    assert "Local HTML Import" in exc_info.value.details["hint_en"]

    # Cloudflare challenge body on HTTP 200 -> ANTIBOT_BLOCKED
    offline_polite_fetcher._cache.clear()
    offline_polite_fetcher._blocked_until = 0.0
    mock_cf = MagicMock(spec=httpx.Response, headers={}, content=b"")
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


def test_jetpunk_router_endpoints(
    offline_polite_fetcher, client: TestClient, isolated_db, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    url = "https://www.jetpunk.com/quizzes/countries-of-western-europe"
    mock_ok = MagicMock(spec=httpx.Response, headers={}, content=b"")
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
    offline_polite_fetcher._cache.clear()
    offline_polite_fetcher._blocked_until = 0.0
    mock_blocked = MagicMock(spec=httpx.Response, headers={}, content=b"")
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


# ---------------------------------------------------------------------------
# Real-world JetPunk `var _page = ...`, sprite/extension filtering, 4-tier SVG
# ---------------------------------------------------------------------------

PRE_QUIZ_VAR_PAGE_HTML = """<!DOCTYPE html>
<html>
<head>
  <title>Countries of Europe Quiz - Name Every Country - JetPunk</title>
</head>
<body>
  <h1>Countries of Europe</h1>
  <!-- Icon sprite SVG (must be ignored) -->
  <svg style="position:absolute;width:0;height:0" aria-hidden="true">
    <defs>
      <symbol id="icon-star" viewBox="0 0 24 24">
        <path id="star-path" d="M12 2 L15 10 L23 10 Z" />
      </symbol>
      <symbol id="icon-search" viewBox="0 0 24 24">
        <circle id="search-circle" cx="10" cy="10" r="6" />
      </symbol>
    </defs>
  </svg>
  <!-- Browser-extension SVG in shadow DOM (must be ignored) -->
  <div class="immersive-translate-root">
    <template shadowrootmode="open">
      <svg class="imt-icon" id="imt-badge" viewBox="0 0 24 24">
        <path id="imt-p1" d="M0 0 L24 24" />
      </svg>
    </template>
  </div>
  <!-- Bare extension SVG outside shadow DOM (must be ignored) -->
  <svg class="imt-fb-icon" viewBox="0 0 20 20">
    <path id="imt-fb" d="M1 1 L10 10" />
  </svg>
  <!-- Bare UI icon without shape IDs (must be ignored) -->
  <svg width="24" height="24" viewBox="0 0 24 24">
    <path d="M4 4 L20 20" />
  </svg>
  <script>
    var _page = {"data":{"quiz":{"answers":[
      {"id":"row-1","display":"Albania","cols":["","Albania"],"path":"al"},
      {"id":"row-2","display":"Czech Republic","cols":["","Czech Republic"],"path":"cz"},
      {"id":"row-3","display":"Bosnia and Herzegovina","cols":["","Bosnia and Herzegovina"],"path":"ba"},
      {"id":"row-4","display":"Netherlands","cols":["","Netherlands"],"path":"nl"},
      {"id":"row-5","display":"North Macedonia","cols":["","North Macedonia"],"path":"mk"}
    ]},"recommendedTypeins":{
      "CZECHREPUBLIC":[
        {"val":"^(THE)?CZECHREPUBLIC","mode":"r"},
        {"val":"CZECHIA","mode":"s"},
        {"val":"^CZECH","mode":"r"},
        {"val":"^BOHEMIA$","mode":"r"}
      ],
      "BOSNIAANDHERZEGOVINA":[
        {"val":"BOSNIA","mode":"s"},
        {"val":"BOSNIA & HERZEGOVINA","mode":"s"},
        {"val":"BIH","mode":"s"}
      ],
      "NETHERLANDS":[
        {"val":"NETHERLANDS","mode":"s"},
        {"val":"HOLLAND","mode":"s"}
      ],
      "NORTHMACEDONIA":[
        {"val":"^(NORTH)?MACEDONIA$","mode":"r"},
        {"val":"MACEDONIA","mode":"s"}
      ]
    },"svgUrl":"/img/jetpunk-svgs/europe.svg?1726075035"}};
  </script>
</body>
</html>
"""

EUROPE_MAP_SVG = """<svg id="europe-map" viewBox="0 0 800 600" xmlns="http://www.w3.org/2000/svg">
  <g id="countries">
    <path id="al" d="M10 10 L20 10 L20 20 Z" />
    <path id="cz" d="M30 10 L40 10 L40 20 Z" />
    <path id="ba" d="M50 10 L60 10 L60 20 Z" />
    <path id="nl" d="M70 10 L80 10 L80 20 Z" />
    <path id="mk" d="M90 10 L100 10 L100 20 Z" />
  </g>
</svg>
"""


def test_var_page_path_mapping_and_recommended_typeins(isolated_db):
    inline_html = PRE_QUIZ_VAR_PAGE_HTML.replace("</body>", f"{EUROPE_MAP_SVG}</body>")
    importer = JetPunkImporter()
    payload, warnings = importer.parse_html(inline_html, allow_network_svg=False)

    assert payload.deck.meta["svg_source"] == "inline"
    assert payload.deck.meta["svg_url"] == "https://www.jetpunk.com/img/jetpunk-svgs/europe.svg?1726075035"
    assert len(payload.items) == 5
    assert warnings == []

    by_name = {it.answer_canonical: it for it in payload.items}
    assert by_name["Albania"].payload["region_id"] == "al"
    assert by_name["Czech Republic"].payload["region_id"] == "cz"
    assert by_name["Czech Republic"].aliases == ["CZECHIA", "BOHEMIA"]
    assert by_name["Bosnia and Herzegovina"].payload["region_id"] == "ba"
    assert "BOSNIA" in by_name["Bosnia and Herzegovina"].aliases
    assert "BIH" in by_name["Bosnia and Herzegovina"].aliases
    assert by_name["Netherlands"].aliases == ["HOLLAND"]
    assert by_name["North Macedonia"].aliases == ["MACEDONIA"]

    assert validate_payload(isolated_db, payload).valid


def test_filters_icon_sprites_and_extension_svgs_then_raises_svg_missing():
    importer = JetPunkImporter()
    with pytest.raises(JetPunkSvgMissingError) as exc_info:
        importer.parse_html(PRE_QUIZ_VAR_PAGE_HTML, allow_network_svg=False)

    err = exc_info.value
    assert err.code == "SVG_MISSING"
    assert err.details["svg_url"] == "https://www.jetpunk.com/img/jetpunk-svgs/europe.svg?1726075035"
    assert "Start Quiz" in err.details["hint_zh"]
    assert "Start Quiz" in err.details["hint_en"]
    assert ".svg" in err.details["hint_zh"]
    assert ".svg" in err.details["hint_en"]


def test_tier2_sibling_files_lookup(tmp_path: Path, isolated_db):
    html_file = tmp_path / "Countries of Europe Quiz.html"
    html_file.write_text(PRE_QUIZ_VAR_PAGE_HTML, encoding="utf-8")
    files_dir = tmp_path / "Countries of Europe Quiz_files"
    files_dir.mkdir()
    # Add an icon sprite decoy in _files/ that must be ignored
    (files_dir / "icons.svg").write_text(
        '<svg style="position:absolute;width:0;height:0"><defs><symbol id="i1"><path id="p1" d="M0 0"/></symbol></defs></svg>',
        encoding="utf-8",
    )
    (files_dir / "europe.svg").write_text(EUROPE_MAP_SVG, encoding="utf-8")

    importer = JetPunkImporter()
    payload, warnings = importer.parse_html(
        PRE_QUIZ_VAR_PAGE_HTML,
        html_path=html_file,
        allow_network_svg=False,
    )
    assert payload.deck.meta["svg_source"] == "sibling_file"
    assert len(payload.items) == 5
    assert any("europe.svg" in w for w in warnings)
    assert validate_payload(isolated_db, payload).valid

    # Fallback when filename does not match svgUrl basename: picks any map-like .svg in _files/
    (files_dir / "europe.svg").rename(files_dir / "map_backup.svg")
    payload2, warnings2 = importer.parse_html(
        PRE_QUIZ_VAR_PAGE_HTML,
        html_path=html_file,
        allow_network_svg=False,
    )
    assert payload2.deck.meta["svg_source"] == "sibling_file"
    assert any("map_backup.svg" in w for w in warnings2)


def test_tier3_remote_svg_url_get_and_prefetch_link(monkeypatch: pytest.MonkeyPatch):
    mock_ok = MagicMock(spec=httpx.Response, headers={}, content=b"")
    mock_ok.status_code = 200
    mock_ok.text = EUROPE_MAP_SVG
    mock_get = MagicMock(return_value=mock_ok)
    monkeypatch.setattr(jetpunk_mod.httpx, "get", mock_get)

    importer = JetPunkImporter()
    payload, warnings = importer.parse_html(PRE_QUIZ_VAR_PAGE_HTML)
    assert payload.deck.meta["svg_source"] == "remote_svg_url"
    assert len(payload.items) == 5
    mock_get.assert_called_once()
    assert (
        mock_get.call_args.args[0]
        == "https://www.jetpunk.com/img/jetpunk-svgs/europe.svg?1726075035"
    )
    assert any("read-only GET" in w for w in warnings)

    # Also test <link rel="prefetch" href="...svg"> when svgUrl is absent from JSON
    prefetch_html = PRE_QUIZ_VAR_PAGE_HTML.replace(
        ',"svgUrl":"/img/jetpunk-svgs/europe.svg?1726075035"', ""
    ).replace(
        "</head>",
        '<link rel="prefetch" href="/img/jetpunk-svgs/europe-alt.svg?v=2"></head>',
    )
    mock_get.reset_mock()
    payload_prefetch, _ = importer.parse_html(prefetch_html)
    assert payload_prefetch.deck.meta["svg_source"] == "remote_svg_url"
    mock_get.assert_called_once()
    assert (
        mock_get.call_args.args[0]
        == "https://www.jetpunk.com/img/jetpunk-svgs/europe-alt.svg?v=2"
    )


def test_tier3_antibot_or_network_error_falls_through_to_tier4_svg_path(
    offline_polite_fetcher, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    svg_file = tmp_path / "europe_local.svg"
    svg_file.write_text(EUROPE_MAP_SVG, encoding="utf-8")

    # Anti-bot 403 on svgUrl falls through cleanly to explicit svg_path
    mock_403 = MagicMock(spec=httpx.Response, headers={}, content=b"")
    mock_403.status_code = 403
    mock_403.text = "Just a moment... cf-turnstile"
    mock_get = MagicMock(return_value=mock_403)
    monkeypatch.setattr(jetpunk_mod.httpx, "get", mock_get)

    importer = JetPunkImporter()
    payload, warnings = importer.parse_html(PRE_QUIZ_VAR_PAGE_HTML, svg_path=svg_file)
    assert payload.deck.meta["svg_source"] == "local_svg_path"
    assert len(payload.items) == 5
    mock_get.assert_called_once()
    assert any("blocked" in w.lower() for w in warnings)
    assert any("europe_local.svg" in w for w in warnings)

    # Network timeout falls through cleanly to explicit svg_path
    offline_polite_fetcher._cache.clear()
    offline_polite_fetcher._blocked_until = 0.0
    mock_timeout = MagicMock(side_effect=httpx.ConnectTimeout("timed out"))
    monkeypatch.setattr(jetpunk_mod.httpx, "get", mock_timeout)
    payload2, warnings2 = importer.parse_html(PRE_QUIZ_VAR_PAGE_HTML, svg_path=svg_file)
    assert payload2.deck.meta["svg_source"] == "local_svg_path"
    mock_timeout.assert_called_once()
    assert any("failed to fetch" in w.lower() for w in warnings2)


def test_router_svg_missing_and_explicit_svg_path(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    html_file = tmp_path / "europe_prequiz.html"
    html_file.write_text(PRE_QUIZ_VAR_PAGE_HTML, encoding="utf-8")
    # Put manual SVG in a separate folder so Tier 2 sibling lookup does not pick it up.
    manual_dir = tmp_path / "manual_svgs"
    manual_dir.mkdir()
    svg_file = manual_dir / "europe.svg"
    svg_file.write_text(EUROPE_MAP_SVG, encoding="utf-8")

    monkeypatch.setattr(
        jetpunk_mod.httpx,
        "get",
        MagicMock(side_effect=httpx.ConnectError("offline")),
    )

    # 1. Without svg_path -> HTTP 422 SVG_MISSING with svg_url & bilingual hints
    resp_missing = client.post(
        "/importers/jetpunk/import-local",
        json={"file_path": str(html_file)},
    )
    assert resp_missing.status_code == 422
    detail = resp_missing.json()["detail"]
    assert detail["code"] == "SVG_MISSING"
    assert detail["svg_url"] == "https://www.jetpunk.com/img/jetpunk-svgs/europe.svg?1726075035"
    assert detail["hint_zh"]
    assert detail["hint_en"]

    # 2. With explicit svg_path -> HTTP 200 draft created
    resp_ok = client.post(
        "/importers/jetpunk/import-local",
        json={"file_path": str(html_file), "svg_path": str(svg_file)},
    )
    assert resp_ok.status_code == 200, resp_ok.text
    data = resp_ok.json()
    assert data["draft_id"].startswith("draft-")
    assert data["items_count"] == 5

    # 3. With invalid non-.svg svg_path -> HTTP 422 VALIDATION_ERROR
    bad_svg = manual_dir / "not_svg.txt"
    bad_svg.write_text("hello", encoding="utf-8")
    resp_bad_svg = client.post(
        "/importers/jetpunk/import-local",
        json={"file_path": str(html_file), "svg_path": str(bad_svg)},
    )
    assert resp_bad_svg.status_code == 422
    assert resp_bad_svg.json()["detail"]["code"] == "VALIDATION_ERROR"

    # 4. Sibling same-directory match (same folder as HTML) succeeds via Tier 2
    sibling_svg = tmp_path / "europe.svg"
    sibling_svg.write_text(EUROPE_MAP_SVG, encoding="utf-8")
    resp_sibling = client.post(
        "/importers/jetpunk/import-local",
        json={"file_path": str(html_file)},
    )
    assert resp_sibling.status_code == 200, resp_sibling.text
    assert resp_sibling.json()["items_count"] == 5
    assert resp_sibling.json()["detected_quiz_kind"] == "map"
    assert any("europe.svg" in w for w in resp_sibling.json()["warnings"])


# ---------------------------------------------------------------------------
# Multi-type JetPunk Importer: Text Table, Picture, and Unsupported Quiz Types
# ---------------------------------------------------------------------------

TEXT_TABLE_JSON_HTML = """<!DOCTYPE html>
<html>
<head><title>Periodic Table Elements Quiz - JetPunk</title></head>
<body>
  <h1>First Four Elements</h1>
  <script>
    var _page = {"data": {"quiz": {
      "type": "text",
      "columns": [
        {"text": "Category"},
        {"text": "Atomic #"},
        {"text": "Symbol"},
        {"text": "Hint"},
        {"text": "Element"}
      ],
      "answers": [
        {
          "id": 1,
          "display": "Hydrogen",
          "cols": ["Nonmetal", "1", "H", "Lightest element", "Hydrogen"],
          "typeins": ["H2", "^hydrogen$"],
          "alt": "Protium"
        },
        {
          "id": 2,
          "display": "Helium",
          "cols": ["Noble Gas", "2", "He", "Used in balloons", "Helium"],
          "typeins": ["He"]
        },
        {
          "id": 3,
          "display": "Lithium",
          "cols": ["Alkali Metal", "3", "Li", "", "Lithium"],
          "hint": "Battery metal"
        },
        {
          "id": 4,
          "display": "Beryllium",
          "cols": ["Alkaline Earth", "4", "Be", "Found in emeralds", "Beryllium"]
        }
      ]
    }, "recommendedTypeins": {
      "HYDROGEN": [
        {"val": "HYDROGEN GAS", "mode": "s"},
        {"val": "^(THE)?HYDROGEN", "mode": "r"}
      ],
      "LITHIUM": [
        {"val": "^LI$", "mode": "r"}
      ]
    }}};
  </script>
</body>
</html>
"""

TEXT_TABLE_HTML_ONLY = """<!DOCTYPE html>
<html>
<head><title>World Capitals Table - JetPunk</title></head>
<body>
  <h1>World Capitals</h1>
  <table>
    <tr><th>Continent</th><th>Country</th><th>Hint</th><th>Answer</th><th>Aliases</th></tr>
    <tr><td>Europe</td><td>France</td><td>Seine River</td><td>Paris</td><td>City of Light</td></tr>
    <tr><td>Asia</td><td>Japan</td><td>Honshu</td><td>Tokyo</td><td>Edo</td></tr>
  </table>
</body>
</html>
"""

PICTURE_QUIZ_LOCAL_HTML = """<!DOCTYPE html>
<html>
<head><title>Famous Landmarks Picture Quiz - JetPunk</title></head>
<body>
  <h1>Famous Landmarks</h1>
  <script>
    var _page = {"data": {"quiz": {
      "type": "picture",
      "answers": [
        {
          "id": 1,
          "display": "Eiffel Tower",
          "image": "https://www.jetpunk.com/img/user-photo-library/eiffel.png",
          "prompt": "Paris, France",
          "hint": "Built in 1889",
          "typeins": ["Tour Eiffel"]
        },
        {
          "id": 2,
          "display": "Japan Flag",
          "image": "https://www.jetpunk.com/img/flags/jp.svg",
          "prompt": "East Asia",
          "typeins": ["Nisshoki", "Hinomaru"]
        },
        {
          "id": 3,
          "display": "Secret Escape Test",
          "image": "../../outside_secret.png",
          "prompt": "Should block path traversal"
        }
      ]
    }}};
  </script>
</body>
</html>
"""

MULTIPLE_CHOICE_HTML = """<!DOCTYPE html>
<html>
<head><title>History Multiple Choice - JetPunk</title></head>
<body>
  <h1>History Multiple Choice</h1>
  <div class="multiple-choice-quiz"></div>
  <script>
    var _page = {"data": {"quiz": {
      "type": "multiple-choice",
      "multipleChoice": true,
      "questions": [
        {"prompt": "Year of Magna Carta?", "choices": ["1066", "1215", "1492", "1776"]}
      ]
    }}};
  </script>
</body>
</html>
"""

TILE_SELECT_HTML = """<!DOCTYPE html>
<html>
<head><title>European Countries Tile Select - JetPunk</title></head>
<body>
  <h1>Tile Select Demo</h1>
  <div data-quiz-type="tile-select" class="tile-select-grid">
    <button class="tile">France</button>
    <button class="tile">Brazil</button>
  </div>
  <script>
    var _page = {"data": {"quiz": {
      "quizType": "tile_select",
      "tiles": ["France", "Brazil", "Japan"]
    }}};
  </script>
</body>
</html>
"""

# Minimal valid 1x1 PNG bytes
_TINY_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
    b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
)


def test_text_table_quiz_extraction_commit_and_router(isolated_db, client: TestClient, tmp_path: Path):
    importer = JetPunkImporter()
    payload, warnings = importer.parse_html(TEXT_TABLE_JSON_HTML)

    assert payload.deck.title == "First Four Elements"
    assert payload.deck.question_type == "text_recall"
    assert payload.deck.source_type == "jetpunk"
    assert payload.deck.meta["detected_quiz_kind"] == "text_table"
    assert payload.source_meta["detected_quiz_kind"] == "text_table"
    assert payload.assets == []
    assert len(payload.items) == 4
    assert len(payload.cards) == 4
    assert warnings == []

    # Every item and card must use card_type="generic" (never "country")
    assert all(it.card_type == "generic" for it in payload.items)
    assert all(c.card_type == "generic" for c in payload.cards)

    by_name = {it.answer_canonical: it for it in payload.items}
    assert by_name["Hydrogen"].prompt == "1 · H"
    assert by_name["Hydrogen"].section_title == "Nonmetal"
    assert by_name["Hydrogen"].payload["hint"] == "Lightest element"
    assert "H2" in by_name["Hydrogen"].aliases
    assert "Protium" in by_name["Hydrogen"].aliases
    assert "HYDROGEN GAS" in by_name["Hydrogen"].aliases
    assert "Hydrogen" not in by_name["Hydrogen"].aliases
    assert all("^" not in a for a in by_name["Hydrogen"].aliases)

    assert by_name["Lithium"].section_title == "Alkali Metal"
    assert by_name["Lithium"].payload["hint"] == "Battery metal"
    assert "LI" in by_name["Lithium"].aliases

    # Validate -> stage -> commit
    validation = validate_payload(isolated_db, payload)
    assert validation.valid, validation.errors
    draft_res = ingest_payload(
        isolated_db, payload, mode="draft", channel="importer:jetpunk", tool_name="test_text"
    )
    commit_res = commit_draft(isolated_db, draft_res.draft_id, conflict_policy="reject")
    assert commit_res.status == "committed"
    assert commit_res.items_imported == 4

    generic_cards = list_cards(isolated_db, card_type="generic")
    assert len(generic_cards) == 4
    assert list_cards(isolated_db, card_type="country") == []

    # Pure HTML table fallback without embedded JSON
    table_payload, table_warnings = importer.parse_html(TEXT_TABLE_HTML_ONLY)
    assert table_payload.deck.question_type == "text_recall"
    assert table_payload.source_meta["detected_quiz_kind"] == "text_table"
    assert len(table_payload.items) == 2
    assert table_payload.items[0].answer_canonical == "Paris"
    assert table_payload.items[0].prompt == "France"
    assert table_payload.items[0].section_title == "Europe"
    assert table_payload.items[0].payload["hint"] == "Seine River"
    assert table_payload.items[0].aliases == ["City of Light"]
    assert any("table" in w.lower() for w in table_warnings)

    # Router response includes detected_quiz_kind
    html_file = tmp_path / "elements.html"
    html_file.write_text(TEXT_TABLE_JSON_HTML, encoding="utf-8")
    resp = client.post(
        "/importers/jetpunk/import-local",
        json={"file_path": str(html_file)},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["detected_quiz_kind"] == "text_table"
    assert data["items_count"] == 4
    draft = get_draft(isolated_db, data["draft_id"])
    assert draft is not None
    assert draft["payload"]["source_meta"]["detected_quiz_kind"] == "text_table"


def test_picture_quiz_local_files_assets_and_path_traversal_guard(
    isolated_db, client: TestClient, tmp_path: Path
):
    # Create a secret file outside the HTML directory to prove traversal is blocked
    secret_file = tmp_path / "outside_secret.png"
    secret_file.write_bytes(_TINY_PNG_BYTES)

    quiz_dir = tmp_path / "nested" / "saved"
    quiz_dir.mkdir(parents=True)
    html_file = quiz_dir / "Famous Landmarks.html"
    html_file.write_text(PICTURE_QUIZ_LOCAL_HTML, encoding="utf-8")

    files_dir = quiz_dir / "Famous Landmarks_files"
    files_dir.mkdir()
    (files_dir / "eiffel.png").write_bytes(_TINY_PNG_BYTES)
    (files_dir / "jp.svg").write_text(
        '<svg viewBox="0 0 90 60" onload="alert(1)"><script>bad()</script>'
        '<rect width="90" height="60" fill="#fff"/><circle cx="45" cy="30" r="18" fill="#bc002d"/></svg>',
        encoding="utf-8",
    )

    importer = JetPunkImporter()
    payload, warnings = importer.parse_html(
        PICTURE_QUIZ_LOCAL_HTML,
        source_ref=str(html_file),
        html_path=html_file,
        allow_network_svg=False,
    )

    assert payload.deck.question_type == "text_recall"
    assert payload.deck.meta["detected_quiz_kind"] == "picture"
    assert payload.source_meta["detected_quiz_kind"] == "picture"
    assert all(it.card_type == "generic" for it in payload.items)
    assert all(c.card_type == "generic" for c in payload.cards)
    assert len(payload.assets) == 2

    by_name = {it.answer_canonical: it for it in payload.items}
    assert by_name["Eiffel Tower"].asset_ref == "assets/eiffel.png"
    assert by_name["Eiffel Tower"].payload["hint"] == "Built in 1889"
    assert by_name["Japan Flag"].asset_ref == "assets/jp.svg"
    # Traversal attempt must NOT resolve outside_secret.png
    assert by_name["Secret Escape Test"].asset_ref == ""
    assert any("unsafe" in w.lower() or "blocked" in w.lower() for w in warnings)

    assets_by_ref = {a.ref: a for a in payload.assets}
    png_asset = assets_by_ref["assets/eiffel.png"]
    assert png_asset.mime_type == "image/png"
    assert png_asset.content_base64 is not None
    assert png_asset.content_text is None

    svg_asset = assets_by_ref["assets/jp.svg"]
    assert svg_asset.mime_type == "image/svg+xml"
    assert svg_asset.content_text is not None
    assert svg_asset.content_base64 is None
    assert "<script" not in svg_asset.content_text.lower()
    assert "onload=" not in svg_asset.content_text.lower()

    # Validate, stage, commit, and verify assets materialized on disk
    validation = validate_payload(isolated_db, payload)
    assert validation.valid, validation.errors
    draft_res = ingest_payload(
        isolated_db, payload, mode="draft", channel="importer:jetpunk", tool_name="test_pic"
    )
    commit_res = commit_draft(isolated_db, draft_res.draft_id, conflict_policy="reject")
    assert commit_res.status == "committed"

    with isolated_db.connect() as conn:
        deck_row = conn.execute(
            "SELECT workspace_path FROM quiz_decks WHERE id = ?", (commit_res.deck_id,)
        ).fetchone()
    deck_dir = Path(deck_row["workspace_path"])
    assert (deck_dir / "assets" / "eiffel.png").read_bytes() == _TINY_PNG_BYTES
    assert (deck_dir / "assets" / "jp.svg").is_file()

    # Router endpoint returns detected_quiz_kind="picture"
    resp = client.post(
        "/importers/jetpunk/import-local",
        json={"file_path": str(html_file)},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["detected_quiz_kind"] == "picture"


def test_picture_quiz_online_fetch_and_antibot_block(monkeypatch: pytest.MonkeyPatch):
    online_pic_html = """<!DOCTYPE html>
    <html><head><title>Online Flag Quiz</title></head><body>
    <script>
      var _page = {"data": {"quiz": {
        "type": "picture",
        "answers": [
          {"id": 1, "display": "France", "image": "/img/flags/fr.png", "prompt": "Western Europe"}
        ]
      }}};
    </script></body></html>
    """
    mock_ok = MagicMock(spec=httpx.Response, headers={}, content=b"")
    mock_ok.status_code = 200
    mock_ok.headers = {"content-type": "image/png"}
    mock_ok.content = _TINY_PNG_BYTES
    mock_get = MagicMock(return_value=mock_ok)
    monkeypatch.setattr(jetpunk_mod.httpx, "get", mock_get)

    importer = JetPunkImporter()
    payload, _ = importer.parse_html(
        online_pic_html,
        source_ref="https://www.jetpunk.com/quizzes/flag-quiz",
    )
    assert payload.source_meta["detected_quiz_kind"] == "picture"
    assert len(payload.assets) == 1
    assert payload.items[0].asset_ref == "assets/fr.png"
    mock_get.assert_called_once()
    assert mock_get.call_args.args[0] == "https://www.jetpunk.com/img/flags/fr.png"



def test_blocked_picture_warns_and_stops_requesting(
    offline_polite_fetcher, client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    answers = ",".join(
        f'{{"id": {i}, "display": "Country {i}", "image": "/img/flags/{i}.png"}}' for i in range(5)
    )
    html_file = tmp_path / "flags.html"
    html_file.write_text(
        "<html><head><title>Flags</title></head><body><script>var _page = "
        f'{{"data": {{"quiz": {{"type": "picture", "answers": [{answers}]}}}}}};</script></body></html>',
        encoding="utf-8",
    )
    mock_403 = MagicMock(spec=httpx.Response, headers={}, content=b"")
    mock_403.status_code = 403
    mock_403.headers = {"content-type": "text/html"}
    mock_get = MagicMock(return_value=mock_403)
    monkeypatch.setattr(httpx, "get", mock_get)

    resp = client.post("/importers/jetpunk/import-local", json={"file_path": str(html_file)})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["items_count"] == 5
    assert data["missing_pictures"] == 5
    assert sum("blocked by JetPunk" in w for w in data["warnings"]) == 1
    mock_get.assert_called_once()

    # A URL import right after the refusal stays silent and reports the cooldown.
    blocked = client.post(
        "/importers/jetpunk/fetch-url", json={"url": "https://www.jetpunk.com/quizzes/flags"}
    )
    assert blocked.status_code == 422
    assert blocked.json()["detail"]["code"] == "ANTIBOT_BLOCKED"
    assert blocked.json()["detail"]["retry_after_seconds"] > 0
    mock_get.assert_called_once()


def test_fetch_url_rejects_other_sites_without_requesting():
    for url in ("https://example.com/quiz", "http://127.0.0.1:8000/", "https://jetpunk.com.evil.test/"):
        with pytest.raises(QuizValidationError):
            JetPunkImporter().fetch_url(url)


def test_quiz_page_embedding_captcha_widget_is_not_a_challenge(monkeypatch: pytest.MonkeyPatch):
    page = MagicMock(spec=httpx.Response, headers={}, content=b"")
    page.status_code = 200
    page.headers = {"content-type": "text/html"}
    page.text = PRE_QUIZ_VAR_PAGE_HTML.replace("</head>", '<div class="g-recaptcha"></div></head>')
    page.content = page.text.encode()
    monkeypatch.setattr(httpx, "get", MagicMock(return_value=page))
    assert "g-recaptcha" in JetPunkImporter().fetch_url("https://www.jetpunk.com/quizzes/europe")


def test_unsupported_quiz_types_raise_clear_validation_error_not_svg_missing(
    client: TestClient,
):
    importer = JetPunkImporter()

    # 1. Multiple Choice -> QuizValidationError (never JetPunkSvgMissingError)
    with pytest.raises(QuizValidationError) as mc_exc:
        importer.parse_html(MULTIPLE_CHOICE_HTML, allow_network_svg=False)
    assert mc_exc.value.code == "VALIDATION_ERROR"
    assert "Multiple Choice" in str(mc_exc.value)
    assert any(i.code == "UNSUPPORTED_JETPUNK_QUIZ_TYPE" for i in mc_exc.value.issues)

    # 2. Tile Select -> QuizValidationError (never JetPunkSvgMissingError)
    with pytest.raises(QuizValidationError) as tile_exc:
        importer.parse_html(TILE_SELECT_HTML, allow_network_svg=False)
    assert tile_exc.value.code == "VALIDATION_ERROR"
    assert "Tile Select" in str(tile_exc.value)
    assert any(i.code == "UNSUPPORTED_JETPUNK_QUIZ_TYPE" for i in tile_exc.value.issues)

    # 3. Router returns HTTP 422 VALIDATION_ERROR (not SVG_MISSING)
    resp = client.post(
        "/importers/jetpunk/import-local",
        json={"html_content": MULTIPLE_CHOICE_HTML},
    )
    assert resp.status_code == 422
    detail = resp.json()["detail"]
    assert detail["code"] == "VALIDATION_ERROR"
    assert detail["code"] != "SVG_MISSING"
    assert "Multiple Choice" in detail["message"]
