"""M3-2 unit & HTTP tests for Memory Quiz private knowledge cards and alias disambiguation."""
from __future__ import annotations

import asyncio
import os
import re
import shutil
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from backend.core.db import HeronDB, reset_db_singleton
from backend.modules.quiz.cards import (
    cards_router,
    create_card,
    delete_card,
    export_cards_json,
    export_cards_markdown,
    get_card,
    import_cards_json,
    import_cards_markdown,
    list_cards,
    resolve_card_by_alias,
    update_card,
    upsert_card,
    validate_card_structured,
)
from backend.modules.quiz.schema import (
    QuizCardAliasInput,
    QuizCardInput,
    QuizConflictError,
    QuizNotFoundError,
    QuizValidationError,
)

TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp"
CARD_ID_RE = re.compile(r"^card-[0-9a-f]{12}$")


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


def _make_cards_app() -> FastAPI:
    app = FastAPI()
    app.include_router(cards_router, prefix="/api/modules/quiz")
    return app


def test_crud_uuid_pks_alias_sync_and_list_filtering() -> None:
    db = _fresh_db("quiz_cards_crud")

    bank_fin = create_card(
        db,
        {
            "card_type": "word",
            "canonical_name": "bank",
            "disambiguation_hint": "financial institution",
            "aliases": ["banking house", {"alias": "deposit bank", "priority": 20}],
            "structured": {
                "senses": [
                    {
                        "pos": "noun",
                        "meaning": "An institution that accepts deposits and makes loans",
                        "examples": ["I went to the bank to deposit a check."],
                        "synonyms": ["lender"],
                        "antonyms": [],
                    }
                ]
            },
            "body_md": "Financial **bank** note (100% safe_key).",
        },
    )
    assert CARD_ID_RE.match(bank_fin["id"])
    assert "bank" in bank_fin["aliases"]
    assert "banking house" in bank_fin["aliases"]
    assert "deposit bank" in bank_fin["aliases"]

    # Duplicate explicit id rejected
    with pytest.raises(QuizConflictError):
        create_card(
            db,
            {"id": bank_fin["id"], "card_type": "word", "canonical_name": "other"},
        )

    # Second card with identical canonical_name gets a distinct UUID PK
    bank_river = create_card(
        db,
        QuizCardInput(
            card_type="word",
            canonical_name="bank",
            disambiguation_hint="edge of a river",
            aliases=["riverbank"],
            structured={"senses": [{"pos": "noun", "meaning": "Land alongside a river"}]},
            body_md="River geography note.",
        ),
    )
    assert CARD_ID_RE.match(bank_river["id"])
    assert bank_river["id"] != bank_fin["id"]

    # Read & list filtering
    fetched = get_card(db, bank_fin["id"])
    assert fetched is not None
    assert fetched["structured"]["senses"][0]["pos"] == "noun"
    assert len(list_cards(db)) == 2
    assert len(list_cards(db, card_type="word")) == 2
    assert len(list_cards(db, card_type="country")) == 0
    assert [c["id"] for c in list_cards(db, query="riverbank")] == [bank_river["id"]]
    # LIKE special characters must be treated literally
    assert [c["id"] for c in list_cards(db, query="100%")] == [bank_fin["id"]]
    assert [c["id"] for c in list_cards(db, query="safe_key")] == [bank_fin["id"]]
    assert list_cards(db, query="%") == [bank_fin]
    assert len(list_cards(db, limit=1, offset=0)) == 1
    assert len(list_cards(db, limit=1, offset=1)) == 1

    # Update replaces fields and purges removed aliases
    updated = update_card(
        db,
        bank_fin["id"],
        {
            "card_type": "word",
            "canonical_name": "bank",
            "disambiguation_hint": "financial institution",
            "aliases": ["credit institution"],
            "structured": {"senses": [{"pos": "noun", "meaning": "Updated meaning"}]},
            "body_md": "Updated note.",
        },
    )
    assert updated["id"] == bank_fin["id"]
    assert "credit institution" in updated["aliases"]
    assert "banking house" not in updated["aliases"]
    assert resolve_card_by_alias(db, "banking house").matched_card_id is None
    assert resolve_card_by_alias(db, "credit institution").matched_card_id == bank_fin["id"]

    with pytest.raises(QuizNotFoundError):
        update_card(db, "card-doesnotexist", {"canonical_name": "ghost"})

    # Delete removes card and aliases
    assert delete_card(db, bank_river["id"]) is True
    assert delete_card(db, bank_river["id"]) is False
    assert get_card(db, bank_river["id"]) is None
    assert resolve_card_by_alias(db, "riverbank").matched_card_id is None


def test_upsert_semantics_and_external_conn_transaction() -> None:
    db = _fresh_db("quiz_cards_upsert")

    c1 = upsert_card(
        db,
        {
            "card_type": "country",
            "canonical_name": "Georgia",
            "disambiguation_hint": "country in Caucasus",
            "aliases": ["Sakartvelo"],
            "structured": {"iso2": "ge", "iso3": "geo"},
        },
    )
    assert CARD_ID_RE.match(c1["id"])
    assert c1["structured"]["iso2"] == "GE"
    assert c1["structured"]["iso3"] == "GEO"

    # Exact (card_type, canonical_name, disambiguation_hint) updates existing UUID PK
    c1_upd = upsert_card(
        db,
        {
            "card_type": "country",
            "canonical_name": "Georgia",
            "disambiguation_hint": "country in Caucasus",
            "aliases": ["Sakartvelo", "Republic of Georgia"],
            "structured": {"iso2": "GE", "iso3": "GEO"},
            "body_md": "Capital: Tbilisi",
        },
    )
    assert c1_upd["id"] == c1["id"]
    assert c1_upd["body_md"] == "Capital: Tbilisi"

    # Different card_type creates a distinct card
    c2 = upsert_card(
        db,
        {
            "card_type": "generic",
            "canonical_name": "Georgia",
            "disambiguation_hint": "US state",
            "aliases": ["GA"],
            "body_md": "Capital: Atlanta",
        },
    )
    assert c2["id"] != c1["id"]

    # Explicit id inserts when absent and updates when present
    c3 = upsert_card(
        db,
        {
            "id": "card-custom000001",
            "card_type": "generic",
            "canonical_name": "Custom",
            "body_md": "v1",
        },
    )
    assert c3["id"] == "card-custom000001"
    c3_upd = upsert_card(
        db,
        {
            "id": "card-custom000001",
            "card_type": "generic",
            "canonical_name": "Custom Renamed",
            "body_md": "v2",
        },
    )
    assert c3_upd["id"] == "card-custom000001"
    assert c3_upd["canonical_name"] == "Custom Renamed"

    # External connection rollback keeps DB clean
    with pytest.raises(RuntimeError, match="force rollback"):
        with db.connect() as conn:
            upsert_card(
                db,
                {
                    "id": "card-rolledback01",
                    "card_type": "word",
                    "canonical_name": "ephemeral",
                    "aliases": ["fleeting"],
                },
                conn=conn,
            )
            raise RuntimeError("force rollback")
    assert get_card(db, "card-rolledback01") is None
    assert resolve_card_by_alias(db, "fleeting").matched_card_id is None


def test_polysemy_and_homonym_alias_disambiguation() -> None:
    db = _fresh_db("quiz_cards_disambig")

    bank_fin = create_card(
        db,
        {
            "card_type": "word",
            "canonical_name": "bank",
            "disambiguation_hint": "financial institution",
        },
    )
    bank_river = create_card(
        db,
        {
            "card_type": "word",
            "canonical_name": "bank",
            "disambiguation_hint": "edge of a river",
        },
    )
    geo_country = create_card(
        db,
        {
            "card_type": "country",
            "canonical_name": "Georgia",
            "disambiguation_hint": "country in the Caucasus",
            "aliases": ["Sakartvelo"],
        },
    )
    geo_state = create_card(
        db,
        {
            "card_type": "generic",
            "canonical_name": "Georgia",
            "disambiguation_hint": "US state",
            "aliases": ["Peach State"],
        },
    )

    # bank without hint -> ambiguous
    res_bank = resolve_card_by_alias(db, "  BANK.  ")
    assert res_bank.alias_norm == "bank"
    assert res_bank.matched_card_id is None
    assert res_bank.ambiguous is True
    assert {c["card_id"] for c in res_bank.candidates} == {bank_fin["id"], bank_river["id"]}

    # Full-width normalization
    res_fw = resolve_card_by_alias(db, "Ｂａｎｋ", disambiguation_hint="river")
    assert res_fw.matched_card_id == bank_river["id"]
    assert res_fw.ambiguous is False

    # Exact hint match
    res_fin = resolve_card_by_alias(db, "bank", disambiguation_hint="financial institution")
    assert res_fin.matched_card_id == bank_fin["id"]
    assert res_fin.ambiguous is False

    # Unknown hint on ambiguous term stays ambiguous and unmatched
    res_unknown_hint = resolve_card_by_alias(db, "bank", disambiguation_hint="aviation")
    assert res_unknown_hint.matched_card_id is None
    assert res_unknown_hint.ambiguous is True
    assert len(res_unknown_hint.candidates) == 2

    # Georgia disambiguation by card_type and by hint
    res_geo = resolve_card_by_alias(db, "georgia")
    assert res_geo.matched_card_id is None
    assert res_geo.ambiguous is True
    assert {c["card_id"] for c in res_geo.candidates} == {geo_country["id"], geo_state["id"]}

    res_geo_country = resolve_card_by_alias(db, "Georgia", card_type="country")
    assert res_geo_country.matched_card_id == geo_country["id"]
    assert res_geo_country.ambiguous is False

    res_geo_state = resolve_card_by_alias(db, "Georgia", card_type="generic")
    assert res_geo_state.matched_card_id == geo_state["id"]
    assert res_geo_state.ambiguous is False

    # Unique alias with conflicting hint must NOT falsely match
    res_conflict_hint = resolve_card_by_alias(db, "Sakartvelo", disambiguation_hint="US state")
    assert res_conflict_hint.matched_card_id is None
    assert res_conflict_hint.ambiguous is False

    # Missing & empty alias
    res_missing = resolve_card_by_alias(db, "nonexistent-word")
    assert res_missing.matched_card_id is None
    assert res_missing.ambiguous is False
    assert res_missing.candidates == []

    res_empty = resolve_card_by_alias(db, "   ")
    assert res_empty.matched_card_id is None
    assert res_empty.ambiguous is False
    assert res_empty.candidates == []


def test_structured_validation_and_asset_path_traversal_rejection() -> None:
    db = _fresh_db("quiz_cards_validation")

    # Valid word & country structured payloads
    word_ok = validate_card_structured(
        "word",
        {
            "senses": [
                {
                    "pos": " verb ",
                    "meaning": "  to accept  ",
                    "examples": ["They accepted the offer."],
                    "synonyms": ["receive", ""],
                    "antonyms": ["reject"],
                }
            ]
        },
    )
    assert word_ok["senses"][0]["pos"] == "verb"
    assert word_ok["senses"][0]["meaning"] == "to accept"
    assert word_ok["senses"][0]["synonyms"] == ["receive"]

    country_ok = validate_card_structured(
        "country",
        {
            "iso2": "fr",
            "iso3": "fra",
            "flag_asset_ref": "shared:flags/fr.svg",
            "facts": [
                {"label": "population", "value": 68_000_000, "as_of": "2024-01-01"},
                {"label": "area_km2", "value": 551695, "as_of": "2023"},
                {"label": "gdp", "value": "3T", "as_of": "2025-02"},
                {"label": "updated", "value": True, "as_of": "2025-02-10T08:30:00Z"},
            ],
        },
    )
    assert country_ok["iso2"] == "FR"
    assert country_ok["iso3"] == "FRA"
    assert country_ok["flag_asset_ref"] == "shared:flags/fr.svg"

    # Relative deck flag ref canonicalized
    country_deck_ref = validate_card_structured("country", {"flag_asset_ref": "flags/jp.svg"})
    assert country_deck_ref["flag_asset_ref"] == "assets/flags/jp.svg"

    # Path traversal & unsafe flag_asset_ref values must all be rejected
    bad_refs = [
        "../secret.svg",
        "shared:../../etc/passwd",
        "assets/../outside.svg",
        "/etc/passwd",
        "flags\\fr.svg",
        "https://evil.example/flag.svg",
        "C:/Windows/System32/flag.svg",
        "flags/fr.svg\x00.png",
    ]
    for bad_ref in bad_refs:
        with pytest.raises(QuizValidationError):
            create_card(
                db,
                {
                    "card_type": "country",
                    "canonical_name": "BadFlag",
                    "structured": {"flag_asset_ref": bad_ref},
                },
            )

    # Invalid ISO codes & facts as_of
    for bad_country in (
        {"iso2": "FRA"},
        {"iso3": "FR"},
        {"facts": [{"label": "pop", "value": 100}]},
        {"facts": [{"label": "pop", "value": 100, "as_of": "not-a-date"}]},
        {"facts": [{"label": "pop", "value": 100, "as_of": "2024-13-45"}]},
        {"facts": "not-a-list"},
    ):
        with pytest.raises(QuizValidationError):
            validate_card_structured("country", bad_country)

    # Invalid word senses
    for bad_word in (
        {"senses": "not-a-list"},
        {"senses": [{"pos": "noun", "meaning": ""}]},
        {"senses": [{"pos": "noun", "meaning": "ok", "examples": [123]}]},
        {"senses": ["raw-string"]},
    ):
        with pytest.raises(QuizValidationError):
            validate_card_structured("word", bad_word)

    with pytest.raises(QuizValidationError):
        validate_card_structured("generic", ["not-a-dict"])  # type: ignore[arg-type]


def test_json_and_markdown_round_trip_and_batch_rollback() -> None:
    db_src = _fresh_db("quiz_cards_io_src")
    c_word = create_card(
        db_src,
        QuizCardInput(
            card_type="word",
            canonical_name="ephemeral",
            disambiguation_hint="short-lived",
            aliases=["transient", QuizCardAliasInput(alias="short lived", priority=15)],
            structured={
                "senses": [
                    {
                        "pos": "adj",
                        "meaning": "Lasting for a very short time",
                        "examples": ["Ephemeral cherry blossoms."],
                        "synonyms": ["fleeting"],
                        "antonyms": ["permanent"],
                    }
                ]
            },
            body_md="记忆联想：转瞬即逝。\n\n---\n\n附加说明。",
        ),
    )
    c_country = create_card(
        db_src,
        {
            "card_type": "country",
            "canonical_name": "Georgia",
            "disambiguation_hint": "Caucasus",
            "aliases": ["Sakartvelo"],
            "structured": {
                "iso2": "GE",
                "iso3": "GEO",
                "flag_asset_ref": "shared:flags/ge.svg",
                "facts": [{"label": "capital", "value": "Tbilisi", "as_of": "2025-01-01"}],
            },
            "body_md": "高加索国家，首都第比利斯。",
        },
    )

    # JSON export filters
    assert export_cards_json(db_src, card_ids=[])["count"] == 0
    only_country = export_cards_json(db_src, card_type="country")
    assert only_country["count"] == 1
    assert only_country["cards"][0]["id"] == c_country["id"]

    # JSON round-trip into a fresh DB
    json_bundle = export_cards_json(db_src)
    assert json_bundle["count"] == 2
    db_json_dst = _fresh_db("quiz_cards_io_json_dst")
    res_json = import_cards_json(db_json_dst, json_bundle)
    assert res_json["total"] == 2
    assert res_json["created"] == 2
    assert res_json["updated"] == 0

    re_word = get_card(db_json_dst, c_word["id"])
    assert re_word is not None
    assert re_word["body_md"] == c_word["body_md"]
    assert re_word["structured"] == c_word["structured"]
    assert any(e["alias_raw"] == "short lived" and e["priority"] == 15 for e in re_word["alias_entries"])

    # Re-import updates rather than duplicates
    res_json_2 = import_cards_json(db_json_dst, json_bundle["cards"])
    assert res_json_2["created"] == 0
    assert res_json_2["updated"] == 2

    # Partial invalid JSON batch must roll back atomically
    db_rb = _fresh_db("quiz_cards_io_rb")
    with pytest.raises(QuizValidationError):
        import_cards_json(
            db_rb,
            [
                {"card_type": "generic", "canonical_name": "ValidFirst"},
                {"card_type": "country", "canonical_name": "Bad", "structured": {"flag_asset_ref": "../evil.svg"}},
            ],
        )
    assert list_cards(db_rb) == []

    # Markdown export / import round-trip (preserving --- inside body_md and CJK text)
    md_text = export_cards_markdown(db_src)
    assert "Sakartvelo" in md_text
    assert "高加索国家，首都第比利斯。" in md_text

    db_md_dst = _fresh_db("quiz_cards_io_md_dst")
    res_md = import_cards_markdown(db_md_dst, md_text)
    assert res_md["total"] == 2
    assert res_md["created"] == 2

    re_md_word = get_card(db_md_dst, c_word["id"])
    re_md_country = get_card(db_md_dst, c_country["id"])
    assert re_md_word is not None and re_md_word["body_md"] == c_word["body_md"]
    assert re_md_word["structured"] == c_word["structured"]
    assert re_md_country is not None and re_md_country["body_md"] == c_country["body_md"]
    assert re_md_country["structured"] == c_country["structured"]

    # Hand-authored multi-card Markdown without boundary comments
    hand_md = (
        "---\n"
        "card_type: word\n"
        "canonical_name: lucid\n"
        "aliases: [clear]\n"
        "---\n\n"
        "Clear and easy to understand.\n\n"
        "---\n"
        "card_type: word\n"
        "canonical_name: vivid\n"
        "---\n\n"
        "Producing strong images.\n"
    )
    res_hand = import_cards_markdown(db_md_dst, hand_md)
    assert res_hand["total"] == 2
    assert resolve_card_by_alias(db_md_dst, "clear").matched_card_id is not None

    # Empty & malformed Markdown
    assert import_cards_markdown(db_md_dst, "   ")["total"] == 0
    with pytest.raises(QuizValidationError):
        import_cards_markdown(db_md_dst, "No frontmatter at all")
    with pytest.raises(QuizValidationError):
        import_cards_markdown(db_md_dst, "---\ncanonical_name: [broken\n---\nbody")


def test_cards_router_http_endpoints_and_static_route_priority() -> None:
    _fresh_db("quiz_cards_http")
    app = _make_cards_app()

    async def _run() -> None:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as c:
            # Create two homonym cards
            r1 = await c.post(
                "/api/modules/quiz/cards",
                json={
                    "card_type": "country",
                    "canonical_name": "Georgia",
                    "disambiguation_hint": "Caucasus",
                    "aliases": ["Sakartvelo"],
                    "structured": {"iso2": "ge", "iso3": "geo", "flag_asset_ref": "shared:flags/ge.svg"},
                    "body_md": "Country note",
                },
            )
            assert r1.status_code == 200
            card_country = r1.json()
            assert CARD_ID_RE.match(card_country["id"])

            r2 = await c.post(
                "/api/modules/quiz/cards",
                json={
                    "card_type": "generic",
                    "canonical_name": "Georgia",
                    "disambiguation_hint": "US state",
                    "body_md": "State note",
                },
            )
            assert r2.status_code == 200
            card_state = r2.json()

            # Path traversal rejected with 422
            r_bad = await c.post(
                "/api/modules/quiz/cards",
                json={
                    "card_type": "country",
                    "canonical_name": "Evil",
                    "structured": {"flag_asset_ref": "../../etc/passwd"},
                },
            )
            assert r_bad.status_code == 422

            # Duplicate id rejected with 409
            r_dup = await c.post(
                "/api/modules/quiz/cards",
                json={"id": card_country["id"], "card_type": "generic", "canonical_name": "Dup"},
            )
            assert r_dup.status_code == 409

            # Static /resolve route must NOT be shadowed by /{card_id}
            r_res_amb = await c.get("/api/modules/quiz/cards/resolve", params={"alias": "Georgia"})
            assert r_res_amb.status_code == 200
            assert r_res_amb.json()["ambiguous"] is True
            assert r_res_amb.json()["matched_card_id"] is None

            r_res_one = await c.get(
                "/api/modules/quiz/cards/resolve",
                params={"alias": "Georgia", "card_type": "country"},
            )
            assert r_res_one.status_code == 200
            assert r_res_one.json()["matched_card_id"] == card_country["id"]

            # List & Get
            r_list = await c.get("/api/modules/quiz/cards", params={"card_type": "country"})
            assert r_list.status_code == 200
            assert [x["id"] for x in r_list.json()] == [card_country["id"]]

            r_get = await c.get(f"/api/modules/quiz/cards/{card_state['id']}")
            assert r_get.status_code == 200
            assert r_get.json()["disambiguation_hint"] == "US state"

            r_404 = await c.get("/api/modules/quiz/cards/card-missing00000")
            assert r_404.status_code == 404

            # Update
            r_upd = await c.put(
                f"/api/modules/quiz/cards/{card_state['id']}",
                json={
                    "card_type": "generic",
                    "canonical_name": "Georgia",
                    "disambiguation_hint": "US state",
                    "aliases": ["Peach State"],
                    "body_md": "Updated state note",
                },
            )
            assert r_upd.status_code == 200
            assert "Peach State" in r_upd.json()["aliases"]

            # Export JSON & Markdown (static /export route)
            r_exp_json = await c.get("/api/modules/quiz/cards/export", params={"format": "json"})
            assert r_exp_json.status_code == 200
            exported_json = r_exp_json.json()
            assert exported_json["count"] == 2

            r_exp_md = await c.get(
                "/api/modules/quiz/cards/export",
                params={"format": "markdown", "card_ids": card_country["id"]},
            )
            assert r_exp_md.status_code == 200
            assert "text/markdown" in r_exp_md.headers["content-type"]
            exported_md = r_exp_md.text
            assert "Sakartvelo" in exported_md

            r_exp_bad = await c.get("/api/modules/quiz/cards/export", params={"format": "xml"})
            assert r_exp_bad.status_code == 422

            # Delete both, then re-import via JSON and Markdown HTTP endpoints
            assert (await c.delete(f"/api/modules/quiz/cards/{card_country['id']}")).status_code == 200
            assert (await c.delete(f"/api/modules/quiz/cards/{card_state['id']}")).status_code == 200
            assert (await c.delete(f"/api/modules/quiz/cards/{card_state['id']}")).status_code == 404

            r_imp_json = await c.post("/api/modules/quiz/cards/import", json=exported_json)
            assert r_imp_json.status_code == 200
            assert r_imp_json.json()["created"] == 2

            r_imp_md = await c.post(
                "/api/modules/quiz/cards/import",
                content=exported_md.encode("utf-8"),
                headers={"Content-Type": "text/markdown; charset=utf-8"},
            )
            assert r_imp_md.status_code == 200
            assert r_imp_md.json()["updated"] == 1

            r_imp_md_json = await c.post(
                "/api/modules/quiz/cards/import",
                json={"format": "markdown", "content": exported_md},
            )
            assert r_imp_md_json.status_code == 200
            assert r_imp_md_json.json()["updated"] == 1

    asyncio.run(_run())
