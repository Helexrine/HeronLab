"""API of the video notes module."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.core.db import get_db
from backend.core.text_models import text_model_name
from backend.core.workspace_rows import archive_workspace

from . import service
from .notes import NotesError, NotesStore
from .settings import MODULE_ID, default_profile_id, get_template, public_settings, save_settings
from .transcribe import TranscribeError, TranscribeOptions

router = APIRouter(prefix="/api/modules/video_notes", tags=["video_notes"])


class VideoOpen(BaseModel):
    source: str = Field(..., min_length=1)


class VideoRename(BaseModel):
    title: str = Field(..., min_length=1)


class RunRequest(BaseModel):
    template: str = ""  # empty = transcript only
    profile_id: str = ""
    feedback: str = ""
    language: str = Field("", pattern=r"^[A-Za-z-]{0,12}$")
    use_subtitles: bool = True
    force_transcribe: bool = False
    allow_upload: bool = False  # send the sound of a local video to an online speech service


class UnclearDecision(BaseModel):
    replacement: str | None = None  # None = the words are right as they are


class CorrectionDecision(BaseModel):
    applied: bool


def _require(workspace_id: str) -> dict[str, Any]:
    ws = get_db().get_workspace(workspace_id)
    if not ws or ws["module_type"] != MODULE_ID:
        raise HTTPException(status_code=404, detail="Video not found")
    return ws


def _store(workspace_id: str) -> NotesStore:
    return NotesStore(service.work_dir(_require(workspace_id)))


@router.get("/settings")
def api_get_settings() -> dict[str, Any]:
    return public_settings(get_db())


@router.put("/settings")
def api_save_settings(payload: dict[str, Any]) -> dict[str, Any]:
    save_settings(get_db(), payload)
    return public_settings(get_db())


@router.get("/workspaces")
def api_list_videos() -> list[dict[str, Any]]:
    return get_db().list_workspaces(module_type=MODULE_ID)


@router.post("/workspaces")
async def api_open_video(payload: VideoOpen) -> dict[str, Any]:
    try:
        ws, existed = await service.open_video(get_db(), payload.source)
    except TranscribeError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {**ws, "existed": existed}


@router.get("/workspaces/{workspace_id}")
def api_get_video(workspace_id: str) -> dict[str, Any]:
    return service.details(_require(workspace_id))


@router.put("/workspaces/{workspace_id}")
def api_rename_video(workspace_id: str, payload: VideoRename) -> dict[str, Any]:
    ws = _require(workspace_id)
    title = payload.title.strip()
    if not title:
        raise HTTPException(status_code=400, detail="The title is empty.")
    # Only the title: the folder keeps the name of the video id.
    return get_db().rename_workspace(
        ws["id"], title=title, slug=ws["slug"], subject=ws["subject"],
        workspace_path=ws["workspace_path"], output_path=ws["output_path"],
    ) or ws


@router.delete("/workspaces/{workspace_id}")
def api_archive_video(workspace_id: str) -> dict[str, Any]:
    ws, db = _require(workspace_id), get_db()
    if service.is_busy(ws["id"]):
        raise HTTPException(status_code=409, detail="Stop the running task first.")
    try:
        return archive_workspace(db, ws, service.workspaces_root(db) / "ARCHIVED")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Failed to archive the video: {exc}") from exc


@router.post("/workspaces/{workspace_id}/run")
async def api_run(workspace_id: str, payload: RunRequest) -> dict[str, Any]:
    ws, db = _require(workspace_id), get_db()
    if service.is_busy(ws["id"]):
        raise HTTPException(status_code=409, detail="A task is already running for this video.")
    template, profile_id = None, ""
    if payload.template:
        try:
            template = get_template(db, payload.template)
        except NotesError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        # A local video is never sent to an online model unless the user picks one.
        profile_id = payload.profile_id or default_profile_id(db, ws["meta"]["video"]["platform"])
        if not text_model_name(db, profile_id):
            raise HTTPException(status_code=400, detail="Choose a model first.")
    options = TranscribeOptions(
        payload.language, payload.use_subtitles, payload.force_transcribe, payload.allow_upload
    )
    return service.start_run(db, ws, options, template, profile_id, payload.feedback).to_dict()


@router.get("/workspaces/{workspace_id}/notes/{template_id}")
def api_get_notes(workspace_id: str, template_id: str, version: int | None = None) -> dict[str, Any]:
    store = _store(workspace_id)
    try:
        return _with_markdown(store, store.load(template_id, version))
    except NotesError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


_VERSION = "/workspaces/{workspace_id}/notes/{template_id}/versions/{version}"


@router.post(_VERSION + "/activate")
def api_activate_notes(workspace_id: str, template_id: str, version: int) -> dict[str, Any]:
    store = _store(workspace_id)
    try:
        return _with_markdown(store, store.activate(template_id, version))
    except NotesError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(_VERSION + "/unclear/{item_id}")
def api_settle_unclear(
    workspace_id: str, template_id: str, version: int, item_id: str, payload: UnclearDecision
) -> dict[str, Any]:
    store = _store(workspace_id)
    try:
        return _with_markdown(store, store.resolve(template_id, version, item_id, payload.replacement))
    except NotesError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post(_VERSION + "/corrections/{item_id}")
def api_set_correction(
    workspace_id: str, template_id: str, version: int, item_id: str, payload: CorrectionDecision
) -> dict[str, Any]:
    store = _store(workspace_id)
    try:
        return _with_markdown(
            store, store.set_correction(template_id, version, item_id, payload.applied)
        )
    except NotesError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


def _with_markdown(store: NotesStore, notes: dict[str, Any]) -> dict[str, Any]:
    path = store.path(notes["template"], notes["version"], "md")
    return {**notes, "markdown": path.read_text(encoding="utf-8"), "markdown_path": str(path)}
