"""Local-only access guard: reject browser requests coming from untrusted websites.

The sidecar listens on loopback, but any web page opened in the user's browser can still
send requests to it. CORS alone only hides responses, so requests are also refused before
they reach a route when their ``Origin`` is untrusted or their ``Host`` is not loopback
(the latter blocks DNS rebinding). Non-browser clients send no ``Origin`` and are unaffected.
"""
from __future__ import annotations

import ipaddress
import os
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

ALLOWED_ORIGINS: tuple[str, ...] = (
    # Tauri WebView (Windows / macOS & Linux)
    "http://tauri.localhost",
    "https://tauri.localhost",
    "tauri://localhost",
    # Vite dev & preview server
    "http://127.0.0.1:5173",
    "http://localhost:5173",
)

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def get_allowed_hosts() -> frozenset[str]:
    """Loopback names plus optional comma-separated ``HERON_ALLOWED_HOSTS`` entries."""
    extra = os.environ.get("HERON_ALLOWED_HOSTS", "")
    return _LOOPBACK_HOSTS | {h.strip().lower() for h in extra.split(",") if h.strip()}


def is_local_url(url: str) -> bool:
    """Whether the server at ``url`` is this computer or in the private network."""
    host = (urlsplit(url).hostname or "").lower()
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host == "localhost"
    return address.is_loopback or address.is_private


def _hostname(host_header: str) -> str:
    try:
        return (urlsplit(f"//{host_header}").hostname or "").lower()
    except ValueError:
        return ""


class LocalAccessMiddleware:
    """Pure ASGI middleware so that SSE responses are streamed through untouched."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self.allowed_hosts = get_allowed_hosts()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        host = headers.get("host", "")
        if _hostname(host) not in self.allowed_hosts:
            await self._reject("Host is not allowed", scope, receive, send)
            return

        origin = headers.get("origin")
        if origin is not None and origin not in ALLOWED_ORIGINS:
            # The backend may serve the built frontend itself (same-origin requests).
            if origin != f"{scope.get('scheme', 'http')}://{host}":
                await self._reject("Origin is not allowed", scope, receive, send)
                return

        await self.app(scope, receive, send)

    @staticmethod
    async def _reject(detail: str, scope: Scope, receive: Receive, send: Send) -> None:
        await JSONResponse({"detail": detail}, status_code=403)(scope, receive, send)
