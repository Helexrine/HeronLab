"""Global Settings API: shared LLM API profile pool + mother data root & Obsidian Vault path."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.config import ensure_data_root_layout
from backend.core.db import get_db
from backend.core.llm_client import LLMClient
from backend.core.mineru_manager import mineru_manager
from backend.core.ocr_providers import test_ocr_profile
from backend.core.reasoning_effort import supported_efforts
from backend.core.speech import check_speech, save_speech_settings, speech_status
from backend.core.storage_migrator import migrate_data_root, migrate_obsidian_vault

router = APIRouter(prefix="/api/global", tags=["global"])

OCR_PROVIDER_TYPES = {"mineru_local", "vlm_api", "custom_http", "local_cli", "paddle_vl"}


class OCRProfilePayload(BaseModel):
    name: str = Field(..., min_length=1)
    provider_type: str
    config: dict[str, Any] = Field(default_factory=dict)
    is_default: bool = False


class OCRProfileUpdate(BaseModel):
    name: str | None = None
    provider_type: str | None = None
    config: dict[str, Any] | None = None
    is_default: bool | None = None


class StorageSettingsPayload(BaseModel):
    data_root: str = Field(..., min_length=1)
    obsidian_vault_path: str = ""


class AgentSettingsPayload(BaseModel):
    agent_max_steps: int = Field(default=12, ge=0, le=1000)


class SpeechSettingsUpdate(BaseModel):
    root: str | None = None
    model_dir: str | None = None
    model: str | None = None
    device: str | None = None
    language: str | None = None
    engine: str | None = None
    api_base_url: str | None = None
    api_model: str | None = None
    api_key: str | None = None


class StorageMigratePayload(BaseModel):
    target_path: str = Field(..., min_length=1)


class PickFolderPayload(BaseModel):
    initial_dir: str = ""


class LLMProfileCreate(BaseModel):
    name: str = Field(..., min_length=1)
    base_url: str = Field(..., min_length=1)
    api_key: str = Field(..., min_length=1)
    model: str = Field(..., min_length=1)
    max_concurrency: int = Field(default=4, ge=1, le=32)
    agent_max_steps: int | None = Field(default=None, ge=0, le=1000)
    reasoning_effort: str | None = None
    supports_vision: bool = False


class LLMProfileUpdate(BaseModel):
    name: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None
    max_concurrency: int | None = Field(default=None, ge=1, le=32)
    agent_max_steps: int | None = Field(default=None, ge=0, le=1000)
    reasoning_effort: str | None = None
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


def _read_agent_max_steps() -> int:
    raw = str(get_db().get_global_settings().get("agent_max_steps", "")).strip()
    if raw != "":
        try:
            val = int(raw)
            if val >= 0:
                return val
        except ValueError:
            pass
    return 12


@router.get("/agent")
def get_agent_settings() -> dict[str, int]:
    return {"agent_max_steps": _read_agent_max_steps()}


@router.put("/agent")
def update_agent_settings(payload: AgentSettingsPayload) -> dict[str, int]:
    get_db().set_global_setting("agent_max_steps", str(payload.agent_max_steps))
    return {"agent_max_steps": _read_agent_max_steps()}


@router.post("/storage/migrate-data-root")
def api_migrate_data_root(payload: StorageMigratePayload) -> dict[str, Any]:
    db = get_db()
    try:
        return migrate_data_root(db, Path(payload.target_path.strip()))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/storage/migrate-obsidian")
def api_migrate_obsidian(payload: StorageMigratePayload) -> dict[str, Any]:
    db = get_db()
    try:
        return migrate_obsidian_vault(db, Path(payload.target_path.strip()))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _pick_folder_windows(initial_dir: str) -> str | None:
    if sys.platform != "win32":
        return None
    escaped = (initial_dir or "").replace("'", "''")
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
        "$dlg.ShowNewFolderButton = $true; "
        + (f"if (Test-Path '{escaped}') {{ $dlg.SelectedPath = '{escaped}' }}; " if escaped else "")
        + "if ($dlg.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dlg.SelectedPath }"
    )
    proc = subprocess.run(
        ["powershell", "-NoProfile", "-STA", "-Command", ps_script],
        capture_output=True,
        text=True,
        timeout=120,
    )
    picked = (proc.stdout or "").strip()
    return picked if picked else None


@router.post("/pick-folder")
async def pick_folder_fallback(payload: PickFolderPayload) -> dict[str, str | None]:
    picked = await asyncio.to_thread(_pick_folder_windows, payload.initial_dir.strip())
    return {"path": picked}


@router.get("/speech")
def get_speech() -> dict[str, Any]:
    return speech_status(get_db())


@router.put("/speech")
def update_speech(payload: SpeechSettingsUpdate) -> dict[str, Any]:
    db = get_db()
    try:
        save_speech_settings(db, payload.model_dump(exclude_none=True))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return speech_status(db)


@router.post("/speech/check")
async def test_speech() -> dict[str, Any]:
    return await check_speech(get_db())


@router.get("/llm-profiles")
def list_llm_profiles() -> list[dict[str, Any]]:
    db = get_db()
    items = db.list_llm_profiles(mask_keys=True)
    for it in items:
        it.pop("api_key", None)
        it["efforts"] = supported_efforts(it)
    return items


def _check_effort(profile: dict[str, Any]) -> None:
    effort = profile.get("reasoning_effort")
    if effort and effort not in supported_efforts(profile):
        raise HTTPException(
            status_code=400, detail=f"'{profile['model']}' has no thinking level '{effort}'"
        )


@router.post("/llm-profiles")
def create_llm_profile(payload: LLMProfileCreate) -> dict[str, Any]:
    db = get_db()
    _check_effort(payload.model_dump())
    created = db.create_llm_profile(payload.model_dump())
    created["api_key_masked"] = (
        created["api_key"][:4] + "…" + created["api_key"][-4:]
        if len(created["api_key"]) > 10
        else "****"
    )
    created.pop("api_key", None)
    created["efforts"] = supported_efforts(created)
    return created


@router.put("/llm-profiles/{profile_id}")
def update_llm_profile(profile_id: str, payload: LLMProfileUpdate) -> dict[str, Any]:
    db = get_db()
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("reasoning_effort"):
        _check_effort({**(db.get_llm_profile(profile_id) or {}), **changes})
    updated = db.update_llm_profile(profile_id, changes)
    if not updated:
        raise HTTPException(status_code=404, detail="LLM profile not found")
    updated["api_key_masked"] = (
        updated["api_key"][:4] + "…" + updated["api_key"][-4:]
        if len(updated["api_key"]) > 10
        else "****"
    )
    updated.pop("api_key", None)
    updated["efforts"] = supported_efforts(updated)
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


# ---- OCR Model Pool ----
def _public_ocr(profile: dict[str, Any]) -> dict[str, Any]:
    item = dict(profile)
    cfg = dict(item.get("config") or {})
    key = str(cfg.get("api_key") or "")
    if key:
        item["api_key_masked"] = key[:4] + "\u2026" + key[-4:] if len(key) > 10 else "****"
    cfg.pop("api_key", None)
    item["config"] = cfg
    return item


def _require_ocr(profile_id: str) -> dict[str, Any]:
    prof = get_db().get_ocr_profile(profile_id)
    if not prof:
        raise HTTPException(status_code=404, detail="OCR profile not found")
    return prof


def _check_provider(provider_type: str) -> None:
    if provider_type not in OCR_PROVIDER_TYPES:
        raise HTTPException(status_code=400, detail=f"Unsupported provider type: {provider_type}")


@router.get("/ocr-profiles")
def list_ocr_profiles() -> list[dict[str, Any]]:
    return [_public_ocr(p) for p in get_db().list_ocr_profiles()]


@router.post("/ocr-profiles")
def create_ocr_profile(payload: OCRProfilePayload) -> dict[str, Any]:
    _check_provider(payload.provider_type)
    return _public_ocr(get_db().create_ocr_profile(payload.model_dump()))


@router.put("/ocr-profiles/{profile_id}")
def update_ocr_profile(profile_id: str, payload: OCRProfileUpdate) -> dict[str, Any]:
    if payload.provider_type:
        _check_provider(payload.provider_type)
    updated = get_db().update_ocr_profile(profile_id, payload.model_dump(exclude_none=True))
    if not updated:
        raise HTTPException(status_code=404, detail="OCR profile not found")
    return _public_ocr(updated)


@router.delete("/ocr-profiles/{profile_id}")
def delete_ocr_profile(profile_id: str) -> dict[str, bool]:
    if not get_db().delete_ocr_profile(profile_id):
        raise HTTPException(status_code=404, detail="OCR profile not found")
    return {"deleted": True}


@router.post("/ocr-profiles/{profile_id}/test")
async def test_ocr(profile_id: str) -> dict[str, Any]:
    return await test_ocr_profile(_require_ocr(profile_id))


def _mineru_cfg(profile: dict[str, Any]) -> dict[str, Any]:
    if profile["provider_type"] != "mineru_local":
        raise HTTPException(status_code=400, detail="Only Local MinerU profiles have a service to manage.")
    cfg = profile["config"]
    return {
        "exe": str(cfg.get("exe") or ""),
        "host": str(cfg.get("host") or "127.0.0.1"),
        "port": int(cfg.get("port") or 8765),
        "tier": str(cfg.get("tier") or "standard"),
    }


@router.get("/ocr-profiles/{profile_id}/service")
async def ocr_service_status(profile_id: str) -> dict[str, Any]:
    c = _mineru_cfg(_require_ocr(profile_id))
    return await asyncio.to_thread(mineru_manager.status, c["host"], c["port"])


@router.post("/ocr-profiles/{profile_id}/start")
async def ocr_service_start(profile_id: str) -> dict[str, Any]:
    c = _mineru_cfg(_require_ocr(profile_id))
    try:
        await asyncio.to_thread(mineru_manager.start, c["exe"], c["host"], c["port"], c["tier"])
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"{type(exc).__name__}: {exc}")
    return await asyncio.to_thread(mineru_manager.status, c["host"], c["port"])


@router.post("/ocr-profiles/{profile_id}/stop")
async def ocr_service_stop(profile_id: str) -> dict[str, Any]:
    c = _mineru_cfg(_require_ocr(profile_id))
    stopped = await asyncio.to_thread(mineru_manager.stop, c["host"], c["port"])
    status = await asyncio.to_thread(mineru_manager.status, c["host"], c["port"])
    return {**status, "stopped": stopped}
