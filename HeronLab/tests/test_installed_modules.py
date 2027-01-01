"""Modules installed on their own: packages that are refused, and the app around a broken module."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

from backend.core import installed_modules as im

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "backend" / "modules" / "video_notes"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("HERON_POINTER_DIR", str(tmp_path))
    return tmp_path


def _package(path: Path, *, drop: str = "", extra: dict[str, str] | None = None, **info) -> Path:
    files = {
        "module.json": json.dumps(
            {"id": "demo", "name": {"zh": "演示", "en": "Demo"}, "version": "1", "host_api": im.HOST_API, **info}
        ),
        "backend/demo/__init__.py": "",
        "backend/demo/manifest.py": "MANIFEST = None",
        "ui/module.js": "export default null;",
        **(extra or {}),
    }
    with zipfile.ZipFile(path, "w") as archive:
        for name, text in files.items():
            if name != drop:
                archive.writestr(name, text)
    return path


def test_install_replaces_the_old_version_and_remove_leaves_nothing(home: Path) -> None:
    assert im.install_package(_package(home / "a", extra={"backend/demo/old.py": ""})) == "demo"
    folder = im.modules_dir() / "demo"
    assert (folder / "backend/demo/old.py").is_file()
    im.install_package(_package(home / "b", version="2"))
    assert json.loads((folder / "module.json").read_text(encoding="utf-8"))["version"] == "2"
    assert not (folder / "backend/demo/old.py").exists()
    assert im.remove_module("demo") and not im.remove_module("demo") and not im.remove_module("../demo")
    assert list(im.modules_dir().iterdir()) == []


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"id": "../x"}, "Not a module id"),
        ({"host_api": im.HOST_API + 1}, "needs a newer HeronLab"),
        ({"host_api": im.HOST_API - 1}, "needs an older HeronLab"),
        ({"name": "Demo"}, "module.json"),
        ({"drop": "module.json"}, "no module.json"),
        ({"drop": "ui/module.js"}, "incomplete"),
        ({"extra": {"../evil.py": ""}}, "may not use"),
        ({"extra": {"C:/evil.py": ""}}, "may not use"),
    ],
)
def test_a_bad_package_is_refused_and_the_installed_one_stays(home: Path, change: dict, reason: str) -> None:
    im.install_package(_package(home / "good"))
    with pytest.raises(im.ModulePackageError, match=reason):
        im.install_package(_package(home / "bad", **change))
    assert [p.name for p in im.modules_dir().iterdir()] == ["demo"]
    assert not (home / "evil.py").exists()


def test_a_file_that_is_no_package_is_refused(home: Path) -> None:
    (home / "x").write_text("no zip")
    with pytest.raises(im.ModulePackageError, match="Not a module package"):
        im.install_package(home / "x")


_PROBE = """
import json
from fastapi.testclient import TestClient
from backend.main import app
client = TestClient(app, base_url="http://127.0.0.1")
installed = client.get("/api/installed-modules").json()
print(json.dumps({
    "ids": [m["id"] for m in client.get("/api/health").json()["modules"]],
    "installed": {m["id"]: [m["state"], m["error"]] for m in installed},
    "list": client.get("/api/modules/video_notes/workspaces").status_code,
    "page": [client.get(m["script"]).status_code for m in installed if m["script"]],
}))
"""


def _run(tmp_path: Path) -> dict:
    env = {**os.environ, "PYTHONPATH": str(tmp_path), "HERON_DATA_ROOT": str(tmp_path / "data"),
           "HERON_POINTER_DIR": str(tmp_path)}
    result = subprocess.run(
        [sys.executable, "-c", _PROBE], cwd=tmp_path, env=env, capture_output=True, text=True, timeout=120
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.splitlines()[-1])


def _install_video_notes(tmp_path: Path) -> Path:
    folder = tmp_path / "modules" / "video_notes"
    shutil.copytree(MODULE, folder / "backend" / "video_notes", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(MODULE / "module.json", folder)
    (folder / "ui").mkdir()
    (folder / "ui" / "module.js").write_text("export default null;")
    return folder


def test_video_notes_works_from_its_own_folder_and_a_broken_one_stops_nothing(tmp_path: Path) -> None:
    shutil.copytree(ROOT / "backend", tmp_path / "backend", ignore=shutil.ignore_patterns("__pycache__"))
    folder = _install_video_notes(tmp_path)
    found = _run(tmp_path)
    assert found["installed"] == {"video_notes": ["unused", ""]} and found["list"] == 200

    shutil.rmtree(tmp_path / "backend" / "modules" / "video_notes")
    found = _run(tmp_path)
    assert found["installed"] == {"video_notes": ["ready", ""]}
    assert found["list"] == 200 and found["page"] == [200] and "video_notes" in found["ids"]

    package = folder / "backend" / "video_notes"
    manifest = (package / "manifest.py").read_text(encoding="utf-8")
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
        (package / "manifest.py").write_text(source, encoding="utf-8")
        found = _run(tmp_path)
        state, error = found["installed"]["video_notes"]
        assert state == "failed" and "boom" in error, when
        assert found["list"] == 404 and "video_notes" not in found["ids"] and "textbook" in found["ids"], when


def test_the_build_names_every_library_the_modules_use() -> None:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        from build_sidecar import module_requirements
    finally:
        sys.path.pop(0)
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
