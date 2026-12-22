"""The shared speech runtime plus what only videos need: yt-dlp, cookies and paragraph sizes."""
from __future__ import annotations

from pathlib import Path
from typing import Any, ClassVar

from backend.core.speech import SpeechRuntime

from .errors import TranscribeError


class Toolchain(SpeechRuntime):
    CONFIG: ClassVar[dict[str, Any]] = {
        **SpeechRuntime.CONFIG,
        "min_paragraph_chars": 90,
        "max_paragraph_chars": 280,
        "pause_break_sec": 0.8,
    }

    @property
    def ytdlp(self) -> Path:
        return self._bin("yt-dlp")

    def cookies_file(self, platform: str) -> Path | None:
        """Path only: the content is private and is read by yt-dlp, never by HeronLab."""
        path = self.root / "cookies" / f"{platform}.txt"
        try:
            return path if path.stat().st_size > 0 else None
        except OSError:
            return None

    def parts(self) -> dict[str, bool]:
        return {"yt-dlp": self.ytdlp.is_file(), **super().parts()}

    def require(self, stage: str, *names: str) -> None:
        parts = self.parts()
        missing = [n for n in names if not parts[n]]
        if missing:
            raise TranscribeError(
                stage,
                f"Missing in {self.root}: {', '.join(missing)}.",
                "Install it or change the folders in the speech recognition settings.",
            )
