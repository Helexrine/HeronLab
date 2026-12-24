"""One mapped item read in full, for the card opened from an exam point."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app

KP = {
    "id": "KP-1",
    "title": "Sines",
    "core_statement": "The statement.",
    "derivation_or_proof": "The proof.",
    "formulas_with_examples": [{"name": "Sine", "formula_latex": "$x$", "worked_example_problem": "Do it."}],
    "pitfalls": ["Degrees."],
    "pages": [215, 216],
}


@pytest.fixture
def setup(tmp_path: Path):
    db = HeronDB(db_path=tmp_path / "heron.db")
    db.set_global_setting("data_root", str(tmp_path / "data"))
    reset_db_singleton(db)
    folder = tmp_path / "book"
    (folder / "parsed" / "kp").mkdir(parents=True)
    chapters = [{"chapter_no": "9", "title": "Differentiation", "start_page": 209, "end_page": 245}]
    (folder / "parsed" / "toc.json").write_text(json.dumps({"chapters": chapters}), encoding="utf-8")
    (folder / "parsed" / "kp" / "ch09.json").write_text(
        json.dumps({"chapter_no": "9", "version": 2, "knowledge_points": [KP]}), encoding="utf-8"
    )
    book = db.create_workspace("textbook", "maths", "Maths", "Mathematics", folder, folder / "output")
    yield TestClient(create_app()), book["id"]
    reset_db_singleton(None)


def test_a_fine_mapping_gives_every_section_and_a_rough_one_none(setup) -> None:
    client, book = setup

    def detail(source_type: str, level: str, item: str):
        query = {"source_type": source_type, "match_level": level, "container": book, "item": item}
        return client.get("/api/materials/item-detail", params=query)

    fine = detail("textbook_kp", "refined", f"tbkp-{book}-9-KP-1").json()
    assert (fine["module"], fine["title"], fine["page"], fine["version"]) == ("textbook", "Sines", 215, "v2")
    text = {s["key"]: s["markdown"] for s in fine["sections"]}
    assert list(text) == ["core", "derivation", "formulas", "pitfalls"]
    assert "Do it." in text["formulas"] and text["pitfalls"] == "- Degrees."

    rough = detail("textbook_toc", "coarse", f"tbtoc-{book}-9").json()
    assert (rough["page"], rough["title"], rough["sections"]) == (209, "Differentiation", [])

    gone = detail("textbook_kp", "refined", "nothing")
    assert gone.status_code == 404 and gone.json()["detail"] == "教材里已经没有这条内容。"
