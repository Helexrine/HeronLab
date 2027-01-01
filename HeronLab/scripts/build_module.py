"""Pack modules as ``build/modules/<id>-<version>.heronmod`` (``ADR-009``).

    python scripts/build_module.py video_notes quiz
    python scripts/build_module.py all

The package is signed with the key made by ``scripts/module_key.py``, which only the maintainer has.
"""
from __future__ import annotations

import argparse
import importlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from backend.core.module_package import TRUSTED_KEYS, write_package  # noqa: E402
from backend.modules.builtin import BUILTIN_MODULE_IDS  # noqa: E402
from module_key import KEY_FILE, load_key, public_key  # noqa: E402

FRONTEND = ROOT / "frontend"
OUT_DIR = ROOT / "build" / "modules"


def build_page(module_id: str, out: Path) -> None:
    npx = shutil.which("npx")
    if npx is None:
        raise SystemExit("Node.js is needed to build the page")
    env = {**os.environ, "HERON_MODULE": module_id, "HERON_MODULE_OUT": str(out)}
    subprocess.run([npx, "vite", "build", "-c", "vite.module.config.ts"], cwd=FRONTEND, env=env, check=True)
    offered = set(re.findall(r'^  "?([\w/-]+)"?(?::|,$)', _shared_block(), re.M))
    used = set(re.findall(r'__heronHost\[?\.?"?([\w/-]+)', (out / "module.js").read_text(encoding="utf-8")))
    if missing := used - offered:
        raise SystemExit(f"Add to frontend/src/moduleHost.ts: {', '.join(sorted(missing))}")


def _shared_block() -> str:
    source = (FRONTEND / "src" / "moduleHost.ts").read_text(encoding="utf-8")
    return source[source.index("const SHARED = {") : source.index("\n};")] + "\n"


def backend_files(module_id: str, version: str = "") -> dict[str, bytes]:
    """The description and the backend of a module, by their path in the package."""
    source = ROOT / "backend" / "modules" / module_id
    description = source / "module.json"
    if not description.is_file():
        raise SystemExit(f"{description} is missing: this module cannot be packed yet")
    manifest = importlib.import_module(f"backend.modules.{module_id}.manifest").MANIFEST
    info = {**json.loads(description.read_text(encoding="utf-8")), "data_version": manifest.data_version}
    if version:
        info["version"] = version
    files = {"module.json": json.dumps(info, ensure_ascii=False, indent=2).encode()}
    for path in sorted(source.rglob("*")):
        if path.is_file() and "__pycache__" not in path.parts and path != description:
            files[f"backend/{module_id}/{path.relative_to(source).as_posix()}"] = path.read_bytes()
    return files


def build_module(module_id: str, private_key: Any, out_dir: Path = OUT_DIR, version: str = "") -> Path:
    files = backend_files(module_id, version)
    with tempfile.TemporaryDirectory() as tmp:
        build_page(module_id, Path(tmp))
        for name in ("module.js", "module.css"):
            if (Path(tmp) / name).is_file():
                files[f"ui/{name}"] = (Path(tmp) / name).read_bytes()
    out_dir.mkdir(parents=True, exist_ok=True)
    package = out_dir / f"{module_id}-{json.loads(files['module.json'])['version']}.heronmod"
    write_package(package, files, private_key)
    print(f"[HeronLab] Module package ready: {package} ({package.stat().st_size / 1024:.0f} KB)")
    return package


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("modules", nargs="+", metavar="module", help="module ids, or all")
    parser.add_argument("--key", type=Path, default=KEY_FILE, help="private key (default: %(default)s)")
    parser.add_argument("--version", default="", help="instead of the one in module.json, to try an upgrade")
    args = parser.parse_args()
    key = load_key(args.key)
    if public_key(key) not in TRUSTED_KEYS:
        raise SystemExit(f"{args.key} is not one of TRUSTED_KEYS in backend/core/module_package.py")
    for name in BUILTIN_MODULE_IDS if args.modules == ["all"] else args.modules:
        build_module(name, key, version=args.version)
