"""Question bank: website list, splitting, storage and routes.

The PDFs here are made up in the test; no Pearson material is stored in the repo,
and no request leaves the machine.
"""
from __future__ import annotations

import asyncio
import json
import shutil
import threading
import time
from pathlib import Path

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.core import ocr_providers
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.llm_client import LLMClient
from backend.core.text_models import TextClient
from backend.main import create_app
from backend.modules.past_papers import check, ingestion, router, service, store
from backend.modules.past_papers.importers import edexcel as source, edexcel_split as split, ocr, ocr_split
from backend.modules.past_papers.payload import QuestionSetPayload
from backend.modules.past_papers.importers.base import SourceError, SourceUnavailable

TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp"
B = "https://qualifications.pearson.com/content/dam/pdf/A-Level/Mathematics/2017/Exam-materials/"
QP_URL, MS_URL = B + "9ma0-01-que-20230607.pdf", B + "9ma0-01-rms-20230817.pdf"


def _pdf(pages: list[list[tuple[float, float, str]]]) -> bytes:
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page(width=595, height=842)
        for x, y, text in lines:
            page.insert_text((x, y), text, fontsize=11)
    content = doc.tobytes()
    doc.close()
    return content


def _question_paper(second_total: int = 3) -> bytes:
    rules = [(43, y, "_" * 60) for y in (300, 320, 340)]
    return _pdf(
        [
            [(60, 100, "There are 2 questions in this paper. The total mark for this paper is 8.")],
            [
                (43, 70, "1."), (61, 70, "A made up integral about widgets."),
                (61, 100, "(a) Find the first widget."), (496, 118, "(2)"),
                (61, 150, "(b) Hence find"), (80, 170, "(i) the second widget"),
                (80, 190, "(ii) the third widget"), (496, 210, "(3)"),
                *rules,
                (300, 760, "(Total for Question 1 is 5 marks)"),
            ],
            [(43, 70, "Question 1 continued"), *rules],
            [
                (43, 70, "2."), (61, 70, "Sketch a trapezium."), (496, 100, "(3)"),
                *rules,
                (300, 760, f"(Total for Question 2 is {second_total} marks)"),
                (250, 780, "TOTAL FOR PAPER IS 8 MARKS"),
            ],
        ]
    )


def _mark_scheme() -> bytes:
    def table(label: str, total: int, word: str) -> list[tuple[float, float, str]]:
        return [
            (40, 60, "Question"), (250, 60, "Scheme"), (480, 60, "Marks"),
            (50, 90, label), (120, 90, f"accept {word}"), (480, 90, "M1"), (450, 130, f"({total} marks)"),
        ]

    return _pdf(
        [
            [(60, 100, "General marking guidance")],
            table("1(a)", 5, "sprocket"),
            [(60, 100, "Notes continued for the first question")],
            table("2", 3, "parallelogram"),
            [(60, 700, "Registered company number 872828")],
        ]
    )


@pytest.fixture
def folder(request: pytest.FixtureRequest):
    path = TMP_ROOT / f"papers_{request.node.name}"
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True)
    return path


@pytest.fixture
def env(folder: Path, monkeypatch: pytest.MonkeyPatch):
    db = HeronDB(db_path=folder / "heron.db")
    db.set_global_setting("data_root", str(folder / "data"))
    reset_db_singleton(db)
    downloads: list[str] = []
    files = {QP_URL: _question_paper(), MS_URL: _mark_scheme()}

    def download(url: str) -> bytes:
        downloads.append(url)
        return files[url]

    monkeypatch.setattr(source.shared_client, "download_pdf", download)
    monkeypatch.setattr(source.shared_client, "list_documents", lambda: [{"url": QP_URL}, {"url": MS_URL}])
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        yield client, db, downloads
    reset_db_singleton(None)


def test_split_finds_questions_parts_and_marks(folder: Path) -> None:
    (folder / "qp.pdf").write_bytes(_question_paper())
    (folder / "ms.pdf").write_bytes(_mark_scheme())

    paper = split.split_question_paper(folder / "qp.pdf", folder)

    assert (paper.stated_count, paper.stated_marks) == (2, 8)
    first, second = paper.questions
    assert [(p.label, p.marks) for p in first.parts] == [("(a)", 2), ("(b)", 3)]
    assert "widgets" in first.stem and "third widget" in first.parts[1].text
    assert "___" not in first.parts[1].text and "continued" not in second.stem
    assert [(p.label, p.marks) for p in second.parts] == [("", 3)]
    assert first.warnings == second.warnings == []
    assert 0 <= first.parts[0].top < first.parts[0].bottom <= first.parts[1].bottom <= 1
    assert (folder / "q01.png").is_file() and (folder / "q02.png").is_file()

    scheme = split.split_mark_scheme(folder / "ms.pdf", folder, 2)
    assert scheme.images == {1: ["ms01-1.png", "ms01-2.png"], 2: ["ms02-1.png"]}
    assert scheme.marks == {1: 5, 2: 3}


def test_marks_that_do_not_add_up_are_flagged(folder: Path) -> None:
    (folder / "paper.pdf").write_bytes(_question_paper(second_total=4))
    (folder / "ms.pdf").write_bytes(_mark_scheme())
    entry = {"series": "2023-06", "paper_code": "01", "paper_name": "", "qp_url": QP_URL, "ms_url": MS_URL}

    payload = source.EdexcelImporter().produce("9ma0", entry, folder)
    ingestion.self_check(payload)

    assert payload.set.warnings == ["整卷应为 8 分，各题合计 9 分"]
    assert payload.questions[0].warnings == []
    assert payload.questions[1].warnings == ["小问分值合计 3，题目总分是 4", "评分标准写 3 分，试卷写 4 分"]


def test_statistics_mark_scheme_headers_carry_the_number(folder: Path) -> None:
    def page(number: int) -> list[tuple[float, float, str]]:
        return [(59, 58, f"Qu {number}"), (260, 58, "Scheme"), (473, 58, "Marks"), (75, 80, "(a) made up"),
                (471, 80, "B1"), (300, 100, f"({number + 2} marks)")]

    (folder / "ms.pdf").write_bytes(_pdf([page(1), page(2)]))
    scheme = split.split_mark_scheme(folder / "ms.pdf", folder, 2)
    assert scheme.marks == {1: 3, 2: 4}


def test_list_pairs_public_files_and_drops_locked_ones() -> None:
    hits = [
        {"url": QP_URL, "category": ["Pearson-UK:Exam-Series/June-2023"]},
        {"url": "/content/dam/pdf/x/9ma0-01-rms-20230817.pdf"},
        {"url": B + "9ma0-31-que-20220615.pdf"},
        {"url": "/content/dam/secure/silver/9ma0-02-que-20250611.pdf"},
        {"url": B + "9ma0-02-que-20240611.pdf", "secure": True},
        {"url": B + "9ma0-02-rms-20190815.pdf"},  # no question paper for it
        {"url": "https://elsewhere.example/content/dam/pdf/9ma0-03-que-20210101.pdf"},
        {"url": B + "9ma0-01-pef-20230817.pdf"},
    ]

    papers = source.parse_documents(hits)

    assert [(p["series"], p["paper_code"], bool(p["ms_url"])) for p in papers] == [
        ("2023-06", "01", True),
        ("2022-06", "31", False),
    ]


def test_client_reads_the_search_settings_and_stops_when_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    html = (
        '<input type="hidden" value="ABC123XYZ9" class="algoliaAppId"/>'
        '<input type="hidden" value="public-key" class="algoliaAPIKey"/>'
        '<input type="hidden" value="content_index" class="algoliaIndexName"/>'
    )
    sent: list[tuple[str, str]] = []

    def request(method: str, url: str, **kwargs):
        sent.append((method, url))
        assert "cookies" not in kwargs and kwargs["follow_redirects"] is False
        if url.endswith("robots.txt"):
            return httpx.Response(200, text="User-agent: *\nDisallow: */secure/*\n")
        if url == source.LIST_PAGE:
            return httpx.Response(200, text=html)
        if method == "POST":
            return httpx.Response(200, json={"hits": [{"url": QP_URL}], "nbPages": 1})
        return httpx.Response(429, headers={"retry-after": "60"})

    monkeypatch.setattr(httpx, "request", request)
    client = source.Client(sleep=lambda _s: None)

    assert client.list_documents() == [{"url": QP_URL}]
    assert sent[-1] == ("POST", "https://abc123xyz9-dsn.algolia.net/1/indexes/content_index/query")
    with pytest.raises(source.SourceError):
        client.download_pdf("https://qualifications.pearson.com/content/dam/secure/silver/a.pdf")
    with pytest.raises(source.SourceError, match="429"):
        client.download_pdf(QP_URL)
    count = len(sent)
    with pytest.raises(source.SourceError, match="分钟后"):
        client.download_pdf(MS_URL)
    assert len(sent) == count

    with pytest.raises(source.SourceError):
        source.parse_search_settings(html.replace("ABC123XYZ9", "evil.example/"))


def _entry(code: str) -> dict:
    return {"series": "2023-06", "paper_code": code, "paper_name": f"Paper {int(code)}", "qp_url": code, "ms_url": ""}


def _start_batch(client: TestClient, db: HeronDB, monkeypatch: pytest.MonkeyPatch, fetch, profile=None) -> dict:
    monkeypatch.setattr(service, "read_catalog", lambda *_: [_entry(code) for code in ("01", "02", "31")])
    monkeypatch.setattr(source.shared_client, "fetch", fetch)
    monkeypatch.setattr(router, "_auto_ocr_profile", lambda: profile)
    papers = [{"series": "2023-06", "paper_code": code} for code in ("01", "02", "31")]
    return client.post("/api/modules/past_papers/papers", json={"collection": "9ma0", "papers": papers}).json()["job"]


def test_one_bad_paper_does_not_stop_the_batch(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _ = env

    def fetch(url: str, dest: Path) -> None:
        if url == "02":
            raise SourceError("made-up failure")
        dest.write_bytes(_question_paper())

    job = _finish(client, _start_batch(client, db, monkeypatch, fetch)["id"])
    assert job["result"]["paper_ids"] == ["9ma0-2023-06-p01", "9ma0-2023-06-p31"]
    assert job["result"]["note"] == "2023-06 Paper 2：made-up failure"

    # Asked again, only the missing one is fetched.
    asked = []
    job = _finish(client, _start_batch(
        client, db, monkeypatch, lambda url, dest: (asked.append(url), dest.write_bytes(_question_paper()))
    )["id"])
    assert asked == ["02"] and job["result"]["note"] == ""
    [collection] = client.get("/api/modules/past_papers/collections").json()["collections"]
    assert (collection["id"], collection["set_count"]) == ("9ma0", 3)


def test_a_refusal_stops_the_batch_and_keeps_what_is_done(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _ = env
    asked = []

    def fetch(url: str, dest: Path) -> None:
        asked.append(url)
        if url == "02":
            raise SourceUnavailable("made-up refusal")
        dest.write_bytes(_question_paper())

    job = _finish(client, _start_batch(client, db, monkeypatch, fetch)["id"])
    assert asked == ["01", "02"]
    assert job["result"]["paper_ids"] == ["9ma0-2023-06-p01"]
    assert job["result"]["note"].endswith("（后面 1 套没有下载）")


def test_a_broken_engine_is_not_tried_on_every_paper(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _ = env
    tried = []

    async def recognise(_db, pid: str, *_args) -> int:
        tried.append(pid)
        raise RuntimeError("no engine")

    monkeypatch.setattr(service, "recognise", recognise)
    job = _finish(client, _start_batch(
        client, db, monkeypatch, lambda _url, dest: dest.write_bytes(_question_paper()), {"name": "x"}
    )["id"])
    assert len(job["result"]["paper_ids"]) == 3 and len(tried) == 2
    assert job["result"]["note"] == "2023-06 Paper 1 转写没有完成：no engine；其余的没有再转写"


def test_stopping_a_batch_finishes_the_paper_in_hand(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _ = env
    begun, go_on = threading.Event(), threading.Event()

    def fetch(url: str, dest: Path) -> None:
        begun.set()
        assert go_on.wait(10)
        dest.write_bytes(_question_paper())

    job = _start_batch(client, db, monkeypatch, fetch)
    assert begun.wait(10)
    client.post(f"/api/jobs/{job['id']}/cancel")
    refused = client.post("/api/modules/past_papers/papers", json={
        "collection": "9ma0", "papers": [{"series": "2023-06", "paper_code": "01"}]})
    assert refused.status_code == 409
    go_on.set()
    deadline = time.time() + 10
    while (state := client.get(f"/api/jobs/{job['id']}").json())["status"] == "cancelling" and time.time() < deadline:
        time.sleep(0.02)
    assert state["status"] == "cancelled"
    assert [paper["id"] for paper in store.list_papers(db)] == ["9ma0-2023-06-p01"]


def test_collections_can_be_put_into_folders(env) -> None:
    client, db, _ = env
    store.ensure_collections(db, [])
    with db.connect() as conn:
        store._add_collection(conn, source.EdexcelImporter.collections[0])
    folder = client.post("/api/folders", json={"module_type": "past_papers", "name": "A level"}).json()
    client.post("/api/folders/reorder", json={
        "module_type": "past_papers", "item_orders": [{"id": "9ma0", "folder_id": folder["id"], "sort_order": 3}]})
    stored = store.list_collections(db)[0]
    assert (stored["folder_id"], stored["sort_order"]) == (folder["id"], 3)
    client.delete(f"/api/folders/{folder['id']}")
    assert store.list_collections(db)[0]["folder_id"] == ""


def _finish(client: TestClient, job_id: str) -> dict:
    for _ in range(200):
        job = next(j for j in client.get("/api/jobs").json() if j["id"] == job_id)
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_download_search_and_proofread(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, downloads = env
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: None)
    api = "/api/modules/past_papers"

    listed = client.post(f"{api}/catalog/9ma0/refresh").json()["papers"]
    assert [(p["series"], p["paper_id"]) for p in listed] == [("2023-06", "")]
    body = {"collection": "9ma0", "papers": [{"series": "2023-06", "paper_code": "01"}]}
    job = _finish(client, client.post(f"{api}/papers", json=body).json()["job"]["id"])
    assert job["status"] == "done", job["error"]

    paper = client.get(f"{api}/papers").json()["papers"][0]
    assert (paper["question_count"], paper["flagged_count"], paper["total_marks"]) == (2, 0, 8)
    found = client.get(f"{api}/questions", params={"q": "third widg"}).json()["questions"]
    assert [(q["number"], q["matched_parts"]) for q in found] == [(1, ["(b)"])]
    # Words that only the mark scheme has are found too.
    found = client.get(f"{api}/questions", params={"q": "parallelogram"}).json()["questions"]
    assert [q["number"] for q in found] == [2]
    assert client.get(f"{api}/questions", params={"q": '" OR ('}).status_code == 200

    qid = "9ma0-2023-06-p01-q1"
    question = client.get(f"{api}/questions/{qid}").json()
    assert question["ms_images"] == ["ms01-1.png", "ms01-2.png"]
    assert client.get(f"{api}/papers/{paper['id']}/files/q01.png").status_code == 200
    assert client.get(f"{api}/papers/{paper['id']}/files/..%2Fheron.db").status_code == 404

    question["parts"][0]["marks"] = 4
    question["parts"][0]["text"] = "(a) Find the corrected sprocket wheel."
    edited = client.patch(
        f"{api}/questions/{qid}",
        json={key: question[key] for key in ("stem", "markdown", "ms_markdown", "reviewed", "parts")},
    ).json()
    assert edited["warnings"] == ["小问分值合计 7，题目总分是 5"]
    assert client.get(f"{api}/papers").json()["papers"][0]["flagged_count"] == 1
    assert client.get(f"{api}/questions", params={"q": "corrected wheel"}).json()["questions"]

    # Asking again neither downloads nor overwrites the proofreading.
    assert client.post(f"{api}/papers", json=body).status_code == 409
    assert downloads == [QP_URL, MS_URL]
    assert store.get_question(db, qid)["parts"][0]["marks"] == 4


def _anchored(*pages: str) -> str:
    return "".join(f'<a id="p{n:04d}"></a>\n<!-- pdf_page {n} -->\n\n{text}\n\n' for n, text in enumerate(pages, 1))


def _import_one(client: TestClient) -> None:
    api = "/api/modules/past_papers"
    client.post(f"{api}/catalog/9ma0/refresh")
    body = {"collection": "9ma0", "papers": [{"series": "2023-06", "paper_code": "01"}]}
    job = _finish(client, client.post(f"{api}/papers", json=body).json()["job"]["id"])
    assert job["status"] == "done", job["error"]


def test_paid_engine_transcribes_only_when_asked(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _downloads = env
    profile = {"id": "paid", "name": "Fake OCR", "provider_type": "vlm_api", "config": {}}
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: profile)
    monkeypatch.setattr(db, "get_ocr_profile", lambda _id: profile)
    asked: list[int] = []

    async def ocr(_profile, src_path: Path, _out, _offset, _report):
        with pymupdf.open(str(src_path)) as doc:
            asked.append(doc.page_count)
        # One request per question: its image, then its mark scheme pages (two for the first).
        if len(asked) == 1:
            return _anchored("$x^2$ widgets", "scheme one", "continued"), {}
        return _anchored("zygote", "scheme two"), {}

    monkeypatch.setattr(service, "run_ocr_with_profile", ocr)
    api = "/api/modules/past_papers"
    _import_one(client)
    assert asked == []
    assert client.get(f"{api}/papers").json()["papers"][0]["unrecognised_count"] == 2
    listed = client.get(f"{api}/questions").json()["questions"]
    assert [(q["recognised"], q["markdown"]) for q in listed] == [(False, ""), (False, "")]

    url = f"{api}/papers/9ma0-2023-06-p01/recognise"
    job = client.post(url, json={"profile_id": "paid"}).json()["job"]
    assert _finish(client, job["id"])["result"]["recognised"] == 2
    assert asked == [3, 2]
    first = store.get_question(db, "9ma0-2023-06-p01-q1")
    assert (first["markdown"], first["ms_markdown"]) == ("$x^2$ widgets", "scheme one\n\ncontinued")
    assert client.get(f"{api}/papers").json()["papers"][0]["unrecognised_count"] == 0
    assert [q["number"] for q in client.get(f"{api}/questions", params={"q": "zygote"}).json()["questions"]] == [2]

    # Proofreading leaves what the engine returned untouched.
    qid = "9ma0-2023-06-p01-q1"
    question = client.get(f"{api}/questions/{qid}").json()
    question["markdown"] = "corrected"
    client.patch(
        f"{api}/questions/{qid}",
        json={key: question[key] for key in ("stem", "markdown", "ms_markdown", "reviewed", "parts")},
    )
    assert store.get_question(db, qid)["ocr_markdown"] == "$x^2$ widgets"
    # The whole paper again does nothing; the proofreading stays.
    job = client.post(url, json={"profile_id": "paid"}).json()["job"]
    assert _finish(client, job["id"])["status"] == "done" and asked == [3, 2]
    assert store.get_question(db, qid)["markdown"] == "corrected"


def test_local_engine_transcribes_on_download_page_by_page(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _downloads = env
    profile = {"id": "paddle", "name": "PaddleOCR-VL", "provider_type": "paddle_vl", "config": {}}
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: profile)
    asked: list[int] = []

    async def ocr(_profile, src_path: Path, out: Path, _offset, _report):
        with pymupdf.open(str(src_path)) as doc:
            asked.append(doc.page_count)
        # An engine that does not mark where its pages begin, and cuts out a figure.
        (out / "images").mkdir(parents=True, exist_ok=True)
        (out / "images" / "a.png").write_bytes(b"picture")
        return "text ![](images/a.png) ![](images/gone.png)", {}

    monkeypatch.setattr(service, "run_ocr_with_profile", ocr)
    api = "/api/modules/past_papers"
    _import_one(client)

    # Each question's batch could not be told apart, so every image was sent alone.
    assert asked == [3, 1, 1, 1, 2, 1, 1]
    markdown = store.get_question(db, "9ma0-2023-06-p01-q1")["markdown"]
    assert markdown == "text ![](fig-q01-a.png) （图见原页）"
    assert client.get(f"{api}/papers/9ma0-2023-06-p01/files/fig-q01-a.png").status_code == 200
    assert client.get(f"{api}/papers").json()["papers"][0]["unrecognised_count"] == 0


@pytest.mark.parametrize(
    "kind, endpoint, local",
    [
        ("mineru_local", "", True),
        ("paddle_vl", "", True),
        ("custom_http", "http://127.0.0.1:8000/ocr", True),
        ("custom_http", "https://ocr.example/v1", False),
        ("vlm_api", "", False),
    ],
)
def test_only_local_engines_run_unasked(kind: str, endpoint: str, local: bool) -> None:
    assert service.runs_locally({"provider_type": kind, "config": {"endpoint_url": endpoint}}) is local


def test_paddle_engine_goes_through_the_core_ocr_entry(env, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _downloads = env
    profile = {"id": "paddle", "name": "PaddleOCR-VL", "provider_type": "paddle_vl", "config": {}}
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: profile)
    python = folder / "python.exe"
    python.write_bytes(b"")
    monkeypatch.setattr(ocr_providers, "paddle_python", lambda _root: python)
    asked: list[int] = []

    async def recognize(_python, _script, _root, src_path: Path, out: Path, _say, _on_page):
        with pymupdf.open(str(src_path)) as doc:
            count = doc.page_count
        asked.append(count)
        pages = [
            {"width": 1, "height": 1, "blocks": [], "markdown": f"<div>page {n} $x^{n}$</div><img src='x.png'>"}
            for n in range(1, count + 1)
        ]
        (out / "paddle_pages.json").write_text(json.dumps(pages), encoding="utf-8")

    monkeypatch.setattr(ocr_providers.paddle_service, "recognize", recognize)
    _import_one(client)

    # One request per question, split back into the question and its scheme.
    assert asked == [3, 2]
    second = store.get_question(db, "9ma0-2023-06-p01-q2")
    assert (second["markdown"], second["ms_markdown"]) == ("page 1 $x^1$", "page 2 $x^2$")


def test_finished_questions_are_kept_when_transcribing_stops(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _downloads = env
    profile = {"id": "paid", "name": "Fake OCR", "provider_type": "vlm_api", "config": {}}
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: profile)
    monkeypatch.setattr(db, "get_ocr_profile", lambda _id: profile)
    calls: list[int] = []

    async def ocr(_profile, _src, _out, _offset, _report):
        calls.append(1)
        if len(calls) > 1:
            raise RuntimeError("engine stopped")
        return _anchored("one", "scheme", "more"), {}

    monkeypatch.setattr(service, "run_ocr_with_profile", ocr)
    api = "/api/modules/past_papers"
    _import_one(client)
    job = client.post(f"{api}/papers/9ma0-2023-06-p01/recognise", json={}).json()["job"]
    assert _finish(client, job["id"])["status"] == "failed"

    assert store.get_question(db, "9ma0-2023-06-p01-q1")["markdown"] == "one"
    assert client.get(f"{api}/papers").json()["papers"][0]["unrecognised_count"] == 1


def _choice_paper(client: TestClient, db, extra: str = "") -> None:
    """The first question becomes a choice question whose own scheme is one table row."""
    _import_one(client)
    with db.connect() as conn:
        conn.execute("UPDATE question_groups SET ms_text = ?, marks = 1 WHERE number = 1", (f"1\nB\n1{extra}",))


def _use_engine(db, monkeypatch: pytest.MonkeyPatch, answer) -> None:
    profile = {"id": "paid", "name": "Fake OCR", "provider_type": "vlm_api", "config": {}}
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: profile)
    monkeypatch.setattr(db, "get_ocr_profile", lambda _id: profile)

    async def ocr(_profile, src_path: Path, _out, _offset, _report):
        with pymupdf.open(str(src_path)) as doc:
            return answer(doc.page_count), {}

    monkeypatch.setattr(service, "run_ocr_with_profile", ocr)


def test_choice_answers_missing_from_a_stored_paper_are_read_from_the_pdf(env, monkeypatch) -> None:
    client, db, _downloads = env
    asked: list[int] = []

    def answer(pages: int) -> str:
        asked.append(pages)
        return _anchored(*["text"] * pages)

    _use_engine(db, monkeypatch, answer)
    _choice_paper(client, db, "\nAO1.2\nTotal\n15")
    store.set_transcript(db, Q1, "markdown", "Which gadget?")
    store.set_transcript(db, Q2, "markdown", "Sketch.")
    store.set_transcript(db, Q2, "ms_markdown", "B1")

    job = client.post(f"{API}/papers/{PAPER}/recognise", json={}).json()["job"]
    assert _finish(client, job["id"])["result"]["recognised"] == 1
    question = store.get_question(db, Q1)
    assert (question["markdown"], asked) == ("Which gadget?", [])
    assert question["ms_markdown"].splitlines()[-1] == "| 1 | B | 1 |"


@pytest.mark.parametrize("text", ["2\nB\n1", "1\nB\n1\nALLOW 7", "1\nB\n2", "1\nSee below\n1", ""])
def test_a_scheme_that_says_more_than_the_letter_goes_to_the_engine(text: str) -> None:
    assert service.choice_scheme({"ms_text": text, "number": 1, "label": "1"}) == ""


def test_only_a_real_table_head_is_dropped(folder: Path) -> None:
    head = "| Question | Answer | Marks | Guidance |\n| --- | --- | --- | --- |"
    row = "| 1 | B | 1 |\n| --- | --- | --- |"
    assert service._page_text(head, folder, folder, "ms01-1.png", 1) == ""
    assert service._page_text(row, folder, folder, "ms01-1.png", 1) == row


def test_long_dotted_lines_are_shortened(folder: Path) -> None:
    text = "Explain.\n" + "." * 200_000 + "\n[3] and 1, 2, ... n"
    assert service._page_text(text, folder, folder, "q01.png", 1) == "Explain.\n...\n[3] and 1, 2, ... n"


def test_questions_without_text_are_named(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _downloads = env
    # Question 1 has three images and question 2 two; only the first image of each gives text.
    _use_engine(db, monkeypatch, lambda pages: _anchored("text", *[""] * (pages - 1)))
    _import_one(client)
    url = f"{API}/papers/{PAPER}/recognise"
    result = _finish(client, client.post(url, json={}).json()["job"]["id"])["result"]
    assert result["recognised"] == 2
    assert result["note"] == "Fake OCR 没有认全第 1、2 题的评分标准，请看原页"

    _use_engine(db, monkeypatch, lambda pages: _anchored(*[""] * pages))
    job = _finish(client, client.post(url, json={}).json()["job"]["id"])
    assert job["status"] == "failed" and "没有返回任何文字：第 1、2 题的评分标准" in job["error"]


def test_merged_table_cells_keep_their_columns() -> None:
    table = ocr_providers.html_table_to_gfm(
        "<table><tr><td>Q</td><td>Scheme</td><td>Marks</td></tr>"
        "<tr><td rowspan='2'>1</td><td>$|x|$ and a|b</td><td>M1</td></tr>"
        "<tr><td>second</td><td>A1</td></tr></table>"
    )

    assert table.splitlines()[2:] == ["| 1 | $\\vert{}x\\vert{}$ and a\\|b | M1 |", "|  | second | A1 |"]


def test_paddle_figures_are_kept_and_lost_pages_are_named(env, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _downloads = env
    profile = {"id": "paddle", "name": "PaddleOCR-VL", "provider_type": "paddle_vl", "config": {}}
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: profile)
    python = folder / "python.exe"
    python.write_bytes(b"")
    monkeypatch.setattr(ocr_providers, "paddle_python", lambda _root: python)

    async def recognize(_python, _script, _root, src_path: Path, out: Path, _say, _on_page):
        with pymupdf.open(str(src_path)) as doc:
            count = doc.page_count
        figure = {"label": "image", "bbox": [10, 10, 200, 100], "content": ""}
        pages = [
            {"width": 1000, "height": 1000, "markdown": f"text {n}", "blocks": [figure] if n == 1 else []}
            for n in range(1, count + 1)
        ]
        if count == 3:  # question 1: the second page of its scheme comes back as a bare table head
            pages[2]["markdown"] = "<table><tr><td>Question</td><td>Scheme</td></tr></table>"
        (out / "paddle_pages.json").write_text(json.dumps(pages), encoding="utf-8")

    monkeypatch.setattr(ocr_providers.paddle_service, "recognize", recognize)
    _import_one(client)

    first = store.get_question(db, "9ma0-2023-06-p01-q1")
    assert first["markdown"] == "text 1\n\n![](fig-q01-1.png)"
    assert first["ms_markdown"] == "text 2\n\n（这一页没有识别出来，请看原页）"
    paper = service.paper_dir(db, store.get_paper(db, "9ma0-2023-06-p01"))
    assert (paper / "fig-q01-1.png").is_file() and not (paper / "ocr").exists()


# ---- checking the transcription for errors ----
API = "/api/modules/past_papers"
PAPER = "9ma0-2023-06-p01"
Q1, Q2 = f"{PAPER}-q1", f"{PAPER}-q2"
QUESTION_TEXT = "Find the first gadgct where $x2$ is positive. A trapezium has 109 sidcs."
SCHEME_TEXT = "| 1(a) | accept sprockct | M1 |"


def _suspect(old: str, new: str, confident: bool = False) -> dict:
    return {"from": old, "to": new, "confident": confident, "reason": "认错"}


class FakeModel:
    """Answers by the text it is asked about, and remembers what it was asked."""

    def __init__(self, answers: dict[str, object]) -> None:
        self.answers, self.asked = answers, []

    async def chat_json(self, _profile: str, _system: str, user: str, **_options):
        self.asked.append(user)
        for needle, answer in self.answers.items():
            if needle in user.split("=== PDF text layer")[0]:
                if isinstance(answer, BaseException):
                    raise answer
                if callable(answer):
                    return await answer()
                return {"doubts": answer}
        return {"doubts": []}


@pytest.fixture
def checked(env, monkeypatch: pytest.MonkeyPatch):
    """A downloaded paper with transcriptions, and a model that doubts them."""
    client, db, _downloads = env
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: None)
    _import_one(client)
    for qid, question, scheme in ((Q1, QUESTION_TEXT, SCHEME_TEXT), (Q2, "Sketch a trapezium.", "B1 correct")):
        store.set_transcript(db, qid, "markdown", question)
        store.set_transcript(db, qid, "ms_markdown", scheme)
    model = FakeModel({
        "gadgct": [
            _suspect("gadgct", "gadget", True),
            _suspect("$x2$", "$x^{2}$"),
            _suspect("sidcs", "sides"),
        ],
        "sprockct": [_suspect("sprockct", "sprocket")],
    })
    monkeypatch.setattr(router, "text_model_name", lambda _db, _id: "fake-model")
    monkeypatch.setattr(TextClient, "chat_json", lambda _self, *a, **k: model.chat_json(*a, **k))
    return client, db, model


def _check(client: TestClient, question_id: str = "") -> dict:
    started = client.post(f"{API}/papers/{PAPER}/check", json={"profile_id": "m", "question_id": question_id})
    assert started.status_code == 200, started.text
    return _finish(client, started.json()["job"]["id"])


def _found(client: TestClient, words: str) -> list[int]:
    return [q["number"] for q in client.get(f"{API}/questions", params={"q": words}).json()["questions"]]


def test_unchecked_questions_are_as_before(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _downloads = env
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: None)
    _import_one(client)
    store.set_transcript(db, Q1, "markdown", QUESTION_TEXT)
    question = client.get(f"{API}/questions/{Q1}").json()
    assert (question["markdown"], question["text_check"], question["has_user_work"]) == (QUESTION_TEXT, {}, False)
    assert _found(client, "gadgct") == [1]
    listed = client.get(f"{API}/questions").json()["questions"]
    assert [q["open_doubts"] for q in listed] == [0, 0]
    assert client.get(f"{API}/questions", params={"doubtful": True}).json()["questions"] == []

    # A database from before the column existed gets it when opened; its data stays.
    with db.connect() as conn:
        conn.execute("ALTER TABLE question_groups DROP COLUMN text_check_json")
    reopened = HeronDB(db_path=db.db_path)
    again = store.get_question(reopened, Q1)
    assert (again["markdown"], again["checks"]) == (QUESTION_TEXT, {})


def test_decisions_change_text_and_search_but_not_the_transcript(checked) -> None:
    client, db, model = checked
    assert _check(client, Q1)["result"]["checked"] == 1
    assert len(model.asked) == 2  # the question and its mark scheme
    question = client.get(f"{API}/questions/{Q1}").json()
    state = question["text_check"]["markdown"]
    word, power, sides = state["doubts"]
    # The certain one stands in the text already, the others wait.
    assert question["markdown"] == QUESTION_TEXT.replace("gadgct", "gadget")
    assert [d["confident"] for d in state["doubts"]] == [True, False, False]
    assert question["markdown"][state["marks"][0]["from"]:state["marks"][0]["to"]] == "gadget"
    assert question["has_user_work"] is False
    listed = client.get(f"{API}/questions", params={"doubtful": True}).json()["questions"]
    assert [(q["number"], q["open_doubts"]) for q in listed] == [(1, 3)]  # two here, one in the scheme
    assert client.get(f"{API}/papers").json()["papers"][0]["doubtful_count"] == 1
    assert _found(client, "gadget") == [1] and _found(client, "sides") == []

    url = f"{API}/questions/{Q1}/doubts/markdown"

    def decide(doubt: dict, decision: str, custom: str = "") -> str:
        response = client.post(f"{url}/{doubt['id']}", json={"decision": decision, "custom": custom})
        assert response.status_code == 200, response.text
        return response.json()["markdown"]

    assert "sides" in decide(sides, "accept") and _found(client, "sides") == [1]
    assert "faces" in decide(sides, "custom", "faces") and _found(client, "faces") == [1]
    assert "gadgct" in decide(word, "keep") and _found(client, "gadget") == []
    assert "gadget" in decide(word, "")
    assert "sidcs" in decide(sides, "") and _found(client, "faces") == []
    response = client.post(f"{API}/questions/{Q1}/accept-confident/markdown").json()
    assert [d["decision"] for d in response["text_check"]["markdown"]["doubts"]] == ["accept", "", ""]
    assert response["has_user_work"] is True
    stored = store.get_question(db, Q1)
    assert (stored["ocr_markdown"], stored["ocr_ms_markdown"]) == (QUESTION_TEXT, SCHEME_TEXT)
    assert client.post(f"{url}/nothing", json={"decision": "keep"}).status_code == 404
    assert client.post(f"{url}/{power['id']}", json={"decision": "custom"}).status_code == 400


def _save(client: TestClient, qid: str, **changes: str) -> dict:
    question = client.get(f"{API}/questions/{qid}").json()
    body = {key: question[key] for key in ("stem", "markdown", "ms_markdown", "reviewed", "parts")}
    response = client.patch(f"{API}/questions/{qid}", json={**body, **changes})
    assert response.status_code == 200, response.text
    return response.json()


def test_editing_the_whole_text_keeps_the_doubts_it_still_has(checked) -> None:
    client, db, _model = checked
    _check(client, Q1)
    saved = _save(client, Q1, markdown="Now: the first gadget where $x2$ is positive, with six faces.")
    assert saved["dropped_doubts"] == 1  # "sidcs" is gone
    state = saved["text_check"]["markdown"]
    # The certain change is part of the text now; the open doubt moved with its words.
    assert [d["from"] for d in state["doubts"]] == ["$x2$"]
    assert saved["markdown"][state["marks"][0]["from"]:state["marks"][0]["to"]] == "$x2$"
    assert saved["ms_markdown"] == SCHEME_TEXT and len(saved["text_check"]["ms_markdown"]["doubts"]) == 1
    assert saved["has_user_work"] is True and _found(client, "faces") == [1]

    profile = {"id": "paid", "name": "Fake OCR", "provider_type": "vlm_api", "config": {}}
    db.get_ocr_profile = lambda _id: profile
    url = f"{API}/papers/{PAPER}/recognise"
    body = {"profile_id": "paid", "question_id": Q1}
    refused = client.post(url, json=body)
    assert refused.status_code == 409 and "丢掉" in refused.json()["detail"]
    assert store.get_question(db, Q1)["markdown"].startswith("Now")

    async def ocr(_profile, _src, _out, _offset, _report):
        return _anchored("fresh question", "fresh scheme", "more"), {}

    service_ocr = service.run_ocr_with_profile
    service.run_ocr_with_profile = ocr
    try:
        job = client.post(url, json={**body, "discard": True}).json()["job"]
        assert _finish(client, job["id"])["status"] == "done"
    finally:
        service.run_ocr_with_profile = service_ocr
    again = client.get(f"{API}/questions/{Q1}").json()
    assert (again["markdown"], again["text_check"], again["has_user_work"]) == ("fresh question", {}, False)


def test_program_does_not_take_the_model_on_trust() -> None:
    text = 'See ![a](fig-q01-1.png) and <td>109</td> where $x3$ and gadgct, l0 ms. $y2$ and $y2$'
    layer = "Find 10 9 and x 3 for the gadget"
    doubts, discarded = check.build_doubts(text, layer, [
        _suspect("not there", "x", True),
        _suspect("gadgct", "gadgct", True),
        _suspect("fig-q01-1.png", "fig-q01-2.png", True),
        _suspect("<td>109</td>", "<th>109</th>", True),
        _suspect("td>109", "td>110", True),
        _suspect("<td>109</td>", "<td>$10^{9}$</td>", True),  # the text layer has these digits
        _suspect("$x3$", "$x^{7}$", True),  # and not these
        _suspect("gadgct", "gadget", True),
        _suspect("$y2$", "$y^2$", True),  # in two places
    ])
    assert discarded == 5
    assert {d["from"]: d["confident"] for d in doubts} == {
        "<td>109</td>": True, "$x3$": False, "gadgct": True, "$y2$": False,
    }
    # One backslash in the JSON would have turned \f and \t into control characters.
    fixed, _ = check.build_doubts("a 1/2 b", "", [_suspect("1/2", "$\x0crac{1}{2}\times1$")])
    assert fixed[0]["to"] == "$\\frac{1}{2}\\times1$"
    # A lost minus sign is certain only when the text layer shows it.
    for layer, certain in (("y = x \u2212 3", True), ("y = x 3", False)):
        assert check.build_doubts("$x 3$", layer, [_suspect("$x 3$", "$x-3$", True)])[0][0]["confident"] is certain


def test_nothing_asks_a_model_unless_the_user_does(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _downloads = env
    profile = {"id": "paddle", "name": "PaddleOCR-VL", "provider_type": "paddle_vl", "config": {}}
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: profile)

    async def refuse(*_args, **_kwargs):
        raise AssertionError("a model was asked")

    monkeypatch.setattr(TextClient, "chat_json", refuse)
    monkeypatch.setattr(LLMClient, "chat_json", refuse)
    monkeypatch.setattr(LLMClient, "chat_text", refuse)

    async def ocr(_profile, _src, _out, _offset, _report):
        return "transcribed", {}

    monkeypatch.setattr(service, "run_ocr_with_profile", ocr)
    _import_one(client)  # downloads and, with a local engine, transcribes
    assert client.get(f"{API}/papers").json()["papers"][0]["check_calls"] == 4
    assert client.get(f"{API}/questions").status_code == 200
    assert client.get(f"{API}/questions/{Q1}").json()["text_check"] == {}


def test_checking_a_paper_keeps_what_is_done_and_resumes(checked) -> None:
    client, db, model = checked
    answers = dict(model.answers)

    async def slow():
        await asyncio.sleep(60)

    # Stopped while the second question is being checked: the first is kept.
    model.answers = {**answers, "Sketch": slow}
    job = client.post(f"{API}/papers/{PAPER}/check", json={"profile_id": "m"}).json()["job"]
    for _ in range(200):
        if len(model.asked) >= 3:
            break
        time.sleep(0.02)
    client.post(f"/api/jobs/{job['id']}/cancel")
    assert _finish(client, job["id"])["status"] == "cancelled"
    assert list(store.get_question(db, Q1)["checks"]) == ["markdown", "ms_markdown"]
    assert store.get_question(db, Q2)["checks"] == {}

    # A question that fails is named, and only it stays unchecked.
    paper = client.get(f"{API}/papers").json()["papers"][0]
    assert (paper["unchecked_count"], paper["check_calls"]) == (1, 2)
    model.answers, model.asked = {**answers, "Sketch": RuntimeError("model is busy")}, []
    result = _check(client)["result"]
    assert result["failed"] == ["2"] and "第 2 题" in result["note"] and len(model.asked) == 1

    model.answers, model.asked = {"Sketch": "not a list"}, []
    assert _check(client)["result"]["failed"] == ["2"]
    assert len(model.asked) == 2 and "rejected" in model.asked[1]  # asked once more

    model.answers, model.asked = answers, []
    assert _check(client)["result"] == {"paper_id": PAPER, "checked": 1, "failed": [], "note": ""}
    assert len(model.asked) == 2 and not any("widg" in user for user in model.asked)
    assert client.get(f"{API}/papers").json()["papers"][0]["check_calls"] == 0
    assert _check(client)["result"]["checked"] == 0


def test_a_word_is_not_found_inside_a_longer_number(checked) -> None:
    doubts, discarded = check.build_doubts("110 and 210 marks", "", [_suspect("10", "16")])
    assert (doubts, discarded) == ([], 1)
    client, db, model = checked
    model.answers = {"gadgct": [_suspect("10", "16")]}
    store.set_transcript(db, Q1, "markdown", "a gadgct of 10 marks")
    _check(client, Q1)
    saved = _save(client, Q1, markdown="a gadgct of 110 marks")
    assert saved["dropped_doubts"] == 1 and saved["text_check"]["markdown"]["doubts"] == []


@pytest.mark.parametrize(
    "old, new, layer, certain",
    [
        ("109", "$10^{9}$", "there are 10 9 atoms", True),
        ("109", "$10^{9}$", "there are 109 atoms", False),
        ("109", "$10^{9}$", "10 9 here and 109 there", False),  # which one is meant is not known
        ("$x2$", "$x^2$", "y = x\n2", True),
        ("$x2$", "$x²$", "y = x2", False),
        ("$x²$", "$x^{2}$", "", True),  # the same, written differently
        ("$x^2$", "$x_2$", "x 2", False),
        ("12", "$\\frac{1}{2}$", "1\n2", True),
        ("12", "$\\frac{1}{2}$", "12", False),
        ("$10g$", "$10^9$", "109", False),
    ],
)
def test_a_new_superscript_needs_the_text_layer_to_set_it_apart(old: str, new: str, layer: str, certain: bool) -> None:
    doubts, _ = check.build_doubts(f"see {old} here", layer, [_suspect(old, new, True)])
    assert doubts[0]["confident"] is certain


def test_checking_again_keeps_the_old_result_until_the_new_one_is_there(checked) -> None:
    client, db, model = checked
    _check(client, Q1)
    url = f"{API}/papers/{PAPER}/check"
    body = {"profile_id": "m", "question_id": Q1, "again": True}
    word = client.get(f"{API}/questions/{Q1}").json()["text_check"]["markdown"]["doubts"][2]
    client.post(f"{API}/questions/{Q1}/doubts/markdown/{word['id']}", json={"decision": "accept"})
    refused = client.post(url, json=body)
    assert refused.status_code == 409 and "决定" in refused.json()["detail"]
    assert client.post(url, json={"profile_id": "m", "again": True}).status_code == 400

    answers = model.answers
    model.answers = {"gadgct": RuntimeError("busy"), "sprockct": RuntimeError("busy")}
    job = client.post(url, json={**body, "discard": True}).json()["job"]
    assert _finish(client, job["id"])["result"]["failed"] == ["1"]
    assert "sides" in store.get_question(db, Q1)["markdown"]

    # Asked about the transcription, not about the text with the suggestions built in.
    model.answers, model.asked = {**answers, "gadgct": [_suspect("trapezium", "parallelogram")]}, []
    job = client.post(url, json={**body, "discard": True}).json()["job"]
    assert _finish(client, job["id"])["result"]["checked"] == 1
    assert QUESTION_TEXT in model.asked[0] and len(model.asked) == 2
    question = client.get(f"{API}/questions/{Q1}").json()
    assert question["markdown"] == QUESTION_TEXT and question["has_user_work"] is False
    assert [d["from"] for d in question["text_check"]["markdown"]["doubts"]] == ["trapezium"]


def test_ticked_doubts_are_decided_together_on_either_side(checked) -> None:
    client, db, _model = checked
    _check(client, Q1)
    url = f"{API}/questions/{Q1}/decide-doubts"

    both = client.post(f"{url}/markdown", json={"ids": ["c2", "c3"], "decision": "accept"}).json()
    assert "$x^{2}$" in both["markdown"] and "sides" in both["markdown"] and _found(client, "sides") == [1]
    scheme = client.post(f"{url}/ms_markdown", json={"ids": ["c1"], "decision": "accept"}).json()
    assert "sprocket" in scheme["ms_markdown"] and scheme["markdown"] == both["markdown"]
    listed = client.get(f"{API}/questions").json()["questions"]
    assert [q["open_doubts"] for q in listed] == [0, 0]

    back = client.post(f"{url}/markdown", json={"ids": ["c2", "c3"], "decision": ""}).json()
    assert "sidcs" in back["markdown"] and "$x2$" in back["markdown"] and _found(client, "sides") == []
    client.post(f"{url}/ms_markdown", json={"ids": ["c1"], "decision": ""})
    assert store.get_question(db, Q1)["ms_markdown"] == SCHEME_TEXT
    # One unknown id, and nothing is changed.
    assert client.post(f"{url}/markdown", json={"ids": ["c2", "c9"], "decision": "accept"}).status_code == 404
    assert client.post(f"{url}/markdown", json={"ids": ["c2"], "decision": "custom"}).status_code == 400
    assert store.get_question(db, Q1)["markdown"] == back["markdown"]


# --- OCR -------------------------------------------------------------------------------------------------------

def _ocr_pdf(pages: list[list[tuple]], width: float = 595, height: float = 842) -> bytes:
    """Like _pdf; a fourth item "b" sets the text in bold."""
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page(width=width, height=height)
        for x, y, text, *bold in lines:
            page.insert_text((x, y), text, fontsize=11, fontname="hebo" if bold else "helv")
    content = doc.tobytes()
    doc.close()
    return content


def _ocr_question_paper() -> bytes:
    return _ocr_pdf([
        [(60, 100, "The total mark for this paper is 9.")],
        [
            (250, 70, "SECTION A", "b"),
            (43, 100, "1", "b"), (61, 100, "How many made up widgets are there?"), (530, 130, "[1]"),
            (43, 170, "2*", "b"), (61, 170, "Describe the 3 sprockets."), (530, 200, "[2]"),
            (43, 230, "3"), (61, 230, "is a plain figure at the margin"),
        ],
        [
            (250, 70, "SECTION B", "b"), (61, 90, "Answer all the questions."),
            (43, 120, "3", "b"), (61, 120, "(a)"), (90, 120, "A gear turns."),
            (75, 140, "(i)"), (90, 140, "Find its speed."), (90, 160, "speed = " + "." * 125 + " [1]"),
            (75, 180, "(ii)"), (90, 180, "Find these:"),
            (90, 200, "1. its radius"), (530, 200, "[1]"), (90, 220, "2. its mass"), (530, 220, "[1]"),
            (61, 250, "*(b)"), (90, 250, "Explain why it stops."), (530, 270, "[3]"),
            (61, 300, "Additional answer space if required."),
        ],
        [(200, 70, "EXTRA ANSWER SPACE", "b"), (61, 100, "Write the number clearly.")],
    ])


def _ocr_mark_scheme() -> bytes:
    def page(*rows: tuple) -> list[tuple]:
        return [(60, 40, "H000/01"), (376, 40, "Mark Scheme"), (65, 70, "Question"), (258, 70, "Answer"),
                (600, 70, "Marks"), *rows]

    return _ocr_pdf([
        [(60, 100, "1. Annotations"), (60, 120, "2. Instructions for examiners")],
        page((67, 100, "1"), (140, 100, "accept twelve"), (67, 160, "2*"), (140, 160, "accept round ones")),
        page((140, 100, "or square ones"), (67, 200, "3 a"), (140, 200, "accept slow"), (67, 230, "(b)"),
             (140, 230, "friction")),
    ], width=842, height=595)


def test_ocr_paper_is_cut_at_bold_numbers(folder: Path) -> None:
    (folder / "qp.pdf").write_bytes(_ocr_question_paper())

    paper = ocr_split.split_question_paper(folder / "qp.pdf", folder)

    assert paper.stated_marks == 9
    assert [(q.number, q.marks) for q in paper.questions] == [(1, 1), (2, 2), (3, 6)]
    first, second, third = paper.questions
    assert [(p.label, p.marks) for p in third.parts] == [
        ("(a)(i)", 1), ("(a)(ii)", 1), ("(a)(ii)", 1), ("(b)", 3),
    ]
    assert "plain figure" in second.parts[0].text  # not a question of its own
    everything = " ".join(part.text for question in paper.questions for part in question.parts)
    for words in ("SECTION", "Answer all", "Additional", "EXTRA", "clearly", "...."):
        assert words not in everything
    assert all((folder / question.image).is_file() for question in paper.questions)


def test_ocr_mark_scheme_rows_go_to_their_question(folder: Path) -> None:
    (folder / "ms.pdf").write_bytes(_ocr_mark_scheme())

    scheme = ocr_split.split_mark_scheme(folder / "ms.pdf", folder, 3)

    assert {number: len(images) for number, images in scheme.images.items()} == {1: 1, 2: 2, 3: 1}
    assert "twelve" in scheme.texts[1] and "round" not in scheme.texts[1]
    assert "round" in scheme.texts[2] and "square" in scheme.texts[2]  # goes on over the page
    assert "slow" in scheme.texts[3] and "friction" in scheme.texts[3]


def test_ocr_mark_scheme_reads_a_number_broken_over_two_lines(folder: Path) -> None:
    rows = [(65, 70, "Question"), (258, 70, "Answer"), (600, 70, "Marks")]
    rows += [(67, 90 + 20 * n, str(n)) for n in range(1, 12)]
    rows += [(67, 400, "1"), (67, 412, "2"), (140, 400, "accept twelve")]
    (folder / "ms.pdf").write_bytes(_ocr_pdf([rows], width=842, height=595))

    scheme = ocr_split.split_mark_scheme(folder / "ms.pdf", folder, 12)

    assert "accept twelve" in scheme.texts[12]


def test_ocr_list_takes_the_a_level_papers_only() -> None:
    def link(name: str, text: str, unit: str) -> str:
        return f'<li><a href="/images/{name}.pdf">{text}</a> <span class="unit-code">{unit}</span></li>'

    html = (
        "<h3>2024 - June series</h3><ul>"
        + link("1-question-paper-one", "Question paper - Widgets", "H432/01")
        + link("2-mark-scheme-one", "Mark scheme - Widgets", "H432/01")
        + link("3-question-paper-as", "Question paper - AS widgets", "H032/01")
        + "</ul><h3>2023 - November series</h3><ul>"
        + link("4-correction", "Question paper - Post exam correction", "H432/02")
        + link("5-question-paper-two", "Question paper - Gears", "H432/02")
        + "</ul>"
    )

    papers = ocr.parse_page(html, *(ocr.SUBJECTS["ocr-h432"][index] for index in (0, 2)))

    assert [(p["series"], p["paper_code"]) for p in papers] == [("2024-06", "01"), ("2023-11", "02")]
    assert papers[0]["ms_url"].endswith("/images/2-mark-scheme-one.pdf")
    assert papers[1]["qp_url"].endswith("/images/5-question-paper-two.pdf") and papers[1]["ms_url"] == ""


@pytest.mark.parametrize("url, public", [
    ("https://www.ocr.org.uk/images/123-question-paper.pdf", True),
    ("http://www.ocr.org.uk/images/123-question-paper.pdf", False),
    ("https://www.ocr.org.uk.example.com/images/123-question-paper.pdf", False),
    ("https://www.ocr.org.uk/interchange/123-question-paper.pdf", False),
    ("https://www.ocr.org.uk/images/../secret/1-a.pdf", False),
])
def test_ocr_downloads_public_papers_only(url: str, public: bool) -> None:
    assert ocr.is_public_pdf(url) is public


def test_ocr_paper_is_downloaded_and_stored(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, _ = env
    base = "https://www.ocr.org.uk/images/"
    files = {base + "1-qp.pdf": _ocr_question_paper(), base + "2-ms.pdf": _ocr_mark_scheme()}
    monkeypatch.setattr(ocr.shared_client, "download_pdf", files.__getitem__)
    entry = {"series": "2024-06", "paper_code": "01", "paper_name": "Paper 1 Widgets",
             "qp_url": base + "1-qp.pdf", "ms_url": base + "2-ms.pdf"}
    monkeypatch.setattr(ocr.OcrImporter, "list_entries", lambda *_: [entry])
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: None)
    api = "/api/modules/past_papers"

    client.post(f"{api}/catalog/ocr-h556/refresh")
    body = {"collection": "ocr-h556", "papers": [{"series": "2024-06", "paper_code": "01"}]}
    job = _finish(client, client.post(f"{api}/papers", json=body).json()["job"]["id"])

    assert job["result"]["paper_ids"] == ["ocr-h556-2024-06-p01"], job
    [paper] = client.get(f"{api}/papers").json()["papers"]
    assert (paper["question_count"], paper["flagged_count"], paper["total_marks"]) == (3, 0, 9)
    assert paper["warnings"] == []
    [collection] = client.get(f"{api}/collections").json()["collections"]
    assert (collection["id"], collection["title"]) == ("ocr-h556", "OCR H556")


# --- the user's own PDFs --------------------------------------------------------------------------------------

def _own_paper(path: Path, cover: str) -> str:
    with pymupdf.open(stream=_ocr_question_paper()) as doc:
        for index, line in enumerate(cover.splitlines()):
            doc[0].insert_text((60, 300 + 20 * index), line, fontsize=11)
        doc.save(path)
    return str(path)


def test_own_pdfs_are_recognised_by_their_cover_and_cut(env, folder: Path, monkeypatch) -> None:
    client, db, _downloads = env
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: None)
    api = "/api/modules/past_papers"
    paper = _own_paper(folder / "my paper.pdf", "Thursday 8 October 2020\nH432/01 Made up chemistry")
    (folder / "my scheme.pdf").write_bytes(_ocr_mark_scheme())

    cover = client.post(f"{api}/paper-pdf/cover", json={"path": paper}).json()["cover"]
    assert cover == {"collection": "ocr-h432", "series": "2020-11", "paper_code": "01"}
    subject = next(s for s in client.get(f"{api}/paper-pdf/subjects").json()["subjects"] if s["id"] == "ocr-h432")
    assert cover["series"][5:] in subject["months"] and "01" in [p["code"] for p in subject["papers"]]

    body = {"paper_path": paper, "scheme_path": str(folder / "my scheme.pdf"), **cover}
    job = _finish(client, client.post(f"{api}/paper-pdf", json=body).json()["job"]["id"])
    assert job["status"] == "done" and job["result"]["paper_ids"] == ["ocr-h432-2020-11-p01"]
    [stored] = store.list_papers(db)
    assert (stored["source_type"], stored["question_count"], stored["warnings"]) == ("pdf", 3, [])
    assert client.get(f"{api}/questions/ocr-h432-2020-11-p01-q1").json()["pdfs"] == ["paper.pdf", "ms.pdf"]
    assert client.post(f"{api}/paper-pdf", json=body).status_code == 409


def test_a_pdf_without_questions_leaves_nothing_behind(env, folder: Path) -> None:
    client, db, _downloads = env
    api = "/api/modules/past_papers"
    (folder / "scan.pdf").write_bytes(_ocr_pdf([[(60, 100, "Nothing to cut.")]]))
    path = str(folder / "scan.pdf")
    assert client.post(f"{api}/paper-pdf/cover", json={"path": path}).json() == {"cover": None}
    body = {"paper_path": path, "collection": "ocr-h432", "series": "2020-11", "paper_code": "01"}
    job = _finish(client, client.post(f"{api}/paper-pdf", json=body).json()["job"]["id"])
    assert job["status"] == "failed" and "没有切出任何题目" in job["error"]
    assert store.list_papers(db) == []
    assert not list((db.get_data_root() / "workspaces" / "past_papers").rglob("*.pdf"))


def test_the_original_pdf_opens_in_the_users_program(env, folder: Path, monkeypatch) -> None:
    client, db, _downloads = env
    opened: list[Path] = []
    monkeypatch.setattr("backend.modules.past_papers.router.open_with_default_app", opened.append)
    paper_id = ingestion.ingest(db, QuestionSetPayload.model_validate({
        "collection": {"id": "made-up", "title": "Made up"}, "set": {"title": "One"},
        "questions": [{"label": "1", "markdown": "Invented."}],
    }), "file")
    url = f"/api/modules/past_papers/papers/{paper_id}/open"
    assert client.post(f"{url}/paper.pdf").status_code == 404
    pdf = service.paper_dir(db, store.get_paper(db, paper_id)) / "paper.pdf"
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"%PDF")
    assert client.post(f"{url}/paper.pdf").status_code == 200 and opened == [pdf]
    assert client.post(f"{url}/q01.png").status_code == 404


def test_cutting_again_keeps_the_work_on_questions_that_come_out_the_same(env, folder: Path, monkeypatch) -> None:
    client, db, _downloads = env
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: None)
    api, pid = "/api/modules/past_papers", "ocr-h432-2020-11-p01"
    paper = _own_paper(folder / "paper.pdf", "Thursday 8 October 2020\nH432/01")
    (folder / "ms.pdf").write_bytes(_ocr_mark_scheme())
    body = {"paper_path": paper, "scheme_path": str(folder / "ms.pdf"), "collection": "ocr-h432",
            "series": "2020-11", "paper_code": "01"}
    _finish(client, client.post(f"{api}/paper-pdf", json=body).json()["job"]["id"])
    for number in (1, 2):
        store.set_transcript(db, f"{pid}-q{number}", "markdown", f"Transcript {number}")
        question = client.get(f"{api}/questions/{pid}-q{number}").json()
        client.patch(f"{api}/questions/{pid}-q{number}", json={**question, "markdown": f"Proofread {number}", "reviewed": True})
    before = store.snapshot(db, pid)
    assert client.get(f"{api}/papers").json()["papers"][0]["can_cut_again"] is True

    # As if the splitter had been corrected: question 2 now looks different.
    page = service.paper_dir(db, store.get_paper(db, pid)) / store.get_question(db, f"{pid}-q2")["image"]
    page.write_bytes(page.read_bytes() + b"older")
    job = _finish(client, client.post(f"{api}/papers/{pid}/cut-again").json()["job"]["id"])
    assert job["status"] == "done", job["error"]
    same, changed = (store.get_question(db, f"{pid}-q{n}") for n in (1, 2))
    assert (same["markdown"], same["ocr_markdown"], same["reviewed"]) == ("Proofread 1", "Transcript 1", True)
    assert (changed["markdown"], changed["reviewed"]) == ("", False)
    assert store.get_paper(db, pid)["source_type"] == "pdf"

    undone = client.post(f"{api}/removed/{job['result']['replaced']}/restore", json={"replace": True})
    assert undone.status_code == 200
    after = store.snapshot(db, pid)
    assert after["groups"] == before["groups"] and after["parts"] == before["parts"]


def test_cutting_again_without_a_result_changes_nothing(env, folder: Path, monkeypatch) -> None:
    client, db, _downloads = env
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: None)
    api, pid = "/api/modules/past_papers", "9ma0-2023-06-p01"
    _import_one(client)
    before = store.snapshot(db, pid)
    pdf = service.paper_dir(db, store.get_paper(db, pid)) / "paper.pdf"
    pdf.write_bytes(_ocr_pdf([[(60, 100, "Nothing to cut.")]]))
    job = _finish(client, client.post(f"{api}/papers/{pid}/cut-again").json()["job"]["id"])
    assert job["status"] == "failed" and "没有改动" in job["error"]
    assert store.snapshot(db, pid) == before and client.get(f"{api}/removed").json()["removed"] == []

    # The same when storing fails after the old version was set aside.
    pdf.write_bytes(_question_paper())
    monkeypatch.setattr(store, "carry_over", lambda *_args: 1 / 0)
    job = _finish(client, client.post(f"{api}/papers/{pid}/cut-again").json()["job"]["id"])
    assert job["status"] == "failed"
    assert store.snapshot(db, pid) == before and pdf.is_file()
