"""Unit tests for K9 knowledge card body text search (no K8 auto-linking)."""
from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.knowledge import store, text_search


def _make_client(tmp_path: Path) -> tuple[TestClient, HeronDB]:
    db = HeronDB(db_path=tmp_path / "heron.db")
    db.set_global_setting("data_root", str(tmp_path / "heron_data"))
    reset_db_singleton(db)
    return TestClient(create_app(), base_url="http://127.0.0.1"), db


def test_formula_and_markup_normalization() -> None:
    assert text_search.plain_math(r"$\mathrm{NH_4^{+}}$") == "NH4+"
    md = r"Ammonia ($\mathrm{NH_3}$) reacts [G 12](#src/book1/12) in **excess** `code`."
    assert "NH3" in text_search.readable(md)
    assert "#src/" not in text_search.readable(md)
    assert "G 12" not in text_search.readable(md)
    assert "**" not in text_search.readable(md)


def test_search_texts_ranks_by_count_and_matches_subscript_variants(tmp_path: Path) -> None:
    client, db = _make_client(tmp_path)
    try:
        a = store.create_card(db, "Haber Process")
        b = store.create_card(db, "Acid Rain")
        c = store.create_card(db, "Empty")
        store.save_card_body(
            db,
            a,
            r"Synthesizes $\mathrm{NH_3}$ from nitrogen; liquid NH₃ dissolves well and NH3 is basic.",
        )
        store.save_card_body(
            db,
            b,
            "Trace NH3 neutralizes acid [Book 5](#src/b/5).",
        )
        store.save_card_body(db, c, "Nothing relevant here.")

        res = client.get("/api/knowledge/search", params={"q": "NH₃"})
        assert res.status_code == 200
        hits = res.json()
        assert [h["card_id"] for h in hits] == [a, b]
        assert hits[0]["count"] == 3
        assert hits[1]["count"] == 1
        assert "NH3" in hits[0]["match"]

        # Formula query also works
        res_tex = client.get("/api/knowledge/search", params={"q": r"$\mathrm{NH_3}$"})
        assert res_tex.status_code == 200
        assert [h["card_id"] for h in res_tex.json()] == [a, b]

        # Blank or markup-only query returns empty list
        assert client.get("/api/knowledge/search", params={"q": "   "}).json() == []
    finally:
        reset_db_singleton(None)
