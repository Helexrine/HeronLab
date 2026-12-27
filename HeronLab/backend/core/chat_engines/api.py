"""HeronLab's own tool-calling loop on top of an OpenAI-compatible API."""
from __future__ import annotations

from typing import Any, AsyncIterator

from .. import agent_harness
from .base import EngineStatus, EngineTurn


class ApiEngine:
    id = "api"
    models: tuple[str, ...] = ()
    efforts: tuple[str, ...] = ()  # these belong to each model profile

    def describe(self) -> EngineStatus:
        return EngineStatus(id=self.id, name="API")

    def probe(self, refresh: bool = False) -> EngineStatus:
        return self.describe()

    def run_turn(self, turn: EngineTurn) -> AsyncIterator[dict[str, Any]]:
        return agent_harness.run_agent_turn_stream(
            db=turn.db,
            session_id=turn.session["id"],
            user_message=turn.user_message,
            model_profile_id=turn.model_profile_id,
            command_policy=turn.command_policy,
            preset_goal_id=turn.preset_goal_id,
            ui_context=turn.ui_context,
        )
