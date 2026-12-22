"""Turn subtitle cues or Whisper segments into readable paragraphs.

Rules carried over from the user's video-to-text workflow: cut on real pauses and sentence
punctuation, about 90-280 characters per paragraph.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CJK = r"\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af"
SENT_END = re.compile(r"(?<=[。！？!?；;…])|(?<=[.])\s+(?=[A-Z0-9\"“])")
NOISE = re.compile(r"^[\s♪♫\[\]（）()<>《》\-–—.,，。!！?？…·:：;；'\"“”‘’]*$")
TAG = re.compile(r"<[^>]+>|\{[^}]*\}")
MUSIC = re.compile(r"[\[【(（]\s*(音乐|music|掌声|applause|笑声|laughter|silence|blank_audio)[^\]】)）]*[\]】)）]",
                   re.IGNORECASE)

# Whisper writes Chinese and Japanese with ASCII punctuation. Korean uses it natively.
_ASCII_AFTER_HAN = re.compile(r"(?<=[\u4e00-\u9fff\u3040-\u30ff])([,?!])\s*")
_FULL_WIDTH = {",": "，", "?": "？", "!": "！"}


@dataclass
class Cue:
    start: float
    end: float
    text: str


@dataclass
class Sentence:
    start: float
    end: float
    text: str


@dataclass
class Paragraph:
    start: float
    end: float
    sentences: list[Sentence] = field(default_factory=list)

    @property
    def text(self) -> str:
        return join_text([s.text for s in self.sentences])


def clean(text: str) -> str:
    text = TAG.sub("", text)
    text = MUSIC.sub(" ", text)
    text = text.replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'")
    text = text.replace("&lt;", "<").replace("&gt;", ">").replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", text).strip()


def full_width_punctuation(text: str) -> str:
    return _ASCII_AFTER_HAN.sub(lambda m: _FULL_WIDTH[m.group(1)], text)


def join_text(parts: list[str]) -> str:
    """No space between two CJK chunks or around full-width punctuation, one space otherwise."""
    out = ""
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if not out:
            out = part
            continue
        prev = out[-1]
        nxt = part[0]
        if re.match(f"[{CJK}]", prev) and re.match(f"[{CJK}]", nxt):
            out += part
        elif nxt in "，。！？；：、）》”’,.!?;:)]}":
            out += part
        elif prev in "（《“‘([{，。！？；：、）》」』】":
            out += part
        else:
            out += " " + part
    return out


def parse_srt(path: Path) -> list[Cue]:
    raw = path.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    blocks = re.split(r"\n\s*\n", raw)
    cues: list[Cue] = []
    ts = re.compile(r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})")
    vtt_ts = re.compile(r"(\d{1,2}):(\d{2})[.:](\d{2})[.,](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2})[.:](\d{2})[.,](\d{1,3})")
    for block in blocks:
        lines = [ln.strip() for ln in block.strip().splitlines() if ln.strip()]
        if not lines:
            continue
        head_idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if head_idx is None:
            continue
        m = ts.search(lines[head_idx]) or vtt_ts.search(lines[head_idx])
        if not m:
            continue
        g = [int(x) for x in m.groups()]
        start = g[0] * 3600 + g[1] * 60 + g[2] + g[3] / 1000
        end = g[4] * 3600 + g[5] * 60 + g[6] + g[7] / 1000
        text = clean(" ".join(lines[head_idx + 1:]))
        if text and not NOISE.match(text):
            cues.append(Cue(start, end, text))
    return cues


def dedupe(cues: list[Cue]) -> list[Cue]:
    """Strip the overlap that rolling/auto captions repeat across consecutive lines.

    Line N+1 usually repeats the tail of line N; we keep only the new words and
    shift the start time forward in proportion to what was trimmed.
    """
    out: list[Cue] = []
    previous = ""
    for cue in cues:
        text = cue.text.strip()
        if not text:
            continue
        take_from = 0
        if previous:
            limit = min(len(previous), len(text))
            for k in range(limit, 5, -1):
                if previous[-k:] == text[:k]:
                    take_from = k
                    break
        new = text[take_from:].strip()
        previous = text
        if not new or NOISE.match(new):
            continue
        span = max(cue.end - cue.start, 0.1)
        start = cue.start + span * take_from / max(len(text), 1)
        out.append(Cue(start, cue.end, new))
    return out


def split_sentences(text: str) -> list[str]:
    parts = [p.strip() for p in SENT_END.split(text) if p and p.strip()]
    return [p for p in parts if not NOISE.match(p)]


def cue_sentences(cues: list[Cue]) -> list[Sentence]:
    """Glue short caption lines into sentences using punctuation and pauses."""
    sentences: list[Sentence] = []
    buf: list[Cue] = []

    def flush() -> None:
        if not buf:
            return
        text = join_text([c.text for c in buf])
        pieces = split_sentences(text) or ([text] if text else [])
        total = sum(len(p) for p in pieces) or 1
        span = max(buf[-1].end - buf[0].start, 0.1)
        acc = 0
        for piece in pieces:
            start = buf[0].start + span * acc / total
            acc += len(piece)
            sentences.append(Sentence(start, buf[0].start + span * acc / total, piece))
        buf.clear()

    for cue in cues:
        if buf and cue.start - buf[-1].end > 1.2:
            flush()
        buf.append(cue)
        joined = join_text([c.text for c in buf])
        if len(joined) > 110 and re.search(r"[。！？!?；;…]$", joined):
            flush()
        elif len(joined) > 160:
            flush()
    flush()
    # collapse the proportional-timing artefacts so ranges stay monotonic
    sentences.sort(key=lambda s: s.start)
    for i in range(1, len(sentences)):
        if sentences[i].start < sentences[i - 1].start:
            sentences[i].start = sentences[i - 1].start
    return sentences


def transcript_sentences(payload: dict) -> list[Sentence]:
    sentences: list[Sentence] = []
    for seg in payload.get("segments", []):
        text = full_width_punctuation(clean(seg.get("text", "")))
        if not text:
            continue
        start, end = float(seg["start"]), float(seg["end"])
        words = seg.get("words") or []
        pieces = split_sentences(text) or [text]
        if len(pieces) == 1 or not words:
            total = sum(len(p) for p in pieces) or 1
            acc = 0
            for piece in pieces:
                a = start + (end - start) * acc / total
                acc += len(piece)
                sentences.append(Sentence(a, start + (end - start) * acc / total, piece))
            continue
        total_words = len(words)
        idx = 0
        for piece in pieces:
            count = max(1, round(len(piece) / len(text) * total_words))
            chunk = words[idx: idx + count] or words[-1:]
            idx += count
            sentences.append(Sentence(float(chunk[0]["start"]), float(chunk[-1]["end"]), piece))
    return sentences


def fix_leading_closers(sentences: list[Sentence]) -> list[Sentence]:
    """A split after `?"` leaves the closing quote stranded at the next sentence."""
    closers = "\"”’'）)】」』"
    for i in range(1, len(sentences)):
        prev, cur = sentences[i - 1], sentences[i]
        text = cur.text.lstrip()
        while text and text[0] in closers:
            prev.text = prev.text.rstrip() + text[0]
            text = text[1:]
        if text != cur.text:
            cur.text = text
    return [s for s in sentences if s.text.strip()]


def cjk_ratio(sentences: list[Sentence]) -> float:
    text = "".join(s.text for s in sentences)
    return len(re.findall(f"[{CJK}]", text)) / max(len(text), 1)


def build_paragraphs(sentences: list[Sentence], min_chars: int, max_chars: int, pause: float) -> list[Paragraph]:
    paragraphs: list[Paragraph] = []
    cur: list[Sentence] = []

    def flush() -> None:
        if cur:
            paragraphs.append(Paragraph(cur[0].start, cur[-1].end, list(cur)))
            cur.clear()

    for sent in sentences:
        if cur:
            chars = sum(len(s.text) for s in cur)
            gap = sent.start - cur[-1].end
            if chars >= min_chars and gap >= pause:
                flush()
            elif chars + len(sent.text) > max_chars:
                flush()
        cur.append(sent)
    flush()
    if len(paragraphs) > 1:
        tail = paragraphs[-1]
        if sum(len(s.text) for s in tail.sentences) < 25 and tail.start - paragraphs[-2].end < 3:
            stub = paragraphs.pop()
            previous = paragraphs[-1]
            previous.sentences.extend(stub.sentences)
            previous.end = stub.end
    return paragraphs


def segment_paragraphs(
    sentences: list[Sentence],
    min_chars: int = 90,
    max_chars: int = 280,
    pause: float = 0.8,
) -> list[Paragraph]:
    sentences = fix_leading_closers(sentences)
    if cjk_ratio(sentences) < 0.15:  # Latin scripts carry less meaning per character
        min_chars, max_chars = int(min_chars * 1.8), int(max_chars * 1.5)
    return build_paragraphs(sentences, min_chars, max_chars, pause)


def format_timestamp(seconds: float) -> str:
    """12.4 -> 0:12, 3725 -> 1:02:05."""
    total = max(0, int(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def paragraph_records(paragraphs: list[Paragraph]) -> list[dict[str, Any]]:
    """Stable ids let AI notes refer to paragraphs, so timestamps never come from a model."""
    return [
        {"id": f"p{i:04d}", "start": round(p.start, 3), "end": round(p.end, 3), "text": p.text}
        for i, p in enumerate(paragraphs, start=1)
    ]
