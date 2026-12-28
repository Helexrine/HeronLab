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
    ui_context: dict[str, Any] | None = None
    server_base_url: str = ""


@dataclass(frozen=True)
class EngineStatus:
    """What the UI needs to offer an engine. ``state`` tells why it can't be used."""

    id: str
    name: str
    state: str = "ready"  # checking | ready | not_installed | outdated | signed_out | error
    read_only: bool = False
    version: str = ""
    min_version: str = ""
    account: str = ""
    config_dir: str = ""
    # Models the user can choose as default; empty when the engine has no settings.
    models: tuple[str, ...] = ()
    # Thinking levels the engine accepts, from weakest to strongest.
    efforts: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class EngineSettings:
    """What the user chose for an engine in the settings page."""

    enabled: bool = True
    model: str = ""  # empty leaves the choice to the engine
    effort: str = ""  # same

    @classmethod
    def load(cls, db: HeronDB, engine_id: str) -> EngineSettings:
        stored = db.get_global_settings()
        return cls(
            enabled=stored.get(f"engine.{engine_id}.enabled", "1") == "1",
            model=stored.get(f"engine.{engine_id}.model", ""),
            effort=stored.get(f"engine.{engine_id}.effort", ""),
        )

    def save(self, db: HeronDB, engine_id: str) -> None:
        db.set_global_setting(f"engine.{engine_id}.enabled", "1" if self.enabled else "0")
        db.set_global_setting(f"engine.{engine_id}.model", self.model)
        db.set_global_setting(f"engine.{engine_id}.effort", self.effort)


class ChatEngine(Protocol):
    id: str
    models: tuple[str, ...]
    efforts: tuple[str, ...]

    def describe(self) -> EngineStatus:
        """What is known right away: the last status, or state "checking"."""

    def probe(self, refresh: bool = False) -> EngineStatus:
        """Check the engine without sending a model request. May block."""

    def run_turn(self, turn: EngineTurn) -> AsyncIterator[dict[str, Any]]:
        """Answer one message: store it and the reply in SQLite and yield the SSE events.

        Cancelling the consuming task must also end everything the engine started.
        """
