"""The items of a book's sections, offered to other modules as material (ADR-014)."""
from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Any

from backend.core import material_items
from backend.core.db import HeronDB
from backend.core.jobs import JobRecord, job_manager
from backend.core.materials import Container, MaterialItem, Unit
from backend.core.text_models import TextClient, text_model_name
from backend.modules.textbook import on_demand
from backend.modules.textbook.book_ingestor import load_toc
from backend.modules.textbook.items import DEFAULT_ITEM_PROMPT, extract_sections
from backend.modules.textbook.settings import MODULE_ID, get_textbook_settings, save_textbook_settings
from backend.modules.textbook.state import load_state


def _workspace(db: HeronDB, workspace_id: str) -> dict[str, Any]:
    workspace = db.get_workspace(workspace_id)
    if not workspace or workspace["module_type"] != MODULE_ID:
        raise LookupError("Textbook workspace not found")
    return workspace


def _state(workspace: dict[str, Any]) -> dict[str, Any]:
    return load_state(
        Path(workspace["workspace_path"]), workspace["id"], workspace["slug"], workspace["title"],
        workspace["subject"],
    )


def list_containers(db: HeronDB) -> list[Container]:
    return [
        Container(id=w["id"], title=w["title"], folder_id=str(w.get("folder_id") or ""))
        for w in db.list_workspaces(module_type=MODULE_ID)
    ]


# ---- contents ----
def _unit(section: dict[str, Any], data: dict[str, Any] | None) -> Unit:
    count = len(data["items"]) if data else 0
    has_text = bool(section["text"])
    return Unit(
        key=section["key"] if has_text else "",
        label=f"{section['code']} {section['title']}".strip(),
        page=section["page_start"],
        state="not_prepared" if has_text and not count else "ready",
        item_count=count,
        pending=material_items.pending_count(data) if data else 0,
        code=section["code"],
        title=section["title"],
        page_end=section["page_end"],
    )


def _nest(rows: list[tuple[dict[str, Any], Unit]]) -> list[Unit]:
    """Sections below the heading they belong to, by their level."""
    roots: list[Unit] = []
    above: list[tuple[int, Unit]] = []
    for section, unit in rows:
        while above and above[-1][0] >= section["level"]:
            above.pop()
        (above[-1][1].children if above else roots).append(unit)
        above.append((section["level"], unit))
    return roots


def contents(chapters: list[dict[str, Any]], rows: list[tuple[dict[str, Any], Unit]]) -> list[Unit]:
    """Chapters from the book's contents with their sections inside; without contents, the headings alone."""
    rest = list(rows)
    result: list[Unit] = []
    for chapter in chapters:
        start, end = int(chapter.get("start_page") or 0), int(chapter.get("end_page") or 0)
        inside = [row for row in rest if start <= row[0]["page_start"] <= end]
        rest = [row for row in rest if not start <= row[0]["page_start"] <= end]
        # The chapter's own heading stands for the chapter row instead of repeating below it.
        own = inside.pop(0)[1] if inside and inside[0][0]["level"] == 0 else Unit(key="", label="")
        own.label, own.page = f"{chapter['chapter_no']} {chapter['title']}", start
        if not own.key and chapter.get("recognized") is False:
            own.state = "unavailable"
        own.children = _nest(inside)
        result.append(own)
    return sorted([*result, *_nest(rest)], key=lambda unit: unit.page)


def list_units(db: HeronDB, workspace_id: str) -> list[Unit]:
    workspace = _workspace(db, workspace_id)
    folder = Path(workspace["workspace_path"])
    chapters = load_toc(folder)
    if (_state(workspace).get("book") or {}).get("on_demand"):
        chapters = on_demand.chapter_progress(folder, chapters)
    rows = [(s, _unit(s, material_items.load(folder, s["key"]))) for s in material_items.read_sections(folder)]
    return contents(chapters, rows)


# ---- items ----
def load_items(db: HeronDB, workspace_id: str, keys: list[str]) -> list[MaterialItem]:
    workspace = _workspace(db, workspace_id)
    result: list[MaterialItem] = []
    for key in keys:
        data = material_items.load(Path(workspace["workspace_path"]), key)
        corrections = material_items.corrections_in_context(data) if data else []
        result += [
            MaterialItem(
                id=item["id"],
                container_id=workspace["id"],
                container_title=workspace["title"],
                unit_key=key,
                item_kind=item["kind"],
                text=item["text"],
                page=item["page"],
                doubts=[c for c in corrections if item["id"] in c.get("item_ids", [])],
            )
            for item in (material_items.view(data) if data else [])
        ]
    return result


def start_extraction(db: HeronDB, workspace_id: str, keys: list[str]) -> dict[str, Any]:
    workspace = _workspace(db, workspace_id)
    cfg = get_textbook_settings(db)
    profiles = db.list_llm_profiles()
    profile_id = str(cfg.get("item_profile_id") or "") or (profiles[0]["id"] if profiles else "")
    model = text_model_name(db, profile_id)
    if not model:
        raise ValueError("请先在映射设置里为“提取条目”选择模型。")

    async def _run(job: JobRecord) -> dict[str, Any]:
        def progress(done: int, total: int, title: str) -> None:
            job_manager.log(
                job, f"提取条目 {done}/{total} {title}".strip(), stage="extracting_items",
                indeterminate=False, current=done, total=total, unit="sections",
            )

        return await extract_sections(
            db, workspace, keys, client=TextClient(db), profile_id=profile_id, model=model,
            prompt=str(cfg.get("item_prompt") or ""), progress=progress,
            failure=lambda message: job_manager.log(job, message),
        )

    return job_manager.submit("item_extract", workspace["id"], f"Extract items ({len(keys)})", _run).to_dict()


def decide_doubt(db: HeronDB, workspace_id: str, key: str, doubt_id: str, decision: str, custom: str) -> None:
    folder = Path(_workspace(db, workspace_id)["workspace_path"])
    material_items.decide(folder, key, doubt_id, decision, custom)


# ---- settings ----
def get_item_settings(db: HeronDB) -> dict[str, str]:
    cfg = get_textbook_settings(db)
    return {
        "model": str(cfg.get("item_profile_id") or ""),
        "prompt": str(cfg.get("item_prompt") or ""),
        "default_prompt": DEFAULT_ITEM_PROMPT,
    }


def save_item_settings(db: HeronDB, values: dict[str, str]) -> None:
    prompt = values["prompt"].strip()
    # The built-in text is not stored, so that later improvements to it still arrive.
    patch = {"item_profile_id": values["model"], "item_prompt": "" if prompt == DEFAULT_ITEM_PROMPT else prompt}
    save_textbook_settings(patch, db)


# ---- original pages ----
def page_image(db: HeronDB, workspace_id: str, printed_page: int, find: str) -> dict[str, Any]:
    """The page of the source PDF, with the places of ``find`` as fractions of its size."""
    workspace = _workspace(db, workspace_id)
    folder = Path(workspace["workspace_path"])
    state = _state(workspace)
    source = Path(str((state.get("book") or {}).get("source_file") or ""))
    if source.suffix.lower() != ".pdf" or not source.is_file():
        raise LookupError("没有可显示的原书 PDF。")
    pdf_page = material_items.pdf_page_of(folder, printed_page, int(state.get("page_offset") or 0))

    import pymupdf

    with pymupdf.open(str(source)) as doc:
        if not 1 <= pdf_page <= len(doc):
            raise LookupError("原书里没有这一页。")
        page = doc[pdf_page - 1]
        png = page.get_pixmap(dpi=130).tobytes("png")
        boxes = _find_on_page(folder, pdf_page, page, material_items.plain_text(find)) if find else []
    return {
        "page": printed_page,
        "image": "data:image/png;base64," + base64.b64encode(png).decode("ascii"),
        "boxes": boxes,
    }


def _find_on_page(ws_dir: Path, pdf_page: int, page: Any, wanted: str) -> list[list[float]]:
    def squeeze(text: str) -> str:
        return "".join(material_items.plain_text(text).split()).casefold()

    layout = ws_dir / "ocr" / "paddle_layout.json"
    if layout.is_file() and squeeze(wanted):
        info = json.loads(layout.read_text(encoding="utf-8")).get(str(pdf_page)) or {}
        width, height = info.get("width") or 0, info.get("height") or 0
        found = [
            [b["bbox"][0] / width, b["bbox"][1] / height, b["bbox"][2] / width, b["bbox"][3] / height]
            for b in info.get("blocks", [])
            if width and height and squeeze(wanted) in squeeze(b.get("content") or "")
        ]
        if found:
            return found[:4]
    # A PDF with its own text layer can be searched directly.
    rect = page.rect
    return [
        [r.x0 / rect.width, r.y0 / rect.height, r.x1 / rect.width, r.y1 / rect.height]
        for r in page.search_for(wanted)[:4]
    ]
