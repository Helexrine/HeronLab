"""Modules declare Agent tools, summaries, preset goals and pending work; the framework only relays."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core import module_registry
from backend.core.agent_harness import get_preset_goal, list_preset_goals
from backend.core.agent_tools import execute_tool, get_openai_tools
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.module_registry import (
    ModuleAgentCapability,
    ModuleAttention,
    ModuleManifest,
    list_workspace_modules,
    register_module,
)
from backend.main import create_app
from backend.modules.builtin import BUILTIN_MODULE_IDS
from backend.modules.quiz.repository import create_deck

BACKEND = Path(__file__).resolve().parents[1] / "backend"
TMP_ROOT = Path(__file__).resolve().parent / ".test_tmp"


@pytest.fixture
def env(request: pytest.FixtureRequest):
    tmp = TMP_ROOT / f"contract_{request.node.name}"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "heron_data"))
    reset_db_singleton(db)
    yield TestClient(create_app(), base_url="http://127.0.0.1"), db
    reset_db_singleton(None)


@pytest.fixture
def demo_module(monkeypatch: pytest.MonkeyPatch):
    """A module the framework has never heard of."""
    monkeypatch.setattr(module_registry, "_MODULES", dict(module_registry._modules()))

    def _boom(_db: HeronDB) -> ModuleAttention:
        raise RuntimeError("boom")

    register_module(
        ModuleManifest(id="broken", name="B", description="", role="tool", api_prefix="", get_attention=_boom)
    )
    return register_module(
        ModuleManifest(
            id="demo",
            name="Demo",
            description="",
            role="tool",
            api_prefix="/api/modules/demo",
            get_attention=lambda _db: ModuleAttention(count=3, remind=True),
            agent=ModuleAgentCapability(
                build_summary=lambda _db, wid: {"title": f"demo {wid}"},
                preset_goals=[{"id": "demo-goal", "prompt": "p"}],
                list_tools=lambda: [{"type": "function", "function": {"name": "demo_echo"}}],
                execute_tool=lambda ctx, name, args: (
                    f"{ctx.workspace_id}:{args['x']}" if name == "demo_echo" else None
                ),
            ),
        )
    )


def test_framework_relays_an_unknown_modules_declarations(env, demo_module, tmp_path) -> None:
    client, db = env
    common = {"db": db, "module_type": "demo", "workspace_id": "w1", "ws_root": tmp_path}

    assert "demo_echo" in {t["function"]["name"] for t in get_openai_tools(module_type="demo")}
    assert "demo_echo" not in {t["function"]["name"] for t in get_openai_tools(module_type="quiz")}
    assert execute_tool("demo_echo", {"x": 1}, **common) == "w1:1"
    with pytest.raises(ValueError, match="Unknown tool"):
        execute_tool("nope", {}, **common)
    summary = json.loads(execute_tool("get_workspace_summary", {}, **common))
    assert summary["title"] == "demo w1" and summary["module_type"] == "demo"
    assert get_preset_goal("demo-goal")["module_type"] == "demo"

    # A failing module is skipped, the rest still report.
    rows = {r["module_id"]: r for r in client.get("/api/modules-manager/attention").json()}
    assert rows["demo"] == {"module_id": "demo", "count": 3, "remind": True}
    assert "broken" not in rows and rows["quiz"]["count"] == 0


def test_quiz_attention_counts_due_cards_and_follows_the_setting(env) -> None:
    client, db = env
    deck = create_deck(db, title="Capitals")
    now = "2026-01-01T00:00:00+00:00"
    with db.connect() as conn:
        for n, (status, due) in enumerate(
            [("active", "2020-01-01T00:00:00+00:00"), ("active", "2999-01-01T00:00:00+00:00"),
             ("retired", "2020-01-01T00:00:00+00:00")]
        ):
            conn.execute(
                "INSERT INTO review_cards (id, item_id, deck_id, status, due_at, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (f"rc{n}", f"i{n}", deck["id"], status, due, now, now),
            )
    url = "/api/modules-manager/attention"
    assert client.get(url).json() == [{"module_id": "quiz", "count": 1, "remind": True}]
    client.put("/api/modules/quiz/settings", json={"anki_reminder_enabled": False})
    assert client.get(url).json() == [{"module_id": "quiz", "count": 1, "remind": False}]


def test_every_workspace_module_describes_itself_to_the_agent() -> None:
    for manifest in list_workspace_modules():
        assert manifest.agent.build_summary is not None, manifest.id
        assert manifest.rewrite_stored_paths is not None, manifest.id
        assert list_preset_goals(manifest.id), manifest.id


def _module_imports(path: Path) -> list[str]:
    """Top-level names under ``backend.modules`` that a file imports, however deep the import sits."""
    return re.findall(
        r"^\s*(?:from|import)\s+backend\.modules\.(\w+)", path.read_text(encoding="utf-8"), re.M
    )


def test_framework_imports_no_business_module() -> None:
    files = [BACKEND / "main.py", *(BACKEND / "core").rglob("*.py"), *(BACKEND / "routers").rglob("*.py")]
    found = {(path.name, name) for path in files for name in _module_imports(path)}
    assert found == {("module_registry.py", "builtin")}


def test_business_modules_do_not_import_each_other() -> None:
    found = {
        (str(path.relative_to(BACKEND)), name)
        for folder in (BACKEND / "modules").iterdir()
        if folder.is_dir()
        for path in folder.rglob("*.py")
        for name in _module_imports(path)
        if name != folder.name
    }
    assert not found


_PROBE = """
import json, sys
from fastapi.testclient import TestClient
from backend.main import app

client = TestClient(app, base_url="http://127.0.0.1")
urls = ["/api/health", "/api/modules-manager/modules", "/api/modules-manager/attention",
        "/api/agent/tree", *json.loads(sys.argv[1])]
print(json.dumps({url: client.get(url).status_code for url in urls}))
print(json.dumps([m["id"] for m in client.get("/api/health").json()["modules"]]))
"""

_LIST_URLS = {
    "textbook": "/api/modules/textbook/workspaces",
    "video_notes": "/api/modules/video_notes/workspaces",
    "syllabus": "/api/modules/syllabus",
    "quiz": "/api/modules/quiz/decks",
    "past_papers": "/api/modules/past_papers/papers",
}


@pytest.mark.parametrize("removed", [*BUILTIN_MODULE_IDS, "all"])
def test_app_runs_without_a_module(removed: str, tmp_path: Path) -> None:
    gone = set(BUILTIN_MODULE_IDS) if removed == "all" else {removed}
    shutil.copytree(BACKEND, tmp_path / "backend", ignore=shutil.ignore_patterns("__pycache__"))
    for module_id in gone:
        shutil.rmtree(tmp_path / "backend" / "modules" / module_id)
    env = {**os.environ, "PYTHONPATH": str(tmp_path), "HERON_DATA_ROOT": str(tmp_path / "data"),
           "HERON_POINTER_DIR": str(tmp_path)}
    result = subprocess.run(
        [sys.executable, "-c", _PROBE, json.dumps(list(_LIST_URLS.values()))],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    statuses, module_ids = (json.loads(line) for line in result.stdout.splitlines()[-2:])
    absent = {_LIST_URLS[module_id] for module_id in gone}
    assert statuses == {url: 404 if url in absent else 200 for url in statuses}
    assert module_ids == [m for m in BUILTIN_MODULE_IDS if m not in gone] + ["knowledge", "sessions", "modules"]
