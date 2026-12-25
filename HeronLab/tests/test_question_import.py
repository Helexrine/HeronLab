"""Question bank: the import format, its checks, and the MCP tools that hand in questions.

Every question here is invented.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.core import review
from backend.modules.past_papers import importers, ingestion, mcp_service, removal, store
from backend.modules.past_papers.payload import QuestionSetPayload

ROOT = Path(__file__).resolve().parents[1]
TMP_ROOT = ROOT / "tests" / ".test_tmp"
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"0" * 16).decode()


def _set(**changes) -> dict:
    """Two questions from an invented workbook, as an outside AI would send them."""
    payload = {
        "schema_version": 1,
        "collection": {"id": "made-up-workbook", "title": "Made-up Workbook", "kind": "exercise"},
        "set": {"title": "Chapter 12"},
        "questions": [
            {
                "label": "12.1", "markdown": "Name the salt in $\\ce{NaCl}$.\n\n![](flask.png)",
                "answer": {"markdown": "Sodium chloride"},
            },
            {
                "label": "12.2", "marks": 3, "markdown": "Balance the equation.",
                "parts": [{"label": "(a)", "marks": 1, "text": "left"}, {"label": "(b)", "marks": 2, "text": "right"}],
            },
        ],
        "assets": [{"name": "flask.png", "content_base64": PNG}],
    }
    payload.update(changes)
    return payload


@pytest.fixture
def folder(request: pytest.FixtureRequest):
    path = TMP_ROOT / request.node.name.split("[")[0]
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True)
    yield path
    shutil.rmtree(path, ignore_errors=True)


@pytest.fixture
def env(folder: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HERON_DATA_ROOT", str(folder / "data"))
    monkeypatch.setenv("HERON_POINTER_DIR", str(folder / "pointer"))
    db = HeronDB(db_path=folder / "data" / "heron.db")
    reset_db_singleton(db)
    with TestClient(create_app()) as client:
        yield client, db
    reset_db_singleton(None)


def _call(client: TestClient, tool: str, payload: dict) -> dict:
    message = {
        "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": {"payload": payload}}
    }
    return client.post("/api/mcp/questions", json=message).json()["result"]


def _files(db: HeronDB) -> list[str]:
    base = db.get_data_root() / "workspaces" / "past_papers"
    return sorted(str(p.relative_to(base)) for p in base.rglob("*") if p.is_file()) if base.exists() else []


def test_pushed_set_is_stored_and_shown(env) -> None:
    client, db = env
    checked = _call(client, "question_validate", _set())
    assert checked["isError"] is False
    assert checked["structuredContent"]["already_stored"] is False
    assert store.list_papers(db) == [] and _files(db) == []

    added = _call(client, "question_add_set", _set())["structuredContent"]
    assert (added["questions"], added["answers"], added["warnings"]) == (2, 1, [])

    [paper] = client.get("/api/modules/past_papers/papers").json()["papers"]
    assert paper["title"] == "Chapter 12" and paper["collection_title"] == "Made-up Workbook"
    assert paper["source_type"] == "mcp" and paper["unrecognised_count"] == 0
    first, second = client.get("/api/modules/past_papers/questions").json()["questions"]
    assert (first["label"], first["marks"], second["label"], second["marks"]) == ("12.1", 0, "12.2", 3)
    detail = client.get(f"/api/modules/past_papers/questions/{first['id']}").json()
    assert detail["ms_markdown"] == "Sodium chloride" and detail["kind"] == "exercise"
    assert "![](fig-flask.png)" in detail["markdown"]
    image = client.get(f"/api/modules/past_papers/papers/{paper['id']}/files/fig-flask.png")
    assert image.status_code == 200
    found = client.get("/api/modules/past_papers/questions", params={"q": "chloride"}).json()["questions"]
    assert [q["id"] for q in found] == [first["id"]]


def test_a_stored_set_is_never_overwritten(env) -> None:
    client, db = env
    _call(client, "question_add_set", _set())
    before = store.get_question(db, store.question_ids(db, store.list_papers(db)[0]["id"])[0])

    changed = _set()
    changed["questions"][0]["markdown"] = "Something else ![](flask.png)"
    result = _call(client, "question_add_set", changed)

    assert result["isError"] is True and result["structuredContent"]["error"] == "ALREADY_STORED"
    assert store.get_question(db, before["id"]) == before


def _bad(change) -> dict:
    payload = _set()
    change(payload)
    return payload


@pytest.mark.parametrize(
    ("change", "path"),
    [
        (lambda p: p["questions"].clear(), "questions"),
        (lambda p: p["set"].clear(), "set.title"),
        (lambda p: p["questions"][1].update(markdown=""), "questions.1"),
        (lambda p: p["questions"][1].update(answer={}), "questions.1.answer"),
        (lambda p: p["questions"][1].update(difficulty="hard"), "questions.1.difficulty"),
        (lambda p: p["collection"].update(id="../up"), "collection.id"),
        (lambda p: p["assets"][0].update(name="../up.png"), "assets.0.name"),
        (lambda p: p["assets"][0].update(content_base64=base64.b64encode(b"<svg>").decode()), "assets.0.content_base64"),
        (lambda p: p["assets"].append({"name": "FLASK.png", "content_base64": PNG}), "assets.1.name"),
        (lambda p: p["questions"][1].update(markdown="![](https://example.com/a.png)"), "questions.1.markdown"),
        (lambda p: p["questions"][1].update(markdown="<img src='other.png'>"), "questions.1.markdown"),
        (lambda p: p["questions"][1].update(image="other.png"), "questions.1.image"),
    ],
)
def test_what_cannot_be_stored_is_named_and_leaves_nothing(env, change, path: str) -> None:
    client, db = env
    for tool in ("question_validate", "question_add_set"):
        result = _call(client, tool, _bad(change))
        assert result["isError"] is True
        assert path in [issue["path"] for issue in result["structuredContent"]["details"]["issues"]]
    assert store.list_papers(db) == [] and _files(db) == []


def test_a_failure_while_storing_leaves_nothing(env, monkeypatch: pytest.MonkeyPatch) -> None:
    _, db = env

    def broken(*_args) -> None:
        raise sqlite3.OperationalError("disk is full")

    monkeypatch.setattr(store, "_index", broken)
    with pytest.raises(sqlite3.OperationalError):
        ingestion.ingest_pushed(db, _set(), "mcp")
    monkeypatch.undo()

    assert store.list_papers(db) == [] and _files(db) == []
    with db.connect() as conn:
        for table in ("question_collections", "question_groups", "question_parts"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0


def test_self_check_names_what_does_not_add_up() -> None:
    def question(label: str, marks: int, answered: int | None = None) -> dict:
        answer = {"markdown": "x", "marks": answered} if answered else None
        return {"label": label, "marks": marks, "markdown": "x", "answer": answer}

    payload = QuestionSetPayload.model_validate({
        "collection": {"id": "made-up", "title": "Made up", "kind": "past_paper"},
        "set": {"series": "2023-06", "paper_code": "01", "expected_questions": 4, "expected_marks": 10},
        "questions": [question("1", 2, 2), question("3", 3, 4), question("3", 4)],
    })
    ingestion.self_check(payload)

    assert payload.set.warnings == ["封面写着 4 题，实际切出 3 题", "整卷应为 10 分，各题合计 9 分"]
    first, second, third = (q.warnings for q in payload.questions)
    assert first == []
    assert second == ["题号不连续：这里应该是第 2 题", "评分标准写 4 分，试卷写 3 分"]
    assert third == ["题号重复：3", "没有找到这一题的评分标准"]
    assert ingestion.numbers(payload.questions) == [1, 2, 3]


def test_tools_only_add_and_their_schema_is_complete(env) -> None:
    client, _ = env
    tools = client.get("/api/mcp/questions/tools").json()["tools"]
    assert [tool["name"] for tool in tools] == ["question_validate", "question_add_set"]
    schema = tools[0]["inputSchema"]

    def references(node):
        if isinstance(node, dict):
            yield from ([node["$ref"]] if isinstance(node.get("$ref"), str) else [])
            node = list(node.values())
        if isinstance(node, list):
            for child in node:
                yield from references(child)

    found = set(references(schema))
    assert found
    for ref in found:
        target = schema
        for key in ref.removeprefix("#/").split("/"):
            target = target[key]
        assert target["type"] == "object"


def test_stdio_script_stores_a_set(folder: Path) -> None:
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
         "params": {"name": "question_add_set", "arguments": {"payload": _set()}}},
    ]
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "heron_questions_mcp_stdio.py")],
        input="\n".join(map(json.dumps, messages)) + "\n", capture_output=True, encoding="utf-8", timeout=60,
        env={**os.environ, "HERON_DATA_ROOT": str(folder / "data"), "HERON_POINTER_DIR": str(folder / "pointer")},
    )
    hello, added = map(json.loads, done.stdout.splitlines())
    assert hello["result"]["serverInfo"]["name"] == mcp_service.SERVER.name
    assert added["result"]["structuredContent"]["questions"] == 2
    [paper] = store.list_papers(HeronDB(db_path=folder / "data" / "heron.db"))
    assert paper["title"] == "Chapter 12"


def test_a_database_from_before_collections_is_upgraded(folder: Path) -> None:
    path = folder / "heron.db"
    db = HeronDB(db_path=path)
    ingestion.ingest(db, QuestionSetPayload.model_validate({
        "collection": importers.collections()[0].model_dump(), "set": {"series": "2023-06", "paper_code": "01"},
        "questions": [{"label": "1", "marks": 2, "markdown": "Invented."}],
    }), "edexcel")
    with sqlite3.connect(path) as conn:
        conn.execute("DROP TABLE question_collections")
        for table, column in (("question_papers", "title"), ("question_papers", "source_type"), ("question_groups", "label")):
            conn.execute(f"ALTER TABLE {table} DROP COLUMN {column}")

    db = HeronDB(db_path=path)
    for _ in range(2):  # doing it again changes nothing
        store.ensure_collections(db, importers.collections())
    [paper] = store.list_papers(db)
    assert paper["id"] == "9ma0-2023-06-p01" and paper["collection_title"] == "Edexcel 9MA0"
    assert store.get_question(db, "9ma0-2023-06-p01-q1")["label"] == "1"


# ---- switching sources off, and the module's settings ----
def _switch(client: TestClient, source: str, enabled: bool):
    return client.put(f"/api/import-sources/past_papers/{source}", json={"enabled": enabled})


def test_a_source_switched_off_takes_nothing_new_and_keeps_what_it_brought(env) -> None:
    client, db = env
    _call(client, "question_add_set", _set())
    sources = {s["id"]: s for s in client.get("/api/import-sources/past_papers").json()["sources"]}
    assert set(sources) == {"9ma0", "ocr-h432", "ocr-h556", "pdf", "file", "manual", "mcp"}
    assert sources["mcp"]["count"] == 1 and sources["mcp"]["last_used"] and sources["9ma0"]["count"] == 0

    assert _switch(client, "mcp", False).status_code == 200
    refused = _call(client, "question_add_set", _set(set={"title": "Chapter 13"}))
    assert refused["isError"] is True and "SOURCE_DISABLED" in refused["content"][0]["text"]
    assert [paper["title"] for paper in store.list_papers(db)] == ["Chapter 12"]
    _switch(client, "mcp", True)
    assert _call(client, "question_add_set", _set(set={"title": "Chapter 13"}))["isError"] is False


def test_a_website_switched_off_is_not_asked(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, _ = env
    monkeypatch.setattr(importers.find("9ma0"), "list_entries", lambda _id: pytest.fail("asked the website"))
    _switch(client, "9ma0", False)
    api = "/api/modules/past_papers"
    assert client.post(f"{api}/catalog/9ma0/refresh").status_code == 409
    paper = {"series": "2023-06", "paper_code": "01"}
    refused = client.post(f"{api}/papers", json={"collection": "9ma0", "papers": [paper]})
    assert refused.status_code == 409 and "已停用" in refused.json()["detail"]
    assert _switch(client, "nope", False).status_code == 404
    assert client.get("/api/import-sources/textbook").status_code == 404


def test_the_question_bank_can_use_an_engine_of_its_own(env, monkeypatch: pytest.MonkeyPatch) -> None:
    client, db = env
    engines = {name: {"id": name, "name": name, "provider_type": "vlm_api", "config": {}} for name in ("app", "own")}
    monkeypatch.setattr(db, "get_default_ocr_profile", lambda: engines["app"])
    monkeypatch.setattr(db, "get_ocr_profile", engines.get)
    api = "/api/modules/past_papers"

    def used() -> str:
        return client.get(f"{api}/papers").json()["default_engine"]

    assert used() == "app"
    client.put(f"{api}/settings", json={"check_model": "m1"})
    assert client.put(f"{api}/settings", json={"ocr_profile": "own"}).json() == {
        "ocr_profile": "own", "check_model": "m1"}
    assert used() == "own"
    del engines["own"]  # removed in the settings of the app
    assert used() == "app"


def test_warnings_about_a_set_can_be_dismissed(env) -> None:
    client, db = env
    _call(client, "question_add_set", _set(set={"title": "Chapter 12", "expected_questions": 5}))
    [paper] = store.list_papers(db)
    assert paper["warnings"]
    url = "/api/modules/past_papers/papers/{}/dismiss-warnings"
    assert client.post(url.format(paper["id"])).status_code == 200
    assert store.list_papers(db)[0]["warnings"] == []
    assert client.post(url.format("nope")).status_code == 404


# ---- the user's own files, and AI tools ----
def test_a_question_file_is_stored_or_refused_with_its_problems(env) -> None:
    client, db = env
    url = "/api/modules/past_papers/question-file"
    path = db.get_data_root() / "mine.json"
    path.write_text(json.dumps(_set()), encoding="utf-8-sig")
    assert client.post(url, json={"path": str(path)}).json()["questions"] == 2
    assert store.list_papers(db)[0]["source_type"] == "file"
    assert client.post(url, json={"path": str(path)}).status_code == 409

    broken = client.post(url, json={"text": json.dumps(_set(set={}))})
    assert broken.status_code == 422 and "set.title" in broken.json()["detail"]["message"]
    assert client.post(url, json={"text": "{"}).status_code == 422
    assert client.post(url, json={"path": str(path.with_suffix(".txt"))}).status_code == 400
    assert "QuestionSet" in client.get(f"{url}/format").json()["text"]

    _switch(client, "file", False)
    assert client.post(url, json={"text": json.dumps(_set(set={"title": "Chapter 13"}))}).status_code == 409


def test_ai_tools_start_the_backend_with_the_module_they_push_to(env) -> None:
    client, db = env
    [(name, entry)] = client.get("/api/mcp-config/past_papers").json()["mcpServers"].items()
    assert name == "heron-questions" and entry["env"] == {"HERON_POINTER_DIR": os.environ["HERON_POINTER_DIR"]}
    assert client.get("/api/mcp-config/textbook").status_code == 404

    # The data has never been moved: there is no pointer yet, and the data stands beside where it would be.
    home = db.get_data_root().parent / "pointer"
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
               "params": {"name": "question_add_set", "arguments": {"payload": _set()}}}
    env_vars = {k: v for k, v in os.environ.items() if k != "HERON_DATA_ROOT"} | entry["env"]
    done = subprocess.run(
        [entry["command"], *entry["args"]], input=json.dumps(message) + "\n", capture_output=True,
        encoding="utf-8", timeout=60, env=env_vars, cwd=home.parent,
    )
    assert json.loads(done.stdout)["result"]["structuredContent"]["questions"] == 2, done.stderr
    assert len(store.list_papers(HeronDB(db_path=home / "heron_data" / "heron.db"))) == 1


# ---- deleting and restoring; typing questions in ----
API = "/api/modules/past_papers"


def _state(db: HeronDB, pid: str) -> dict:
    """Every row of a set, without what changes by itself."""
    rows = store.snapshot(db, pid)
    rows["paper"].pop("updated_at")
    for entry in rows["review"]["log"]:
        entry.pop("id")
    return rows


def _worked_on(client: TestClient, db: HeronDB) -> tuple[str, dict]:
    """A set with a question proofread, one in review, and one linked."""
    pid = _call(client, "question_add_set", _set())["structuredContent"]["set_id"]
    first = client.get(f"{API}/questions/{pid}-q1").json()
    client.patch(f"{API}/questions/{pid}-q1", json={**first, "markdown": "Proofread ![](fig-flask.png)", "reviewed": True})
    review.add(db, "past_papers", [f"{pid}-q2"])
    review.rate(db, "past_papers", f"{pid}-q2", 3, review.ReviewOptions())
    now = "2026-01-01T00:00:00+00:00"
    with db.connect() as conn:
        conn.execute(
            """INSERT INTO knowledge_mappings (id, source_type, source_workspace_id, source_id, target_type, target_id,
               match_level, created_at, updated_at) VALUES ('m', 'question_part', ?, ?, 'syllabus', 's1', 'exact', ?, ?)""",
            (pid, f"{pid}-q1-1", now, now),
        )
    return pid, _state(db, pid)


def test_a_deleted_set_comes_back_with_its_work_and_review_progress(env) -> None:
    client, db = env
    pid, before = _worked_on(client, db)
    files = _files(db)
    assert client.get(f"{API}/papers/{pid}/work").json() == {
        "questions": 2, "worked_on": ["12.1"], "in_review": 1, "links": 1}

    removed = client.delete(f"{API}/papers/{pid}").json()["removed"]
    assert store.list_papers(db) == [] and store.list_collections(db) == []
    assert client.get(f"{API}/questions", params={"q": "proofread"}).json()["questions"] == []
    assert review.statuses(db, "past_papers", [f"{pid}-q2"]) == {}
    [listed] = client.get(f"{API}/removed").json()["removed"]
    assert (listed["id"], listed["title"], listed["question_count"]) == (removed, "Chapter 12", 2)

    assert client.post(f"{API}/removed/{removed}/restore", json={}).json() == {"paper_id": pid}
    assert _state(db, pid) == before and _files(db) == files
    assert len(client.get(f"{API}/questions", params={"q": "proofread"}).json()["questions"]) == 1
    assert client.post(f"{API}/removed/{removed}/restore", json={}).status_code == 409


def test_a_deleted_question_comes_back(env) -> None:
    client, db = env
    pid, before = _worked_on(client, db)
    removed = client.delete(f"{API}/questions/{pid}-q2").json()["removed"]
    assert len(store.question_ids(db, pid)) == 1 and store.get_paper(db, pid)["total_marks"] == 0
    assert client.post(f"{API}/removed/{removed}/restore", json={}).status_code == 200
    assert _state(db, pid) == before


def test_a_set_that_was_imported_again_is_not_overwritten_by_restoring(env) -> None:
    client, db = env
    pid, _ = _worked_on(client, db)
    removed = client.delete(f"{API}/papers/{pid}").json()["removed"]
    _call(client, "question_add_set", _set())
    now = _state(db, pid)
    assert client.post(f"{API}/removed/{removed}/restore", json={}).status_code == 409
    assert _state(db, pid) == now and len(client.get(f"{API}/removed").json()["removed"]) == 1


def test_what_was_deleted_long_ago_is_forgotten(env) -> None:
    client, db = env
    pid, _ = _worked_on(client, db)
    trash = removal._root(db)
    removed = client.delete(f"{API}/papers/{pid}").json()["removed"]
    removal.purge(db)
    assert (trash / removed).is_dir()
    (trash / removed).rename(trash / "20200101000000-abcdef")
    removal.purge(db)
    assert list(trash.iterdir()) == []


def test_questions_are_typed_in_one_after_the_other(env) -> None:
    client, db = env
    first = {"collection": "My problems", "set": "Week 1", "label": "1", "marks": 2, "markdown": "Why? ![](a.png)",
             "answer": "Because.", "assets": [{"name": "a.png", "content_base64": PNG}]}
    added = client.post(f"{API}/manual", json=first).json()
    second = {"collection": "My problems", "set": "Week 1", "label": "2b", "marks": 3, "markdown": "How? ![](b.png)",
              "assets": [{"name": "b.png", "content_base64": PNG}]}
    other = client.post(f"{API}/manual", json=second).json()
    assert other["paper_id"] == added["paper_id"]
    [paper] = store.list_papers(db)
    assert (paper["source_type"], paper["question_count"], paper["total_marks"]) == ("manual", 2, 5)
    shown = client.get(f"{API}/questions/{other['question_id']}").json()
    assert shown["label"] == "2b" and "![](fig-b.png)" in shown["markdown"] and shown["ms_markdown"] == ""

    assert client.post(f"{API}/manual", json=second).status_code == 409  # that number is taken
    missing = {**first, "label": "3", "assets": []}
    assert client.post(f"{API}/manual", json=missing).status_code == 422
    assert paper["question_count"] == len(store.question_ids(db, paper["id"]))
    _switch(client, "manual", False)
    assert client.post(f"{API}/manual", json={**second, "label": "9"}).status_code == 409
