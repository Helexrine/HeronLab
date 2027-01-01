"""Heron FastAPI application entrypoint with pluggable module registration."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.core import installed_modules, process_tree
from backend.core.agent_mcp_bridge import router as agent_mcp_router
from backend.core.agent_run_manager import agent_run_manager
from backend.core.db import get_db
from backend.core.local_access import ALLOWED_ORIGINS, LocalAccessMiddleware
from backend.core.import_sources import router as import_sources_router
from backend.core.mcp import config_router as mcp_config_router
from backend.core.materials_api import router as materials_router
from backend.core.mineru_manager import mineru_manager
from backend.core.module_registry import drop_failed_module, list_modules, list_public_modules
from backend.routers.agent_chat import router as agent_chat_router
from backend.routers.folders import router as folders_router
from backend.routers.global_settings import router as global_router
from backend.routers.jobs import router as jobs_router
from backend.routers.module_manager import router as module_manager_router


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    await agent_run_manager.cancel_all()
    process_tree.kill_all()
    mineru_manager.stop_all()


def create_app() -> FastAPI:
    app = FastAPI(title="Heron Learning Toolbox", version="0.8.0-rc2", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(ALLOWED_ORIGINS),
        allow_methods=["*"],
        allow_headers=["*"],
    )
    # Added last so it runs first, before CORS handling and routing.
    app.add_middleware(LocalAccessMiddleware)

    installed_modules.begin_start()
    # Ensure DB & module files are initialized on startup
    db = get_db()
    for manifest in list_modules():
        if manifest.prepare_data is not None:
            try:
                with installed_modules.starting(manifest.id):
                    manifest.prepare_data(db)
            except Exception as exc:  # noqa: BLE001
                drop_failed_module(manifest, exc)

    app.include_router(global_router)
    app.include_router(jobs_router)
    app.include_router(folders_router)
    app.include_router(agent_chat_router)
    app.include_router(agent_mcp_router)
    for manifest in list_modules():
        if manifest.get_routers is not None:
            try:
                with installed_modules.starting(manifest.id):
                    module_routers = list(manifest.get_routers())
            except Exception as exc:  # noqa: BLE001
                drop_failed_module(manifest, exc)
                continue
            for module_router in module_routers:
                app.include_router(module_router)
    app.include_router(module_manager_router)
    app.include_router(installed_modules.router)
    app.include_router(materials_router)
    app.include_router(import_sources_router)
    app.include_router(mcp_config_router)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True, "modules": list_public_modules()}

    # Serve built frontend if frontend/dist exists
    dist_dir = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if dist_dir.is_dir():
        app.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="frontend")
    else:
        dev_index = Path(__file__).resolve().parents[1] / "frontend" / "index.html"
        if dev_index.is_file():

            @app.get("/", include_in_schema=False)
            def serve_dev_index() -> FileResponse:
                return FileResponse(dev_index)

    return app


app = create_app()
