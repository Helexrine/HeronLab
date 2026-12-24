"""Question bank: website list, splitting, storage and routes.

The PDFs here are made up in the test; no Pearson material is stored in the repo,
and no request leaves the machine.
"""
from __future__ import annotations

import json
import shutil
import time
from pathlib import Path

import httpx
import pymupdf
import pytest
from fastapi.testclient import TestClient

from backend.core import ocr_providers
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.past_papers import service, source, split, store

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
    monkeypatch.setattr(service.source.shared_client, "list_documents", lambda: [{"url": QP_URL}, {"url": MS_URL}])
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        yield client, db, downloads
    reset_db_singleton(None)


def test_split_finds_questions_parts_and_marks(folder: Path) -> None:
    (folder / "qp.pdf").write_bytes(_question_paper())
    (folder / "ms.pdf").write_bytes(_mark_scheme())

    paper = split.split_question_paper(folder / "qp.pdf", folder)

    assert paper.warnings == [] and paper.total_marks == 8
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
    assert split.mark_scheme_warnings(first, scheme) == []


def test_split_flags_marks_that_do_not_add_up(folder: Path) -> None:
    (folder / "qp.pdf").write_bytes(_question_paper(second_total=4))
    (folder / "ms.pdf").write_bytes(_mark_scheme())

    paper = split.split_question_paper(folder / "qp.pdf", folder)
    scheme = split.split_mark_scheme(folder / "ms.pdf", folder, 2)

    assert any("合计 9" in w for w in paper.warnings)
    assert any("题目总分是 4" in w for w in paper.questions[1].warnings)
    assert split.mark_scheme_warnings(paper.questions[1], scheme) == ["评分标准写 3 分，试卷写 4 分"]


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


def _finish(client: TestClient, job_id: str) -> dict:
    for _ in range(200):
        job = next(j for j in client.get("/api/jobs").json() if j["id"] == job_id)
        if job["status"] in ("done", "failed"):
            return job
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def test_download_search_and_proofread(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db, downloads = env
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: None)
    api = "/api/modules/past_papers"

    listed = client.post(f"{api}/catalog/refresh").json()["papers"]
    assert [(p["series"], p["paper_id"]) for p in listed] == [("2023-06", "")]
    body = {"series": "2023-06", "paper_code": "01"}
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
    client.post(f"{api}/catalog/refresh")
    body = {"series": "2023-06", "paper_code": "01"}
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
