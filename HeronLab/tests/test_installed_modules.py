"""Modules installed on their own: packages that are refused, and the app around a broken module."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import zipfile
from dataclasses import replace
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from backend.core import installed_modules as im
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.module_package import HOST_API, ModulePackageError, read_package, write_package

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "backend" / "modules" / "video_notes"
sys.path.insert(0, str(ROOT / "scripts"))
from build_sidecar import module_requirements  # noqa: E402
from module_key import create_key, load_key, public_key  # noqa: E402

KEY = Ed25519PrivateKey.generate()


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HERON_POINTER_DIR", str(tmp_path))
    monkeypatch.setenv("HERON_DATA_ROOT", str(tmp_path / "data"))
    monkeypatch.setenv("HERON_MODULE_TEST_KEY", public_key(KEY))
    monkeypatch.setattr(im, "_watching", False)
    reset_db_singleton()
    yield tmp_path
    reset_db_singleton()


def _files(**info) -> dict[str, bytes]:
    described = {"id": "demo", "name": {"zh": "演示", "en": "Demo"}, "version": "1", "host_api": HOST_API, **info}
    return {
        "module.json": json.dumps(described).encode(),
        "backend/demo/__init__.py": b"",
        "backend/demo/manifest.py": b"MANIFEST = None",
        "ui/module.js": b"export default null;",
    }


def _package(path: Path, *, drop: str = "", extra: dict[str, bytes] | None = None, key=KEY, **info) -> Path:
    files = {**_files(**info), **(extra or {})}
    files.pop(drop, None)
    write_package(path, files, key)
    return path


def _version(folder: str = "demo") -> str:
    return im._version_in(im.modules_dir() / folder)


def test_changes_wait_for_the_next_start(home: Path) -> None:
    assert im.install_package(_package(home / "a", extra={"backend/demo/old.py": b""})) == "demo"
    assert _version() == "" and [m.state for m in im.list_installed()] == ["new"]
    im.begin_start()
    assert _version() == "1"

    im.install_package(_package(home / "b", version="2"))
    assert _version() == "1" and im._pending("demo") == {"action": "install", "version": "2"}
    im.begin_start()
    assert (_version(), _version(".previous/demo")) == ("2", "1")
    assert not (im.modules_dir() / "demo/backend/demo/old.py").exists()

    im.request_rollback("demo")
    assert im._pending("demo") == {"action": "rollback", "version": "1"}
    im.begin_start()
    assert (_version(), _version(".previous/demo")) == ("1", "2")

    im.request_removal("demo")
    im.cancel_pending("demo")
    im.begin_start()
    assert _version() == "1"
    im.request_removal("demo")
    im.begin_start()
    assert list(im.modules_dir().glob("**/module.json")) == []


@pytest.mark.parametrize("done", [1, 2, 3])
def test_a_start_that_is_cut_off_is_finished_by_the_next(
    home: Path, monkeypatch: pytest.MonkeyPatch, done: int
) -> None:
    for version in "12":
        im.install_package(_package(home / version, version=version))
        im.begin_start()
    im.request_rollback("demo")
    moves, move = 0, im._move

    def cut_off(source: Path, target: Path) -> None:
        nonlocal moves
        moves += 1
        if moves == done:
            raise KeyboardInterrupt
        move(source, target)

    monkeypatch.setattr(im, "_move", cut_off)
    with pytest.raises(KeyboardInterrupt):
        im.begin_start()
    monkeypatch.setattr(im, "_move", move)
    im.begin_start()
    assert (_version(), _version(".previous/demo")) == ("1", "2") and im._pending("demo") is None


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"id": "../x"}, "damaged"),
        ({"host_api": HOST_API + 1}, "needs_new_app"),
        ({"host_api": HOST_API - 1}, "needs_new_module"),
        ({"name": "Demo"}, "damaged"),
        ({"drop": "module.json"}, "damaged"),
        ({"drop": "ui/module.js"}, "damaged"),
        ({"extra": {"../evil.py": b""}}, "damaged"),
        ({"extra": {"C:/evil.py": b""}}, "damaged"),
        ({"key": Ed25519PrivateKey.generate()}, "signature"),
    ],
)
def test_a_bad_package_is_refused_and_the_installed_one_stays(home: Path, change: dict, code: str) -> None:
    im.install_package(_package(home / "good"))
    im.begin_start()
    with pytest.raises(ModulePackageError) as refused:
        im.install_package(_package(home / "bad", **change))
    assert refused.value.code == code
    assert _version() == "1" and im._pending("demo") is None
    assert not (home / "evil.py").exists()


def _rewritten(package: Path, change) -> bytes:
    """The package with its files changed after it was signed."""
    with zipfile.ZipFile(package) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    change(files)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


@pytest.mark.parametrize(
    ("change", "code"),
    [
        (lambda f: f.update({"backend/demo/manifest.py": b"evil"}), "changed"),
        (lambda f: f.update({"backend/demo/extra.py": b"evil"}), "changed"),
        (lambda f: f.pop("backend/demo/__init__.py"), "changed"),
        (lambda f: f.update({"files.json": f["files.json"].replace(b"a", b"b")}), "signature"),
        (lambda f: f.pop("files.sig"), "signature"),
        (lambda f: f.update({"files.sig": b"?"}), "signature"),
    ],
)
def test_a_package_changed_after_signing_is_refused(home: Path, change, code: str) -> None:
    package = _package(home / "a")
    package.write_bytes(_rewritten(package, change))
    with pytest.raises(ModulePackageError) as refused:
        read_package(package)
    assert refused.value.code == code


def test_a_file_that_is_no_package_is_refused(home: Path) -> None:
    (home / "x").write_text("no zip")
    for path in (home / "x", home / "missing", home):
        with pytest.raises(ModulePackageError) as refused:
            im.install_package(path)
        assert refused.value.code == "not_a_package"


def test_the_packaged_app_does_not_take_the_test_key(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    package = _package(home / "a")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    with pytest.raises(ModulePackageError, match="signature"):
        read_package(package)


def test_an_older_version_does_not_open_newer_data(home: Path) -> None:
    for version in "12":
        im.install_package(_package(home / version, version=version, data_version=int(version)))
        im.begin_start()
    from backend.core.db import get_db

    with get_db().connect() as conn:
        conn.execute("INSERT INTO module_data VALUES ('demo', 2, '')")
    for attempt in (lambda: im.request_rollback("demo"), lambda: im.install_package(home / "1")):
        with pytest.raises(ModulePackageError) as refused:
            attempt()
        assert refused.value.code == "data_too_new"


def _syllabus_at(data_version: int, upgrade):
    from backend.core.module_registry import get_module

    manifest = get_module("syllabus")
    return replace(manifest, data_version=data_version, tables=replace(manifest.tables, upgrade=upgrade))


def test_the_database_is_saved_before_an_upgrade_and_put_back_if_it_fails(home: Path) -> None:
    db = HeronDB(home / "data" / "heron.db")
    with db.connect() as conn:
        conn.execute("CREATE TABLE kept (x)")
        conn.execute("INSERT INTO kept VALUES (1)")

    def fails(conn: sqlite3.Connection) -> None:
        conn.executescript("DROP TABLE kept;")
        raise RuntimeError("boom")

    with db.connect() as conn, pytest.raises(RuntimeError):
        db._open_module(conn, _syllabus_at(2, fails))
    with db.connect() as conn:
        assert conn.execute("SELECT x FROM kept").fetchone()[0] == 1
    assert db.module_data_version("syllabus") == 1
    assert len(list((home / "data" / "db-backup").glob("*before-syllabus-data-2.db"))) == 1

    with db.connect() as conn:
        db._open_module(conn, _syllabus_at(2, None))
    assert db.module_data_version("syllabus") == 2


def test_stored_paths_follow_when_the_data_moved_without_the_module(home: Path) -> None:
    db = HeronDB(home / "data" / "heron.db")
    db.create_workspace(
        module_type="video_notes", slug="a", title="a", subject="", workspace_id="v1",
        workspace_path=Path("/old/place/workspaces/a"), output_path=Path("/old/place/workspaces/a/output"),
    )
    with db.connect() as conn:
        conn.execute("UPDATE module_data SET data_root = '/old/place' WHERE module_id = 'video_notes'")
    moved = HeronDB(home / "data" / "heron.db")
    assert Path(moved.get_workspace("v1")["workspace_path"]) == moved.get_data_root() / "workspaces" / "a"


def test_the_key_is_never_replaced(tmp_path: Path) -> None:
    path = tmp_path / "folder" / "key.pem"
    create_key(path)
    before = public_key(load_key(path))
    with pytest.raises(FileExistsError):
        create_key(path)
    assert public_key(load_key(path)) == before


_PROBE = """
import json
from fastapi.testclient import TestClient
from backend.main import app
client = TestClient(app, base_url="http://127.0.0.1")
installed = client.get("/api/installed-modules").json()
print(json.dumps({
    "ids": [m["id"] for m in client.get("/api/health").json()["modules"]],
    "installed": {m["id"]: [m["state"], m["error_code"] or m["error"]] for m in installed},
    "list": client.get("/api/modules/video_notes/workspaces").status_code,
    "page": [client.get(m["script"]).status_code for m in installed if m["script"]],
}))
"""


def _run(tmp_path: Path, probe: str = _PROBE) -> dict:
    env = {**os.environ, "PYTHONPATH": str(tmp_path), "HERON_DATA_ROOT": str(tmp_path / "data"),
           "HERON_POINTER_DIR": str(tmp_path), "HERON_MODULE_TEST_KEY": public_key(KEY)}
    result = subprocess.run(
        [sys.executable, "-c", probe], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.splitlines()[-1])


def _install_video_notes(tmp_path: Path, manifest: str | None = None, version: str = "1") -> None:
    files = {
        f"backend/video_notes/{path.relative_to(MODULE).as_posix()}": path.read_bytes()
        for path in MODULE.rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    }
    info = json.loads((MODULE / "module.json").read_text(encoding="utf-8"))
    files["module.json"] = json.dumps({**info, "version": version}).encode()
    files["ui/module.js"] = b"export default null;"
    if manifest is not None:
        files["backend/video_notes/manifest.py"] = manifest.encode()
    package = tmp_path / "package"
    write_package(package, files, KEY)
    im.install_package(package)


def test_video_notes_works_from_its_own_folder_and_a_broken_one_stops_nothing(
    home: Path, tmp_path: Path
) -> None:
    shutil.copytree(ROOT / "backend", tmp_path / "backend", ignore=shutil.ignore_patterns("__pycache__"))
    _install_video_notes(tmp_path)
    found = _run(tmp_path)
    assert found["installed"] == {"video_notes": ["unused", ""]} and found["list"] == 200

    shutil.rmtree(tmp_path / "backend" / "modules" / "video_notes")
    found = _run(tmp_path)
    assert found["installed"] == {"video_notes": ["ready", ""]}
    assert found["list"] == 200 and found["page"] == [200] and "video_notes" in found["ids"]

    manifest = (MODULE / "manifest.py").read_text(encoding="utf-8")
    breaks = {
        "while it is read": manifest + "\nraise RuntimeError('boom')\n",
        "while its tables are made": manifest + (
            "\nfrom dataclasses import replace\nfrom backend.core.module_registry import ModuleTables\n"
            "MANIFEST = replace(MANIFEST, tables=ModuleTables(create='boom'))\n"
        ),
        "while its routes are added": manifest + (
            "\nfrom dataclasses import replace\ndef _boom(): raise RuntimeError('boom')\n"
            "MANIFEST = replace(MANIFEST, get_routers=_boom)\n"
        ),
    }
    for when, source in breaks.items():
        _install_video_notes(tmp_path, source, version=when)
        found = _run(tmp_path)
        state, error = found["installed"]["video_notes"]
        assert state == "failed" and "boom" in error, when
        assert found["list"] == 404 and "video_notes" not in found["ids"] and "textbook" in found["ids"], when

    # Changed on the disk after it was installed.
    im.request_rollback("video_notes")
    _install_video_notes(tmp_path)
    _run(tmp_path)
    with (tmp_path / "modules/video_notes/backend/video_notes/router.py").open("a") as file:
        file.write("# changed")
    assert _run(tmp_path)["installed"] == {"video_notes": ["failed", "changed"]}

    # It ends the whole application: the next start goes on without it, until the user tries again.
    _install_video_notes(tmp_path, manifest + "\nimport os\nos._exit(3)\n", version="dies")
    with pytest.raises(AssertionError):
        _run(tmp_path)
    for _ in range(2):
        assert _run(tmp_path)["installed"] == {"video_notes": ["failed", "crashed"]}
    im._switch_off("video_notes", False)
    with pytest.raises(AssertionError):
        _run(tmp_path)


def test_the_page_can_install_change_and_undo(home: Path, tmp_path: Path) -> None:
    from fastapi.testclient import TestClient

    from backend.main import app

    client = TestClient(app, base_url="http://127.0.0.1")
    url = "/api/installed-modules"
    package = _package(home / "a")
    seen = client.post(f"{url}/inspect", data={"file_path": str(package)}).json()
    assert (seen["id"], seen["version"], seen["installed_version"]) == ("demo", "1", "")
    assert client.get(url).json() == []
    assert client.post(f"{url}/import", files={"file": package.read_bytes()}).json() == {"id": "demo"}
    assert client.get(url).json()[0]["state"] == "new"
    assert client.delete(f"{url}/demo/change").status_code == 200
    assert client.get(url).json() == []
    assert client.post(f"{url}/demo/change", json={"action": "remove"}).status_code == 404

    built_in = _files(id="quiz")
    built_in["backend/quiz/manifest.py"] = b""
    write_package(home / "b", built_in, KEY)
    for step in ("inspect", "import"):
        refused = client.post(f"{url}/{step}", data={"file_path": str(home / "b")})
        assert (refused.status_code, refused.json()["detail"]["code"]) == (400, "built_in")


def test_the_build_names_every_library_the_modules_use() -> None:
    assert {"httpx", "yaml", "sqlite3"} <= set(module_requirements())
    assert not {"torch", "whisper"} & set(module_requirements())


def test_video_notes_uses_only_what_modules_are_offered() -> None:
    src = ROOT / "frontend" / "src"
    host = (src / "moduleHost.ts").read_text(encoding="utf-8")
    offered = set(re.findall(r'^import \* as \w+ from "\./(.+)";', host, re.M))
    used = {
        target
        for path in (src / "modules" / "video_notes").rglob("*.ts*")
        for target in re.findall(
            r'^(?:import (?!type )[^;]*?|\} )from "\.\./\.\./(.+)";', path.read_text(encoding="utf-8"), re.M
        )
    }
    assert used and used - {"moduleRegistry"} <= offered
