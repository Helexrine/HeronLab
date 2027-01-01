"""Modules declare Agent tools, summaries, preset goals and pending work; the framework only relays."""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from example_module.manifest import MANIFEST as EXAMPLE
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

from backend.core import module_registry
from backend.core.agent_harness import get_preset_goal, list_preset_goals
from backend.core.agent_tools import execute_tool, get_openai_tools
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.db_parts.schema import SCHEMA_SQL
from backend.core.module_package import write_package
from backend.core.module_registry import (
    FRAMEWORKS,
    ModuleAttention,
    ModuleManifest,
    get_module,
    list_workspace_modules,
    register_module,
)
from backend.main import create_app
from backend.modules.builtin import BUILTIN_MODULE_IDS, load_builtin_manifests
from backend.modules.quiz.repository import create_deck

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from build_module import backend_files  # noqa: E402
from module_key import public_key  # noqa: E402

BACKEND = Path(__file__).resolve().parents[1] / "backend"
EXAMPLE_DIR = Path(__file__).resolve().parent / "example_module"
FRONTEND_SRC = BACKEND.parent / "frontend" / "src"
TAB_REGISTRY = FRONTEND_SRC / "moduleRegistry.ts"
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
def example_module(monkeypatch: pytest.MonkeyPatch):
    """The example module, which the framework has never heard of, and one whose code fails."""
    monkeypatch.setattr(module_registry, "_MODULES", dict(module_registry._modules()))

    def _boom(_db: HeronDB) -> ModuleAttention:
        raise RuntimeError("boom")

    register_module(
        ModuleManifest(id="broken", name="B", description="", role="tool", api_prefix="", get_attention=_boom)
    )
    return register_module(EXAMPLE)


def test_framework_relays_an_unknown_modules_declarations(env, example_module, tmp_path) -> None:
    client, db = env
    common = {"db": db, "module_type": "example", "workspace_id": "w1", "ws_root": tmp_path}

    assert "example_echo" in {t["function"]["name"] for t in get_openai_tools(module_type="example")}
    assert "example_echo" not in {t["function"]["name"] for t in get_openai_tools(module_type="quiz")}
    assert execute_tool("example_echo", {"x": 1}, **common) == "w1:1"
    with pytest.raises(ValueError, match="Unknown tool"):
        execute_tool("nope", {}, **common)
    summary = json.loads(execute_tool("get_workspace_summary", {}, **common))
    assert summary["title"] == "example w1" and summary["module_type"] == "example"
    assert get_preset_goal("example-goal")["module_type"] == "example"

    # A failing module is skipped, the rest still report.
    rows = {r["module_id"]: r for r in client.get("/api/modules-manager/attention").json()}
    assert rows["example"] == {"module_id": "example", "count": 3, "remind": True}
    assert "broken" not in rows and rows["review"]["count"] == 0


def test_example_module_serves_its_route_and_runs_a_job(example_module, env) -> None:
    with env[0] as client:
        job = client.post("/api/modules/example/count", json={"text": "one two three"}).json()
        for _ in range(100):
            job = client.get(f"/api/jobs/{job['id']}").json()
            if job["finished_at"]:
                break
            time.sleep(0.02)
    assert job["status"] == "done" and job["result"] == {"words": 3}


def test_review_attention_counts_by_source_and_follows_the_setting(env) -> None:
    client, db = env
    deck = create_deck(db, title="Capitals")
    now = "2026-01-01T00:00:00+00:00"
    with db.connect() as conn:
        for n in range(3):
            conn.execute(
                "INSERT INTO quiz_items (id, deck_id, item_order, prompt, answer_canonical,"
                " created_at, updated_at) VALUES (?, ?, ?, 'q', 'a', ?, ?)",
                (f"i{n}", deck["id"], n, now, now),
            )
    client.post("/api/modules/quiz/review", json={"action": "add", "item_ids": ["i0", "i1", "i2"]})
    client.post("/api/modules/quiz/review", json={"action": "pause", "item_ids": ["i2"]})

    url = "/api/modules-manager/attention"
    row = {"module_id": "review", "count": 2, "remind": True, "parts": {"quiz": 2}}
    assert client.get(url).json() == [row]
    settings = client.get("/api/modules/review/settings").json()
    client.put("/api/modules/review/settings", json={**settings, "reminder_enabled": False})
    assert client.get(url).json() == [{**row, "remind": False}]


def test_every_workspace_module_describes_itself_to_the_agent() -> None:
    for manifest in list_workspace_modules():
        assert manifest.agent.build_summary is not None, manifest.id
        assert manifest.rewrite_stored_paths is not None, manifest.id
        assert list_preset_goals(manifest.id), manifest.id


def _imports(path: Path) -> set[str]:
    """Dotted names a file imports, however deep the import sits and whichever form it takes."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level and path.is_relative_to(BACKEND):
                package = path.relative_to(BACKEND.parent).parts[: -node.level]
                base = ".".join((*package, base)).rstrip(".")
            names.add(base)
            names.update(f"{base}.{alias.name}" for alias in node.names)
    return names


def _module_imports(path: Path) -> set[str]:
    """Top-level names under ``backend.modules`` that a file imports."""
    prefix = "backend.modules."
    return {name.removeprefix(prefix).split(".")[0] for name in _imports(path) if name.startswith(prefix)}


def _frameworks_in_use(manifest: ModuleManifest, folder: Path) -> set[str]:
    imported = {name for path in folder.rglob("*.py") for name in _imports(path)}
    found = {name for name, core in FRAMEWORKS.items() if core in imported}
    pages = list((FRONTEND_SRC / "modules" / manifest.id).rglob("*.ts*"))
    if any("components/framework/map/" in page.read_text(encoding="utf-8") for page in pages):
        found.add("map")
    return found | ({"directory"} if manifest.supports_directory_sidebar else set())


def test_map_framework_knows_no_module() -> None:
    files = [path for path in (FRONTEND_SRC / "components" / "framework" / "map").iterdir() if path.is_file()]
    assert files
    for path in files:
        source = path.read_text(encoding="utf-8")
        for name in (*BUILTIN_MODULE_IDS, "modules/"):
            assert name not in source.lower(), f"{path.name}: {name}"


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


def test_frontend_modules_are_imported_by_the_registry_alone() -> None:
    modules = FRONTEND_SRC / "modules"
    found = set()
    for path in FRONTEND_SRC.rglob("*.ts*"):
        source = path.read_text(encoding="utf-8")
        for target in re.findall(r"""(?:from|import|import\()\s*["'](\.[^"']+)["']""", source):
            resolved = Path(os.path.normpath(path.parent / target))
            if path != TAB_REGISTRY and resolved.is_relative_to(modules):
                module = modules / resolved.relative_to(modules).parts[0]
                if module not in path.parents:
                    found.add((str(path.relative_to(FRONTEND_SRC)), target))
    assert not found


def _created_tables(sql: str) -> list[str]:
    return re.findall(r"CREATE (?:VIRTUAL )?TABLE IF NOT EXISTS (\w+)", sql)


def test_every_table_has_one_owner() -> None:
    created = _created_tables(SCHEMA_SQL)
    for manifest in load_builtin_manifests():
        if manifest.tables is not None:
            own = _created_tables(manifest.tables.create)
            assert {*manifest.tables.per_workspace, manifest.tables.folder_items} - {""} <= set(own)
            created += own
    assert len(created) == len(set(created))


def test_only_a_module_itself_touches_its_tables() -> None:
    for manifest in load_builtin_manifests():
        if manifest.tables is None:
            continue
        names = "|".join(_created_tables(manifest.tables.create))
        use = re.compile(rf"\b(?:FROM|INTO|UPDATE|JOIN|TABLE|EXISTS|table_info\()\s*(?:{names})\b")
        own = BACKEND / "modules" / manifest.id
        found = {
            (str(path.relative_to(BACKEND)), match.group())
            for path in BACKEND.rglob("*.py")
            if not path.is_relative_to(own)
            for match in use.finditer(path.read_text(encoding="utf-8"))
        }
        assert not found, manifest.id


@pytest.mark.parametrize("manifest", [*load_builtin_manifests(), EXAMPLE], ids=lambda m: m.id)
def test_modules_declare_exactly_the_frameworks_they_use(manifest: ModuleManifest) -> None:
    folder = EXAMPLE_DIR if manifest is EXAMPLE else BACKEND / "modules" / manifest.id
    used = _frameworks_in_use(manifest, folder)
    assert used - set(manifest.uses) == set(), "used but missing from `uses`"
    assert set(manifest.uses) - used == set(), "listed in `uses` but not used"


@pytest.mark.parametrize("line", [
    "from backend.core import ocr_providers",
    "from backend.core import db, ocr_providers as ocr",
    "from backend.core.ocr_providers import run_ocr_with_profile",
    "import backend.core.ocr_providers",
    "def f():\n    from backend.core.ocr_providers import run_ocr_with_profile",
])
def test_every_form_of_import_counts_as_use(line: str, tmp_path: Path) -> None:
    (tmp_path / "code.py").write_text(line, encoding="utf-8")
    assert _frameworks_in_use(EXAMPLE, tmp_path) == {"ocr"}


def test_relative_imports_are_resolved() -> None:
    names = _imports(BACKEND / "modules" / "knowledge" / "mapping_router.py")
    assert {"backend.modules.knowledge.runs", "backend.modules.knowledge.router"} <= names


def test_unknown_framework_is_refused_at_registration(example_module) -> None:
    with pytest.raises(ValueError, match="telepathy"):
        register_module(replace(EXAMPLE, id="odd", uses=("jobs", "telepathy")))
    assert get_module("odd") is None


def test_every_framework_is_provided_by_a_core_file() -> None:
    for name, core in FRAMEWORKS.items():
        assert core is None or (BACKEND.parent / f"{core.replace('.', '/')}.py").is_file(), name


def _tabs() -> dict[str, tuple[Path, dict[str, str]]]:
    """Folder and declared fields of every module's ``module.tsx``, by tab id."""
    tabs = {}
    for path in FRONTEND_SRC.glob("modules/*/module.tsx"):
        fields = dict(re.findall(r"^  (\w+): (.+),$", path.read_text(encoding="utf-8"), re.M))
        tabs[json.loads(fields["id"])] = (path.parent, fields)
        assert f'from "./modules/{path.parent.name}/module"' in TAB_REGISTRY.read_text(encoding="utf-8")
    return tabs


def test_frontend_tabs_match_the_manifests() -> None:
    assert {
        tab: (
            json.loads(fields["role"]),
            json.loads(fields["togglable"]),
            json.loads(fields["navigationMode"]) == "directory",
        )
        for tab, (_, fields) in _tabs().items()
    } == {
        m.id: (m.role, m.togglable, m.supports_directory_sidebar) for m in module_registry.list_modules()
    }


def test_every_tab_says_what_it_remembers() -> None:
    """``frameworks/place.md``: a list of fields, or "nothing"; each listed field is used."""
    for tab, (folder, fields) in _tabs().items():
        assert "remembers" in fields, f"{tab}: list what it remembers, or say \"nothing\""
        remembers = json.loads(fields["remembers"])
        if remembers == "nothing":
            continue
        assert remembers, f"{tab}: say \"nothing\" instead of an empty list"
        code = "\n".join(
            p.read_text(encoding="utf-8") for p in folder.rglob("*.ts*") if p.name != "module.tsx"
        )
        for name in remembers:
            used = "useRememberedScroll(" if name == "scroll" else f'"{name}"'
            assert used in code, f"{tab}: \"{name}\" is listed but never used"


_PROBE = """
import json, sys
from fastapi.testclient import TestClient
from backend.main import app

from pathlib import Path
from backend.core import mapping_store
from backend.core.db import get_db
from backend.core.workspace_rows import restore_workspace, snapshot_child_rows

# What the framework does with modules' tables works with the tables of a missing module gone.
db = get_db()
for module in json.loads(sys.argv[2]):
    folder = db.create_folder(module, "f")
    db.reorder_folders_and_items(module, [], [{"id": "x", "folder_id": folder["id"]}])
    assert db.delete_folder(folder["id"])
ws = db.create_workspace("textbook", "b", "B", "", Path("b"), Path("b/output"))
rows = snapshot_child_rows(db, ws["id"])
assert db.delete_workspace(ws["id"])
restore_workspace(db, ws, rows)
assert db.get_workspace(ws["id"])
mapping_store.upsert_mappings(db, [{"source_type": "textbook_toc", "source_workspace_id": ws["id"],
    "source_id": "s", "target_type": "syllabus_point", "target_scope_id": "syl", "target_id": "p",
    "match_level": "coarse"}])
assert mapping_store.summarize_source_references(db, ws["id"])["total_mappings"] == 1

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
    "review": "/api/modules/review/settings",
    "knowledge": "/api/knowledge/graph",
}


def _probe_app(tmp_path: Path, present: set[str], installed: set[str] = frozenset()) -> None:
    """Starts a copy of the application and asks every module for its list."""
    shutil.copytree(BACKEND, tmp_path / "backend", ignore=shutil.ignore_patterns("__pycache__"))
    for module_id in set(BUILTIN_MODULE_IDS) - present:
        shutil.rmtree(tmp_path / "backend" / "modules" / module_id)
    key = Ed25519PrivateKey.generate()
    for module_id in installed:
        package = tmp_path / f"{module_id}.heronmod"
        write_package(package, {**backend_files(module_id), "ui/module.js": b"export default null;"}, key)
        with zipfile.ZipFile(package) as archive:
            archive.extractall(tmp_path / "modules" / module_id)
    env = {**os.environ, "PYTHONPATH": str(tmp_path), "HERON_DATA_ROOT": str(tmp_path / "data"),
           "HERON_POINTER_DIR": str(tmp_path), "HERON_MODULE_TEST_KEY": public_key(key)}
    result = subprocess.run(
        [sys.executable, "-c", _PROBE, json.dumps(list(_LIST_URLS.values())), json.dumps(BUILTIN_MODULE_IDS)],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stderr
    statuses, module_ids = (json.loads(line) for line in result.stdout.splitlines()[-2:])
    there = present | installed
    absent = {url for module_id, url in _LIST_URLS.items() if module_id not in there}
    assert statuses == {url: 404 if url in absent else 200 for url in statuses}
    assert module_ids == [m for m in BUILTIN_MODULE_IDS if m in there] + ["sessions", "modules"]


@pytest.mark.parametrize("removed", [*BUILTIN_MODULE_IDS, "all"])
def test_app_runs_without_a_module(removed: str, tmp_path: Path) -> None:
    _probe_app(tmp_path, set() if removed == "all" else set(BUILTIN_MODULE_IDS) - {removed})


@pytest.mark.parametrize("installed", [*BUILTIN_MODULE_IDS, "all"])
def test_a_module_runs_from_its_package(installed: str, tmp_path: Path) -> None:
    """Alone, with no other module there, and all of them together."""
    _probe_app(tmp_path, set(), set(BUILTIN_MODULE_IDS) if installed == "all" else {installed})
