"""Locate the external runtime (yt-dlp, ffmpeg, Whisper venv). It is never bundled with HeronLab."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .errors import TranscribeError

DEFAULT_ROOT = r"D:\Tools\video-text"
_DEFAULT_CONFIG: dict[str, Any] = {
    "whisper_dir": r"D:\Models\whisper",
    "model": "large-v3",
    "device": "cuda",
    "word_timestamps": False,
    "min_paragraph_chars": 90,
    "max_paragraph_chars": 280,
    "pause_break_sec": 0.8,
}


@dataclass(frozen=True)
class Toolchain:
    root: Path

    @classmethod
    def locate(cls, configured: str = "") -> "Toolchain":
        return cls(Path(configured.strip() or os.environ.get("VIDEO_TEXT_HOME") or DEFAULT_ROOT))

    def _bin(self, name: str) -> Path:
        return self.root / "bin" / (f"{name}.exe" if sys.platform == "win32" else name)

    @property
    def ytdlp(self) -> Path:
        return self._bin("yt-dlp")

    @property
    def ffmpeg(self) -> Path:
        return self._bin("ffmpeg")

    @property
    def python(self) -> Path:
        if sys.platform == "win32":
            return self.root / "venv" / "Scripts" / "python.exe"
        return self.root / "venv" / "bin" / "python"

    def cookies_file(self, platform: str) -> Path | None:
        """Path only: the content is private and is read by yt-dlp, never by HeronLab."""
        path = self.root / "cookies" / f"{platform}.txt"
        try:
            return path if path.stat().st_size > 0 else None
        except OSError:
            return None

    def config(self) -> dict[str, Any]:
        merged = dict(_DEFAULT_CONFIG)
        try:
            loaded = json.loads((self.root / "config.json").read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            loaded = None
        if isinstance(loaded, dict):
            merged.update({k: v for k, v in loaded.items() if k in _DEFAULT_CONFIG})
        return merged

    def env(self) -> dict[str, str]:
        """Whisper calls ffmpeg by name, so ``bin`` has to be on PATH."""
        env = dict(os.environ)
        env["PATH"] = str(self.root / "bin") + os.pathsep + env.get("PATH", "")
        env["PYTHONIOENCODING"] = "utf-8"
        return env

    def status(self) -> dict[str, Any]:
        cfg = self.config()
        model = Path(str(cfg["whisper_dir"])) / f"{cfg['model']}.pt"
        parts = {
            "yt-dlp": self.ytdlp.is_file(),
            "ffmpeg": self.ffmpeg.is_file(),
            "whisper-python": self.python.is_file(),
            "whisper-model": model.is_file(),
        }
        return {
            "root": str(self.root),
            "ready": all(parts.values()),
            "parts": parts,
            "cookies_configured": {
                p: self.cookies_file(p) is not None for p in ("bilibili", "youtube")
            },
        }

    def require(self, stage: str, *names: str) -> None:
        parts = self.status()["parts"]
        missing = [n for n in names if not parts[n]]
        if missing:
            raise TranscribeError(
                stage,
                f"Missing in {self.root}: {', '.join(missing)}.",
                "Install the video-to-text runtime or set its folder.",
            )
