"""Modules installed on their own, next to those that come with the application (``ADR-009``).

``<pointer dir>/modules/`` holds:

- ``<id>/``: the module in use, unpacked from its package (``module_package.py``). Its
  ``backend/<id>/`` is imported as ``backend.modules.<id>``, its ``ui/`` is the page
- ``.previous/<id>/``: the version before it, to go back to
- ``.pending/``: what the user asked for; done at the next start, as running code cannot be
  exchanged safely
- ``.starting``: the module being started right now. Still there at the next start, it means that
  the application died there, so that module is switched off (``.off.json``)

A module that cannot be loaded is left out and the rest still starts. Nothing here touches the
data of a module. Installing is for the user alone: no agent tool may offer it.
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from importlib import import_module
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterator, Literal

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from backend.core.config import get_pointer_file_path
from backend.core.module_package import (
    MODULE_ID,
    ModulePackageError,
    check_files,
    read_description,
    read_folder,
    read_package,
)

if TYPE_CHECKING:
    from backend.core.module_registry import ModuleManifest

_UI_FILES = {"module.js": "text/javascript", "module.css": "text/css"}


@dataclass
class InstalledModule:
    id: str
    folder: Path
    name: dict[str, str]
    version: str
    # "unused": this build already has the module; "new": it is there from the next start.
    state: Literal["ready", "failed", "unused", "new"] = "ready"
    error: str = ""
    error_code: str = ""

    def pending(self) -> dict[str, str] | None:
        if self.error_code == "crashed" and self.id not in _switched_off():
            return {"action": "retry", "version": ""}
        return _pending(self.id)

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
            "error_code": self.error_code,
            "previous_version": _version_in(modules_dir() / ".previous" / self.id),
            "pending": self.pending(),
            "script": url("module.js"),
            "style": url("module.css"),
        }


_installed: dict[str, InstalledModule] = {}
#: The ids this build has itself.
_built_in: set[str] = set()
#: Only the application itself watches for modules that end it, not e.g. an MCP server beside it.
_watching = False


def modules_dir() -> Path:
    return get_pointer_file_path().parent / "modules"


def _version_in(folder: Path) -> str:
    try:
        return str(json.loads((folder / "module.json").read_bytes())["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return ""


def _name_in(folder: Path) -> dict[str, str]:
    """Also for a module that cannot be used, so that its card has its name."""
    try:
        name = json.loads((folder / "module.json").read_bytes())["name"]
        return {lang: str(name[lang]) for lang in ("zh", "en")}
    except (OSError, ValueError, KeyError, TypeError):
        return {"zh": folder.name, "en": folder.name}


# ---- What happens at the next start ----
Action = Literal["install", "rollback", "remove"]


def _pending(module_id: str) -> dict[str, str] | None:
    """The change that waits for the next start, with the version it leads to."""
    root = modules_dir()
    try:
        action = json.loads((root / ".pending" / f"{module_id}.json").read_bytes())["action"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    source = {"install": ".pending", "rollback": ".previous"}.get(action)
    return {"action": action, "version": _version_in(root / source / module_id) if source else ""}


def _set_pending(module_id: str, action: Action) -> None:
    waiting = modules_dir() / ".pending"
    waiting.mkdir(parents=True, exist_ok=True)
    (waiting / f"{module_id}.json").write_text(json.dumps({"action": action}), encoding="utf-8")


def cancel_pending(module_id: str) -> None:
    waiting = modules_dir() / ".pending"
    (waiting / f"{module_id}.json").unlink(missing_ok=True)
    shutil.rmtree(waiting / module_id, ignore_errors=True)


def install_package(package: Path) -> str:
    """Checks a ``.heronmod`` and unpacks it for the next start. Returns its id."""
    info, files = read_package(package)
    module_id = info["id"]
    _refuse_newer_data(module_id, info["data_version"])
    cancel_pending(module_id)
    folder = modules_dir() / ".pending" / module_id
    for name, data in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    check_files(read_folder(folder))
    _set_pending(module_id, "install")
    return module_id


def request_rollback(module_id: str) -> None:
    previous = modules_dir() / ".previous" / module_id
    if not previous.is_dir():
        raise ModulePackageError("no_previous", "There is no earlier version to go back to")
    info = check_files(read_folder(previous))
    _refuse_newer_data(module_id, info["data_version"])
    cancel_pending(module_id)
    _set_pending(module_id, "rollback")


def request_removal(module_id: str) -> None:
    cancel_pending(module_id)
    if (modules_dir() / module_id).is_dir():
        _set_pending(module_id, "remove")


def _refuse_newer_data(module_id: str, data_version: int) -> None:
    from backend.core.db import get_db

    refuse_newer_data(get_db().module_data_version(module_id), data_version)


def refuse_newer_data(recorded: int, data_version: int) -> None:
    if recorded > data_version:
        raise ModulePackageError(
            "data_too_new", f"The data was already changed for a newer version ({recorded} > {data_version})"
        )


def _move(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    os.replace(source, target)


def _delete(folder: Path) -> None:
    """Renamed first, so that a file in use leaves the module whole instead of half deleted."""
    if folder.is_dir():
        gone = modules_dir() / ".pending" / f"{folder.name}.gone"
        shutil.rmtree(gone, ignore_errors=True)
        _move(folder, gone)
        shutil.rmtree(gone, ignore_errors=True)


def _carry_out(module_id: str, action: str) -> None:
    """Each step may have been done already by a start that was cut off."""
    root = modules_dir()
    used, previous = root / module_id, root / ".previous" / module_id
    request = root / ".pending" / f"{module_id}.json"
    swap = root / ".pending" / f"{module_id}.swap"
    if action == "install":
        new = root / ".pending" / module_id
        if new.is_dir():
            if used.is_dir():
                if _version_in(used) == _version_in(new):
                    _delete(used)
                else:
                    _delete(previous)
                    _move(used, previous)
            _move(new, used)
    elif action == "rollback":
        if previous.is_dir():
            if used.is_dir():
                _move(used, swap)
            _move(previous, used)
    elif action == "remove":
        _delete(used)
        _delete(previous)
    request.unlink(missing_ok=True)
    if swap.is_dir():
        _move(swap, previous)


def begin_start() -> None:
    """Before the modules are loaded: notes a crash of the last start and does what is pending."""
    global _watching
    root = modules_dir()
    if not root.is_dir():
        return
    _watching = True
    mark = root / ".starting"
    if mark.is_file():
        module_id = mark.read_text(encoding="utf-8").strip()
        if MODULE_ID.fullmatch(module_id):
            _switch_off(module_id, True)
        mark.unlink(missing_ok=True)
    waiting = root / ".pending"
    for swap in waiting.glob("*.swap"):
        if not (waiting / f"{swap.stem}.json").exists() and not (root / ".previous" / swap.stem).exists():
            _move(swap, root / ".previous" / swap.stem)
    for request in sorted(waiting.glob("*.json")):
        pending = _pending(request.stem)
        if pending is None or not MODULE_ID.fullmatch(request.stem):
            continue
        try:
            _carry_out(request.stem, pending["action"])
            _switch_off(request.stem, False)
        except OSError as exc:  # a file in use; tried again at the next start
            print(f"[HeronLab] Module '{request.stem}' could not be changed: {exc}", file=sys.stderr)


def _switched_off() -> set[str]:
    try:
        return set(json.loads((modules_dir() / ".off.json").read_bytes()))
    except (OSError, ValueError, TypeError):
        return set()


def _switch_off(module_id: str, off: bool) -> None:
    before = _switched_off()
    after = before | {module_id} if off else before - {module_id}
    if after != before:
        (modules_dir() / ".off.json").write_text(json.dumps(sorted(after)), encoding="utf-8")


@contextmanager
def starting(module_id: str) -> Iterator[None]:
    """Around each step of starting a module, so that the next start knows where this one died."""
    if not _watching or module_id in _built_in:
        yield
        return
    mark = modules_dir() / ".starting"
    mark.write_text(module_id, encoding="utf-8")
    try:
        yield
    finally:
        mark.unlink(missing_ok=True)


# ---- Loading ----
def _fail(module: InstalledModule, exc: BaseException) -> None:
    module.state = "failed"
    module.error = str(exc) or type(exc).__name__
    module.error_code = getattr(exc, "code", "") if isinstance(exc, ModulePackageError) else ""
    print(f"[HeronLab] Module '{module.id}' was left out: {module.error}", file=sys.stderr)


def load_installed_manifests(present: set[str]) -> list["ModuleManifest"]:
    """Manifests of the installed modules that work; ``present`` are the ids this build has."""
    import backend.modules

    _installed.clear()
    _built_in.clear()
    _built_in.update(present)
    root = modules_dir()
    switched_off = _switched_off()
    manifests = []
    for folder in sorted(root.iterdir()) if root.is_dir() else []:
        if not folder.is_dir() or not MODULE_ID.fullmatch(folder.name):
            continue
        module = InstalledModule(folder.name, folder, _name_in(folder), _version_in(folder))
        _installed[module.id] = module
        try:
            if module.id in present:
                module.state = "unused"
                continue
            if check_files(read_folder(folder))["id"] != module.id:
                raise ModulePackageError("damaged", "The folder holds another module")
            if module.id in switched_off:
                raise ModulePackageError("crashed", "HeronLab stopped while it was starting this module")
            # Compiled files beside the module would not be in its signed list.
            sys.dont_write_bytecode = True
            package_root = str(folder / "backend")
            if package_root not in backend.modules.__path__:
                backend.modules.__path__.append(package_root)
            with starting(module.id):
                manifest = import_module(f"backend.modules.{module.id}.manifest").MANIFEST
            if manifest.id != module.id:
                raise ModulePackageError("damaged", f"The manifest belongs to another module: {manifest.id}")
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


def is_built_in(module_id: str) -> bool:
    return module_id in _built_in


def list_installed() -> list[InstalledModule]:
    """Those of this start, and those that are there from the next one."""
    out = list(_installed.values())
    for request in sorted((modules_dir() / ".pending").glob("*.json")):
        folder = request.with_suffix("")
        if request.stem in _installed or not folder.is_dir():
            continue
        try:
            info = read_description((folder / "module.json").read_bytes())
        except (OSError, ModulePackageError):
            continue
        out.append(InstalledModule(info["id"], folder, info["name"], info["version"], "new"))
    return out


# ---- API ----
router = APIRouter(prefix="/api/installed-modules", tags=["installed-modules"])


class ChangePayload(BaseModel):
    # "retry": a module that was switched off after a crash
    action: Literal["rollback", "remove", "retry"]


@contextmanager
def _refusals() -> Iterator[None]:
    try:
        yield
    except ModulePackageError as exc:
        raise HTTPException(status_code=400, detail={"code": exc.code, "message": str(exc)}) from exc


@contextmanager
def _chosen_file(file: UploadFile | None, file_path: str) -> Iterator[Path]:
    """The desktop app names a file, a browser sends it."""
    if file is None:
        yield Path(file_path)
        return
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "package"
        with path.open("wb") as out:
            shutil.copyfileobj(file.file, out)
        yield path


def _require(module_id: str) -> InstalledModule:
    for module in list_installed():
        if module.id == module_id:
            return module
    raise HTTPException(status_code=404, detail="Module not found")


@router.get("")
def api_list_installed() -> list[dict[str, Any]]:
    return [module.to_public_dict() for module in list_installed()]


@router.post("/inspect")
def api_inspect(file: UploadFile | None = File(None), file_path: str = Form("")) -> dict[str, Any]:
    """What a package holds, shown before the user confirms."""
    with _refusals(), _chosen_file(file, file_path) as path:
        info, _files = read_package(path)
        if is_built_in(info["id"]):
            raise ModulePackageError("built_in", "This build already has the module")
        _refuse_newer_data(info["id"], info["data_version"])
    return {**info, "installed_version": _version_in(modules_dir() / info["id"])}


@router.post("/import")
def api_import(file: UploadFile | None = File(None), file_path: str = Form("")) -> dict[str, Any]:
    with _refusals(), _chosen_file(file, file_path) as path:
        if is_built_in(read_package(path)[0]["id"]):
            raise ModulePackageError("built_in", "This build already has the module")
        return {"id": install_package(path)}


@router.post("/{module_id}/change")
def api_change(module_id: str, payload: ChangePayload) -> dict[str, Any]:
    """Happens at the next start; until then it can be taken back."""
    _require(module_id)
    with _refusals():
        if payload.action == "rollback":
            request_rollback(module_id)
        elif payload.action == "remove":
            request_removal(module_id)
        else:
            _switch_off(module_id, False)
    return {"ok": True}


@router.delete("/{module_id}/change")
def api_cancel_change(module_id: str) -> dict[str, Any]:
    module = _require(module_id)
    cancel_pending(module_id)
    if module.error_code == "crashed":
        _switch_off(module_id, True)
    return {"ok": True}


@router.get("/{module_id}/ui/{file}")
def api_ui_file(module_id: str, file: str) -> FileResponse:
    module = _installed.get(module_id)
    path = module.folder / "ui" / file if module and file in _UI_FILES else None
    if path is None or not path.is_file():
        raise HTTPException(status_code=404, detail="No such file")
    return FileResponse(path, media_type=_UI_FILES[file])
