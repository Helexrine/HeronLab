"""Archive the active changelog entry into a released version and update its index."""
from __future__ import annotations

import argparse
import os
import re
import sys
import tempfile
from datetime import date
from pathlib import Path
from typing import Sequence

DEFAULT_CHANGELOG_DIR = (
    Path(__file__).resolve().parents[1] / "agents_documents" / "changelog"
)
UNRELEASED_TEMPLATE = "# Unreleased\n\n## [Unreleased]\n\n（暂无未发布变更）\n"
ALLOWED_SECTIONS = ("Added", "Changed", "Fixed", "Removed")
_VERSION_RE = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-[0-9A-Za-z.-]+)?$"
)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_UNRELEASED_HEADING_RE = re.compile(
    r"^## \[Unreleased\](?:\s*-\s*\d{4}-\d{2}-\d{2})?\s*$"
)
_SECTION_RE = re.compile(r"^###\s+(.+?)\s*$")


class ReleaseChangelogError(ValueError):
    """Raised when the changelog cannot be archived safely."""


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(
        dir=path.parent, prefix=f".{path.name}.", suffix=".tmp"
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        os.replace(temp_name, path)
    except BaseException:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass
        raise


def _validate_version(version: str) -> None:
    if not _VERSION_RE.fullmatch(version):
        raise ReleaseChangelogError(
            f"invalid version {version!r}; expected MAJOR.MINOR.PATCH"
        )


def _validate_date(release_date: str) -> None:
    if not _DATE_RE.fullmatch(release_date):
        raise ReleaseChangelogError(
            f"invalid release date {release_date!r}; expected YYYY-MM-DD"
        )
    try:
        date.fromisoformat(release_date)
    except ValueError as exc:
        raise ReleaseChangelogError(
            f"invalid release date {release_date!r}; expected YYYY-MM-DD"
        ) from exc


def _build_archive(version: str, release_date: str, unreleased_text: str) -> str:
    lines = unreleased_text.splitlines()
    if not lines or lines[0].strip() != "# Unreleased":
        raise ReleaseChangelogError(
            "UNRELEASED.md must start with the '# Unreleased' heading"
        )

    heading_indexes = [
        index
        for index, line in enumerate(lines)
        if _UNRELEASED_HEADING_RE.match(line)
    ]
    if len(heading_indexes) != 1:
        raise ReleaseChangelogError(
            "UNRELEASED.md must contain exactly one '## [Unreleased]' heading"
        )
    start = heading_indexes[0]

    current_section: str | None = None
    has_entry = False
    for line in lines[start + 1 :]:
        if line.startswith("## ["):
            raise ReleaseChangelogError(
                "UNRELEASED.md must not contain a released-version heading"
            )
        section_match = _SECTION_RE.match(line)
        if section_match:
            section_name = section_match.group(1)
            if section_name not in ALLOWED_SECTIONS:
                allowed = ", ".join(ALLOWED_SECTIONS)
                raise ReleaseChangelogError(
                    f"unsupported changelog section {section_name!r}; allowed: {allowed}"
                )
            current_section = section_name
            continue
        if line.startswith("- "):
            if current_section is None:
                raise ReleaseChangelogError(
                    "changelog entries must appear under Added/Changed/Fixed/Removed"
                )
            if line[2:].strip():
                has_entry = True

    if not has_entry:
        raise ReleaseChangelogError("UNRELEASED.md has no changelog entries")

    body = lines[start + 1 :]
    while body and not body[0].strip():
        body.pop(0)
    while body and not body[-1].strip():
        body.pop()

    archive_lines = [
        f"# HeronLab {version}",
        "",
        f"## [{version}] - {release_date}",
        "",
        *body,
    ]
    return "\n".join(archive_lines) + "\n"


def _render_index(index_text: str, version: str, release_date: str) -> str:
    lines = index_text.splitlines()
    heading_index = next(
        (
            index
            for index, line in enumerate(lines)
            if line.strip() == "## 已发布版本"
        ),
        None,
    )
    if heading_index is None:
        raise ReleaseChangelogError("CHANGELOG.md is missing '## 已发布版本'")

    table_index = next(
        (
            index
            for index in range(heading_index + 1, len(lines))
            if lines[index].lstrip().startswith("|")
        ),
        None,
    )
    if table_index is None or table_index + 1 >= len(lines):
        raise ReleaseChangelogError(
            "CHANGELOG.md is missing the release index table"
        )

    header_cells = [
        cell.strip()
        for cell in lines[table_index].strip().strip("|").split("|")
    ]
    if not {"版本", "发布日期", "完整记录"}.issubset(header_cells):
        raise ReleaseChangelogError(
            "release index table must have 版本 / 发布日期 / 完整记录 columns"
        )

    separator_cells = [
        cell.strip()
        for cell in lines[table_index + 1].strip().strip("|").split("|")
    ]
    if not separator_cells or not all(
        re.fullmatch(r":?-{3,}:?", cell) for cell in separator_cells
    ):
        raise ReleaseChangelogError(
            "release index table has an invalid separator row"
        )

    link_marker = f"releases/{version}.md"
    if any(link_marker in line for line in lines[table_index:]):
        raise ReleaseChangelogError(
            f"version {version} already exists in the changelog index"
        )

    row = f"| {version} | {release_date} | [{link_marker}]({link_marker}) |"
    new_lines = [*lines[: table_index + 2], row, *lines[table_index + 2 :]]
    return "\n".join(new_lines).rstrip() + "\n"


def archive_release(
    version: str,
    release_date: str | None = None,
    changelog_dir: Path | None = None,
) -> Path:
    """Archive UNRELEASED.md as releases/<version>.md and update the index."""
    resolved_date = release_date or date.today().isoformat()
    _validate_version(version)
    _validate_date(resolved_date)

    root = Path(changelog_dir) if changelog_dir is not None else DEFAULT_CHANGELOG_DIR
    index_path = root / "CHANGELOG.md"
    unreleased_path = root / "UNRELEASED.md"
    release_path = root / "releases" / f"{version}.md"

    if not index_path.is_file():
        raise ReleaseChangelogError(f"missing changelog index: {index_path}")
    if not unreleased_path.is_file():
        raise ReleaseChangelogError(f"missing active changelog: {unreleased_path}")
    if release_path.exists():
        raise ReleaseChangelogError(
            f"release archive already exists: {release_path}"
        )

    index_original = index_path.read_text(encoding="utf-8-sig")
    unreleased_original = unreleased_path.read_text(encoding="utf-8-sig")
    archive_text = _build_archive(version, resolved_date, unreleased_original)
    index_text = _render_index(index_original, version, resolved_date)

    _atomic_write(release_path, archive_text)
    try:
        _atomic_write(index_path, index_text)
        try:
            _atomic_write(unreleased_path, UNRELEASED_TEMPLATE)
        except BaseException:
            _atomic_write(index_path, index_original)
            raise
    except BaseException:
        try:
            release_path.unlink()
        except FileNotFoundError:
            pass
        raise

    return release_path


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Archive UNRELEASED.md into releases/<version>.md and update the index."
    )
    parser.add_argument("version", help="release version in MAJOR.MINOR.PATCH format")
    parser.add_argument(
        "--date",
        dest="release_date",
        default=None,
        help="release date in YYYY-MM-DD format (defaults to today)",
    )
    parser.add_argument(
        "--changelog-dir",
        type=Path,
        default=DEFAULT_CHANGELOG_DIR,
        help="directory containing CHANGELOG.md, UNRELEASED.md and releases/",
    )
    args = parser.parse_args(argv)

    try:
        release_path = archive_release(
            args.version, args.release_date, args.changelog_dir
        )
    except (ReleaseChangelogError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(f"archived {args.version} -> {release_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
