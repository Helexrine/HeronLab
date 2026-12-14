"""In-process ASGI integration tests for FastAPI global, textbook, and static frontend routes."""
from __future__ import annotations

import asyncio
import os
import shutil
from pathlib import Path

import httpx

from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app


def test_http_api_and_frontend_bundle() -> None:
    tmp = Path(__file__).resolve().parent / ".test_tmp" / "api_routes"
    if tmp.exists():
        shutil.rmtree(tmp)
    os.makedirs(tmp, exist_ok=True)

    db = HeronDB(db_path=tmp / "heron.db")
    db.set_global_setting("data_root", str(tmp / "heron_data"))
    reset_db_singleton(db)

    async def _run() -> None:
        app = create_app()
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://heron.local") as client:
            # 1. Health & registered modules
            r_health = await client.get("/api/health")
            assert r_health.status_code == 200
            body = r_health.json()
            assert body["ok"] is True
            assert any(m["id"] == "textbook" for m in body["modules"])

            # 2. Global LLM profiles
            r_add = await client.post(
                "/api/global/llm-profiles",
                json={
                    "name": "Test-Model",
                    "base_url": "https://api.example.com/v1",
                    "api_key": "sk-test-1234567890",
                    "model": "test-chat",
                    "max_concurrency": 3,
                    "supports_vision": True,
                },
            )
            assert r_add.status_code == 200
            pid = r_add.json()["id"]

            # 3. Textbook tool settings & presets
            r_cfg = await client.put(
                "/api/modules/textbook/settings",
                json={"toc_profile_id": pid, "chapter_profile_id": pid, "mapping_profile_id": pid},
            )
            assert r_cfg.status_code == 200
            assert r_cfg.json()["chapter_profile_id"] == pid

            r_presets = await client.get("/api/modules/textbook/presets")
            assert r_presets.status_code == 200
            assert len(r_presets.json()) >= 2

            # 4. Create textbook workspace
            r_ws = await client.post(
                "/api/modules/textbook/workspaces",
                json={"title": "Pure Math Year 2", "subject": "AL-Mathematics"},
            )
            assert r_ws.status_code == 200
            ws_id = r_ws.json()["id"]

            r_detail = await client.get(f"/api/modules/textbook/workspaces/{ws_id}")
            assert r_detail.status_code == 200
            assert r_detail.json()["slug"] == "pure-math-year-2"

            # 5. Built React frontend index.html served at /
            r_root = await client.get("/")
            assert r_root.status_code == 200
            assert "Heron" in r_root.text

    try:
        asyncio.run(_run())
    finally:
        reset_db_singleton(None)
