"""Websites opened in the user's browser must not be able to drive the local backend."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core.db import HeronDB, reset_db_singleton
from backend.core.local_access import ALLOWED_ORIGINS
from backend.main import create_app


@pytest.fixture()
def client():
    tmp = Path(__file__).resolve().parent / ".test_tmp" / "local_access"
    shutil.rmtree(tmp, ignore_errors=True)
    data_root = tmp / "heron_data"
    os.makedirs(data_root, exist_ok=True)
    os.environ["HERON_DATA_ROOT"] = str(data_root)
    os.environ["HERON_POINTER_DIR"] = str(tmp / "pointer")
    db = HeronDB(db_path=data_root / "heron.db")
    reset_db_singleton(db)
    try:
        yield TestClient(create_app(), base_url="http://127.0.0.1:43210"), db
    finally:
        reset_db_singleton(None)


@pytest.mark.parametrize("origin", ALLOWED_ORIGINS)
def test_app_origins_are_allowed(client, origin: str) -> None:
    c, _db = client
    res = c.get("/api/health", headers={"Origin": origin})
    assert res.status_code == 200
    assert res.headers["access-control-allow-origin"] == origin

    preflight = c.options(
        "/api/folders",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )
    assert preflight.status_code == 200
    assert preflight.headers["access-control-allow-origin"] == origin


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "null",
        "http://127.0.0.1:9999",
        "http://tauri.localhost.evil.example",
    ],
)
def test_foreign_origins_are_refused_before_side_effects(client, origin: str) -> None:
    c, db = client
    body = {"module_type": "textbook", "name": "Injected"}
    res = c.post("/api/folders", json=body, headers={"Origin": origin})
    assert res.status_code == 403
    assert "access-control-allow-origin" not in res.headers
    assert db.list_folders("textbook") == []

    # The same request without a foreign Origin works, so the 403 above is the guard's doing.
    assert c.post("/api/folders", json=body).status_code == 200


def test_same_origin_and_non_browser_clients_are_allowed(client) -> None:
    c, _db = client
    assert c.get("/api/health").status_code == 200
    assert (
        c.get("/api/health", headers={"Origin": "http://127.0.0.1:43210"}).status_code == 200
    )


@pytest.mark.parametrize("host", ["evil.example:43210", "127.0.0.1.evil.example", "[bad"])
def test_dns_rebinding_hosts_are_refused(client, host: str) -> None:
    c, _db = client
    headers = {"Host": host, "Origin": f"http://{host}"}
    assert c.get("/api/health", headers=headers).status_code == 403


@pytest.mark.parametrize("host", ["localhost:8787", "127.0.0.1", "[::1]:8787"])
def test_loopback_hosts_are_allowed(client, host: str) -> None:
    c, _db = client
    assert c.get("/api/health", headers={"Host": host}).status_code == 200
