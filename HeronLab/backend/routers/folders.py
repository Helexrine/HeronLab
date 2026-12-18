"""Virtual Folders API for organizing module workspaces and syllabi."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from backend.core.agent_tools import delete_folder_agents_md
from backend.core.db import get_db

router = APIRouter(prefix="/api/folders", tags=["folders"])


class FolderCreate(BaseModel):
    module_type: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)


class FolderUpdate(BaseModel):
    name: str | None = None
    collapsed: bool | None = None


class FolderOrderItem(BaseModel):
    id: str
    sort_order: int = 0


class ItemOrderEntry(BaseModel):
    id: str
    folder_id: str = ""
    sort_order: int = 0


class FolderReorderPayload(BaseModel):
    module_type: str = Field(..., min_length=1)
    folder_orders: list[FolderOrderItem] = Field(default_factory=list)
    item_orders: list[ItemOrderEntry] = Field(default_factory=list)


@router.get("")
def list_folders(module_type: str = Query(..., min_length=1)) -> list[dict[str, Any]]:
    return get_db().list_folders(module_type)


@router.post("")
def create_folder(payload: FolderCreate) -> dict[str, Any]:
    return get_db().create_folder(payload.module_type.strip(), payload.name.strip())


@router.put("/{folder_id}")
def update_folder(folder_id: str, payload: FolderUpdate) -> dict[str, Any]:
    updated = get_db().update_folder(
        folder_id,
        name=payload.name,
        collapsed=payload.collapsed,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Folder not found")
    return updated


@router.delete("/{folder_id}")
def delete_folder(folder_id: str) -> dict[str, bool]:
    db = get_db()
    folder = db.get_folder(folder_id)
    deleted = db.delete_folder(folder_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Folder not found")
    if folder:
        try:
            delete_folder_agents_md(db.get_data_root(), folder["module_type"], folder["id"])
        except Exception:
            pass
    return {"deleted": True}


@router.post("/reorder")
def reorder_folders(payload: FolderReorderPayload) -> dict[str, bool]:
    get_db().reorder_folders_and_items(
        module_type=payload.module_type.strip(),
        folder_orders=[fo.model_dump() for fo in payload.folder_orders],
        item_orders=[io.model_dump() for io in payload.item_orders],
    )
    return {"ok": True}
