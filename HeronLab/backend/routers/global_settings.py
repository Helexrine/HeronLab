"""Global Settings API: shared LLM API profile pool + mother data root & Obsidian Vault path."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.config import ensure_data_root_layout
from backend.core.db import get_db
from backend.core.llm_client import LLMClient

router = APIRouter(prefix="/api/global", tags=["global"])


class StorageSettingsPayload(BaseModel):
    data_root: str = Field(..., min_length=1)
    obsidian_vault_path: str = ""


class LLMProfileCreate(BaseModel):
    name: str = Field(..., min_length=1)
    base_url: str = Field(..., min_length=1)
    api_key: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    max_concurrency: int = Field(default=4, ge=1, le=32)
    supports_vision: bool = False


class LLMProfileUpdate(BaseModel):
    name: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    max_concurrency: int | None = Field(default=None, ge=1, le=32)
    supports_vision: bool | None = None


@router.get("/storage")
def get_storage_settings() -> dict[str, Any]:
    db = get_db()
    settings = db.get_global_settings()
    vault_path = settings.get("obsidian_vault_path", "").strip()
    return {
        "data_root": settings.get("data_root", ""),
        "obsidian_vault_path": vault_path,
        "obsidian_vault_exists": bool(vault_path and Path(vault_path).is_dir()),
    }


@router.put("/storage")
def update_storage_settings(payload: StorageSettingsPayload) -> dict[str, Any]:
    db = get_db()
    data_root = Path(payload.data_root.strip())
    ensure_data_root_layout(data_root)
    db.set_global_setting("data_root", str(data_root))

    vault_str = payload.obsidian_vault_path.strip()
    if vault_str:
        vault_path = Path(vault_str)
        os.makedirs(vault_path / "99_Inbox", exist_ok=True)
    db.set_global_setting("obsidian_vault_path", vault_str)

    return get_storage_settings()


@router.get("/llm-profiles")
def list_llm_profiles() -> list[dict[str, Any]]:
    db = get_db()
    items = db.list_llm_profiles(mask_keys=True)
    for it in items:
        it.pop("api_key", None)
    return items


@router.post("/llm-profiles")
def create_llm_profile(payload: LLMProfileCreate) -> dict[str, Any]:
    db = get_db()
    created = db.create_llm_profile(payload.model_dump())
    created["api_key_masked"] = (
        created["api_key"][:4] + "…" + created["api_key"][-4:]
        if len(created["api_key"]) > 10
        else "****"
    )
    created.pop("api_key", None)
    return created


@router.put("/llm-profiles/{profile_id}")
def update_llm_profile(profile_id: str, payload: LLMProfileUpdate) -> dict[str, Any]:
    db = get_db()
    updated = db.update_llm_profile(profile_id, payload.model_dump(exclude_none=True))
    if not updated:
        raise HTTPException(status_code=404, detail="LLM profile not found")
    updated["api_key_masked"] = (
        updated["api_key"][:4] + "…" + updated["api_key"][-4:]
        if len(updated["api_key"]) > 10
        else "****"
    )
    updated.pop("api_key", None)
    return updated


@router.delete("/llm-profiles/{profile_id}")
def delete_llm_profile(profile_id: str) -> dict[str, bool]:
    db = get_db()
    ok = db.delete_llm_profile(profile_id)
    if not ok:
        raise HTTPException(status_code=404, detail="LLM profile not found")
    return {"deleted": True}


@router.post("/llm-profiles/{profile_id}/test")
async def test_llm_profile(profile_id: str) -> dict[str, Any]:
    client = LLMClient()
    try:
        return await client.test_profile(profile_id)
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
