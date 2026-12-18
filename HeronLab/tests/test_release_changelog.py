"""Tests for archiving the active changelog into a released version."""
from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from scripts.release_changelog import (
    ReleaseChangelogError,
    archive_release,
    main,
)

INDEX_TEMPLATE = """# HeronLab Changelog 索引

## 未发布

- [UNRELEASED.md](UNRELEASED.md)

## 已发布版本

| 版本 | 发布日期 | 完整记录 |
| --- | --- | --- |
| 0.6.7 | 2026-12-18 | [releases/0.6.7.md](releases/0.6.7.md) |
"""

UNRELEASED_TEMPLATE = """# Unreleased

## [Unreleased] - 2026-12-18

### Added
- 新功能

### Fixed
- 修复问题
"""


def _setup(
    base_dir: Path,
    index_text: str = INDEX_TEMPLATE,
    unreleased_text: str = UNRELEASED_TEMPLATE,
) -> Path:
    root = base_dir / "changelog"
    (root / "releases").mkdir(parents=True)
    (root / "releases" / "0.6.7.md").write_text(
        "# HeronLab 0.6.7\n", encoding="utf-8"
    )
    (root / "CHANGELOG.md").write_text(index_text, encoding="utf-8")
    (root / "UNRELEASED.md").write_text(unreleased_text, encoding="utf-8")
    return root


def _fresh_dir(name: str) -> Path:
    root = (
        Path(__file__).resolve().parent
        / ".test_tmp"
        / "release_changelog"
        / name
    )
    if root.exists():
        shutil.rmtree(root)
    root.mkdir(parents=True)
    return root


def _snapshot(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_archive_release_moves_entries_updates_index_and_resets() -> None:
    root = _setup(_fresh_dir("archive"))

    release_path = archive_release("0.7.0", "2026-12-19", root)

    assert release_path == root / "releases" / "0.7.0.md"
    assert release_path.read_text(encoding="utf-8") == (
        "# HeronLab 0.7.0\n\n"
        "## [0.7.0] - 2026-12-19\n\n"
        "### Added\n- 新功能\n\n"
        "### Fixed\n- 修复问题\n"
    )
    assert (root / "UNRELEASED.md").read_text(encoding="utf-8") == (
        "# Unreleased\n\n## [Unreleased]\n\n（暂无未发布变更）\n"
    )

    index_lines = (root / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
    separator = index_lines.index("| --- | --- | --- |")
    assert index_lines[separator + 1] == (
        "| 0.7.0 | 2026-12-19 | [releases/0.7.0.md](releases/0.7.0.md) |"
    )
    assert index_lines[separator + 2].startswith("| 0.6.7 |")
    for path in root.rglob("*.md"):
        assert not path.read_bytes().startswith(b"\xef\xbb\xbf")


def test_cli_archives_release(capsys: pytest.CaptureFixture[str]) -> None:
    root = _setup(_fresh_dir("cli"))

    code = main(
        [
            "0.7.0",
            "--date",
            "2026-12-19",
            "--changelog-dir",
            str(root),
        ]
    )

    assert code == 0
    assert "archived 0.7.0" in capsys.readouterr().out
    assert (root / "releases" / "0.7.0.md").is_file()


def test_refuses_existing_release_without_changing_files() -> None:
    root = _setup(_fresh_dir("existing"))
    (root / "releases" / "0.7.0.md").write_text("existing\n", encoding="utf-8")
    before = _snapshot(root)

    with pytest.raises(ReleaseChangelogError, match="already exists"):
        archive_release("0.7.0", "2026-12-19", root)

    assert _snapshot(root) == before


def test_refuses_empty_unreleased_log() -> None:
    root = _setup(
        _fresh_dir("empty"),
        unreleased_text="# Unreleased\n\n## [Unreleased]\n\n（暂无未发布变更）\n",
    )
    before = _snapshot(root)

    with pytest.raises(ReleaseChangelogError, match="no changelog entries"):
        archive_release("0.7.0", "2026-12-19", root)

    assert _snapshot(root) == before


@pytest.mark.parametrize(
    ("version", "release_date"),
    [
        ("v0.7.0", "2026-12-19"),
        ("0.7", "2026-12-19"),
        ("0.7.0", "2026-02-30"),
        ("0.7.0", "2026/12/19"),
    ],
)
def test_rejects_invalid_version_or_date(
    version: str, release_date: str
) -> None:
    root = _setup(_fresh_dir("invalid"))
    before = _snapshot(root)

    with pytest.raises(ReleaseChangelogError):
        archive_release(version, release_date, root)

    assert _snapshot(root) == before


def test_refuses_index_without_release_table() -> None:
    root = _setup(
        _fresh_dir("missing_table"),
        index_text="# HeronLab Changelog 索引\n\n## 已发布版本\n\n（无）\n",
    )
    before = _snapshot(root)

    with pytest.raises(ReleaseChangelogError, match="release index table"):
        archive_release("0.7.0", "2026-12-19", root)

    assert _snapshot(root) == before
