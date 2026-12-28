"""Framework Agent Chat, Sessions Tree, Presets, and Agents.md API."""
from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.core.agent_harness import (
    list_preset_goals,
    resolve_command_approval,
    resolve_tool_approval,
)
from backend.core.agent_mcp_bridge import format_loopback_base_url
from backend.core.agent_run_manager import agent_run_manager
from backend.core.agent_tools import (
    get_agents_md_path,
    get_folder_agents_md_path,
    read_agents_md,
    read_folder_agents_md,
    resolve_workspace_root,
    write_agents_md,
    write_folder_agents_md,
)
from backend.core.chat_engines import (
    DEFAULT_ENGINE_ID,
    EngineSettings,
    get_engine,
    list_engine_status,
    save_engine_settings,
)
from backend.core.db import HeronDB, get_db
from backend.core.module_registry import (
    get_module,
    list_workspace_modules,
    resolve_module_workspace_dir,
)

router = APIRouter(prefix="/api/agent", tags=["agent"])


# A model without the chosen level falls back to its default when the message is sent.
Effort = Literal["", "none", "low", "medium", "high", "xhigh", "max"]


class CreateSessionPayload(BaseModel):
    module_type: str = Field(..., min_length=1)
    workspace_id: str = Field(..., min_length=1)
    title: str = "New Chat"
    model_profile_id: str = ""
    engine_id: str = DEFAULT_ENGINE_ID
    reasoning_effort: Effort = ""


class UpdateSessionPayload(BaseModel):
    title: str | None = None
    archived: bool | None = None
    model_profile_id: str | None = None
    engine_id: str | None = None
    reasoning_effort: Effort | None = None


class EngineSettingsPayload(BaseModel):
    enabled: bool
    model: str = ""
    effort: str = ""


class ApproveCommandPayload(BaseModel):
    approval_id: str = Field(..., min_length=1)
    approved: bool
    reason: str = ""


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
    ui_context: dict[str, Any] | None = None


@router.get("/tree")
def get_agent_tree(include_archived: bool = Query(default=False)) -> list[dict[str, Any]]:
    db = get_db()
    all_sessions = db.list_all_chat_sessions(include_archived=include_archived)
    sessions_by_key: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for s in all_sessions:
        sessions_by_key.setdefault((s["module_type"], s["workspace_id"]), []).append(s)

    modules_out: list[dict[str, Any]] = []
    data_root = db.get_data_root()

    for manifest in list_workspace_modules():
        mod_type = manifest.id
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

        items = manifest.list_workspaces(db) if manifest.list_workspaces else []

        for item in items:
            item_id = item["id"]
            fid = item.get("folder_id") or ""
            ws_root = resolve_module_workspace_dir(db, mod_type, item_id, create=False)
            has_agents = ws_root is not None and (ws_root / "Agents.md").is_file()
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


def _require_engine(engine_id: str) -> str:
    try:
        return get_engine(engine_id).id
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


def _require_engine_for_module(module_type: str, engine_id: str) -> str:
    resolved = _require_engine(engine_id)
    manifest = get_module(module_type)
    if manifest is not None and not manifest.supports_chat_engine(resolved):
        raise HTTPException(
            status_code=400,
            detail=f"Module '{module_type}' does not support chat engine '{resolved}'",
        )
    return resolved


@router.get("/engines")
def list_engines(
    refresh: bool = Query(default=False), probe: bool = Query(default=True)
) -> list[dict[str, Any]]:
    """Report which chat engines are installed and signed in; never sends a model request.

    ``probe=false`` answers at once with what is already known.
    """
    return list_engine_status(get_db(), refresh=refresh, probe=probe)


@router.put("/engines/{engine_id}/settings")
def update_engine_settings(engine_id: str, payload: EngineSettingsPayload) -> dict[str, Any]:
    try:
        return save_engine_settings(
            get_db(),
            engine_id,
            EngineSettings(enabled=payload.enabled, model=payload.model, effort=payload.effort),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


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
    module_type = payload.module_type.strip()
    workspace_id = payload.workspace_id.strip()
    engine_id = _require_engine_for_module(module_type, payload.engine_id)
    try:
        resolve_workspace_root(db, module_type, workspace_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return db.create_chat_session(
        module_type=module_type,
        workspace_id=workspace_id,
        title=payload.title,
        model_profile_id=payload.model_profile_id,
        engine_id=engine_id,
        reasoning_effort=payload.reasoning_effort,
    )


@router.patch("/sessions/{session_id}")
def update_session(session_id: str, payload: UpdateSessionPayload) -> dict[str, Any]:
    db = get_db()
    session = db.get_chat_session(session_id)
    effort = payload.reasoning_effort
    if session and payload.engine_id:
        _require_engine_for_module(str(session.get("module_type") or ""), payload.engine_id)
        if payload.engine_id != session["engine_id"]:
            # Each engine keeps its own context, so a started conversation stays on its engine.
            if agent_run_manager.has_active_run(session_id) or db.list_chat_messages(session_id):
                raise HTTPException(status_code=409, detail="A started chat cannot change its engine")
            effort = effort or ""  # the same level name means something else to another engine
    updated = db.update_chat_session(
        session_id,
        title=payload.title,
        archived=payload.archived,
        model_profile_id=payload.model_profile_id,
        engine_id=payload.engine_id or None,
        reasoning_effort=effort,
    )
    if not updated:
        raise HTTPException(status_code=404, detail="Chat session not found")
    return updated


@router.delete("/sessions/{session_id}")
async def delete_session(session_id: str) -> dict[str, bool]:
    # A run left behind would keep using the model and store messages without a session.
    await agent_run_manager.cancel_run(session_id)
    if not get_db().delete_chat_session(session_id):
        raise HTTPException(status_code=404, detail="Chat session not found")
    return {"deleted": True}


class BatchSessionsPayload(BaseModel):
    session_ids: list[str]
    action: Literal["archive", "unarchive", "delete"]


@router.post("/sessions/batch")
async def change_sessions(payload: BatchSessionsPayload) -> dict[str, int]:
    """Archive, restore or delete several sessions; ones that no longer exist are skipped."""
    if payload.action == "delete":
        for session_id in payload.session_ids:
            await agent_run_manager.cancel_run(session_id)
    db = get_db()
    changed = 0
    for session_id in payload.session_ids:
        if payload.action == "delete":
            done = db.delete_chat_session(session_id)
        else:
            done = db.update_chat_session(session_id, archived=payload.action == "archive")
        changed += bool(done)
    return {"changed": changed}


@router.get("/sessions/{session_id}/messages")
def list_session_messages(session_id: str) -> list[dict[str, Any]]:
    db = get_db()
    if not db.get_chat_session(session_id):
        raise HTTPException(status_code=404, detail="Chat session not found")
    return db.list_chat_messages(session_id)


@router.post("/sessions/{session_id}/approve-command")
def approve_command(session_id: str, payload: ApproveCommandPayload) -> dict[str, bool]:
    ok = resolve_command_approval(
        session_id, payload.approval_id, payload.approved, reason=payload.reason
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Pending command approval not found")
    return {"ok": True}


@router.post("/sessions/{session_id}/approve-tool")
def approve_tool(session_id: str, payload: ApproveCommandPayload) -> dict[str, bool]:
    ok = resolve_tool_approval(
        session_id, payload.approval_id, payload.approved, reason=payload.reason
    )
    if not ok:
        raise HTTPException(status_code=404, detail="Pending tool approval not found")
    return {"ok": True}


@router.get("/runs/active")
def list_active_runs() -> list[dict[str, Any]]:
    return agent_run_manager.list_active_runs()


@router.post("/sessions/{session_id}/cancel")
async def cancel_agent_run(session_id: str) -> dict[str, bool]:
    db = get_db()
    if not db.get_chat_session(session_id):
        raise HTTPException(status_code=404, detail="Chat session not found")
    cancelled = await agent_run_manager.cancel_run(session_id)
    return {"ok": True, "cancelled": cancelled}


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
async def stream_agent_chat(
    session_id: str,
    payload: StreamChatPayload,
    request: Request,
) -> StreamingResponse:
    db = get_db()
    session = db.get_chat_session(session_id)
    if not session:
        raise HTTPException(status_code=404, detail="Chat session not found")
    if session.get("kind") == "pipeline_trace":
        raise HTTPException(status_code=400, detail="Pipeline trace sessions are read-only")

    policy = payload.command_policy if payload.command_policy in ("ask", "auto", "disabled") else "ask"
    server = request.scope.get("server")
    server_base_url = (
        format_loopback_base_url(server[0], server[1])
        if isinstance(server, (tuple, list)) and len(server) >= 2
        else ""
    )

    try:
        agent_run_manager.start_run(
            db=db,
            session_id=session_id,
            user_message=payload.message,
            model_profile_id=payload.model_profile_id,
            command_policy=policy,
            preset_goal_id=payload.preset_goal_id,
            ui_context=payload.ui_context,
            server_base_url=server_base_url,
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))

    async def _event_gen():
        async for ev in agent_run_manager.subscribe(session_id, after_seq=0):
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/sessions/{session_id}/stream")
async def resume_agent_chat_stream(
    session_id: str,
    after_seq: int = Query(default=0, ge=0),
) -> StreamingResponse:
    db = get_db()
    if not db.get_chat_session(session_id):
        raise HTTPException(status_code=404, detail="Chat session not found")

    async def _event_gen():
        async for ev in agent_run_manager.subscribe(session_id, after_seq=after_seq):
            yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"

    return StreamingResponse(
        _event_gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
