"""Speech recognition through an OpenAI-compatible ``/audio/transcriptions`` endpoint.

Many online services and local servers such as vLLM offer it, so other models than Whisper can
be used. Some return timed segments, others plain text only. The latter get their times from
sending short pieces, cut where the speaker is quiet.
"""
from __future__ import annotations

import array
import io
import json
import math
import re
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from openai import APIStatusError, AsyncOpenAI, OpenAIError

from .local_access import is_local_url

SHORT_SEC = 30.0  # decides how exact the times are when a model returns text only
LONG_SEC = 600.0  # below the usual upload limit of 25 MB
_SEARCH_SEC = 8.0  # how far before the limit a quiet place is looked for
_WINDOW_SEC = 0.2
_SILENT_PEAK = 200  # of 32768; models invent words for silence
_TIMEOUT_SEC = 600.0
# SenseVoice adds these for the mood and sounds it hears.
_EVENT_MARKS = re.compile(r"<\|[^|]*\|>|[🎼👏😀😭🤧😷❓😊😔😡😰🤢😮]")


class SpeechApiError(RuntimeError):
    """The service refused or could not be reached."""


@dataclass(frozen=True)
class SpeechApi:
    base_url: str
    model: str
    api_key: str = ""

    @property
    def host(self) -> str:
        return urlsplit(self.base_url).hostname or ""

    @property
    def is_local(self) -> bool:
        return is_local_url(self.base_url)

    def _client(self) -> AsyncOpenAI:
        return AsyncOpenAI(
            api_key=self.api_key or "none", base_url=self.base_url, timeout=_TIMEOUT_SEC
        )

    async def _send(
        self, client: AsyncOpenAI, audio: bytes, language: str, *, timed: bool
    ) -> dict[str, Any]:
        options = {"language": language} if language else {}
        response = await client.audio.transcriptions.with_raw_response.create(
            file=("audio.wav", audio, "audio/wav"),
            model=self.model,
            response_format="verbose_json" if timed else "json",
            **options,
        )
        data = json.loads(response.text)
        if not isinstance(data, dict):
            raise ValueError("The answer is not an object.")
        return data

    async def check(self) -> None:
        """Send one second of silence, to see whether the address, key and model are accepted."""
        silence = _to_wav(array.array("h", bytes(2 * 16000)), 16000)
        await self._guard(lambda client: self._send(client, silence, "", timed=False))

    async def _guard(self, work: Callable[[AsyncOpenAI], Any]) -> Any:
        try:
            async with self._client() as client:
                return await work(client)
        except (OpenAIError, ValueError) as exc:
            raise SpeechApiError(f"{self.host}: {str(exc)[:400] or type(exc).__name__}") from exc

    async def transcribe(
        self, path: Path, language: str, progress: Callable[[float], None]
    ) -> dict[str, Any]:
        """Return the same payload as the local Whisper worker. ``path`` is a mono 16-bit WAV."""
        with wave.open(str(path), "rb") as wav:
            rate = wav.getframerate()
            samples = array.array("h", wav.readframes(wav.getnframes()))
        return await self._guard(
            lambda client: self._transcribe(client, samples, rate, language, progress)
        )

    async def _transcribe(
        self,
        client: AsyncOpenAI,
        samples: array.array,
        rate: int,
        language: str,
        progress: Callable[[float], None],
    ) -> dict[str, Any]:
        segments: list[dict[str, Any]] = []
        found_language = ""
        timed: bool | None = None  # unknown until the first piece with sound was sent
        start = 0
        while start < len(samples):
            end = _cut(samples, start, int((LONG_SEC if timed else SHORT_SEC) * rate), rate)
            piece = samples[start:end]
            if max(max(piece), -min(piece)) >= _SILENT_PEAK:
                audio = _to_wav(piece, rate)
                try:
                    data = await self._send(client, audio, language, timed=timed is not False)
                except APIStatusError as exc:
                    if timed is not None or exc.status_code not in (400, 422):
                        raise
                    timed = False  # this model does not know the timed format
                    data = await self._send(client, audio, language, timed=False)
                parts = _segments(data, start / rate, (end - start) / rate)
                if timed is None:
                    timed = bool(data.get("segments"))
                segments += parts
                found_language = found_language or str(data.get("language") or "")
            start = end
            progress(start / len(samples))
        return {
            "segments": segments,
            "language": language or found_language,
            "model": self.model,
            "device": self.host,
            "warnings": [],
        }


def _segments(data: dict[str, Any], offset: float, length: float) -> list[dict[str, Any]]:
    raw = data.get("segments") or [{"start": 0.0, "end": length, "text": data.get("text")}]
    segments = []
    for item in raw:
        text = _EVENT_MARKS.sub("", str(item.get("text") or "")).strip()
        if text:
            start = min(max(float(item["start"]), 0.0), length)
            end = min(max(float(item["end"]), start), length)
            segments.append(
                {"start": round(offset + start, 3), "end": round(offset + end, 3), "text": text}
            )
    return segments


def _cut(samples: array.array, start: int, limit: int, rate: int) -> int:
    """The end of the next piece: the quietest moment in the last seconds before ``limit``."""
    if len(samples) - start <= limit:
        return len(samples)
    window = int(_WINDOW_SEC * rate)
    first = start + limit - int(_SEARCH_SEC * rate)
    # Every eighth sample is enough to compare loudness.
    quietest = min(
        range(first, start + limit - window, window),
        key=lambda i: math.fsum(abs(s) for s in samples[i : i + window : 8]),
    )
    return quietest + window // 2


def _to_wav(samples: array.array, rate: int) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(samples.tobytes())
    return buffer.getvalue()
