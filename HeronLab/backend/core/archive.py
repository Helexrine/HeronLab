"""Archive helpers for user data removed from active workspace/syllabus lists."""
from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path


def move_to_archive(src_dir: Path, archive_root: Path) -> Path | None:
    """Move ``src_dir`` into ``archive_root`` as ``<name>_<YYYYMMDD-HHMMSS>``.

    Deleted workspaces and syllabi are archived instead of being purged. Returns
    the archived path, or ``None`` when ``src_dir`` is missing or not a
    directory. If the timestamped name is already taken, ``-2``, ``-3``, ...
    is appended. ``OSError`` from the move propagates so callers can abort the
    surrounding delete without touching the database.
    """
    src = Path(src_dir)
    if not src.is_dir():
        return None
    archive = Path(archive_root)
    archive.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    base = f"{src.name}_{stamp}"
    target = archive / base
    suffix = 2
    while target.exists():
        target = archive / f"{base}-{suffix}"
        suffix += 1
    shutil.move(str(src), str(target))
    return target
