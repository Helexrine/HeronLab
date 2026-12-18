"""Framework Agent Chat, Sessions Tree, Presets, and Agents.md API."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.core.agent_harness import (
    list_preset_goals,
    resolve_command_approval,
    run_agent_turn_stream,
)
from backend.core.agent_tools import (
    get_agents_md_path,
    get_folder_agents_md_path,
    read_agents_md,
    read_folder_agents_md,
    resolve_workspace_root,
    write_agents_md,
    write_folder_agents_md,
)
from backend.core.db import HeronDB, get_db

router = APIRouter(prefix="/api/agent", tags=["agent"])


class CreateSessionPayload(BaseModel):
    module_type: str = Field(..., min_length=1)
    workspace_id: str = Field(..., min_length=1)
    title: str = "New Chat"
    model_profile_id: str = ""


class UpdateSessionPayload(BaseModel):
    title: str | None = None
    archived: bool | None = None
    model_profile_id: str | None = None


class ApproveCommandPayload(BaseModel):
    approval_id: str = Field(..., min_length=1)
    approved: bool


class SaveAgentsMdPayload(BaseModel):
    module_type: str = Field(..., min_length=1)
    workspace_id: str = Field(..., min_length=1)
    content: str = ""


class SaveFolderAgentsMdPayload(BaseModel):
    module_type: str = Field(..., min_length=1)
    folder_id: str = Field(..., min_length=1)
    content: str = ""


class StreamChatPayload(BaseModel):
    message: str = Field(..., min_length=1)
    model_profile_id: str = ""
    command_policy: str = "ask"
    preset_goal_id: str | None = None


@router.get("/tree")
def get_agent_tree(include_archived: bool = Query(default=False)) -> list[dict[str, Any]]:
    db = get_db()
    all_sessions = db.list_all_chat_sessions(include_archived=include_archived)
    sessions_by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for s in all_sessions:
        sessions_by_key.setdefault((s["module_type"], s["workspace_id"]), []).append(s)

    modules_out: list[dict[str, Any]] = []
    data_root = db.get_data_root()

    for mod_type in ("textbook", "syllabus"):
        folders = db.list_folders(mod_type)
        folder_map: dict[str, dict[str, Any]] = {
            f["id"]: {
                "id": f["id"],
                "name": f["name"],
                "sort_order": f["sort_order"],
                "has_agents_md": get_folder_agents_md_path(
                    data_root, mod_type, f["id"]
                ).is_file(),
                "workspaces": [],
            }
            for f in folders
        }
        ungrouped: list[dict[str, Any]] = []

        if mod_type == "textbook":
            items = db.list_workspaces(module_type="textbook")
        else:
            items = db.list_syllabi()

        for item in items:
            item_id = item["id"]
            fid = item.get("folder_id") or ""
            if mod_type == "textbook":
                ws_root = Path(item["workspace_path"])
            else:
                ws_root = data_root / "syllabi" / item_id
            has_agents = (ws_root / "Agents.md").is_file()
            ws_entry = {
                "id": item_id,
                "title": item.get("title", ""),
                "subject": item.get("subject", ""),
                "folder_id": fid,
                "has_agents_md": has_agents,
                "sessions": sessions_by_key.get((mod_type, item_id), []),
            }
            if fid and fid in folder_map:
                folder_map[fid]["workspaces"].append(ws_entry)
            else:
                ungrouped.append(ws_entry)

        modules_out.append(
            {
                "module_type": mod_type,
                "folders": list(folder_map.values()),
                "ungrouped_workspaces": ungrouped,
            }
        )

    return modules_out


@router.get("/sessions")
def list_sessions(
    module_type: str = Query(..., min_length=1),
    workspace_id: str = Query(..., min_length=1),
    include_archived: bool = Query(default=False),
) -> list[dict[str, Any]]:
    return get_db().list_chat_sessions(module_type, workspace_id, include_archived=include_archived)


@router.post("/sessions")
def create_session(payload: CreateSessionPayload) -> dict[str, Any]:
    db = get_db()
    try:
        resolve_workspace_root(db, payload.module_type.strip(), payload.workspace_id.strip())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return db.create_chat_session(
        module_type=payload.module_type.strip(),
        workspace_id=payload.workspace_id.strip(),
        title=payload.title,
        model_profile_id=payload.model_profile_id,
    )


@router.patch("/sessions/{session_id}")
def update_session(session_id: str, payload: UpdateSessionPayload) -> dict[str, Any]:
    updated = get_db().update_chat_session(
        session_id,
        title=payload.title,
        archived=payload.archived,
        model_profile_id=payload.model_profile_id,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Chat session not found")
    return updated


@router.delete("/sessions/{session_id}")
def delete_session(session_id: str) -> dict[str, bool]:
    if not get_db().delete_chat_session(session_id):
        raise HTTPException(status_code=404, detail="Chat session not found")
    return {"deleted": True}


@router.get("/sessions/{session_id}/messages")
def list_session_messages(session_id: str) -> list[dict[str, Any]]:
    db = get_db()
    if not db.get_chat_session(session_id):
        raise HTTPException(status_code=404, detail="Chat session not found")
    return db.list_chat_messages(session_id)


@router.post("/sessions/{session_id}/approve-command")
def approve_command(session_id: str, payload: ApproveCommandPayload) -> dict[str, bool]:
    ok = resolve_command_approval(session_id, payload.approval_id, payload.approved)
    if not ok:
        raise HTTPException(status_code=404, detail="Pending command approval not found")
    return {"ok": True}


@router.get("/presets")
def get_presets(module_type: str = Query(..., min_length=1)) -> list[dict[str, Any]]:
    return list_preset_goals(module_type)


def _require_folder(module_type: str, folder_id: str) -> tuple[HeronDB, str, str]:
    db = get_db()
    mod = (module_type or "").strip()
    fid = (folder_id or "").strip()
    folder = db.get_folder(fid) if fid else None
    if not folder or folder.get("module_type") != mod:
        raise HTTPException(status_code=404, detail="Folder not found")
    return db, mod, fid


@router.get("/agents-md")
def get_agents_md(
    module_type: str = Query(..., min_length=1),
    workspace_id: str = Query(..., min_length=1),
) -> dict[str, Any]:
    db = get_db()
    try:
        ws_root = resolve_workspace_root(db, module_type, workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    exists, content = read_agents_md(ws_root)
    return {
        "module_type": module_type,
        "workspace_id": workspace_id,
        "exists": exists,
        "path": str(get_agents_md_path(ws_root)),
        "content": content,
    }


@router.put("/agents-md")
def put_agents_md(payload: SaveAgentsMdPayload) -> dict[str, Any]:
    db = get_db()
    try:
        ws_root = resolve_workspace_root(db, payload.module_type.strip(), payload.workspace_id.strip())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    path = write_agents_md(ws_root, payload.content)
    return {
        "module_type": payload.module_type.strip(),
        "workspace_id": payload.workspace_id.strip(),
        "exists": True,
        "path": str(path),
        "content": payload.content,
    }


@router.get("/folder-agents-md")
def get_folder_agents_md(
    module_type: str = Query(..., min_length=1),
    folder_id: str = Query(..., min_length=1),
) -> dict[str, Any]:
    db, mod, fid = _require_folder(module_type, folder_id)
    exists, content = read_folder_agents_md(db.get_data_root(), mod, fid)
    return {
        "module_type": mod,
        "folder_id": fid,
        "exists": exists,
        "path": str(get_folder_agents_md_path(db.get_data_root(), mod, fid)),
        "content": content,
    }


@router.put("/folder-agents-md")
def put_folder_agents_md(payload: SaveFolderAgentsMdPayload) -> dict[str, Any]:
    db, mod, fid = _require_folder(payload.module_type, payload.folder_id)
    path = write_folder_agents_md(db.get_data_root(), mod, fid, payload.content)
    return {
        "module_type": mod,
        "folder_id": fid,
        "exists": True,
        "path": str(path),
        "content": payload.content,
    }


@router.post("/sessions/{session_id}/stream")
async def stream_agent_chat(session_id: str, payload: StreamChatPayload) -> StreamingResponse:
    db = get_db()
    session = db.get_chat_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Chat session not found")
    if session.get("kind") == "pipeline_trace":
        raise HTTPException(status_code=400, detail="Pipeline trace sessions are read-only")

    policy = payload.command_policy if payload.command_policy in ("ask", "auto", "disabled") else "ask"

    async def _event_gen():
        async for ev in run_agent_turn_stream(
            db=db,
            session_id=session_id,
            user_message=payload.message,
            model_profile_id=payload.model_profile_id,
            command_policy=policy,
            preset_goal_id=payload.preset_goal_id,
        ):
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
