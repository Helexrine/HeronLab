"""Error type shared by all transcription stages."""
from __future__ import annotations


class TranscribeError(RuntimeError):
    """A stage failed; ``hint`` tells the user what to do about it."""

    def __init__(self, stage: str, message: str, hint: str = "") -> None:
        super().__init__(f"{message} {hint}".strip())
        self.stage = stage
        self.message = message
        self.hint = hint
