"""Local speech recognition shared by all modules: where Whisper is, which model and device to use.

Whisper lives in an external folder and is never bundled with HeronLab. That folder may have its
own ``config.json``; settings saved here win over it, and the file itself is never written.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar

from .db import HeronDB

SETTINGS_KEY = "speech"
DEFAULT_ROOT = r"D:\Tools\video-text"
DEVICES = ("cuda", "cpu")
# Empty = use the runtime's own config.json, or else the built-in default.
DEFAULT_SETTINGS = {"root": "", "model_dir": "", "model": "", "device": "", "language": ""}

_CHECK_TIMEOUT = 120  # the first import of torch can be slow
_CHECK_SCRIPT = """
import json, torch, whisper
gpu = torch.cuda.is_available()
print(json.dumps({"gpu": torch.cuda.get_device_name(0) if gpu else ""}))
"""


@dataclass(frozen=True)
class SpeechRuntime:
    root: Path
    overrides: dict[str, Any] = field(default_factory=dict)

    CONFIG: ClassVar[dict[str, Any]] = {
        "whisper_dir": r"D:\Models\whisper",
        "model": "large-v3",
        "device": "cuda",
        "word_timestamps": False,
    }

    @classmethod
    def from_settings(cls, settings: dict[str, str]):
        root = settings["root"] or os.environ.get("VIDEO_TEXT_HOME") or DEFAULT_ROOT
        chosen = {
            "whisper_dir": settings["model_dir"],
            "model": settings["model"],
            "device": settings["device"],
        }
        return cls(Path(root), {k: v for k, v in chosen.items() if v})

    def _bin(self, name: str) -> Path:
        return self.root / "bin" / (f"{name}.exe" if sys.platform == "win32" else name)

    @property
    def ffmpeg(self) -> Path:
        return self._bin("ffmpeg")

    @property
    def python(self) -> Path:
        if sys.platform == "win32":
            return self.root / "venv" / "Scripts" / "python.exe"
        return self.root / "venv" / "bin" / "python"

    def config(self) -> dict[str, Any]:
        merged = dict(self.CONFIG)
        try:
            loaded = json.loads((self.root / "config.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            loaded = None
        if isinstance(loaded, dict):
            merged.update({k: v for k, v in loaded.items() if k in self.CONFIG})
        return {**merged, **self.overrides}

    def env(self) -> dict[str, str]:
        """Whisper calls ffmpeg by name, so ``bin`` has to be on PATH."""
        env = dict(os.environ)
        env["PATH"] = str(self.root / "bin") + os.pathsep + env.get("PATH", "")
        env["PYTHONIOENCODING"] = "utf-8"
        return env

    def parts(self) -> dict[str, bool]:
        cfg = self.config()
        model = Path(str(cfg["whisper_dir"])) / f"{cfg['model']}.pt"
        return {
            "ffmpeg": self.ffmpeg.is_file(),
            "whisper-python": self.python.is_file(),
            "whisper-model": model.is_file(),
        }

    def models(self) -> list[str]:
        """Names of the Whisper models in the model folder."""
        try:
            return sorted(p.stem for p in Path(str(self.config()["whisper_dir"])).glob("*.pt"))
        except OSError:
            return []

    def check(self) -> dict[str, Any]:
        """Start the Whisper environment once: files alone do not show that it works or has a GPU."""
        if not self.python.is_file():
            return {"ok": False, "gpu": "", "error": f"File not found: {self.python}"}
        try:
            done = subprocess.run(
                [self.python, "-I", "-c", _CHECK_SCRIPT],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                timeout=_CHECK_TIMEOUT, env=self.env(),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if done.returncode == 0:
                return {"ok": True, "gpu": json.loads(done.stdout.splitlines()[-1])["gpu"], "error": ""}
            error = done.stderr.strip()[-400:]
        except (OSError, ValueError, IndexError, KeyError, subprocess.TimeoutExpired) as exc:
            error = str(exc)
        return {"ok": False, "gpu": "", "error": error or "Whisper did not start."}


def get_speech_settings(db: HeronDB) -> dict[str, str]:
    try:
        saved = json.loads(db.get_global_settings().get(SETTINGS_KEY) or "{}")
    except ValueError:
        saved = {}
    if not isinstance(saved, dict):
        saved = {}
    return {k: str(saved.get(k) or v) for k, v in DEFAULT_SETTINGS.items()}


def save_speech_settings(db: HeronDB, patch: dict[str, str]) -> None:
    settings = get_speech_settings(db)
    settings.update({k: v.strip() for k, v in patch.items() if k in settings})
    if settings["device"] not in ("", *DEVICES):
        raise ValueError("Unknown device.")
    if re.search(r"[\\/:]", settings["model"]):
        raise ValueError("The model must be a name, not a path.")
    if not re.fullmatch(r"[a-z]{0,3}", settings["language"]):
        raise ValueError("Unknown language.")
    db.set_global_setting(SETTINGS_KEY, json.dumps(settings, ensure_ascii=False))


def speech_status(db: HeronDB) -> dict[str, Any]:
    """The saved settings and what they come down to on this computer."""
    settings = get_speech_settings(db)
    runtime = SpeechRuntime.from_settings(settings)
    cfg, parts = runtime.config(), runtime.parts()
    return {
        "settings": settings,
        "root": str(runtime.root),
        "model_dir": str(cfg["whisper_dir"]),
        "model": str(cfg["model"]),
        "device": str(cfg["device"]),
        "models": runtime.models(),
        "parts": parts,
        "ready": all(parts.values()),
    }
