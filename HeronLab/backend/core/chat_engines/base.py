"""The contract between the chat run manager and whatever produces the replies."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, AsyncIterator, Protocol

from ..db import HeronDB


@dataclass(frozen=True)
class EngineTurn:
    """One user message to answer."""

    db: HeronDB
    session: dict[str, Any]
    user_message: str
    model_profile_id: str = ""
    command_policy: str = "ask"
    preset_goal_id: str | None = None


@dataclass(frozen=True)
class EngineStatus:
    """What the UI needs to offer an engine. ``state`` tells why it can't be used."""

    id: str
    name: str
    state: str = "ready"  # ready | not_installed | outdated | signed_out | error
    read_only: bool = False
    version: str = ""
    min_version: str = ""
    account: str = ""
    config_dir: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ChatEngine(Protocol):
    id: str

    def probe(self, refresh: bool = False) -> EngineStatus:
        """Check the engine without sending a model request. May block."""

    def run_turn(self, turn: EngineTurn) -> AsyncIterator[dict[str, Any]]:
        """Answer one message: store it and the reply in SQLite and yield the SSE events.

        Cancelling the consuming task must also end everything the engine started.
        """
