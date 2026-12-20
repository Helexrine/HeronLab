"""Tests: OCR profile pool, shared Syllabus Library (binding / legacy migration / cross-book coverage),
OCR adapters (local CLI + custom HTTP), MinerU manager, and job progress fields."""
from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import httpx
import pytest

from backend.core import archive as archive_mod
from backend.core import mapping_store
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.jobs import JobRecord
from backend.core.mineru_manager import MineruProcessManager
from backend.core.ocr_providers import run_custom_http_ocr, run_local_cli_ocr, run_ocr_with_profile
from backend.main import create_app
from backend.modules.syllabus import library as syllabus_library_mod
from backend.modules.syllabus.library import (
    bind_workspace,
    compute_cross_book_coverage,
    delete_library_syllabus,
    find_syllabus_dir,
    load_library_syllabus,
    migrate_legacy_workspace,
    save_library_syllabus,
    syllabus_dir,
)

TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp"

POINTS = [
    {"code": "1", "title": "Algebra", "description": ""},
    {"code": "1.1", "parent_code": "1", "title": "Proof", "description": "Proof by contradiction"},
    {"code": "2.1", "title": "Sequences", "description": ""},
    {"code": "3.1", "title": "Vectors", "description": ""},
]


def _fresh_db(name: str) -> HeronDB:
    tmp = TMP_ROOT / name
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "heron_data"))
    reset_db_singleton(db)
    return db


def _make_ws(db: HeronDB, slug: str, title: str = "") -> dict:
    ws_dir = db.get_data_root() / "workspaces" / "textbook" / slug
    for sub in ("raw", "ocr", "parsed", "output"):
        os.makedirs(ws_dir / sub, exist_ok=True)
    return db.create_workspace("textbook", slug, title or slug, "AL-Mathematics", ws_dir, ws_dir / "output")


@pytest.fixture(autouse=True)
def _reset_singleton():
    yield
    reset_db_singleton(None)


def test_ocr_profile_pool_crud_and_defaults() -> None:
    db = _fresh_db("ocr_pool")
    profiles = db.list_ocr_profiles()
    assert len(profiles) == 1
    seeded = profiles[0]
    assert seeded["provider_type"] == "mineru_local" and seeded["is_default"] is True
    assert seeded["config"]["port"] == 8765

    created = db.create_ocr_profile(
        {
            "name": "My HTTP OCR",
            "provider_type": "custom_http",
            "config": {"endpoint_url": "http://x/ocr", "api_key": "sk-secret-123456789"},
            "is_default": True,
        }
    )
    assert db.get_default_ocr_profile()["id"] == created["id"]
    assert db.get_ocr_profile(seeded["id"])["is_default"] is False

    # Blank api_key on update keeps the stored secret
    upd = db.update_ocr_profile(created["id"], {"config": {"endpoint_url": "http://y/ocr", "api_key": ""}})
    assert upd["config"]["endpoint_url"] == "http://y/ocr"
    assert upd["config"]["api_key"] == "sk-secret-123456789"
    masked = [p for p in db.list_ocr_profiles(mask_keys=True) if p["id"] == created["id"]][0]
    assert masked["config"]["api_key"] == "" and masked["api_key_masked"].startswith("sk-s")

    # Deleting the default promotes another one
    assert db.delete_ocr_profile(created["id"]) is True
    assert db.get_default_ocr_profile()["id"] == seeded["id"]


def test_legacy_mineru_settings_seed_default_profile() -> None:
    tmp = TMP_ROOT / "ocr_legacy_seed"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    # Pre-create legacy tool settings, then open DB afresh to trigger the seeding migration.
    first = HeronDB(db_path=tmp / "heron.db")
    with first.connect() as conn:
        conn.execute("DELETE FROM ocr_profiles")
    first.save_tool_settings("textbook", {"mineru_exe": "E:/m/mineru-kit.exe", "mineru_port": 9001, "mineru_tier": "basic"})
    second = HeronDB(db_path=tmp / "heron.db")
    cfg = second.get_default_ocr_profile()["config"]
    assert cfg["exe"] == "E:/m/mineru-kit.exe" and cfg["port"] == 9001 and cfg["tier"] == "basic"


def test_shared_syllabus_binding_and_cross_book_coverage() -> None:
    db = _fresh_db("syllabus_lib")
    syl = db.create_syllabus("Edexcel 9MA0", "AL-Mathematics")
    save_library_syllabus(syl["id"], syl["title"], "AL-Mathematics", POINTS, "x.pdf", "done", db)
    assert db.get_syllabus(syl["id"])["point_count"] == 4

    ws1, ws2 = _make_ws(db, "pure-1"), _make_ws(db, "stats-1")
    bind_workspace(ws1, syl["id"], db)
    bind_workspace(ws2, syl["id"], db)

    local = json.loads((Path(ws1["workspace_path"]) / "parsed" / "syllabus.json").read_text(encoding="utf-8"))
    assert local["syllabus_id"] == syl["id"]
    assert local["points"][0]["id"] == f"sp-{ws1['id']}-1"  # workspace-scoped IDs stay compatible with mapper
    assert {w["id"] for w in db.list_workspaces_by_syllabus(syl["id"])} == {ws1["id"], ws2["id"]}

    # Book 1: coarse for 1.1 (ch 1) + refined KP for 2.1 (ch 2); Book 2: coarse for 1.1 (ch 4)
    mapping_store.upsert_mappings(
        db,
        [
            {
                "source_type": "textbook_toc",
                "source_workspace_id": ws1["id"],
                "source_id": f"tbtoc-{ws1['id']}-1",
                "source_version": "",
                "source_chapter_no": "1",
                "target_type": "syllabus_point",
                "target_scope_id": syl["id"],
                "target_id": "1.1",
                "match_level": "coarse",
                "role": "primary",
                "status": "suggested",
                "evidence": {"workspace_title": ws1["title"], "chapter_no": "1"},
            },
            {
                "source_type": "textbook_kp",
                "source_workspace_id": ws1["id"],
                "source_id": f"tbkp-{ws1['id']}-2-k1",
                "source_version": "v1",
                "source_chapter_no": "2",
                "target_type": "syllabus_point",
                "target_scope_id": syl["id"],
                "target_id": "2.1",
                "match_level": "refined",
                "role": "primary",
                "status": "confirmed",
                "evidence": {"workspace_title": ws1["title"], "chapter_no": "2", "kp_id": "k1"},
            },
            {
                "source_type": "textbook_toc",
                "source_workspace_id": ws2["id"],
                "source_id": f"tbtoc-{ws2['id']}-4",
                "source_version": "",
                "source_chapter_no": "4",
                "target_type": "syllabus_point",
                "target_scope_id": syl["id"],
                "target_id": "1.1",
                "match_level": "coarse",
                "role": "primary",
                "status": "suggested",
                "evidence": {"workspace_title": ws2["title"], "chapter_no": "4"},
            },
        ],
    )

    cov = compute_cross_book_coverage(syl["id"], db)
    by_code = {p["code"]: p for p in cov["points"]}
    assert cov["total"] == 4 and cov["covered"] == 2 and cov["refined"] == 1 and cov["uncovered"] == 2
    assert by_code["2.1"]["status"] == "refined" and by_code["2.1"]["covered_by"][0]["kp_count"] == 1
    assert by_code["1.1"]["status"] == "coarse" and len(by_code["1.1"]["covered_by"]) == 2
    assert by_code["3.1"]["status"] == "uncovered"

    # Editing the library re-syncs every bound book
    save_library_syllabus(syl["id"], "", "AL-Mathematics", POINTS + [{"code": "4.1", "title": "Calculus"}], None, "done", db)
    for ws in (ws1, ws2):
        pts = json.loads((Path(ws["workspace_path"]) / "parsed" / "syllabus.json").read_text(encoding="utf-8"))["points"]
        assert len(pts) == 5

    # Deleting the syllabus archives its folder, cleans knowledge_mappings, unbinds the books, and keeps them intact
    deleted = delete_library_syllabus(syl["id"], db)
    assert deleted["deleted"] is True
    archived = Path(deleted["archived_to"])
    assert archived.is_dir()
    assert archived.parent == db.get_data_root() / "workspaces" / "syllabus" / "ARCHIVED"
    assert not (db.get_data_root() / "workspaces" / "syllabus" / "Edexcel 9MA0").exists()
    assert db.get_syllabus(syl["id"]) is None
    assert mapping_store.list_by_target(db, target_type="syllabus_point", target_scope_id=syl["id"]) == []
    assert not (Path(ws1["workspace_path"]) / "parsed" / "syllabus.json").exists()
    assert (db.get_workspace(ws1["id"])["meta"].get("syllabus_id") or "") == ""


def test_legacy_workspace_syllabus_is_migrated_into_library() -> None:
    db = _fresh_db("syllabus_legacy")
    ws = _make_ws(db, "legacy-book")
    (Path(ws["workspace_path"]) / "parsed" / "syllabus.json").write_text(
        json.dumps({"syllabus_id": "syl-old", "syllabus_title": "Old Syl", "points": POINTS}), encoding="utf-8"
    )
    assert migrate_legacy_workspace(ws, db) is True
    ws_after = db.get_workspace(ws["id"])
    sid = ws_after["meta"]["syllabus_id"]
    assert db.get_syllabus(sid)["title"] == "Old Syl"
    assert len(load_library_syllabus(sid, db)["points"]) == 4
    assert migrate_legacy_workspace(ws_after, db) is False  # idempotent


def test_local_cli_ocr_adapter(tmp_path: Path) -> None:
    script = tmp_path / "fake ocr.py"  # space in path exercises quoting
    script.write_text(
        "import sys, pathlib\n"
        "src, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])\n"
        "out.mkdir(parents=True, exist_ok=True)\n"
        "(out / 'result.md').write_text('# Title\\n\\nHello ' + src.name, encoding='utf-8')\n",
        encoding="utf-8",
    )
    src = tmp_path / "book.pdf"
    src.write_bytes(b"%PDF-1.4")
    profile = {
        "provider_type": "local_cli",
        "config": {"command": f'"{sys.executable}" {{input_script}} {{input}} {{output_dir}}'.replace(
            "{input_script}", f'"{script}"'
        )},
    }
    events: list[tuple] = []
    md, meta = asyncio.run(
        run_ocr_with_profile(profile, src, tmp_path / "out", 0, lambda m, p=None, s=None: events.append((m, p, s)))
    )
    assert "Hello book.pdf" in md and '<a id="p0001"></a>' in md
    assert any(e[2] == "recognizing" for e in events)

    bad = {"provider_type": "local_cli", "config": {"command": f'"{sys.executable}" -c "import sys; sys.exit(3)"'}}
    with pytest.raises(RuntimeError, match="code 3"):
        asyncio.run(run_local_cli_ocr(src, tmp_path / "out2", bad["config"]))


def test_custom_http_ocr_adapter(tmp_path: Path) -> None:
    received: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", 0))
            received["body_len"] = len(self.rfile.read(length))
            received["auth"] = self.headers.get("Authorization")
            payload = json.dumps({"pages": [{"markdown": "Page one"}, {"markdown": "Page two"}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_a) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        src = tmp_path / "s.pdf"
        src.write_bytes(b"%PDF-1.4 data")
        cfg = {
            "endpoint_url": f"http://127.0.0.1:{server.server_port}/ocr",
            "api_key": "k-123",
            "request_format": "multipart_pdf",
        }
        md, meta = asyncio.run(run_custom_http_ocr(src, tmp_path / "o", cfg, page_offset=0))
        assert meta["page_count"] == 2 and "Page two" in md and '<a id="p0002"></a>' in md
        assert received["auth"] == "Bearer k-123" and received["body_len"] > 10
    finally:
        server.shutdown()


def test_mineru_manager_reuses_online_service_and_reports_missing_exe() -> None:
    class Health(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            payload = b'{"status":"ok"}'
            self.send_response(200)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_a) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    mgr = MineruProcessManager()
    try:
        msgs: list[str] = []
        mgr.ensure_running("does-not-matter.exe", "127.0.0.1", server.server_port, on_progress=lambda m, _f: msgs.append(m))
        assert msgs and "online" in msgs[-1].lower()
        assert mgr.status("127.0.0.1", server.server_port)["online"] is True
    finally:
        server.shutdown()

    with pytest.raises(FileNotFoundError):
        mgr.ensure_running("Z:/nope/mineru-kit.exe", "127.0.0.1", 59997, timeout_s=3)


def test_job_record_exposes_stage_and_timestamps() -> None:
    rec = JobRecord(id="j1", kind="k", workspace_id="w", title="t")
    d = rec.to_dict()
    assert {"stage", "started_at", "finished_at", "progress"} <= set(d)


def test_http_api_ocr_pool_and_syllabus_library() -> None:
    db = _fresh_db("api_lib")

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r = await c.get("/api/global/ocr-profiles")
            assert r.status_code == 200 and r.json()[0]["provider_type"] == "mineru_local"

            r = await c.post(
                "/api/global/ocr-profiles",
                json={"name": "CLI", "provider_type": "local_cli", "config": {"command": "echo {input} {output_dir}"}},
            )
            assert r.status_code == 200
            pid = r.json()["id"]
            assert (await c.post("/api/global/ocr-profiles", json={"name": "bad", "provider_type": "nope"})).status_code == 400
            assert (await c.post(f"/api/global/ocr-profiles/{pid}/test")).json()["ok"] in (True, False)
            assert (await c.get(f"/api/global/ocr-profiles/{pid}/service")).status_code == 400  # not a MinerU profile

            ws = (await c.post("/api/modules/textbook/workspaces", json={"title": "Pure 1", "subject": "AL-Mathematics"})).json()
            syl = db.create_syllabus("Edexcel", "AL-Mathematics")
            save_library_syllabus(syl["id"], syl["title"], "AL-Mathematics", POINTS, "", "done", db)

            r = await c.get("/api/modules/textbook/syllabi")
            assert [s["id"] for s in r.json()] == [syl["id"]]

            r = await c.post(f"/api/modules/textbook/workspaces/{ws['id']}/syllabus/bind", json={"syllabus_id": syl["id"]})
            assert r.json()["point_count"] == 4
            detail = (await c.get(f"/api/modules/textbook/workspaces/{ws['id']}")).json()
            assert detail["state"]["syllabus"]["syllabus_id"] == syl["id"]
            assert len(detail["syllabus"]["points"]) == 4

            r = await c.get(f"/api/modules/textbook/syllabi/{syl['id']}/coverage")
            assert r.json()["total"] == 4 and r.json()["books"][0]["id"] == ws["id"]

            r = await c.put(
                f"/api/modules/textbook/syllabi/{syl['id']}",
                json={"title": "Edexcel v2", "points": POINTS[:2]},
            )
            assert r.json()["title"] == "Edexcel v2" and len(r.json()["points"]) == 2

            # Non-finished syllabi cannot be bound
            pending = db.create_syllabus("Pending", "AL-Mathematics")
            r = await c.post(f"/api/modules/textbook/workspaces/{ws['id']}/syllabus/bind", json={"syllabus_id": pending["id"]})
            assert r.status_code == 400

            r = await c.post(f"/api/modules/textbook/workspaces/{ws['id']}/syllabus/bind", json={"syllabus_id": ""})
            assert r.json()["syllabus_id"] == ""
            assert (await c.delete(f"/api/modules/textbook/syllabi/{syl['id']}")).json()["deleted"] is True
            assert (await c.delete(f"/api/global/ocr-profiles/{pid}")).json()["deleted"] is True

    asyncio.run(_run())


def test_three_step_syllabus_pipeline_slice_clean_and_readable_md(tmp_path: Path) -> None:
    from backend.modules.syllabus.library import load_syllabus_artifacts, load_syllabus_markdown, syllabus_dir
    from backend.modules.syllabus.parser import clean_and_extract_syllabus, slice_syllabus_sections

    db = _fresh_db("syllabus_3step")
    syl = db.create_syllabus("Edexcel 9MA0", "AL-Mathematics")
    sdir = syllabus_dir(syl["id"], db)

    raw_md = (
        '<a id="p0001"></a>\n# Administration & Rules\nExam entry policies and copyright.\n\n'
        '<a id="p0002"></a>\n# Pure Mathematics Content\n1.1 Proof by contradiction.\n\n'
        '<a id="p0003"></a>\n1.2 Algebraic fractions and partial fractions.\n\n'
        '<a id="p0004"></a>\n# Appendix\nGrade boundaries.\n'
    )
    (sdir / "raw.md").write_text(raw_md, encoding="utf-8")

    sections = [
        {"section_no": "1", "title": "Administration", "start_page": 1, "end_page": 1, "is_exam_content": False},
        {"section_no": "2", "title": "Pure Mathematics", "start_page": 2, "end_page": 3, "is_exam_content": True},
        {"section_no": "3", "title": "Appendix", "start_page": 4, "end_page": 4, "is_exam_content": False},
    ]
    sliced = slice_syllabus_sections(sdir, raw_md, sections)
    assert sliced[0]["section_md_rel"] == ""
    assert sliced[1]["section_md_rel"] == "sections/sec02.md"
    sec_text = (sdir / "sections/sec02.md").read_text(encoding="utf-8")
    assert "Proof by contradiction" in sec_text and "Grade boundaries" not in sec_text

    class FakeLLM:
        async def chat_json(self, **_kwargs):
            return {
                "syllabus_title": "Edexcel 9MA0",
                "section_heading": "Pure Mathematics",
                "cleaned_markdown": "### 1.1 Proof\n- Understand proof by contradiction ($\\sqrt{2} \\notin \\mathbb{Q}$).",
                "points": [
                    {"code": "1.1", "parent_code": "1", "title": "Proof", "description": "Proof by contradiction"},
                    {"code": "1.2", "parent_code": "1", "title": "Algebraic fractions", "description": "Partial fractions"},
                ],
            }

    title, pts, readable = asyncio.run(
        clean_and_extract_syllabus(sdir, "AL-Mathematics", "Edexcel 9MA0", "fake-llm", llm_client=FakeLLM())
    )
    assert title == "Edexcel 9MA0" and len(pts) == 2
    assert "### 1.1 Proof" in readable and (sdir / "Syllabus_Points.md").exists()

    artifacts = load_syllabus_artifacts(syl["id"], db)
    assert artifacts["has_raw_md"] and artifacts["has_toc_md"] and artifacts["has_points_md"]
    assert "### 1.1 Proof" in load_syllabus_markdown(syl["id"], "points", db)
    assert "| # | Exam Content |" in load_syllabus_markdown(syl["id"], "toc", db)

    # Empty LLM output must raise rather than silently succeeding
    class EmptyLLM:
        async def chat_json(self, **_kwargs):
            return {"points": []}

    with pytest.raises(RuntimeError, match="0 examinable syllabus points"):
        asyncio.run(clean_and_extract_syllabus(sdir, "AL-Mathematics", "Edexcel 9MA0", "fake-llm", llm_client=EmptyLLM()))


def test_mineru_4x_middle_json_and_fallback_and_recovery() -> None:
    from backend.core.ocr_providers import load_ocr_output_dir, render_middle_json_to_markdown
    from backend.modules.syllabus.library import load_syllabus_artifacts, load_syllabus_markdown, syllabus_dir

    # 1. MinerU 4.1.7 middle_json.json (pages + doc_title/paragraph_title/table/equation)
    middle_4x = {
        "schema": "docvortex",
        "schema_version": "4.1.7",
        "pages": [
            {
                "page_idx": 0,
                "blocks": [
                    {"type": "header", "content": "Confidential"},
                    {"type": "doc_title", "content": "Cambridge International AS & A Level"},
                    {"type": "paragraph_title", "level": 1, "content": "1 Pure Mathematics"},
                    {"type": "text", "content": "Understand quadratics and functions."},
                    {"type": "equation", "content": "$$ax^2 + bx + c = 0$$"},
                    {
                        "type": "table",
                        "html": "<table><tr><th>Code</th><th>Topic</th></tr><tr><td>1.1</td><td>Quadratics</td></tr></table>",
                    },
                ],
            }
        ],
    }
    md, meta = render_middle_json_to_markdown(middle_4x)
    assert meta["page_count"] == 1
    assert '<a id="p0001"></a>' in md
    assert "# Cambridge International AS & A Level" in md
    assert "## 1 Pure Mathematics" in md
    assert "ax^2 + bx + c = 0" in md
    assert "| Code | Topic |" in md
    assert "Confidential" not in md

    # 2. load_ocr_output_dir fallback to markdown.md when middle_json is empty
    tmp = TMP_ROOT / "mineru_fallback"
    if tmp.exists():
        shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp, exist_ok=True)
    (tmp / "middle_json.json").write_text(json.dumps({"pages": []}), encoding="utf-8")
    (tmp / "markdown.md").write_text("# Fallback Syllabus\n\nContent from markdown.md", encoding="utf-8")
    fb_md, fb_meta = load_ocr_output_dir(tmp)
    assert fb_meta["source"] == "ocr_md"
    assert '<a id="p0001"></a>' in fb_md
    assert "Fallback Syllabus" in fb_md

    # 3. Auto-recovery of empty raw.md from sdir/ocr/
    db = _fresh_db("syl_recovery")
    syl = db.create_syllabus("Recovered Syllabus", "AL-Mathematics", status="ocr_done")
    sdir = syllabus_dir(syl["id"], db)
    (sdir / "raw.md").write_text("\n", encoding="utf-8")
    ocr_dir = sdir / "ocr"
    os.makedirs(ocr_dir, exist_ok=True)
    (ocr_dir / "middle_json.json").write_text(json.dumps(middle_4x), encoding="utf-8")

    artifacts = load_syllabus_artifacts(syl["id"], db)
    assert artifacts["has_raw_md"] is True
    recovered = load_syllabus_markdown(syl["id"], "raw", db)
    assert "Cambridge International AS & A Level" in recovered
    assert (sdir / "raw.md").read_text(encoding="utf-8").strip() != ""


def test_reasoning_tracker_streaming_and_api(monkeypatch: pytest.MonkeyPatch) -> None:
    from types import SimpleNamespace
    from backend.core import llm_client as llm_mod
    from backend.core.llm_client import LLMClient, reasoning_tracker

    db = _fresh_db("reasoning_api")
    profile = db.create_llm_profile(
        {
            "name": "DeepSeek Reasoner",
            "base_url": "https://api.deepseek.com/v1",
            "api_key": "sk-test-1234",
            "model": "deepseek-reasoner",
            "max_concurrency": 2,
        }
    )
    reasoning_tracker.clear()

    # Streaming chunks with delta.reasoning_content
    async def _fake_stream_create(**_kwargs):
        async def _gen():
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(reasoning_content="Step 1: ", content=None))])
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(reasoning_content="check.", content=None))])
            yield SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(reasoning_content=None, content="Final answer"))])
        return _gen()

    class FakeStreamClient:
        def __init__(self, **_kwargs):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=_fake_stream_create))

    monkeypatch.setattr(llm_mod, "AsyncOpenAI", FakeStreamClient)
    client = LLMClient(db=db)
    out = asyncio.run(client.chat_text(profile["id"], "sys", "Solve 1+1", label="Test Stream"))
    assert out == "Final answer"

    # Non-streaming fallback with message.reasoning_content
    async def _fake_nonstream_create(**kwargs):
        if kwargs.get("stream"):
            raise RuntimeError("stream not supported")
        msg = SimpleNamespace(reasoning_content="Non-stream thought", content="OK")
        return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    class FakeNonStreamClient:
        def __init__(self, **_kwargs):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=_fake_nonstream_create))

    monkeypatch.setattr(llm_mod, "AsyncOpenAI", FakeNonStreamClient)
    out2 = asyncio.run(client.chat_text(profile["id"], "sys", "Ping", label="Test NonStream"))
    assert out2 == "OK"

    app = create_app()

    async def _check_api():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as ac:
            r = await ac.get("/api/jobs/reasoning")
            assert r.status_code == 200
            items = r.json()
            assert len(items) == 2
            assert items[0]["reasoning"] == "Non-stream thought"
            assert items[0]["status"] == "done"
            assert items[1]["reasoning"] == "Step 1: check."

            r_del = await ac.delete("/api/jobs/reasoning")
            assert r_del.status_code == 200 and r_del.json()["cleared"] is True
            r_after = await ac.get("/api/jobs/reasoning")
            assert r_after.json() == []

    asyncio.run(_check_api())


def test_http_syllabus_delete_archives_and_unbinds_workspaces() -> None:
    db = _fresh_db("api_syl_delete")
    data_root = db.get_data_root()

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            ws = (
                await c.post(
                    "/api/modules/textbook/workspaces",
                    json={"title": "Bound Book", "subject": "AL-Mathematics"},
                )
            ).json()
            syl = db.create_syllabus("Archive Syllabus", "AL-Mathematics")
            save_library_syllabus(syl["id"], syl["title"], "AL-Mathematics", POINTS, "", "done", db)
            sdir = syllabus_dir(syl["id"], db)
            (sdir / "raw.md").write_text("syllabus raw text", encoding="utf-8")
            r_bind = await c.post(
                f"/api/modules/textbook/workspaces/{ws['id']}/syllabus/bind",
                json={"syllabus_id": syl["id"]},
            )
            assert r_bind.status_code == 200
            ws_dir = Path(ws["workspace_path"])
            assert (ws_dir / "parsed" / "syllabus.json").is_file()

            r = await c.delete(f"/api/modules/textbook/syllabi/{syl['id']}")
            assert r.status_code == 200
            body = r.json()
            assert body["deleted"] is True
            archived = Path(body["archived_to"])
            assert archived.is_dir()
            assert archived.parent == data_root / "workspaces" / "syllabus" / "ARCHIVED"
            assert re.match(r"^Archive Syllabus_\d{8}-\d{6}(-\d+)?$", archived.name)
            assert (archived / "raw.md").read_text(encoding="utf-8") == "syllabus raw text"
            assert not sdir.exists()
            assert db.get_syllabus(syl["id"]) is None
            assert not (ws_dir / "parsed" / "syllabus.json").exists()
            assert (db.get_workspace(ws["id"])["meta"].get("syllabus_id") or "") == ""
            state = json.loads((ws_dir / "state.json").read_text(encoding="utf-8"))
            assert state["syllabus"]["syllabus_id"] == ""
            assert state["syllabus"]["status"] == "pending"

    asyncio.run(_run())


def test_http_syllabus_create_rejects_duplicate_titles() -> None:
    db = _fresh_db("api_syl_duplicate_create")

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r = await c.post(
                "/api/modules/textbook/syllabi",
                json={"title": "Edexcel 9MA0", "subject": "AL-Mathematics"},
            )
            assert r.status_code == 200
            first_id = r.json()["id"]
            for variant in ("edexcel 9ma0", "  Edexcel 9MA0  ", "EDEXCEL 9MA0"):
                r_dup = await c.post(
                    "/api/modules/textbook/syllabi",
                    json={"title": variant, "subject": "AL-Mathematics"},
                )
                assert r_dup.status_code == 409
                assert "already exists" in r_dup.json()["detail"]
                assert variant.strip() in r_dup.json()["detail"]
            assert [row["id"] for row in db.list_syllabi()] == [first_id]
            # A distinct title still succeeds.
            r_other = await c.post(
                "/api/modules/textbook/syllabi",
                json={"title": "Edexcel 9MA0 Further", "subject": "AL-Mathematics"},
            )
            assert r_other.status_code == 200
            assert len(db.list_syllabi()) == 2

    asyncio.run(_run())


def test_http_syllabus_rename_rejects_existing_title_and_keeps_state() -> None:
    db = _fresh_db("api_syl_duplicate_rename")
    ws = _make_ws(db, "rename-conflict-book")

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            alpha = (
                await c.post(
                    "/api/modules/textbook/syllabi",
                    json={"title": "Alpha", "subject": "AL-Mathematics"},
                )
            ).json()
            beta = (
                await c.post(
                    "/api/modules/textbook/syllabi",
                    json={"title": "Beta", "subject": "AL-Mathematics"},
                )
            ).json()
            save_library_syllabus(alpha["id"], "Alpha", "AL-Mathematics", POINTS, "", "done", db)
            save_library_syllabus(beta["id"], "Beta", "AL-Mathematics", POINTS, "", "done", db)
            alpha_dir = syllabus_dir(alpha["id"], db)
            (alpha_dir / "raw.md").write_text("alpha file", encoding="utf-8")
            source_before = str(alpha_dir / "raw.md")
            db.update_syllabus(alpha["id"], source_file=source_before)
            bind_workspace(ws, alpha["id"], db)
            ws_dir = Path(ws["workspace_path"])
            state_before = json.loads((ws_dir / "state.json").read_text(encoding="utf-8"))
            local_before = json.loads((ws_dir / "parsed" / "syllabus.json").read_text(encoding="utf-8"))

            r = await c.put(
                f"/api/modules/textbook/syllabi/{alpha['id']}",
                json={"title": "  beta  ", "subject": "AL-Mathematics", "points": POINTS},
            )
            assert r.status_code == 409
            assert "already exists" in r.json()["detail"]
            row = db.get_syllabus(alpha["id"])
            assert row["title"] == "Alpha"
            assert row["source_file"] == source_before
            assert alpha_dir.is_dir()
            assert (alpha_dir / "raw.md").read_text(encoding="utf-8") == "alpha file"
            names = sorted(p.name for p in (db.get_data_root() / "workspaces" / "syllabus").iterdir() if p.is_dir())
            assert names == ["Alpha", "Beta"]
            state_after = json.loads((ws_dir / "state.json").read_text(encoding="utf-8"))
            assert state_after["syllabus"] == state_before["syllabus"]
            local_after = json.loads((ws_dir / "parsed" / "syllabus.json").read_text(encoding="utf-8"))
            assert local_after["syllabus_title"] == "Alpha"
            assert local_after["points"] == local_before["points"]

    asyncio.run(_run())


def test_http_syllabus_rename_moves_folder_and_repairs_bound_paths() -> None:
    db = _fresh_db("api_syl_rename")
    ws = _make_ws(db, "rename-book")
    syl = db.create_syllabus("Old Title", "AL-Mathematics")
    save_library_syllabus(syl["id"], "Old Title", "AL-Mathematics", POINTS, "", "done", db)
    old_dir = syllabus_dir(syl["id"], db)
    raw_file = old_dir / "raw" / "book.pdf"
    raw_file.parent.mkdir(parents=True, exist_ok=True)
    raw_file.write_bytes(b"%PDF-1.4")
    db.update_syllabus(syl["id"], source_file=str(raw_file))
    bind_workspace(ws, syl["id"], db)
    new_dir = db.get_data_root() / "workspaces" / "syllabus" / "New Title"
    expected_source = str(new_dir / "raw" / "book.pdf")

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r = await c.put(
                f"/api/modules/textbook/syllabi/{syl['id']}",
                json={"title": "New Title", "subject": "AL-Mathematics", "points": POINTS},
            )
            assert r.status_code == 200
            body = r.json()
            assert body["title"] == "New Title"
            assert body["source_file"] == expected_source

    asyncio.run(_run())
    assert old_dir.name == "Old Title"
    assert not old_dir.exists()
    assert new_dir.is_dir()
    assert (new_dir / "raw" / "book.pdf").read_bytes() == b"%PDF-1.4"
    library = json.loads((new_dir / "syllabus.json").read_text(encoding="utf-8"))
    assert library["syllabus_title"] == "New Title"
    row = db.get_syllabus(syl["id"])
    assert row["title"] == "New Title"
    assert row["source_file"] == expected_source
    assert row["point_count"] == 4
    ws_dir = Path(ws["workspace_path"])
    state = json.loads((ws_dir / "state.json").read_text(encoding="utf-8"))
    assert state["syllabus"]["syllabus_title"] == "New Title"
    assert state["syllabus"]["source_file"] == expected_source
    assert state["syllabus"]["syllabus_id"] == syl["id"]
    local = json.loads((ws_dir / "parsed" / "syllabus.json").read_text(encoding="utf-8"))
    assert local["syllabus_title"] == "New Title"
    assert local["syllabus_id"] == syl["id"]
    assert db.get_workspace(ws["id"])["meta"]["syllabus_id"] == syl["id"]


def test_http_syllabus_case_only_title_change_does_not_self_conflict() -> None:
    db = _fresh_db("api_syl_case_edit")

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            syl = (
                await c.post(
                    "/api/modules/textbook/syllabi",
                    json={"title": "Edexcel 9MA0", "subject": "AL-Mathematics"},
                )
            ).json()
            r = await c.put(
                f"/api/modules/textbook/syllabi/{syl['id']}",
                json={"title": "  edexcel 9ma0  ", "subject": "AL-Mathematics", "points": POINTS},
            )
            assert r.status_code == 200
            assert r.json()["title"] == "edexcel 9ma0"
            assert db.get_syllabus(syl["id"])["title"] == "edexcel 9ma0"
            names = [p.name for p in (db.get_data_root() / "workspaces" / "syllabus").iterdir() if p.is_dir()]
            assert names == ["edexcel 9ma0"]
            assert (syllabus_dir(syl["id"], db) / "syllabus.json").is_file()

    asyncio.run(_run())


def test_syllabus_rename_uses_suffixed_folder_when_base_folder_is_taken() -> None:
    db = _fresh_db("syl_rename_suffix")
    data_root = db.get_data_root()
    first = db.create_syllabus("Math/Stats", "AL-Mathematics")
    save_library_syllabus(first["id"], "Math/Stats", "AL-Mathematics", POINTS, "", "done", db)
    second = db.create_syllabus("Physics", "AL-Mathematics")
    save_library_syllabus(second["id"], "Physics", "AL-Mathematics", POINTS, "", "done", db)
    old_dir = syllabus_dir(second["id"], db)
    (old_dir / "raw.md").write_text("second", encoding="utf-8")

    save_library_syllabus(second["id"], "Math:Stats", "AL-Mathematics", POINTS, None, "done", db)

    suffixed = data_root / "workspaces" / "syllabus" / f"Math_Stats_{second['id'][-6:]}"
    assert suffixed.is_dir()
    assert not old_dir.exists()
    assert (suffixed / "raw.md").read_text(encoding="utf-8") == "second"
    assert syllabus_dir(second["id"], db) == suffixed
    assert syllabus_dir(first["id"], db).name == "Math_Stats"
    assert db.get_syllabus(second["id"])["title"] == "Math:Stats"


def test_http_syllabus_rename_failure_keeps_title_and_folder(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("api_syl_rename_fail")
    syl = db.create_syllabus("Old Name", "AL-Mathematics")
    save_library_syllabus(syl["id"], "Old Name", "AL-Mathematics", POINTS, "", "done", db)
    old_dir = syllabus_dir(syl["id"], db)

    def _boom(self, target):
        raise OSError("simulated rename failure")

    monkeypatch.setattr(Path, "rename", _boom)

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r = await c.put(
                f"/api/modules/textbook/syllabi/{syl['id']}",
                json={"title": "New Name", "subject": "AL-Mathematics", "points": POINTS},
            )
            assert r.status_code == 500
            assert "rename" in r.json()["detail"].lower()

    asyncio.run(_run())
    assert db.get_syllabus(syl["id"])["title"] == "Old Name"
    assert old_dir.is_dir()
    assert not (db.get_data_root() / "workspaces" / "syllabus" / "New Name").exists()


def test_syllabus_delete_move_failure_keeps_db_and_bindings(monkeypatch: pytest.MonkeyPatch) -> None:
    db = _fresh_db("syl_delete_move_fail")
    ws = _make_ws(db, "delete-fail-book")
    syl = db.create_syllabus("Fail Delete", "AL-Mathematics")
    save_library_syllabus(syl["id"], syl["title"], "AL-Mathematics", POINTS, "", "done", db)
    bind_workspace(ws, syl["id"], db)
    sdir = syllabus_dir(syl["id"], db)
    ws_dir = Path(ws["workspace_path"])

    def _boom(*_args, **_kwargs):
        raise OSError("simulated archive failure")

    monkeypatch.setattr(archive_mod.shutil, "move", _boom)

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r = await c.delete(f"/api/modules/textbook/syllabi/{syl['id']}")
            assert r.status_code == 500
            assert "archive" in r.json()["detail"].lower()

    asyncio.run(_run())
    assert db.get_syllabus(syl["id"]) is not None
    assert sdir.is_dir()
    assert db.get_workspace(ws["id"])["meta"]["syllabus_id"] == syl["id"]
    assert (ws_dir / "parsed" / "syllabus.json").is_file()


def test_http_syllabus_rename_rolls_back_when_workspace_sync_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _fresh_db("api_syl_rename_sync_fail")
    ws = _make_ws(db, "rename-sync-fail-book")
    syl = db.create_syllabus("Old Sync Title", "AL-Mathematics")
    save_library_syllabus(syl["id"], "Old Sync Title", "AL-Mathematics", POINTS, "", "done", db)
    old_dir = syllabus_dir(syl["id"], db)
    raw_file = old_dir / "raw" / "book.pdf"
    raw_file.parent.mkdir(parents=True, exist_ok=True)
    raw_file.write_bytes(b"%PDF-1.4")
    db.update_syllabus(syl["id"], source_file=str(raw_file))
    bind_workspace(ws, syl["id"], db)
    old_source = str(raw_file)
    old_meta_text = (old_dir / "syllabus.json").read_text(encoding="utf-8")
    ws_dir = Path(ws["workspace_path"])
    old_local = json.loads((ws_dir / "parsed" / "syllabus.json").read_text(encoding="utf-8"))
    original_materialize = syllabus_library_mod.materialize_to_workspace
    calls = {"count": 0}

    def _flaky_materialize(ws_arg, library, db_arg):
        calls["count"] += 1
        original_materialize(ws_arg, library, db_arg)  # apply new data, then fail
        raise RuntimeError("simulated workspace sync failure")

    monkeypatch.setattr(syllabus_library_mod, "materialize_to_workspace", _flaky_materialize)

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r = await c.put(
                f"/api/modules/textbook/syllabi/{syl['id']}",
                json={
                    "title": "New Sync Title",
                    "subject": "AL-Mathematics",
                    "points": POINTS[:2],
                },
            )
            assert r.status_code == 500
            assert "sync" in r.json()["detail"].lower()

    asyncio.run(_run())
    assert calls["count"] == 1
    row = db.get_syllabus(syl["id"])
    assert row["title"] == "Old Sync Title"
    assert row["source_file"] == old_source
    assert row["status"] == "done"
    assert row["point_count"] == 4
    assert old_dir.is_dir()
    assert not (db.get_data_root() / "workspaces" / "syllabus" / "New Sync Title").exists()
    assert (old_dir / "syllabus.json").read_text(encoding="utf-8") == old_meta_text
    state = json.loads((ws_dir / "state.json").read_text(encoding="utf-8"))
    assert state["syllabus"]["syllabus_title"] == "Old Sync Title"
    assert state["syllabus"]["source_file"] == old_source
    assert state["syllabus"]["point_count"] == 4
    local = json.loads((ws_dir / "parsed" / "syllabus.json").read_text(encoding="utf-8"))
    assert local["syllabus_title"] == "Old Sync Title"
    assert local["points"] == old_local["points"]
    assert db.get_workspace(ws["id"])["meta"]["syllabus_id"] == syl["id"]
    with db.connect() as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM syllabus_points WHERE workspace_id = ?", (ws["id"],)
            ).fetchone()[0]
            == 4
        )


def test_syllabus_delete_db_failure_restores_folder_and_bindings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _fresh_db("api_syl_delete_db_fail")
    ws = _make_ws(db, "delete-db-fail-book")
    syl = db.create_syllabus("Restore Me", "AL-Mathematics")
    save_library_syllabus(syl["id"], syl["title"], "AL-Mathematics", POINTS, "", "done", db)
    sdir = syllabus_dir(syl["id"], db)
    (sdir / "raw.md").write_text("keep me", encoding="utf-8")
    bind_workspace(ws, syl["id"], db)
    ws_dir = Path(ws["workspace_path"])
    data_root = db.get_data_root()

    def _boom(*_args, **_kwargs):
        raise RuntimeError("simulated db delete failure")

    monkeypatch.setattr(db, "delete_syllabus", _boom)

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r = await c.delete(f"/api/modules/textbook/syllabi/{syl['id']}")
            assert r.status_code == 500
            assert "delete" in r.json()["detail"].lower()

    asyncio.run(_run())
    assert db.get_syllabus(syl["id"]) is not None
    assert sdir.is_dir()
    assert (sdir / "raw.md").read_text(encoding="utf-8") == "keep me"
    assert not (data_root / "workspaces" / "syllabus" / "ARCHIVED").exists()
    assert db.get_workspace(ws["id"])["meta"]["syllabus_id"] == syl["id"]
    local = json.loads((ws_dir / "parsed" / "syllabus.json").read_text(encoding="utf-8"))
    assert local["syllabus_id"] == syl["id"]
    assert local["syllabus_title"] == "Restore Me"
    state = json.loads((ws_dir / "state.json").read_text(encoding="utf-8"))
    assert state["syllabus"]["syllabus_id"] == syl["id"]
    assert state["syllabus"]["syllabus_title"] == "Restore Me"
    assert state["syllabus"]["status"] == "done"
    with db.connect() as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM syllabus_points WHERE workspace_id = ?", (ws["id"],)
            ).fetchone()[0]
            == 4
        )


def test_syllabus_delete_unbind_failure_restores_bindings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = _fresh_db("api_syl_unbind_fail")
    ws = _make_ws(db, "unbind-fail-book")
    syl = db.create_syllabus("Unbind Fail", "AL-Mathematics")
    save_library_syllabus(syl["id"], syl["title"], "AL-Mathematics", POINTS, "", "done", db)
    sdir = syllabus_dir(syl["id"], db)
    bind_workspace(ws, syl["id"], db)
    ws_dir = Path(ws["workspace_path"])
    original_bind = syllabus_library_mod.bind_workspace
    calls = {"count": 0}

    def _flaky_bind(ws_arg, syllabus_id_arg, db_arg=None):
        calls["count"] += 1
        if not syllabus_id_arg:
            raise RuntimeError("simulated unbind failure")
        return original_bind(ws_arg, syllabus_id_arg, db_arg)

    monkeypatch.setattr(syllabus_library_mod, "bind_workspace", _flaky_bind)

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r = await c.delete(f"/api/modules/textbook/syllabi/{syl['id']}")
            assert r.status_code == 500
            assert "unbind" in r.json()["detail"].lower()
            assert (ws_dir / "parsed" / "syllabus.json").is_file()

    asyncio.run(_run())
    assert calls["count"] == 2  # one unbind attempt + one rollback re-bind
    assert db.get_syllabus(syl["id"]) is not None
    assert sdir.is_dir()
    assert db.get_workspace(ws["id"])["meta"]["syllabus_id"] == syl["id"]
    local = json.loads((ws_dir / "parsed" / "syllabus.json").read_text(encoding="utf-8"))
    assert local["syllabus_id"] == syl["id"]
    assert local["syllabus_title"] == "Unbind Fail"
    state = json.loads((ws_dir / "state.json").read_text(encoding="utf-8"))
    assert state["syllabus"]["syllabus_id"] == syl["id"]
    assert not (db.get_data_root() / "workspaces" / "syllabus" / "ARCHIVED").exists()


def test_http_syllabus_delete_missing_directory_does_not_archive() -> None:
    db = _fresh_db("api_syl_delete_missing_dir")
    syl = db.create_syllabus("Missing Folder", "AL-Mathematics")
    data_root = db.get_data_root()
    assert find_syllabus_dir(syl["id"], db) is None
    assert not any((data_root / "workspaces" / "syllabus").iterdir())

    async def _run() -> None:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://heron.local") as c:
            r = await c.delete(f"/api/modules/textbook/syllabi/{syl['id']}")
            assert r.status_code == 200
            assert r.json() == {"deleted": True, "archived_to": ""}
            assert db.get_syllabus(syl["id"]) is None
            assert not (data_root / "workspaces" / "syllabus" / "ARCHIVED").exists()
            assert not any((data_root / "workspaces" / "syllabus").iterdir())

    asyncio.run(_run())
