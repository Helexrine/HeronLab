"""Transcription engine: resolve a video, get subtitles or run Whisper, split into paragraphs."""
from .errors import TranscribeError
from .pipeline import TranscribeOptions, TranscriptResult, transcribe
from .fetch import VideoInfo, resolve_video
from .toolchain import Toolchain

__all__ = [
    "Toolchain",
    "TranscribeError",
    "TranscribeOptions",
    "TranscriptResult",
    "VideoInfo",
    "resolve_video",
    "transcribe",
]
