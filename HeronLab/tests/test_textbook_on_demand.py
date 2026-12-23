"""A large book is indexed first and recognized chapter by chapter."""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.core import material_items
from backend.core.ocr_providers import _assemble_pages
from backend.modules.textbook import on_demand

CHAPTERS = [
    {"chapter_no": "1", "title": "One", "start_page": 1, "end_page": 2, "sections": []},
    {"chapter_no": "2", "title": "Two", "start_page": 3, "end_page": 4, "sections": []},
    {"chapter_no": "3", "title": "Three", "start_page": 5, "end_page": 6, "sections": []},
]
OFFSET = 2


def make_pdf(path: Path) -> Path:
    import pymupdf

    with pymupdf.open() as doc:
        for number in range(1, 9):
            page = doc.new_page()
            page.insert_text((72, 72), f"pdf-{number}")
        doc.save(str(path))
    return path


@pytest.fixture
def scripted_ocr(monkeypatch):
    """Reads the text layer of the file it is given, as an engine would read its pages."""
    calls: list[list[int]] = []

    async def fake(profile, src, out_dir, page_offset, report):
        import pymupdf

        texts, seen = [], []
        with pymupdf.open(str(src)) as doc:
            for page in doc:
                marker = page.get_text().strip()
                original = int(marker.split("-")[1])
                seen.append(original)
                texts.append(
                    f"## {original - OFFSET}.1 Topic {original}\n\ntext of {marker}" if original % 2 else f"more {marker}"
                )
        calls.append(seen)
        return _assemble_pages(texts, Path(out_dir) / "x.md", page_offset, "fake")

    monkeypatch.setattr(on_demand, "run_ocr_with_profile", fake)
    return calls


def run(ws: Path, pdf: Path, numbers: list[str]) -> None:
    chosen = [c for c in CHAPTERS if c["chapter_no"] in numbers]
    pages = on_demand.missing_pages(ws, chosen, OFFSET, 8)
    on_demand.save_chapters(ws, CHAPTERS)
    asyncio.run(on_demand.recognize(ws, pdf, pages, OFFSET, {}, lambda *a, **k: None))


def test_later_chapters_join_the_same_book_without_moving_earlier_sections(tmp_path, scripted_ocr):
    pdf = make_pdf(tmp_path / "book.pdf")
    ws = tmp_path / "ws"
    on_demand.adopt_index(ws, pdf, "")
    run(ws, pdf, ["3"])
    assert scripted_ocr == [[7, 8]]
    third = material_items.read_sections(ws)
    assert [s["page_start"] for s in third] == [5]
    assert material_items.pdf_page_of(ws, 5, OFFSET) == 7

    run(ws, pdf, ["1", "2", "3"])
    assert scripted_ocr[1:] == [[3, 4], [5, 6]]  # chapter 3 is not read again
    after = material_items.read_sections(ws)
    assert [s["page_start"] for s in after] == [1, 3, 5]
    assert after[-1] == third[0]
    assert all(c["recognized"] for c in on_demand.chapter_progress(ws, CHAPTERS))
    assert (ws / "parsed" / "chapters" / "ch02.md").read_text(encoding="utf-8").count("<a id=") == 2
    assert on_demand.missing_pages(ws, CHAPTERS, OFFSET, 8) == []


def test_pages_outside_the_pdf_are_refused(tmp_path):
    with pytest.raises(ValueError):
        on_demand.missing_pages(tmp_path, [{"chapter_no": "9", "start_page": 6, "end_page": 9}], OFFSET, 8)


def test_a_fully_recognized_book_is_kept_when_reread_as_an_index(tmp_path):
    pdf = make_pdf(tmp_path / "book.pdf")
    ws = tmp_path / "ws"
    (ws / "parsed").mkdir(parents=True)
    (ws / "parsed" / "book_full.md").write_text('<a id="p0001"></a>\n\n# A\n\n<a id="p0002"></a>\n\nb\n', encoding="utf-8")
    on_demand.adopt_index(ws, pdf, str(pdf))
    assert sorted(on_demand.read_pages(ws)) == [1, 2]

    other = make_pdf(tmp_path / "other.pdf")
    on_demand.adopt_index(ws, other, str(pdf))
    assert on_demand.read_pages(ws) == {}
    assert (ws / "parsed" / "book_full.bak.md").is_file()


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.core.db import HeronDB, reset_db_singleton
    from backend.main import create_app

    monkeypatch.setenv("HERON_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("HERON_POINTER_DIR", str(tmp_path / "pointer"))
    (tmp_path / "data").mkdir()
    (tmp_path / "pointer").mkdir()
    reset_db_singleton(HeronDB(db_path=tmp_path / "data" / "heron.db"))
    with TestClient(create_app()) as running:
        yield running


def test_index_then_recognize_through_the_api(client, tmp_path, scripted_ocr):
    import time

    from backend.core.db import get_db

    pdf = make_pdf(tmp_path / "book.pdf")
    base = "/api/modules/textbook/workspaces"
    ws = client.post(base, json={"title": "Big Book", "subject": "Chemistry"}).json()["id"]

    def wait(job):
        for _ in range(200):
            found = next(j for j in client.get("/api/jobs", params={"workspace_id": ws}).json() if j["id"] == job["id"])
            if found["status"] in ("done", "failed"):
                assert found["status"] == "done", found
                return
            time.sleep(0.05)
        raise AssertionError("job did not finish")

    wait(client.post(f"{base}/{ws}/book/import-local", json={"file_path": str(pdf), "page_offset": OFFSET, "on_demand": True}).json())
    assert client.get(f"{base}/{ws}").json()["state"]["book"]["status"] == "indexed"
    assert client.post(f"{base}/{ws}/book/slice-toc", json={"chapters": CHAPTERS}).status_code == 200

    profile = get_db().get_default_ocr_profile() or client.post(
        "/api/global/ocr-profiles", json={"name": "fake", "provider_type": "paddle_vl", "config": {}}
    ).json()
    wait(client.post(f"{base}/{ws}/book/recognize", json={"chapters": CHAPTERS, "chapter_nos": ["2"], "ocr_profile_id": profile["id"]}).json())
    toc = client.get(f"{base}/{ws}").json()["toc"]
    assert [c["recognized"] for c in toc] == [False, True, False]
    assert [s["page_start"] for s in client.get(f"{base}/{ws}/sections").json()] == [3]


def test_contents_are_found_then_read_into_the_chapter_table(client, tmp_path, monkeypatch):
    import time

    from backend.core.llm_client import LLMClient
    from backend.core.ocr_providers import _assemble_pages
    from backend.modules.textbook import contents_pages, router

    async def ocr(profile, src, out_dir, page_offset, report):
        import pymupdf

        with pymupdf.open(str(src)) as doc:
            numbers = [int(page.get_text().strip().split("-")[1]) for page in doc]
        texts = [
            "# Contents\n\n1 Alpha 1\n2 Beta 3\nIndex 6" if n == 1 else f"body\n\n{n - 2}" for n in numbers
        ]
        return _assemble_pages(texts, Path(out_dir) / "x.md", page_offset, "fake")

    async def chat_json(self, **_):
        return {"chapters": [{"chapter_no": "1", "title": "Alpha", "page": 1}, {"chapter_no": "2", "title": "Beta", "page": 3}]}

    monkeypatch.setattr(contents_pages, "run_ocr_with_profile", ocr)
    monkeypatch.setattr(LLMClient, "chat_json", chat_json)
    pdf = make_pdf(tmp_path / "scan.pdf")
    base = "/api/modules/textbook/workspaces"
    ws = client.post(base, json={"title": "Scan", "subject": "Chemistry"}).json()["id"]

    def wait(response):
        assert response.status_code == 200, response.text
        for _ in range(200):
            found = next(j for j in client.get("/api/jobs", params={"workspace_id": ws}).json() if j["id"] == response.json()["id"])
            if found["status"] in ("done", "failed"):
                assert found["status"] == "done", found
                return
            time.sleep(0.05)
        raise AssertionError("job did not finish")

    wait(client.post(f"{base}/{ws}/book/import-local", json={"file_path": str(pdf), "on_demand": True}))
    profile = client.post("/api/global/ocr-profiles", json={"name": "fake", "provider_type": "paddle_vl", "config": {}}).json()
    body = {"ocr_profile_id": profile["id"]}
    wait(client.post(f"{base}/{ws}/book/find-contents", json=body))
    assert client.get(f"{base}/{ws}").json()["state"]["book"]["contents_pages"] == [1, 1]

    pages = {**body, "first_page": 1, "last_page": 1}
    assert "目录提取模型" in client.post(f"{base}/{ws}/book/read-contents", json=pages).json()["detail"]
    monkeypatch.setattr(router, "get_textbook_settings", lambda: {"toc_profile_id": "model"})
    wait(client.post(f"{base}/{ws}/book/read-contents", json=pages))
    detail = client.get(f"{base}/{ws}").json()
    assert detail["state"]["page_offset"] == 2
    assert [(c["title"], c["start_page"], c["end_page"]) for c in detail["toc"]] == [("Alpha", 1, 2), ("Beta", 3, 6)]
    assert client.get(f"{base}/{ws}/book/pdf-pages/1/image").json()["image"].startswith("data:image/png")
