"""Notes to Markdown. Times and links come from the transcript, never from a model."""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from backend.core import text_check

from ..transcribe.segment import format_timestamp

_SOURCE_NAMES = {"manual": "人工字幕", "auto": "自动字幕", "asr": "Whisper 转写"}


def timed_url(url: str, seconds: float) -> str:
    """Bilibili and YouTube both accept ``t=<seconds>``; the part number has to survive."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "t"] + [("t", str(int(seconds)))]
    return urlunsplit(parts._replace(query=urlencode(query)))


def _time_link(url: str, seconds: float) -> str:
    label = format_timestamp(seconds)
    return f"[{label}]({timed_url(url, seconds)})" if url else label


def _span(item: dict[str, Any]) -> str:
    return f"{format_timestamp(item['start'])}–{format_timestamp(item['end'])}"


def _date(value: Any) -> str:
    """yt-dlp reports ``20261206``."""
    m = re.fullmatch(r"(\d{4})-?(\d{2})-?(\d{2})", str(value or ""))
    return "-".join(m.groups()) if m else ""


def _frontmatter(fields: list[tuple[str, Any]]) -> list[str]:
    """JSON strings and lists are valid YAML. Empty values are left out."""
    lines = [f"{k}: {json.dumps(v, ensure_ascii=False)}" for k, v in fields if v not in ("", None)]
    return ["---", *lines, "---", ""]


def _open(notes: dict[str, Any]) -> list[text_check.Doubt]:
    return [d for d in notes["doubts"] if not d["confident"] and not d["decision"]]


def render_lecture(meta: dict[str, Any], notes: dict[str, Any]) -> str:
    url, title = str(meta.get("url") or ""), str(meta.get("title") or "")
    pending, dropped = _open(notes), notes["dropped"]
    applied = [d for d in notes["doubts"] if d["confident"] and text_check.value(d) != d["from"]]
    changes = "、".join(f"{d['from']}→{text_check.value(d)}" for d in applied[:12])
    source = _SOURCE_NAMES.get(notes["transcript_source"], "")
    lines = _frontmatter([
        ("title", title),
        ("source_url", url),
        ("platform", meta.get("platform")),
        ("author", meta.get("author")),
        ("duration", format_timestamp(float(meta.get("duration") or 0))),
        ("published", _date(meta.get("published"))),
        ("subtitle_source", f"{source} ({notes['language']})" if source and notes["language"] else source),
        ("cleaned_at", notes["created_at"][:10]),
        ("note", "；".join(filter(None, [
            f"修正 {changes}" if changes else "",
            f"删去 {len(dropped)} 处" if dropped else "",
        ]))),
    ])
    summary = notes["summary"]
    lines += [f"# {title}", "", "# 一、中文摘要", "", summary["thesis"].strip(), ""]
    lines += [f"{i}. **{p['title'].strip()}**：{p['text'].strip()}" for i, p in enumerate(summary["points"], 1)]
    if summary["quotes"]:
        lines += ["", "**金句**", ""]
        lines += [f"- {q['text'].strip()}" for q in summary["quotes"]]

    translated = not notes["language"].lower().startswith("zh")
    lines += ["", f"# 二、教学干货（{'中文翻译，' if translated else ''}按原片时间轴）", ""]
    for section in notes["sections"]:
        lines += [f"## {section['title']} [{_span(section)}]", "", section["digest"], ""]

    lines += ["# 三、附注", ""]
    facts = [d for d in dropped if d["facts"]]
    if facts:
        lines += ["**已删段落里的事实**", ""]
        lines += [f"- {_time_link(url, d['start'])} {d['facts']}" for d in facts] + [""]
    if pending:
        lines += ["**听写存疑**", ""]
        for u in pending:
            guess = f"，可能是“{u['to']}”" if u["to"] else ""
            reason = f"（{u['reason']}）" if u["reason"] else ""
            lines.append(f"- {_time_link(url, u['start'])} “{u['from']}”{guess}{reason}")
        lines.append("")
    if not facts and not pending:
        lines += ["无。", ""]

    lines += ["# 四、清洗后的全文", ""]
    body = [
        (b["start"], f"**[{_span(b)}]** {text_check.shown(b['id'], b['text'], notes['doubts'])[0]}")
        for s in notes["sections"] for b in s["blocks"]
    ]
    body += [
        (d["start"], "*(sponsor segment — removed)*" if d["kind"] == "sponsor" else f"*（已删去：{d['reason']}）*")
        for d in dropped
    ]
    previous = ""
    for _, text in sorted(body, key=lambda item: item[0]):
        if text != previous:  # one advert may have been removed in several pieces
            lines += [text, ""]
        previous = text
    return "\n".join(lines).rstrip() + "\n"


def render_musing(meta: dict[str, Any], notes: dict[str, Any]) -> str:
    title, pending = str(meta.get("title") or ""), _open(notes)
    unclear = {d["id"] for d in pending}
    lines = _frontmatter([
        ("title", title),
        ("date", _date(meta.get("published"))),
        ("duration", format_timestamp(float(meta.get("duration") or 0))),
        ("platform", meta.get("platform")),
        ("source", meta.get("url")),
        ("tags", ["随想"]),
        ("uncertain", len(pending)),
        ("raw", "parsed/transcript.md"),
    ])
    lines += [f"# {title}", ""]
    for section in notes["sections"]:
        lines += [f"## {section['title']} [{format_timestamp(section['start'])}]", ""]
        for block in section["blocks"]:
            text, marks = text_check.shown(block["id"], block["text"], notes["doubts"])
            for mark in reversed(marks):
                if mark["id"] in unclear:
                    start, end = mark["from"], mark["to"]
                    text = f"{text[:start]}=={text[start:end]}=={text[end:]}"
            lines += [text, ""]
    return "\n".join(lines).rstrip() + "\n"
