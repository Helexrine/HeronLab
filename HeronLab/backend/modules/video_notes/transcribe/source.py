"""Identify a video. The key names the workspace, so it must differ for every part and file."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .errors import TranscribeError

_PLATFORM_HOSTS = {
    "bilibili": ("bilibili.com", "b23.tv"),
    "youtube": ("youtube.com", "youtu.be"),
}
_FINGERPRINT_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class VideoSource:
    platform: str  # bilibili | youtube | local
    url: str = ""
    path: Path | None = None
    part: int | None = None


def parse_source(raw: str) -> VideoSource:
    """Accept a Bilibili/YouTube link or the path of a local media file."""
    text = (raw or "").strip().strip('"')
    if not text:
        raise TranscribeError("source", "No video link or file was given.")
    if re.match(r"^[a-z][a-z0-9+.-]*://", text, re.IGNORECASE):
        return _parse_url(text)
    path = Path(text)
    if not path.is_file():
        raise TranscribeError("source", f"File not found: {text}")
    return VideoSource(platform="local", path=path.resolve())


def _parse_url(url: str) -> VideoSource:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme.lower() in ("http", "https"):
        for platform, domains in _PLATFORM_HOSTS.items():
            if any(host == d or host.endswith(f".{d}") for d in domains):
                part = None
                if platform == "bilibili":
                    raw_part = (parse_qs(parts.query).get("p") or [""])[0]
                    part = int(raw_part) if raw_part.isdecimal() and int(raw_part) > 0 else None
                return VideoSource(platform=platform, url=url, part=part)
    raise TranscribeError("source", "Only Bilibili and YouTube links are supported.")


def video_key(platform: str, extractor_id: str, part: int | None = None) -> str:
    """``bilibili-BV1xx-p2`` style key from the id reported by yt-dlp.

    yt-dlp appends ``_p2`` for multi-part Bilibili videos; the part from the link is the fallback.
    """
    base, reported = extractor_id, None
    if platform == "bilibili":
        m = re.fullmatch(r"(.+?)_p(\d+)", extractor_id)
        if m:
            base, reported = m.group(1), int(m.group(2))
        part = reported or part or 1
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", base).strip("_")
    if not safe:
        raise TranscribeError("probe", "The video has no usable id.")
    return f"{platform}-{safe}-p{part}" if platform == "bilibili" else f"{platform}-{safe}"


def file_fingerprint(path: Path) -> str:
    """Cheap content fingerprint: size plus the first and last MiB (videos can be many GB)."""
    size = path.stat().st_size
    digest = hashlib.sha256(str(size).encode("ascii"))
    with path.open("rb") as fh:
        digest.update(fh.read(_FINGERPRINT_CHUNK))
        if size > _FINGERPRINT_CHUNK:
            fh.seek(max(_FINGERPRINT_CHUNK, size - _FINGERPRINT_CHUNK))
            digest.update(fh.read(_FINGERPRINT_CHUNK))
    return digest.hexdigest()[:16]
