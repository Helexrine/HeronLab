"""Modules installed on their own, next to those that come with the application (``ADR-009``).

Each lives in ``<pointer dir>/modules/<id>/``:

- ``module.json``: id, name, version and the ``host_api`` it was made for
- ``backend/<id>/``: its Python package, imported as ``backend.modules.<id>``
- ``ui/module.js`` and optionally ``ui/module.css``: its page (``frontend/src/installedModules.ts``)

They are read once at the start. One that cannot be loaded is left out and the rest still starts.
Installing and removing touch only the program files, never the data of a module.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sys
import zipfile
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path, PurePosixPath
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from backend.core.config import get_pointer_file_path

if TYPE_CHECKING:
    from backend.core.module_registry import ModuleManifest

#: Raised when something a module may use is removed or changed in a way that breaks modules:
#: ``backend.core``, ``ModuleManifest`` and ``frontend/src/moduleHost.ts``.
HOST_API = 1

PACKAGE_SUFFIX = ".heronmod"
_ID = re.compile(r"[a-z][a-z0-9_]{0,39}")
_UI_FILES = {"module.js": "text/javascript", "module.css": "text/css"}
_MAX_FILES = 2000
_MAX_BYTES = 100 * 1024 * 1024


class ModulePackageError(ValueError):
    """The package cannot be installed; the message says why."""


@dataclass
class InstalledModule:
    id: str
    folder: Path
    name: dict[str, str]
    version: str
    state: str = "ready"  # "ready" | "failed" | "unused" (this build already has the module)
    error: str = ""

    def to_public_dict(self) -> dict[str, Any]:
        def url(file: str) -> str:
            path = self.folder / "ui" / file
            # A new version has a new address, so the browser does not show the page of the old one.
            stamp = path.stat().st_mtime_ns if path.is_file() else 0
            return f"/api/installed-modules/{self.id}/ui/{file}?v={stamp}" if stamp else ""

        return {
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "state": self.state,
            "error": self.error,
            "script": url("module.js"),
            "style": url("module.css"),
        }


_installed: dict[str, InstalledModule] = {}


def modules_dir() -> Path:
    return get_pointer_file_path().parent / "modules"


def _read_description(raw: bytes) -> dict[str, Any]:
    """The checked contents of a ``module.json``."""
    try:
        info = json.loads(raw.decode("utf-8"))
        module_id, version, host_api = str(info["id"]), str(info["version"]), info["host_api"]
        name = {lang: str(info["name"][lang]) for lang in ("zh", "en")}
    except (ValueError, KeyError, TypeError) as exc:
        raise ModulePackageError("module.json is missing something or cannot be read") from exc
    if not _ID.fullmatch(module_id):
        raise ModulePackageError(f"Not a module id: {module_id!r}")
    if host_api != HOST_API:
        newer = isinstance(host_api, int) and host_api > HOST_API
        raise ModulePackageError(
            f"The module needs {'a newer' if newer else 'an older'} HeronLab"
            f" (module interface {host_api}, this one offers {HOST_API})"
        )
    return {"id": module_id, "version": version, "name": name}


def _fail(module: InstalledModule, exc: BaseException) -> None:
    module.state = "failed"
    module.error = str(exc) or type(exc).__name__
    print(f"[HeronLab] Module '{module.id}' was left out: {module.error}", file=sys.stderr)


def load_installed_manifests(present: set[str]) -> list["ModuleManifest"]:
    """Manifests of the installed modules that work; ``present`` are the ids this build has."""
    import backend.modules

    _installed.clear()
    root = modules_dir()
    manifests = []
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if not folder.is_dir() or not _ID.fullmatch(folder.name):
            continue
        module = InstalledModule(folder.name, folder, {"zh": folder.name, "en": folder.name}, "")
        _installed[module.id] = module
        try:
            info = _read_description((folder / "module.json").read_bytes())
            module.name, module.version = info["name"], info["version"]
            if info["id"] != module.id:
                raise ModulePackageError(f"module.json belongs to another module: {info['id']}")
            if module.id in present:
                module.state = "unused"
                continue
            package_root = str(folder / "backend")
            if package_root not in backend.modules.__path__:
                backend.modules.__path__.append(package_root)
            manifest = import_module(f"backend.modules.{module.id}.manifest").MANIFEST
            if manifest.id != module.id:
                raise ModulePackageError(f"The manifest belongs to another module: {manifest.id}")
            manifests.append(manifest)
        except Exception as exc:  # noqa: BLE001 - whatever it is, the application has to start
            _fail(module, exc)
    return manifests


def leave_out(module_id: str, exc: BaseException) -> bool:
    """Notes that an installed module failed after it was loaded; False for a built-in one."""
    module = _installed.get(module_id)
    if module is None or module.state == "unused":
        return False
    _fail(module, exc)
    return True


def list_installed() -> list[InstalledModule]:
    return list(_installed.values())


def install_package(package: Path) -> str:
    """Unpacks a ``.heronmod`` over an earlier version; it is used from the next start. Returns its id."""
    try:
        with zipfile.ZipFile(package) as archive:
            files = [entry for entry in archive.infolist() if not entry.is_dir()]
            if len(files) > _MAX_FILES or sum(entry.file_size for entry in files) > _MAX_BYTES:
                raise ModulePackageError("The package is too large")
            names = {entry.filename for entry in files}
            if "module.json" not in names:
                raise ModulePackageError("The package has no module.json")
            module_id = _read_description(archive.read("module.json"))["id"]
            if not {f"backend/{module_id}/manifest.py", "ui/module.js"} <= names:
                raise ModulePackageError("The package is incomplete")
            for name in names:
                path = PurePosixPath(name)
                if path.is_absolute() or ".." in path.parts or re.search(r'[\\:*?"<>|]', name):
                    raise ModulePackageError(f"The package has a file in a place it may not use: {name}")
            root = modules_dir()
            new, old = root / f".{module_id}.new", root / f".{module_id}.old"
            for leftover in (new, old):
                shutil.rmtree(leftover, ignore_errors=True)
            new.mkdir(parents=True)
            archive.extractall(new)
    except zipfile.BadZipFile as exc:
        raise ModulePackageError("Not a module package") from exc
    target = root / module_id
    if target.exists():
        os.replace(target, old)
    try:
        os.replace(new, target)
    except OSError:
        if old.exists():
            os.replace(old, target)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return module_id


def remove_module(module_id: str) -> bool:
    """Deletes the program files of an installed module; its data stays."""
    folder = modules_dir() / module_id
    if not _ID.fullmatch(module_id) or not folder.is_dir():
        return False
    # Renamed first, so that a file in use leaves the module whole instead of half deleted.
    gone = folder.with_name(f".{module_id}.old")
    shutil.rmtree(gone, ignore_errors=True)
    os.replace(folder, gone)
    shutil.rmtree(gone, ignore_errors=True)
    return True


def run_command(args: list[str]) -> int:
    """``heron-backend module install <file> | remove <id> | list``, for use while HeronLab is closed."""
    local = os.environ.get("LOCALAPPDATA")
    if sys.platform == "win32" and local:
        # Where the desktop app looks (``app_local_data_dir`` in ``src-tauri/src/lib.rs``).
        os.environ.setdefault("HERON_POINTER_DIR", str(Path(local) / "com.heronlab.desktop"))
    if len(args) == 2 and args[0] == "install":
        try:
            print(f"Installed: {install_package(Path(args[1]))}")
        except (ModulePackageError, OSError) as exc:
            print(f"Not installed: {exc}", file=sys.stderr)
            return 1
        return 0
    if len(args) == 2 and args[0] == "remove":
        removed = remove_module(args[1])
        print(f"Removed: {args[1]}" if removed else f"Not installed: {args[1]}")
        return 0 if removed else 1
    if args == ["list"]:
        for path in sorted(modules_dir().glob("*/module.json")):
            try:
                print(path.parent.name, _read_description(path.read_bytes())["version"])
            except ModulePackageError as exc:
                print(path.parent.name, exc)
        return 0
    print("Usage: module install <file> | remove <id> | list", file=sys.stderr)
    return 2


router = APIRouter(prefix="/api/installed-modules", tags=["installed-modules"])


@router.get("")
def api_list_installed() -> list[dict[str, Any]]:
    return [module.to_public_dict() for module in list_installed()]


@router.get("/{module_id}/ui/{file}")
def api_ui_file(module_id: str, file: str) -> FileResponse:
    module = _installed.get(module_id)
    path = module.folder / "ui" / file if module and file in _UI_FILES else None
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="No such file")
    return FileResponse(path, media_type=_UI_FILES[file])
