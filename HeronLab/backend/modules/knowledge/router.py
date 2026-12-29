"""Knowledge graph API: cards, their branches and Markdown bodies."""
from __future__ import annotations

import base64
import json
import os
import time
import uuid
from pathlib import Path
from contextlib import contextmanager
from typing import Any, Iterator, Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from backend.core import material_items
from backend.core.db import get_db

from . import branch_review
from . import split as kg_split
from . import store as knowledge_store
from . import text_search
from . import workspaces as kg_workspaces
from .material import book_names
from .runs import material_of
from .sample import SAMPLE_CARDS

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


class WorkspaceCreate(BaseModel):
    title: str
    slug: str | None = None
    subject: str = ""
    folder_id: str = ""


class WorkspaceUpdate(BaseModel):
    title: str | None = None
    slug: str | None = None
    subject: str | None = None
    folder_id: str | None = None
    sort_order: int | None = None
    is_default: bool | None = None


class CardMove(BaseModel):
    target_workspace_id: str


class CardsBulkMove(BaseModel):
    card_ids: list[str]


class CardBody(BaseModel):
    body: str
    expected_body: str | None = None


class CardNames(BaseModel):
    title: str
    aliases: list[str] = []


class Placement(BaseModel):
    """An existing card, or a title for one; an existing branch, or a title for one."""

    owner_id: str
    card_id: str = ""
    title: str = ""
    branch_id: str = ""
    branch_title: str = ""
    kind: Literal["child", "related"] = "child"
    from_branch_id: str = ""
    workspace_id: str | None = None


class NewCard(BaseModel):
    title: str
    workspace_id: str | None = None


class NewBranch(BaseModel):
    title: str
    kind: Literal["child", "related"] = "child"


class BranchUpdate(BaseModel):
    title: str | None = None
    kind: Literal["child", "related"] | None = None


class BranchOrder(BaseModel):
    branch_ids: list[str]


class NodePosition(BaseModel):
    node_key: str = Field(min_length=1)
    dx: float = Field(allow_inf_nan=False)
    dy: float = Field(allow_inf_nan=False)
    side: Literal["right", "left", "down", "up"]


class MergeTarget(BaseModel):
    into: str


class RestoreCard(BaseModel):
    undo_token: str


class ReviewChange(BaseModel):
    action: Literal["add", "pause"]


class ReviewCards(BaseModel):
    card_ids: list[str]


@contextmanager
def _http_errors() -> Iterator[None]:
    try:
        yield
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (knowledge_store.NameTakenError, knowledge_store.RestoreBlockedError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/graph")
def get_graph() -> dict[str, Any]:
    return knowledge_store.get_graph(get_db())


@router.get("/cards/{card_id}")
def get_card(card_id: str) -> dict[str, Any]:
    card = knowledge_store.get_card(get_db(), card_id)
    if card is None:
        raise HTTPException(status_code=404, detail="Card not found")
    return card


@router.post("/cards/{card_id}/review")
def set_review(card_id: str, payload: ReviewChange) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.set_review(get_db(), card_id, payload.action)
    return get_graph()


@router.post("/branches/{branch_id}/review")
def add_branch_to_review(branch_id: str) -> dict[str, Any]:
    with _http_errors():
        result = branch_review.add(get_db(), branch_id)
    return {**result, "graph": get_graph()}


@router.post("/review/pause")
def pause_reviews(payload: ReviewCards) -> dict[str, Any]:
    """Takes back a batch that was just added."""
    branch_review.pause(get_db(), payload.card_ids)
    return get_graph()


@router.get("/search")
def search_texts(q: str) -> list[dict[str, Any]]:
    return text_search.search_texts(get_db(), q)


@router.get("/cards/{card_id}/body")
def get_card_body(card_id: str) -> dict[str, str]:
    body = knowledge_store.get_card_body(get_db(), card_id)
    if body is None:
        raise HTTPException(status_code=404, detail="Card not found")
    return {"body": body}


@router.put("/cards/{card_id}/body")
def save_card_body(card_id: str, payload: CardBody) -> dict[str, str]:
    try:
        saved = knowledge_store.save_card_body(
            get_db(),
            card_id,
            payload.body,
            expected_body=payload.expected_body,
        )
    except knowledge_store.BodyConflictError as exc:
        raise HTTPException(status_code=409, detail="BODY_CONFLICT") from exc
    if not saved:
        raise HTTPException(status_code=404, detail="Card not found")
    return {"body": payload.body}


@router.get("/material-changes")
def get_material_changes() -> dict[str, dict[str, int]]:
    """The cards whose text is behind their material."""
    db = get_db()
    material_of(db).keep_all_sources()
    return material_of(db).changes()


@router.get("/cards/{card_id}/material")
def get_material(card_id: str) -> dict[str, Any]:
    """Every item confirmed for a card, and what its text has made of it."""
    db = get_db()
    if knowledge_store.get_card_body(db, card_id) is None:
        raise HTTPException(status_code=404, detail="Card not found")
    state = material_of(db).card(card_id)
    shown = ("id", "workspace_id", "book", "short", "kind", "page", "text", "state")
    return {**state, "items": [{k: i[k] for k in shown} for i in state["items"]]}


@router.post("/cards/{card_id}/material/settle")
def settle_material(card_id: str) -> dict[str, Any]:
    """The text needs no update for what has changed up to now."""
    with _http_errors():
        material_of(get_db()).settle(card_id)
    return get_material(card_id)


@router.get("/cards/{card_id}/versions")
def list_versions(card_id: str) -> list[dict[str, Any]]:
    with _http_errors():
        versions = knowledge_store.list_versions(get_db(), card_id)
    return [{k: v[k] for k in ("id", "body", "kind", "created_at")} for v in versions]


@router.post("/cards/{card_id}/versions/{version_id}/restore")
def restore_version(card_id: str, version_id: str) -> dict[str, str]:
    db = get_db()
    with _http_errors():
        before = material_of(db).text(card_id).sources
        return {"body": knowledge_store.restore_version(db, card_id, version_id, before=before)}


# Every change answers with the new graph, so that the page never shows a stale one.


@router.get("/workspaces")
def list_workspaces() -> list[dict[str, Any]]:
    return kg_workspaces.list_workspaces(get_db())


@router.post("/workspaces")
def create_workspace(payload: WorkspaceCreate) -> dict[str, Any]:
    with _http_errors():
        return kg_workspaces.create_workspace(
            get_db(),
            title=payload.title,
            slug=payload.slug,
            subject=payload.subject,
            folder_id=payload.folder_id,
        )


@router.get("/workspaces/{workspace_id}")
def get_workspace(workspace_id: str) -> dict[str, Any]:
    ws = kg_workspaces.get_workspace(get_db(), workspace_id)
    if not ws:
        raise HTTPException(status_code=404, detail="Workspace not found")
    return ws


@router.patch("/workspaces/{workspace_id}")
def update_workspace(workspace_id: str, payload: WorkspaceUpdate) -> dict[str, Any]:
    with _http_errors():
        return kg_workspaces.update_workspace(
            get_db(),
            workspace_id,
            title=payload.title,
            slug=payload.slug,
            subject=payload.subject,
            folder_id=payload.folder_id,
            sort_order=payload.sort_order,
            is_default=payload.is_default,
        )


@router.delete("/workspaces/{workspace_id}")
def delete_workspace(workspace_id: str) -> dict[str, Any]:
    with _http_errors():
        return kg_workspaces.archive_workspace(get_db(), workspace_id)


@router.post("/cards/{card_id}/move")
def move_card(card_id: str, payload: CardMove) -> dict[str, Any]:
    with _http_errors():
        kg_workspaces.move_card(get_db(), card_id, payload.target_workspace_id)
    return get_graph()


@router.post("/workspaces/{workspace_id}/cards/move")
def move_cards_to_workspace(workspace_id: str, payload: CardsBulkMove) -> dict[str, Any]:
    with _http_errors():
        kg_workspaces.move_cards_bulk(get_db(), payload.card_ids, workspace_id)
    return get_graph()


@router.post("/cards")
def create_card(payload: NewCard) -> dict[str, Any]:
    with _http_errors():
        card_id = knowledge_store.create_card(
            get_db(), payload.title, workspace_id=payload.workspace_id
        )
    return {"card_id": card_id, **get_graph()}


@router.patch("/cards/{card_id}")
def rename_card(card_id: str, payload: CardNames) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.rename_card(get_db(), card_id, payload.title, payload.aliases)
    return get_graph()


@router.delete("/cards/{card_id}")
def delete_card(card_id: str) -> dict[str, Any]:
    with _http_errors():
        token = knowledge_store.delete_card(get_db(), card_id)
    return {**get_graph(), "undo_token": token}


@router.post("/cards/restore")
def restore_card(payload: RestoreCard) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.restore_card(get_db(), payload.undo_token)
    return get_graph()


@router.post("/cards/{card_id}/merge")
def merge_card(card_id: str, payload: MergeTarget) -> dict[str, Any]:
    db = get_db()
    material = material_of(db)
    for card in (card_id, payload.into):
        material.keep_sources(card, always=True)
    with _http_errors():
        summary = knowledge_store.merge_cards(db, card_id, payload.into)
    target_card = knowledge_store.get_card(db, payload.into)
    target_title = target_card["title"] if target_card else payload.into
    from . import runs as kg_runs

    sync_warnings = kg_runs.sync_runs_on_merge(db, card_id, payload.into, target_title)
    if sync_warnings:
        summary = {**summary, "warnings": sync_warnings}
    return {**get_graph(), "merge_summary": summary}


@router.post("/placements")
def place_card(payload: Placement) -> dict[str, Any]:
    with _http_errors():
        card_id = knowledge_store.place_card(get_db(), **payload.model_dump())
    return {"card_id": card_id, **get_graph()}


@router.post("/cards/{card_id}/branches")
def create_branch(card_id: str, payload: NewBranch) -> dict[str, Any]:
    with _http_errors():
        branch_id = knowledge_store.create_branch(
            get_db(), card_id, payload.title, payload.kind
        )
    return {"branch_id": branch_id, **get_graph()}


@router.patch("/branches/{branch_id}")
def update_branch(branch_id: str, payload: BranchUpdate) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.update_branch(
            get_db(), branch_id, title=payload.title, kind=payload.kind
        )
    return get_graph()


@router.put("/cards/{card_id}/branches/order")
def reorder_branches(card_id: str, payload: BranchOrder) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.reorder_branches(get_db(), card_id, payload.branch_ids)
    return get_graph()


@router.delete("/branches/{branch_id}")
def delete_branch(branch_id: str) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.delete_branch(get_db(), branch_id)
    return get_graph()


@router.delete("/branches/{branch_id}/cards/{card_id}")
def remove_from_branch(branch_id: str, card_id: str) -> dict[str, Any]:
    with _http_errors():
        knowledge_store.remove_from_branch(get_db(), branch_id, card_id)
    return get_graph()


@router.put("/cards/{card_id}/positions")
def save_position(card_id: str, payload: NodePosition) -> dict[str, bool]:
    with _http_errors():
        knowledge_store.save_position(get_db(), card_id, **payload.model_dump())
    return {"saved": True}


@router.delete("/cards/{card_id}/positions")
def reset_positions(card_id: str, keep_sides: bool = False) -> dict[str, Any]:
    knowledge_store.reset_positions(get_db(), card_id, keep_sides=keep_sides)
    return get_graph()


@router.post("/sample")
def add_sample() -> dict[str, int]:
    return {
        "created": knowledge_store.add_missing_cards(get_db(), SAMPLE_CARDS, origin="sample")
    }


@router.delete("/sample")
def remove_sample() -> dict[str, int]:
    return {"deleted": knowledge_store.delete_cards_by_origin(get_db(), "sample")}


# ---- card assets (upload & crop) ----
@router.get("/cards/{card_id}/assets/{filename}")
def get_card_asset(card_id: str, filename: str) -> FileResponse:
    safe_name = Path(filename).name
    file_path = get_db().get_data_root() / "assets" / "knowledge" / card_id / safe_name
    if not file_path.is_file():
        raise HTTPException(404, "Asset not found")
    media_type = "image/png"
    if safe_name.lower().endswith((".jpg", ".jpeg")):
        media_type = "image/jpeg"
    elif safe_name.lower().endswith(".svg"):
        media_type = "image/svg+xml"
    elif safe_name.lower().endswith(".webp"):
        media_type = "image/webp"
    return FileResponse(file_path, media_type=media_type)


@router.post("/cards/{card_id}/assets")
async def upload_or_crop_asset(card_id: str, request: Request) -> dict[str, Any]:
    db = get_db()
    card = knowledge_store.get_card(db, card_id)
    if card is None:
        raise HTTPException(404, "Card not found")

    assets_dir = db.get_data_root() / "assets" / "knowledge" / card_id
    content_type = request.headers.get("content-type", "")

    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        upload = form.get("file")
        if not upload or not hasattr(upload, "filename"):
            raise HTTPException(400, "No file provided in form-data")
        ext = Path(upload.filename).suffix.lower() or ".png"
        if ext not in (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg"):
            ext = ".png"
        safe_name = f"{int(time.time()*1000)}_{uuid.uuid4().hex[:6]}{ext}"
        os.makedirs(assets_dir, exist_ok=True)
        content = await upload.read()
        (assets_dir / safe_name).write_bytes(content)
        return {
            "filename": safe_name,
            "url": f"/api/knowledge/cards/{card_id}/assets/{safe_name}",
        }

    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "Invalid JSON body")

    if payload.get("image") or payload.get("image_data"):
        raw = str(payload.get("image") or payload.get("image_data"))
        if "," in raw:
            raw = raw.split(",", 1)[1]
        img_bytes = base64.b64decode(raw)
        caption = str(payload.get("caption") or "").strip()
        safe_name = f"{int(time.time()*1000)}_{uuid.uuid4().hex[:6]}.png"
        os.makedirs(assets_dir, exist_ok=True)
        (assets_dir / safe_name).write_bytes(img_bytes)
        url = f"/api/knowledge/cards/{card_id}/assets/{safe_name}"
        markdown = f"![{caption}]({url})" if caption else f"![]({url})"
        return {
            "filename": safe_name,
            "url": url,
            "asset_url": url,
            "markdown": markdown,
        }

    crop_obj = payload.get("crop") if isinstance(payload.get("crop"), dict) else payload
    if crop_obj.get("workspace_id") and crop_obj.get("page") is not None:
        ws_id = str(crop_obj["workspace_id"]).strip()
        printed_page = int(crop_obj["page"])
        rect = crop_obj.get("rect") or crop_obj.get("box") or [0, 0, 1, 1]
        x0, y0, x1, y1 = float(rect[0]), float(rect[1]), float(rect[2]), float(rect[3])
        x0 = max(0.0, min(1.0, x0))
        y0 = max(0.0, min(1.0, y0))
        x1 = max(0.0, min(1.0, x1))
        y1 = max(0.0, min(1.0, y1))
        if x1 <= x0 or y1 <= y0:
            x0, y0, x1, y1 = 0.0, 0.0, 1.0, 1.0

        with db.connect() as conn:
            row = conn.execute("SELECT * FROM workspaces WHERE id = ?", (ws_id,)).fetchone()
            workspace = dict(row) if row else None
        if not workspace:
            raise HTTPException(404, f"Workspace '{ws_id}' not found")
        ws_dir = Path(workspace["workspace_path"])
        state_file = ws_dir / "state.json"
        if not state_file.is_file():
            raise HTTPException(404, f"State file not found for workspace '{ws_id}'")
        state = json.loads(state_file.read_text(encoding="utf-8"))
        source_file = Path(str((state.get("book") or {}).get("source_file") or ""))
        if not source_file.is_file():
            raise HTTPException(404, "Source PDF file not found")

        page_offset = int(state.get("page_offset") or 0)
        pdf_page = material_items.pdf_page_of(ws_dir, printed_page, page_offset)

        png_bytes = _crop_workspace_page(source_file, pdf_page, x0, y0, x1, y1)

        safe_name = f"crop-p{printed_page}-{int(time.time()*1000)%1000000}_{uuid.uuid4().hex[:4]}.png"
        os.makedirs(assets_dir, exist_ok=True)
        (assets_dir / safe_name).write_bytes(png_bytes)

        names = book_names(db)
        short = names.get(ws_id) or str((state.get("book") or {}).get("short_name") or (state.get("book") or {}).get("title") or ws_id)
        citation = f"[{short} p.{printed_page}](#src/{ws_id}/{printed_page})"
        caption = str(payload.get("caption") or crop_obj.get("caption") or "").strip()
        url = f"/api/knowledge/cards/{card_id}/assets/{safe_name}"
        markdown = f"![{caption}]({url})\n\n{citation}" if caption else f"![]({url})\n\n{citation}"

        return {
            "filename": safe_name,
            "url": url,
            "asset_url": url,
            "book_short": short,
            "citation": citation,
            "markdown": markdown,
        }

    raise HTTPException(400, "Unrecognized asset payload: expected file upload, image base64, or workspace crop")


def _crop_workspace_page(source_file: Path, pdf_page: int, x0: float, y0: float, x1: float, y1: float) -> bytes:
    import pymupdf

    with pymupdf.open(str(source_file)) as doc:
        if not (1 <= pdf_page <= len(doc)):
            raise HTTPException(400, f"Page out of PDF range")
        page_obj = doc[pdf_page - 1]
        clip = pymupdf.Rect(
            x0 * page_obj.rect.width,
            y0 * page_obj.rect.height,
            x1 * page_obj.rect.width,
            y1 * page_obj.rect.height,
        )
        pix = page_obj.get_pixmap(dpi=200, clip=clip)
        return pix.tobytes("png")


# ---- card split ----
class SplitPreviewRequest(BaseModel):
    mode: Literal["headings", "ai", "manual"] = "headings"
    run_id: str | None = None


class SplitApplyRequest(BaseModel):
    parent_summary: str = ""
    parent_items: list[int] = []
    children: list[dict[str, Any]]
    branch_title: str = "下级"
    run_id: str | None = None


@router.post("/cards/{card_id}/split/preview")
async def preview_card_split(card_id: str, payload: SplitPreviewRequest) -> dict[str, Any]:
    with _http_errors():
        return await kg_split.split_preview(get_db(), card_id, payload.mode, payload.run_id)


@router.post("/cards/{card_id}/split/apply")
def apply_card_split(card_id: str, payload: SplitApplyRequest) -> dict[str, Any]:
    with _http_errors():
        return kg_split.split_apply(get_db(), card_id, payload.model_dump(), payload.run_id)

