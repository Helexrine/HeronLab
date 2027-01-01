"""The ``.heronmod`` package: a zip whose files are listed with their hashes, and the list is signed.

- ``module.json``: id, name, version, ``host_api`` and ``data_version``
- ``backend/<id>/`` and ``ui/module.js`` (``ui/module.css``)
- ``files.json``: the SHA-256 of every file above
- ``files.sig``: Ed25519 signature of ``files.json``, in base64

An installed module keeps all of them, so it is checked again at every start (``ADR-009``).
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sys
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

#: Raised when something a module may use is removed or changed in a way that breaks modules:
#: ``backend.core``, ``ModuleManifest`` and ``frontend/src/moduleHost.ts``.
HOST_API = 1

#: Public halves of the keys packages are signed with (``scripts/module_key.py``). The private
#: half stays on the maintainer's computer.
TRUSTED_KEYS: tuple[str, ...] = ("s5M++7tv7FFdFvuE359t87xS4tIX7EgJEV3BxDwu5Ro=",)

MODULE_ID = re.compile(r"[a-z][a-z0-9_]{0,39}")
FILES, SIGNATURE = "files.json", "files.sig"
_SIGNED_PREFIX = b"heronmod 1\n"
_MAX_FILES = 2000
_MAX_BYTES = 100 * 1024 * 1024


class ModulePackageError(ValueError):
    """The module cannot be used. ``code`` picks the text shown (``modules.install.error.*``)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def read_description(raw: bytes) -> dict[str, Any]:
    """The checked contents of a ``module.json``."""
    try:
        info = json.loads(raw.decode("utf-8"))
        module_id, version, host_api = str(info["id"]), str(info["version"]), info["host_api"]
        name = {lang: str(info["name"][lang]) for lang in ("zh", "en")}
        data_version = int(info.get("data_version", 1))
    except (ValueError, KeyError, TypeError) as exc:
        raise ModulePackageError("damaged", "module.json is missing something or cannot be read") from exc
    if not MODULE_ID.fullmatch(module_id):
        raise ModulePackageError("damaged", f"Not a module id: {module_id!r}")
    if host_api != HOST_API:
        newer = isinstance(host_api, int) and host_api > HOST_API
        raise ModulePackageError(
            "needs_new_app" if newer else "needs_new_module",
            f"The module needs {'a newer' if newer else 'an older'} HeronLab"
            f" (module interface {host_api}, this one offers {HOST_API})",
        )
    return {"id": module_id, "version": version, "name": name, "data_version": data_version}


def _trusted_keys() -> tuple[str, ...]:
    # Tests sign with a key of their own. The packaged application never looks at this.
    extra = "" if getattr(sys, "frozen", False) else os.environ.get("HERON_MODULE_TEST_KEY", "")
    return (*TRUSTED_KEYS, *([extra] if extra else []))


def _check_signature(listing: bytes, signature: bytes) -> None:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    for key in _trusted_keys():
        try:
            Ed25519PublicKey.from_public_bytes(base64.b64decode(key)).verify(
                base64.b64decode(signature, validate=True), _SIGNED_PREFIX + listing
            )
            return
        except (InvalidSignature, ValueError):
            continue
    raise ModulePackageError("signature", "The signature does not match: the module is not from HeronLab")


def check_files(files: dict[str, bytes]) -> dict[str, Any]:
    """Checks signature, hashes and contents of a whole module; returns its description."""
    if FILES not in files or SIGNATURE not in files:
        raise ModulePackageError("signature", "The module is not signed")
    _check_signature(files[FILES], files[SIGNATURE])
    found = {
        name: hashlib.sha256(data).hexdigest()
        for name, data in files.items()
        if name not in (FILES, SIGNATURE)
    }
    if found != json.loads(files[FILES]):
        raise ModulePackageError("changed", "The files of the module were changed after it was signed")
    info = read_description(files.get("module.json", b""))
    if not {f"backend/{info['id']}/manifest.py", "ui/module.js"} <= files.keys():
        raise ModulePackageError("damaged", "The module is incomplete")
    return info


def read_package(package: Path) -> tuple[dict[str, Any], dict[str, bytes]]:
    """Description and files of a ``.heronmod`` that may be installed."""
    try:
        with zipfile.ZipFile(package) as archive:
            entries = [entry for entry in archive.infolist() if not entry.is_dir()]
            if len(entries) > _MAX_FILES or sum(entry.file_size for entry in entries) > _MAX_BYTES:
                raise ModulePackageError("damaged", "The package is too large")
            for entry in entries:
                path = PurePosixPath(entry.filename)
                if path.is_absolute() or ".." in path.parts or re.search(r'[\\:*?"<>|]', entry.filename):
                    raise ModulePackageError(
                        "damaged", f"The package has a file in a place it may not use: {entry.filename}"
                    )
            files = {entry.filename: archive.read(entry) for entry in entries}
    except FileNotFoundError as exc:
        raise ModulePackageError("not_a_package", "File not found") from exc
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError) as exc:
        raise ModulePackageError("not_a_package", "Not a module package") from exc
    return check_files(files), files


def read_folder(folder: Path) -> dict[str, bytes]:
    return {
        path.relative_to(folder).as_posix(): path.read_bytes()
        for path in folder.rglob("*")
        if path.is_file()
    }


def write_package(package: Path, files: dict[str, bytes], private_key: Any) -> None:
    """Signs the files with an ``Ed25519PrivateKey`` and writes the package."""
    listing = json.dumps(
        {name: hashlib.sha256(data).hexdigest() for name, data in sorted(files.items())}, indent=1
    ).encode()
    signature = base64.b64encode(private_key.sign(_SIGNED_PREFIX + listing))
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in {**files, FILES: listing, SIGNATURE: signature}.items():
            archive.writestr(name, data)
