"""Chat engines a session can use. Add an engine by listing it in ``_ENGINES``."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from typing import Any

from ..db import HeronDB
from .api import ApiEngine
from .base import ChatEngine, EngineSettings, EngineStatus, EngineTurn
from .claude_code import ClaudeCodeEngine

DEFAULT_ENGINE_ID = ApiEngine.id

_ENGINES: dict[str, ChatEngine] = {e.id: e for e in (ApiEngine(), ClaudeCodeEngine())}


def get_engine(engine_id: str) -> ChatEngine:
    engine = _ENGINES.get(engine_id)
    if engine is None:
        raise ValueError(f"Unknown chat engine '{engine_id}'")
    return engine


def list_engine_status(
    db: HeronDB, refresh: bool = False, probe: bool = True
) -> list[dict[str, Any]]:
    """``probe=False`` answers at once, without starting any program."""
    engines = list(_ENGINES.values())
    if probe:
        with ThreadPoolExecutor(max_workers=len(engines)) as pool:
            statuses = list(pool.map(lambda e: e.probe(refresh), engines))
    else:
        statuses = [e.describe() for e in engines]
    return [{**s.to_dict(), "settings": asdict(EngineSettings.load(db, s.id))} for s in statuses]


def save_engine_settings(db: HeronDB, engine_id: str, settings: EngineSettings) -> dict[str, Any]:
    engine = get_engine(engine_id)
    if not engine.models:
        raise ValueError(f"Chat engine '{engine_id}' has no settings")
    if settings.model and settings.model not in engine.models:
        raise ValueError(f"Unknown model '{settings.model}'")
    if settings.effort and settings.effort not in engine.efforts:
        raise ValueError(f"Unknown effort '{settings.effort}'")
    settings.save(db, engine_id)
    return asdict(EngineSettings.load(db, engine_id))


__all__ = [
    "DEFAULT_ENGINE_ID",
    "ChatEngine",
    "EngineSettings",
    "EngineStatus",
    "EngineTurn",
    "get_engine",
    "list_engine_status",
    "save_engine_settings",
]
