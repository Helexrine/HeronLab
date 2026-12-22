"""Notes to Markdown. Times and links come from the transcript, never from a model."""
from __future__ import annotations

from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..transcribe.segment import format_timestamp


def timed_url(url: str, seconds: float) -> str:
    """Bilibili and YouTube both accept ``t=<seconds>``; the part number has to survive."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if k != "t"] + [("t", str(int(seconds)))]
    return urlunsplit(parts._replace(query=urlencode(query)))


def _time(url: str, start: float, end: float | None = None) -> str:
    label = format_timestamp(start) + (f"–{format_timestamp(end)}" if end is not None else "")
    return f"[{label}]({timed_url(url, start)})" if url else label


def render_markdown(meta: dict[str, Any], notes: dict[str, Any]) -> str:
    url = str(meta.get("url") or "")
    lines = [f"# {meta.get('title') or notes['template_name']}", ""]
    for section in notes["sections"]:
        lines += [f"## {section['title']}", ""]
        for block in section["blocks"]:
            lines += [f"*{_time(url, block['start'], block['end'])}*", "", block["text"], ""]
    if pending := [u for u in notes["unclear"] if u["status"] == "open"]:
        lines += ["## 待确认", ""]
        for u in pending:
            guess = f"，可能是“{u['guess']}”" if u["guess"] else ""
            reason = f"（{u['reason']}）" if u["reason"] else ""
            lines.append(f"- {_time(url, u['start'])} “{u['text']}”{guess}{reason}")
        lines.append("")
    if notes["dropped"]:
        lines += ["## 已删去", ""]
        lines += [f"- {_time(url, d['start'])} {d['reason']}" for d in notes["dropped"]]
    return "\n".join(lines).rstrip() + "\n"
