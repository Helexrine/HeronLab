"""Archive helpers for user data removed from active workspace/syllabus lists."""
from __future__ import annotations

import json
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ARCHIVE_META_FILENAME = ".heron_archive.json"
ARCHIVE_STATE_FILENAME = ".heron_archive_state.json"
ARCHIVE_STATE_SCHEMA_VERSION = 1

_STANDARD_META_KEYS = {
    "module_type",
    "original_id",
    "title",
    "slug",
    "subject",
    "archived_at",
}
_TIMESTAMP_SUFFIX_RE = re.compile(r"^(?P<base>.*)_(?P<stamp>\d{8}-\d{6})(?:-(?P<seq>\d+))?$")


def _now_iso_utc() -> str:
    now = datetime.now()
    if now.tzinfo is None:
        now = now.astimezone()
    return now.astimezone(timezone.utc).isoformat(timespec="seconds")


def _strip_timestamp_suffix(name: str) -> str:
    match = _TIMESTAMP_SUFFIX_RE.match(name)
    return match.group("base") if match else name


def _timestamp_from_name(name: str) -> str:
    match = _TIMESTAMP_SUFFIX_RE.match(name)
    if not match:
        return ""
    try:
        dt = datetime.strptime(match.group("stamp"), "%Y%m%d-%H%M%S")
    except ValueError:
        return ""
    return dt.isoformat(timespec="seconds")


def move_to_archive(
    src_dir: Path,
    archive_root: Path,
    metadata: dict[str, Any] | None = None,
    state: dict[str, Any] | None = None,
) -> Path | None:
    """Move ``src_dir`` into ``archive_root`` as ``<name>_<YYYYMMDD-HHMMSS>``.

    Deleted workspaces and syllabi are archived instead of being purged. Returns
    the archived path, or ``None`` when ``src_dir`` is missing or not a
    directory. If the timestamped name is already taken, ``-2``, ``-3``, ...
    is appended. When ``metadata`` is provided, a normalized sidecar
    ``.heron_archive.json`` is written inside the archived directory. When
    ``state`` is provided, the module's database rows are kept next to it in
    ``.heron_archive_state.json`` so a later restore can bring them back.
    ``OSError`` from the move propagates so callers can abort the surrounding
    delete without touching the database.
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
    if metadata is not None or state is not None:
        try:
            _write_sidecars(target, metadata, state)
        except Exception:
            # Roll the move back when a sidecar cannot be written so callers
            # can treat the whole archive step as failed.
            try:
                remove_archive_sidecars(target)
                shutil.move(str(target), str(src))
            except Exception:
                pass
            raise
    return target


def _write_sidecars(
    archive_dir: Path,
    metadata: dict[str, Any] | None,
    state: dict[str, Any] | None,
) -> None:
    if metadata is not None:
        normalized: dict[str, Any] = {
            "module_type": str(metadata.get("module_type") or ""),
            "original_id": str(metadata.get("original_id") or ""),
            "title": str(metadata.get("title") or ""),
            "slug": str(metadata.get("slug") or ""),
            "subject": str(metadata.get("subject") or ""),
            "archived_at": str(metadata.get("archived_at") or _now_iso_utc()),
        }
        for key, value in metadata.items():
            if key not in normalized:
                normalized[key] = value
        (archive_dir / ARCHIVE_META_FILENAME).write_text(
            json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    if state is not None:
        (archive_dir / ARCHIVE_STATE_FILENAME).write_text(
            json.dumps(
                {"schema_version": ARCHIVE_STATE_SCHEMA_VERSION, "state": state},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )


def remove_archive_sidecars(directory: Path) -> None:
    """Best-effort removal of archive sidecars from a directory that is active again."""
    for name in (ARCHIVE_META_FILENAME, ARCHIVE_STATE_FILENAME):
        try:
            (Path(directory) / name).unlink(missing_ok=True)
        except OSError:
            pass


def read_archive_state(archive_dir: Path) -> dict[str, Any] | None:
    """Return the module state saved with an archive, or ``None`` for older archives.

    Raises ``ValueError`` when the file exists but cannot be used, so a restore
    stops instead of silently dropping the user's records.
    """
    path = Path(archive_dir) / ARCHIVE_STATE_FILENAME
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"{ARCHIVE_STATE_FILENAME} is unreadable: {exc}") from exc
    if not isinstance(data, dict) or not isinstance(data.get("state"), dict):
        raise ValueError(f"{ARCHIVE_STATE_FILENAME} has an unexpected structure")
    if data.get("schema_version") != ARCHIVE_STATE_SCHEMA_VERSION:
        raise ValueError(
            f"{ARCHIVE_STATE_FILENAME} has unsupported schema_version "
            f"{data.get('schema_version')!r}"
        )
    return data["state"]


def safe_resolve_archive_dir(archive_root: Path, archive_name: str) -> Path:
    """Resolve an archive entry strictly as a direct child of ``archive_root``."""
    raw = archive_name if isinstance(archive_name, str) else ""
    if (
        not raw
        or raw in (".", "..")
        or "/" in raw
        or "\\" in raw
        or ":" in raw
        or "\x00" in raw
        or Path(raw).is_absolute()
    ):
        raise ValueError(f"Invalid archive name: {archive_name!r}")
    root_resolved = Path(archive_root).resolve()
    candidate = (root_resolved / raw).resolve()
    if candidate.parent != root_resolved or candidate == root_resolved:
        raise ValueError(f"Invalid archive name: {archive_name!r}")
    return candidate


def _read_json_dict(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def read_archive_metadata(archive_dir: Path, module_type: str) -> dict[str, Any]:
    """Read archive metadata, falling back to legacy files/directory name."""
    archive_path = Path(archive_dir)
    archive_name = archive_path.name
    meta_file = _read_json_dict(archive_path / ARCHIVE_META_FILENAME)
    has_meta_file = meta_file is not None

    original_id = ""
    title = ""
    slug = ""
    subject = ""
    archived_at = ""
    extra: dict[str, Any] = {}

    if meta_file is not None:
        original_id = str(meta_file.get("original_id") or "")
        title = str(meta_file.get("title") or "")
        slug = str(meta_file.get("slug") or "")
        subject = str(meta_file.get("subject") or "")
        archived_at = str(meta_file.get("archived_at") or "")
        for key, value in meta_file.items():
            if key not in _STANDARD_META_KEYS:
                extra[key] = value
        resolved_module_type = str(module_type or meta_file.get("module_type") or "")
    else:
        resolved_module_type = str(module_type or "")
        if resolved_module_type == "syllabus":
            data = _read_json_dict(archive_path / "syllabus.json") or {}
            original_id = str(data.get("syllabus_id") or data.get("id") or "")
            title = str(data.get("title") or data.get("syllabus_title") or "")
            slug = str(data.get("slug") or "")
            subject = str(data.get("subject") or "")
            for key in ("source_file", "status", "point_count"):
                if key in data:
                    extra[key] = data[key]
            if not title:
                title = _strip_timestamp_suffix(archive_name)
        elif resolved_module_type == "quiz":
            data = _read_json_dict(archive_path / "deck.json") or {}
            original_id = str(data.get("deck_id") or data.get("id") or "")
            title = str(data.get("title") or "")
            slug = str(data.get("slug") or "")
            subject = str(data.get("subject") or "")
            for key in (
                "description",
                "question_type",
                "source_type",
                "source_ref",
                "version",
                "tags",
                "status",
                "meta",
            ):
                if key in data:
                    extra[key] = data[key]
            if not slug and not title:
                stripped = _strip_timestamp_suffix(archive_name)
                slug = stripped
                title = stripped
            elif not slug:
                slug = _strip_timestamp_suffix(archive_name)
            elif not title:
                title = slug
        elif resolved_module_type == "knowledge":
            data = _read_json_dict(archive_path / "workspace.json") or {}
            original_id = str(data.get("workspace_id") or data.get("id") or "")
            title = str(data.get("title") or "")
            slug = str(data.get("slug") or "")
            subject = str(data.get("subject") or "")
            for key in ("folder_id", "sort_order", "is_default"):
                if key in data:
                    extra[key] = data[key]
            if not slug and not title:
                stripped = _strip_timestamp_suffix(archive_name)
                slug = stripped
                title = stripped
            elif not slug:
                slug = _strip_timestamp_suffix(archive_name)
            elif not title:
                title = slug
        else:
            data = _read_json_dict(archive_path / "state.json") or {}
            original_id = str(data.get("workspace_id") or data.get("id") or "")
            title = str(data.get("title") or "")
            slug = str(data.get("slug") or "")
            subject = str(data.get("subject") or "")
            state_meta = data.get("meta")
            if isinstance(state_meta, dict):
                extra["meta"] = state_meta
            if "status" in data:
                extra["status"] = data["status"]
            if not slug and not title:
                stripped = _strip_timestamp_suffix(archive_name)
                slug = stripped
                title = stripped
            elif not slug:
                slug = _strip_timestamp_suffix(archive_name)
            elif not title:
                title = slug
        archived_at = _timestamp_from_name(archive_name)
        if not archived_at:
            try:
                mtime = archive_path.stat().st_mtime
                archived_at = datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat(
                    timespec="seconds"
                )
            except OSError:
                archived_at = ""

    if not title:
        title = _strip_timestamp_suffix(archive_name)
    if not archived_at and meta_file is not None:
        try:
            mtime = archive_path.stat().st_mtime
            archived_at = datetime.fromtimestamp(mtime, tz=timezone.utc).isoformat(
                timespec="seconds"
            )
        except OSError:
            archived_at = ""

    return {
        "archive_name": archive_name,
        "archive_path": str(archive_path),
        "module_type": resolved_module_type,
        "original_id": original_id,
        "title": title,
        "slug": slug,
        "subject": subject,
        "archived_at": archived_at,
        "has_meta_file": has_meta_file,
        "extra": extra,
    }


def list_archives(archive_root: Path, module_type: str) -> list[dict[str, Any]]:
    """List archived directories for ``module_type``, newest first."""
    root = Path(archive_root)
    if not root.is_dir():
        return []
    items: list[dict[str, Any]] = []
    try:
        children = list(root.iterdir())
    except OSError:
        return []
    for child in children:
        if not child.is_dir():
            continue
        items.append(read_archive_metadata(child, module_type))
    items.sort(
        key=lambda item: (str(item.get("archived_at") or ""), str(item.get("archive_name") or "")),
        reverse=True,
    )
    return items
