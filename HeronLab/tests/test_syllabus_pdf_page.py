"""Tests for direct syllabus PDF page rendering endpoint."""
from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.syllabus import store


@pytest.fixture
def env(tmp_path: Path):
    db = HeronDB(db_path=tmp_path / "heron.db")
    db.set_global_setting("data_root", str(tmp_path / "data"))
    reset_db_singleton(db)
    yield TestClient(create_app(), base_url="http://127.0.0.1"), db, tmp_path
    reset_db_singleton(None)


def _make_sample_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    page1 = doc.new_page(width=400, height=600)
    page1.insert_text((72, 100), "Differentiation and gradients")
    page2 = doc.new_page(width=400, height=600)
    page2.insert_text((72, 100), "Integration techniques")
    doc.save(str(path))
    doc.close()
    return path


def _insert_syllabus(db: HeronDB, sid: str, source_file: str) -> None:
    store.create_syllabus(db, title=f"Syllabus {sid}", subject="Mathematics", source_file=source_file, syllabus_id=sid)


def test_syllabus_pdf_page_renders_and_highlights(env) -> None:
    client, db, tmp_path = env
    pdf_path = _make_sample_pdf(tmp_path / "math.pdf")
    _insert_syllabus(db, "syl-pdf-ok", str(pdf_path))

    res = client.get("/api/modules/syllabus/syl-pdf-ok/pdf-page?page=1")
    assert res.status_code == 200
    data = res.json()
    assert data["page"] == 1
    assert data["page_count"] == 2
    assert data["image"].startswith("data:image/png;base64,")
    assert data["boxes"] == []

    # Search highlight returns normalized box coordinates
    res_find = client.get("/api/modules/syllabus/syl-pdf-ok/pdf-page?page=1&find=Differentiation")
    assert res_find.status_code == 200
    find_data = res_find.json()
    assert len(find_data["boxes"]) >= 1
    x0, y0, x1, y1 = find_data["boxes"][0]
    assert 0.0 <= x0 < x1 <= 1.0
    assert 0.0 <= y0 < y1 <= 1.0

    # Page 2 renders cleanly
    res_p2 = client.get("/api/modules/syllabus/syl-pdf-ok/pdf-page?page=2")
    assert res_p2.status_code == 200
    assert res_p2.json()["page"] == 2


def test_syllabus_pdf_page_errors(env) -> None:
    client, db, tmp_path = env
    pdf_path = _make_sample_pdf(tmp_path / "math.pdf")
    _insert_syllabus(db, "syl-pdf-range", str(pdf_path))
    _insert_syllabus(db, "syl-no-pdf", "")
    _insert_syllabus(db, "syl-missing-pdf", str(tmp_path / "gone.pdf"))

    assert client.get("/api/modules/syllabus/syl-pdf-range/pdf-page?page=0").status_code == 404
    assert client.get("/api/modules/syllabus/syl-pdf-range/pdf-page?page=99").status_code == 404
    assert client.get("/api/modules/syllabus/syl-no-pdf/pdf-page?page=1").status_code == 404
    assert client.get("/api/modules/syllabus/syl-missing-pdf/pdf-page?page=1").status_code == 404
    assert client.get("/api/modules/syllabus/unknown-syl/pdf-page?page=1").status_code == 404
