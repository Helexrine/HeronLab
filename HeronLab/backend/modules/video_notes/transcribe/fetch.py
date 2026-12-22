"""Read video details and get a subtitle track or 16 kHz mono audio."""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from .errors import TranscribeError
from .process import ProcessResult, run_process
from .source import VideoSource, file_fingerprint, video_key
from .toolchain import Toolchain

Progress = Callable[[str, str, float | None], None]  # (stage, message, 0..1 or None)

# Bilibili lists its on-screen comments, and YouTube its live chat, as subtitle tracks.
_NOT_SUBTITLES = {"danmaku", "live_chat"}
_SUB_LANG_PRIORITY = ("zh-Hans", "zh-CN", "zh", "zh-Hant", "zh-TW", "en", "en-US", "en-GB")
_PERCENT = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")


@dataclass
class VideoInfo:
    key: str
    platform: str
    title: str
    url: str = ""
    local_path: str = ""
    author: str = ""
    duration: float = 0.0
    published: str = ""
    language: str = ""
    subtitle_lang: str = ""
    subtitle_kind: str = ""  # manual | auto | ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class SubtitleResult:
    path: Path | None = None
    warnings: list[str] = field(default_factory=list)


def _attempts(tools: Toolchain, platform: str) -> list[list[str]]:
    """Anonymous first; the login cookies are only used when that fails."""
    cookies = tools.cookies_file(platform)
    return [[], *([["--cookies", str(cookies)]] if cookies else [])]


def _login_hint(tools: Toolchain, platform: str) -> str:
    target = tools.root / "cookies" / f"{platform}.txt"
    return (
        "The site may require a login: export cookies.txt from the browser to "
        f"{target}. If that does not help, update yt-dlp."
    )


async def _ytdlp(
    tools: Toolchain, args: list[str], url: str, on_line: Callable[[str], None] | None = None
) -> ProcessResult:
    return await run_process(
        [tools.ytdlp, "--no-warnings", "--no-playlist", *args, "--", url], tools.env(), on_line
    )


def pick_subtitle(info: dict[str, Any]) -> tuple[str, str]:
    """Return (language, manual|auto), or two empty strings when only audio is usable."""
    spoken = str(info.get("language") or "").lower().split("-")[0]

    def score(code: str) -> tuple[int, int]:
        low = code.lower()
        # YouTube also offers machine translations; "-orig" marks the spoken language.
        if low.endswith("-orig") or (spoken and low.split("-")[0] == spoken):
            return (0, -len(code))
        for i, pref in enumerate(_SUB_LANG_PRIORITY):
            if low.startswith(pref.lower()):
                return (i + 1, -len(code))
        return (99, 0)

    for field_name, kind in (("subtitles", "manual"), ("automatic_captions", "auto")):
        codes = [c for c in (info.get(field_name) or {}) if c not in _NOT_SUBTITLES]
        if codes:
            return min(codes, key=score), kind
    return "", ""


async def resolve_video(source: VideoSource, tools: Toolchain) -> VideoInfo:
    """Look the video up without downloading it; the result's ``key`` identifies the workspace."""
    if source.platform == "local":
        assert source.path is not None
        return VideoInfo(
            key=f"local-{file_fingerprint(source.path)}",
            platform="local",
            title=source.path.stem,
            local_path=str(source.path),
        )

    tools.require("probe", "yt-dlp")
    error = ""
    info: dict[str, Any] | None = None
    for cookies in _attempts(tools, source.platform):
        res = await _ytdlp(tools, ["-J", *cookies], source.url)
        if res.returncode == 0:
            try:
                info = json.loads(res.stdout.lstrip("\ufeff"))
                break
            except json.JSONDecodeError:
                error = "yt-dlp did not return JSON."
        else:
            error = res.stderr_tail[-400:]
    if not isinstance(info, dict):
        raise TranscribeError(
            "probe", f"Could not read the video: {error}", _login_hint(tools, source.platform)
        )
    if info.get("_type") == "playlist":
        entries = [e for e in info.get("entries") or [] if isinstance(e, dict)]
        wanted = (source.part or 1) - 1
        if wanted >= len(entries):
            raise TranscribeError("probe", "This link has no matching video.")
        info = entries[wanted]
    if info.get("is_live"):
        raise TranscribeError("probe", "Live streams are not supported.")

    video_id = str(info.get("id") or "")
    key = video_key(source.platform, video_id, source.part)
    url = str(info.get("webpage_url") or source.url)
    if source.platform == "bilibili":
        # Pin the part: webpage_url may drop "?p=", which would download part 1 instead.
        base_id, part = key.removeprefix("bilibili-").rsplit("-p", 1)
        if base_id.upper().startswith("BV"):
            url = f"https://www.bilibili.com/video/{base_id}?p={part}"
        elif int(part) > 1:
            url = source.url
    lang, kind = pick_subtitle(info)
    return VideoInfo(
        key=key,
        platform=source.platform,
        title=str(info.get("title") or video_id),
        url=url,
        author=str(info.get("uploader") or info.get("channel") or ""),
        duration=float(info.get("duration") or 0),
        published=str(info.get("upload_date") or ""),
        language=str(info.get("language") or ""),
        subtitle_lang=lang,
        subtitle_kind=kind,
    )


async def download_subtitle(info: VideoInfo, tools: Toolchain, tmp: Path) -> SubtitleResult:
    result = SubtitleResult()
    if not info.subtitle_lang:
        return result
    tools.require("subtitle", "yt-dlp", "ffmpeg")
    flag = "--write-subs" if info.subtitle_kind == "manual" else "--write-auto-subs"
    for cookies in _attempts(tools, info.platform):
        res = await _ytdlp(
            tools,
            [
                "--skip-download", flag,
                # The option takes regular expressions.
                "--sub-langs", f"^{re.escape(info.subtitle_lang)}$",
                "--sub-format", "srt/vtt/best", "--convert-subs", "srt",
                "--ffmpeg-location", str(tools.root / "bin"),
                "-o", str(tmp / "sub.%(ext)s"), *cookies,
            ],
            info.url,
        )
        found = [p for p in tmp.glob("sub*.srt") if p.stat().st_size > 0]
        if found:
            result.path = max(found, key=lambda p: p.stat().st_size)
            return result
        result.warnings.append(f"Subtitle download failed: {res.stderr_tail[-200:]}")
    return result


async def download_audio(
    info: VideoInfo, tools: Toolchain, tmp: Path, progress: Progress
) -> Path:
    tools.require("audio", "yt-dlp", "ffmpeg")
    # Bilibili's CDN answers HTTP 567 to long single-request downloads; ranged ones get through.
    profiles: list[list[str]] = [[]]
    if info.platform == "bilibili":
        profiles = [["--http-chunk-size", "5M"], ["-N", "4"], []]

    def on_line(line: str) -> None:
        if m := _PERCENT.search(line):
            progress("audio", "Downloading audio", float(m.group(1)) / 100)

    error = ""
    for profile in profiles:
        for cookies in _attempts(tools, info.platform):
            res = await _ytdlp(
                tools,
                ["-f", "bestaudio/best", "--newline", "--retries", "10",
                 *profile, "-o", str(tmp / "media.%(ext)s"), *cookies],
                info.url,
                on_line,
            )
            media = [
                p for p in tmp.glob("media.*") if p.suffix not in (".part", ".ytdl")
            ]
            if res.returncode == 0 and media:
                return await extract_audio(media[0], tools, tmp)
            error = res.stderr_tail[-400:]
    raise TranscribeError(
        "audio", f"Audio download failed: {error}", _login_hint(tools, info.platform)
    )


async def extract_audio(media: Path, tools: Toolchain, tmp: Path) -> Path:
    """Convert any media file to the 16 kHz mono WAV Whisper expects. The source is only read."""
    tools.require("audio", "ffmpeg")
    target = tmp / "audio.wav"
    res = await run_process(
        [tools.ffmpeg, "-nostdin", "-y", "-loglevel", "error", "-i", media,
         "-vn", "-ac", "1", "-ar", "16000", target],
        tools.env(),
    )
    if res.returncode != 0 or not target.is_file():
        raise TranscribeError(
            "audio", f"Could not extract audio: {res.stderr_tail[-300:]}",
            "Check that the file plays and contains sound.",
        )
    return target
