"""Pack one module as ``build/modules/<id>-<version>.heronmod`` (``ADR-009``).

    python scripts/build_module.py video_notes

The package is not signed yet, so it is for trying out and not for publishing.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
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


def build_module(module_id: str, out_dir: Path = OUT_DIR) -> Path:
    source = ROOT / "backend" / "modules" / module_id
    description = source / "module.json"
    if not description.is_file():
        raise SystemExit(f"{description} is missing: this module cannot be packed yet")
    info = json.loads(description.read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    package = out_dir / f"{module_id}-{info['version']}.heronmod"
    with tempfile.TemporaryDirectory() as tmp:
        ui = Path(tmp) / "ui"
        build_page(module_id, ui)
        with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(description, "module.json")
            for path in sorted(source.rglob("*")):
                if path.is_file() and "__pycache__" not in path.parts and path != description:
                    archive.write(path, f"backend/{module_id}/{path.relative_to(source).as_posix()}")
            for name in ("module.js", "module.css"):
                if (ui / name).is_file():
                    archive.write(ui / name, f"ui/{name}")
    print(f"[HeronLab] Module package ready: {package} ({package.stat().st_size / 1024:.0f} KB)")
    return package


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("module")
    build_module(parser.parse_args().module)
    sys.exit(0)
