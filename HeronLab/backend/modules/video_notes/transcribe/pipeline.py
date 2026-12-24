"""Produce a transcript in a workspace directory: subtitles when available, Whisper otherwise."""
from __future__ import annotations

import asyncio
import contextlib
import json
import re
import shutil
import weakref
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from backend.core import jobs
from backend.core.speech_api import SpeechApiError

from ..files import read_json, write_atomic
from . import segment
from .errors import TranscribeError
from .fetch import Progress, VideoInfo, download_audio, download_subtitle, extract_audio
from .process import run_process
from .toolchain import Toolchain

_WORKER = Path(__file__).with_name("asr_worker.py")
_BAR_PERCENT = re.compile(r"^\s*(\d{1,3})%\|")
_gpu_locks: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Lock] = (
    weakref.WeakKeyDictionary()
)


@dataclass
class TranscribeOptions:
    language: str = ""  # empty = detect
    use_subtitles: bool = True
    force: bool = False
    allow_upload: bool = False  # for the sound of local videos


@dataclass
class TranscriptResult:
    source: str  # manual | auto | asr
    language: str
    paragraphs: list[dict[str, Any]]
    model: str = ""
    device: str = ""
    reused: bool = False
    warnings: list[str] = field(default_factory=list)


def _gpu_lock() -> asyncio.Lock:
    """One Whisper run at a time: two do not fit in the memory of one GPU."""
    return _gpu_locks.setdefault(asyncio.get_running_loop(), asyncio.Lock())


def _load_existing(info: VideoInfo, parsed_path: Path) -> TranscriptResult | None:
    data = read_json(parsed_path)
    if not data or data.get("key") != info.key or not data.get("paragraphs"):
        return None
    return TranscriptResult(
        source=str(data.get("source") or ""),
        language=str(data.get("language") or ""),
        paragraphs=data["paragraphs"],
        model=str(data.get("model") or ""),
        device=str(data.get("device") or ""),
        reused=True,
        warnings=list(data.get("warnings") or []),
    )


def render_markdown(info: VideoInfo, result: TranscriptResult) -> str:
    lines = [f"# {info.title}", ""]
    for p in result.paragraphs:
        span = f"{segment.format_timestamp(p['start'])}–{segment.format_timestamp(p['end'])}"
        lines += [f"**[{span}]** {p['text']}", ""]
    return "\n".join(lines).rstrip() + "\n"


async def _run_whisper(
    audio: Path, out: Path, tools: Toolchain, options: TranscribeOptions, progress: Progress
) -> dict[str, Any]:
    tools.require("asr", "whisper-python", "whisper-model", "ffmpeg")
    cfg = tools.config()

    def on_line(line: str) -> None:
        if m := _BAR_PERCENT.match(line):
            progress("asr", "Transcribing", min(int(m.group(1)), 100) / 100)
        elif line.startswith("HERON_GPU_FAILED"):
            progress("asr", "GPU failed, continuing on the CPU (much slower)", None)

    cmd: list[str | Path] = [
        tools.python, "-I", _WORKER, audio, out,
        "--model", str(cfg["model"]), "--model-dir", str(cfg["whisper_dir"]),
        "--device", str(cfg["device"]), "--language", options.language,
    ]
    if cfg["word_timestamps"]:
        cmd.append("--word-timestamps")
    lock = _gpu_lock()
    if lock.locked():
        progress("asr", "Waiting for another transcription to finish", None)
    with jobs.waiting("transcribe"):
        await lock.acquire()
    try:
        progress("asr", "Loading the Whisper model", None)
        res = await run_process(cmd, tools.env(), on_line)
    finally:
        lock.release()
    payload = read_json(out)
    if res.returncode != 0 or payload is None:
        raise TranscribeError("asr", f"Transcription failed: {res.stderr_tail[-400:]}")
    return payload


async def _run_api(
    audio: Path, tools: Toolchain, options: TranscribeOptions, progress: Progress
) -> dict[str, Any]:
    tools.require("asr", "speech-api")
    progress("asr", "Transcribing", None)
    try:
        return await tools.api.transcribe(
            audio, options.language, lambda fraction: progress("asr", "Transcribing", fraction)
        )
    except SpeechApiError as exc:
        raise TranscribeError("asr", f"Transcription failed: {exc}") from exc


async def transcribe(
    info: VideoInfo,
    work_dir: Path,
    tools: Toolchain,
    options: TranscribeOptions | None = None,
    progress: Progress = lambda _stage, _message, _fraction: None,
) -> TranscriptResult:
    """Fill ``raw/`` and ``parsed/`` of ``work_dir``.

    Results appear only once complete: a failed, cancelled or forced run leaves an earlier
    transcript untouched. Temporary audio is always removed.
    """
    options = options or TranscribeOptions()
    raw_dir, parsed_dir = work_dir / "raw", work_dir / "parsed"
    parsed_path = parsed_dir / "transcript.json"
    if not options.force and (existing := _load_existing(info, parsed_path)):
        return existing

    tmp = work_dir / ".transcribe_tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        warnings: list[str] = []
        sentences: list[segment.Sentence] = []
        source = language = model = device = ""
        raw_text = raw_name = ""

        if options.use_subtitles and info.subtitle_lang:
            progress("subtitle", "Downloading subtitles", None)
            sub = await download_subtitle(info, tools, tmp)
            warnings += sub.warnings
            if sub.path is not None:
                sentences = segment.cue_sentences(segment.dedupe(segment.parse_srt(sub.path)))
                if sentences:
                    source, language = info.subtitle_kind, info.subtitle_lang
                    raw_name = "subtitle.srt"
                    raw_text = sub.path.read_text(encoding="utf-8-sig", errors="replace")
                else:
                    warnings.append("The subtitle track was empty; the audio was transcribed.")

        if not sentences:
            if info.local_path:
                if tools.api and not tools.api.is_local and not options.allow_upload:
                    raise TranscribeError(
                        "asr", f"The sound of a local video is not sent to {tools.api.host} unasked."
                    )
                progress("audio", "Extracting audio", None)
                audio = await extract_audio(Path(info.local_path), tools, tmp)
            else:
                progress("audio", "Downloading audio", None)
                audio = await download_audio(info, tools, tmp, progress)
            if tools.api:
                payload = await _run_api(audio, tools, options, progress)
            else:
                payload = await _run_whisper(audio, tmp / "asr.json", tools, options, progress)
            warnings += payload.get("warnings") or []
            sentences = segment.transcript_sentences(payload)
            source, language = "asr", str(payload.get("language") or "")
            model, device = str(payload.get("model") or ""), str(payload.get("device") or "")
            raw_name = "asr.json" if tools.api else "whisper.json"
            raw_text = json.dumps(payload, ensure_ascii=False)
        if not sentences:
            raise TranscribeError("asr", "No speech was found in this video.")

        cfg = tools.config()
        paragraphs = segment.segment_paragraphs(
            sentences,
            int(cfg["min_paragraph_chars"]),
            int(cfg["max_paragraph_chars"]),
            float(cfg["pause_break_sec"]),
        )
        result = TranscriptResult(
            source=source,
            language=language,
            paragraphs=segment.paragraph_records(paragraphs),
            model=model,
            device=device,
            warnings=warnings,
        )
        write_atomic(raw_dir / raw_name, raw_text)
        write_atomic(
            raw_dir / "meta.json", json.dumps(info.to_dict(), ensure_ascii=False, indent=2)
        )
        write_atomic(parsed_dir / "transcript.md", render_markdown(info, result))
        # Written last: its presence marks the transcript as complete.
        write_atomic(
            parsed_path,
            json.dumps(
                {
                    "schema_version": 1,
                    "key": info.key,
                    "source": source,
                    "language": language,
                    "model": model,
                    "device": device,
                    "warnings": warnings,
                    "paragraphs": result.paragraphs,
                },
                ensure_ascii=False,
                indent=2,
            ),
        )
        for stale in {"subtitle.srt", "whisper.json", "asr.json"} - {raw_name}:
            with contextlib.suppress(OSError):
                (raw_dir / stale).unlink(missing_ok=True)
        return result
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
