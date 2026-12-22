"""Chat engines a session can use. Add an engine by listing it in ``_ENGINES``."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .api import ApiEngine
from .base import ChatEngine, EngineStatus, EngineTurn
from .claude_code import ClaudeCodeEngine

DEFAULT_ENGINE_ID = ApiEngine.id

_ENGINES: dict[str, ChatEngine] = {e.id: e for e in (ApiEngine(), ClaudeCodeEngine())}


def get_engine(engine_id: str) -> ChatEngine:
    engine = _ENGINES.get(engine_id)
    if engine is None:
        raise ValueError(f"Unknown chat engine '{engine_id}'")
    return engine


def list_engine_status(refresh: bool = False) -> list[dict[str, Any]]:
    engines = list(_ENGINES.values())
    with ThreadPoolExecutor(max_workers=len(engines)) as pool:
        return [s.to_dict() for s in pool.map(lambda e: e.probe(refresh), engines)]


__all__ = [
    "DEFAULT_ENGINE_ID",
    "ChatEngine",
    "EngineStatus",
    "EngineTurn",
    "get_engine",
    "list_engine_status",
]
