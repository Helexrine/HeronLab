"""Speech recognition through an OpenAI-compatible service, against a small local server."""
from __future__ import annotations

import array
import asyncio
import io
import json
import math
import threading
import wave
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from backend.core.speech_api import SpeechApi, SpeechApiError

RATE = 16000


class Service:
    """Records each piece it gets. ``mode``: timed | text | refuses_timed | denied."""

    def __init__(self) -> None:
        self.mode = "timed"
        self.pieces: list[tuple[float, str]] = []
        self.keys: set[str] = set()
        service = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["Content-Length"]))
                service.keys.add(self.headers["Authorization"])
                status, answer = service.answer(self.path, body)
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(json.dumps(answer).encode())

            def log_message(self, *_args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.api = SpeechApi(f"http://127.0.0.1:{self.server.server_port}/v1", "asr", "key")

    def answer(self, path: str, body: bytes) -> tuple[int, dict]:
        assert path == "/v1/audio/transcriptions" and b"\r\n\r\nasr\r\n" in body
        if self.mode == "denied":
            return 401, {"error": {"message": "bad key"}}
        timed = b"verbose_json" in body
        if self.mode == "refuses_timed" and timed:
            return 400, {"error": {"message": "unsupported response_format"}}
        start = body.index(b"RIFF")
        with wave.open(io.BytesIO(body[start:])) as wav:
            seconds = wav.getnframes() / wav.getframerate()
        self.pieces.append((round(seconds, 1), "timed" if timed else "text"))
        text = f"<|zh|>第{len(self.pieces)}段。😊"
        if self.mode == "timed":
            segments = [{"start": 1.0, "end": 2.0, "text": text}]
            return 200, {"text": text, "language": "zh", "segments": segments}
        return 200, {"text": text}


@pytest.fixture
def service():
    service = Service()
    yield service
    service.server.shutdown()
    service.server.server_close()


def write_wav(path: Path, parts: list[tuple[float, int]]) -> Path:
    """``parts`` are seconds and loudness."""
    samples = array.array("h")
    for seconds, volume in parts:
        wave_form = array.array("h", [int(volume * math.sin(i / 5)) for i in range(RATE)])
        samples += (wave_form * math.ceil(seconds))[: int(seconds * RATE)]
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(samples.tobytes())
    return path


def transcribe(service: Service, path: Path) -> tuple[dict, list[float]]:
    progress: list[float] = []
    payload = asyncio.run(service.api.transcribe(path, "", progress.append))
    return payload, progress


def test_timed_answers_allow_long_pieces(service: Service, tmp_path: Path) -> None:
    path = write_wav(tmp_path / "a.wav", [(25, 9000), (1, 0), (74, 9000)])
    payload, progress = transcribe(service, path)
    assert [kind for _, kind in service.pieces] == ["timed", "timed"]
    first = service.pieces[0][0]
    assert 25 <= first <= 26  # cut in the pause
    assert [s["text"] for s in payload["segments"]] == ["第1段。", "第2段。"]
    assert payload["segments"][1]["start"] == pytest.approx(first + 1, abs=0.1)
    assert (payload["language"], payload["model"], payload["device"]) == ("zh", "asr", "127.0.0.1")
    assert progress[-1] == 1.0 and service.keys == {"Bearer key"}


@pytest.mark.parametrize("mode", ["text", "refuses_timed"])
def test_text_only_answers_get_their_times_from_short_pieces(
    service: Service, tmp_path: Path, mode: str
) -> None:
    service.mode = mode
    path = write_wav(tmp_path / "a.wav", [(40, 9000), (40, 0), (20, 9000)])
    payload, _ = transcribe(service, path)
    assert all(seconds <= 30 for seconds, _ in service.pieces)
    assert service.pieces[-1][1] == "text"
    segments = payload["segments"]
    assert segments[0]["start"] == 0 and segments[-1]["end"] == 100
    assert sum(seconds for seconds, _ in service.pieces) < 95  # silence is not sent
    assert all(a["end"] <= b["start"] for a, b in zip(segments, segments[1:]))


def test_errors_name_the_service(service: Service) -> None:
    asyncio.run(service.api.check())
    service.mode = "denied"
    with pytest.raises(SpeechApiError, match="127.0.0.1: .*bad key"):
        asyncio.run(service.api.check())
    with pytest.raises(SpeechApiError):
        asyncio.run(SpeechApi("http://127.0.0.1:1/v1", "m").check())
