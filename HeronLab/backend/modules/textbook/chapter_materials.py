"""The refined knowledge points and the table of contents of books, offered as material (ADR-014).

Item ids, versions and chapter numbers are written to the mapping table, so they
have to stay exactly as they are: rows written long ago are found by them.
Nothing here creates or changes a file.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from backend.core.db import HeronDB
from backend.core.materials import MaterialItem, Unit
from backend.modules.textbook.settings import MODULE_ID

CONTENTS_KEY = "toc"
_CH_STEM = re.compile(r"^ch(.+)$", re.IGNORECASE)


def _read_json(path: Path) -> Any:
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _workspace(db: HeronDB, workspace_id: str) -> dict[str, Any]:
    workspace = db.get_workspace(workspace_id)
    if not workspace or workspace["module_type"] != MODULE_ID:
        raise LookupError("Textbook workspace not found")
    return workspace


def _folder(workspace: dict[str, Any]) -> Path | None:
    path = str(workspace.get("workspace_path") or "")
    return Path(path) if path else None


def _contents(folder: Path | None) -> list[dict[str, Any]]:
    data = _read_json(folder / "parsed" / "toc.json") if folder else None
    if isinstance(data, dict):
        data = data.get("chapters")
    return [c for c in data if isinstance(c, dict)] if isinstance(data, list) else []


def _by_number(chapters: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {number: c for c in chapters if (number := str(c.get("chapter_no") or "").strip())}


def _state_chapters(folder: Path | None) -> dict[str, Any]:
    data = _read_json(folder / "state.json") if folder else None
    chapters = data.get("chapters") if isinstance(data, dict) else None
    return chapters if isinstance(chapters, dict) else {}


def _padded(number: str) -> str:
    return number.zfill(2) if number.isdigit() else number


def _sort_key(number: str) -> tuple[int, int, str]:
    return (0, int(number), number) if number.isdigit() else (1, 0, number.casefold())


def _page(value: Any) -> int:
    found = re.search(r"\d+", str(value or ""))
    return int(found.group()) if found else 0


def _pages_text(pages: list[Any]) -> str:
    cleaned = [str(p).strip() for p in pages if str(p).strip()]
    if not cleaned:
        return ""
    return f"p. {cleaned[0]}" if len(cleaned) == 1 else f"pp. {cleaned[0]}–{cleaned[-1]}"


def _record(chapters: dict[str, Any], number: str) -> dict[str, Any]:
    found = chapters.get(number) or chapters.get(_padded(number)) or {}
    return found if isinstance(found, dict) else {}


def _refined(folder: Path | None) -> dict[str, dict[str, Any]]:
    """The knowledge point file of every refined chapter, by chapter number."""
    if not folder or not (folder / "parsed" / "kp").is_dir():
        return {}
    state = _state_chapters(folder)
    listed = _by_number(_contents(folder))
    result: dict[str, dict[str, Any]] = {}
    for path in sorted((folder / "parsed" / "kp").glob("ch*.json")):
        payload = _read_json(path)
        if not isinstance(payload, dict):
            continue
        number = str(payload.get("chapter_no") if payload.get("chapter_no") is not None else "").strip()
        if not number:
            match = _CH_STEM.match(path.stem)
            number = match.group(1).strip() if match else path.stem
            if number not in state and number not in listed and number.isdigit():
                number = str(int(number))
        if number:
            result.setdefault(number, payload)
    return result


def _points(payload: dict[str, Any]) -> list[dict[str, Any]]:
    return [p for p in payload.get("knowledge_points") or [] if isinstance(p, dict) and p.get("id")]


def _title(number: str, *records: dict[str, Any]) -> str:
    for record in records:
        if title := str(record.get("title") or "").strip():
            return title
    return f"Chapter {number}"


# ---- refined knowledge points ----
def list_point_units(db: HeronDB, workspace_id: str) -> list[Unit]:
    """One row per chapter; a chapter that is not refined cannot be chosen."""
    folder = _folder(_workspace(db, workspace_id))
    listed = _by_number(_contents(folder))
    state = _state_chapters(folder)
    refined = _refined(folder)
    units = []
    for number in sorted({*listed, *refined}, key=_sort_key):
        chapter = listed.get(number) or listed.get(_padded(number)) or {}
        payload = refined.get(number) or {}
        count = len(_points(payload))
        title = _title(number, chapter, _record(state, number), payload)
        units.append(
            Unit(
                key=number if count else "",
                label=f"{number} {title}",
                page=_page(chapter.get("start_page")),
                page_end=_page(chapter.get("end_page")),
                state="ready" if count else "unavailable",
                item_count=count,
                code=number,
                title=title,
            )
        )
    return units


def load_point_items(db: HeronDB, workspace_id: str, keys: list[str]) -> list[MaterialItem]:
    workspace = _workspace(db, workspace_id)
    folder = _folder(workspace)
    listed = _by_number(_contents(folder))
    state = _state_chapters(folder)
    refined = _refined(folder)
    title = str(workspace.get("title") or workspace.get("slug") or workspace_id)
    book_code = str(workspace.get("slug") or workspace_id).upper()
    result: list[MaterialItem] = []
    for number in keys:
        payload = refined.get(number)
        if payload is None:
            continue
        record = _record(state, number)
        chapter = listed.get(number) or listed.get(_padded(number)) or {}
        try:
            revision = int(payload.get("version") or record.get("version") or 1)
        except (TypeError, ValueError):
            revision = 1
        version = str(payload.get("source_version") or "").strip() or f"v{revision}"
        chapter_title = _title(number, chapter, record, payload)
        output = str(record.get("output_rel_path") or "").strip()
        stem = Path(output).stem if output else f"Chapter{_padded(number)}_Refinement"
        for point in _points(payload):
            point_id = str(point["id"]).strip()
            name = str(point.get("title") or point_id).strip()
            pages = list(point.get("pages") or [])
            statement = str(point.get("core_statement") or "")
            result.append(
                MaterialItem(
                    id=str(point.get("source_id") or "").strip() or f"tbkp-{workspace_id}-{number}-{point_id}",
                    container_id=workspace_id,
                    container_title=title,
                    unit_key=number,
                    item_kind="kp",
                    text=f"**{name}**" + (f"\n\n{statement}" if statement else ""),
                    page=_page(pages[0]) if pages else 0,
                    version=str(point.get("source_version") or "").strip() or version,
                    chapter_no=number,
                    evidence={
                        "workspace_title": title,
                        "book_code": book_code,
                        "chapter_no": number,
                        "chapter_title": chapter_title,
                        "kp_id": point_id,
                        "kp_title": name,
                        "pages": pages,
                        "pages_str": _pages_text(pages),
                        "obsidian_link": str(point.get("obsidian_link") or f"[[{stem}#{name}|{name}]]"),
                    },
                    details={
                        "title": name,
                        "section": str(point.get("section") or ""),
                        "statement": statement,
                        "point": point,
                    },
                )
            )
    return result


def point_detail(item: MaterialItem) -> list[tuple[str, str]]:
    """Everything the refinement kept about one knowledge point, by section."""
    from backend.modules.textbook.chapter_harness import kp_sections

    return [(key, "\n".join(lines).strip()) for key, lines in kp_sections(item.details["point"])]


# ---- the table of contents ----
def list_contents_units(db: HeronDB, workspace_id: str) -> list[Unit]:
    """A book's contents are chosen as a whole."""
    count = len(_by_number(_contents(_folder(_workspace(db, workspace_id)))))
    return [
        Unit(
            key=CONTENTS_KEY if count else "",
            label="章节目录",
            state="ready" if count else "unavailable",
            item_count=count,
            title="章节目录",
        )
    ]


def load_contents_items(db: HeronDB, workspace_id: str, keys: list[str]) -> list[MaterialItem]:
    workspace = _workspace(db, workspace_id)
    if CONTENTS_KEY not in keys:
        return []
    title = str(workspace.get("title") or workspace.get("slug") or workspace_id)
    book_code = str(workspace.get("slug") or workspace_id).upper()
    result: list[MaterialItem] = []
    for number, chapter in _by_number(_contents(_folder(workspace))).items():
        name = str(chapter.get("title") or "").strip()
        sections = chapter.get("sections") or []
        names = [s if isinstance(s, str) else str(s.get("title") or "") for s in sections if s]
        result.append(
            MaterialItem(
                id=f"tbtoc-{workspace_id}-{number}",
                container_id=workspace_id,
                container_title=title,
                unit_key=CONTENTS_KEY,
                item_kind="chapter",
                text=f"**{number} {name}**" + (f"\n\n{' · '.join(n for n in names if n)}" if names else ""),
                page=_page(chapter.get("start_page")),
                chapter_no=number,
                evidence={
                    "workspace_title": title,
                    "book_code": book_code,
                    "chapter_no": number,
                    "chapter_title": name,
                },
                details={
                    "title": name,
                    "pages": f"{chapter.get('start_page', '')}-{chapter.get('end_page', '')}".strip("-"),
                    "sections": sections,
                },
            )
        )
    return result
