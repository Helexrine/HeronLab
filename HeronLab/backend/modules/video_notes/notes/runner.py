"""Run a template over a transcript: one model call per chunk plus at most one repair."""
from __future__ import annotations

import asyncio
import hashlib
import json
from functools import partial
from pathlib import Path
from typing import Any, Awaitable, Callable, Protocol

from ..files import read_json
from ..transcribe.segment import format_timestamp
from .contract import NotesError, Paragraph, Template, assemble, chunk_paragraphs, validate
from .store import NotesStore

Progress = Callable[[str, float], None]


class ChatClient(Protocol):
    async def chat_json(self, profile_id: str, system_prompt: str, user_prompt: str, **kwargs: Any) -> Any: ...


def transcript_hash(paragraphs: list[Paragraph]) -> str:
    """Tells whether notes were made from the current transcript."""
    text = json.dumps([[p["id"], p["text"]] for p in paragraphs], ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _check_names(payload: Any) -> list[str]:
    names = payload.get("names") if isinstance(payload, dict) else None
    if not isinstance(names, list) or not all(
        isinstance(n, dict) and isinstance(n.get("name"), str) and isinstance(n.get("heard"), list)
        for n in names
    ):
        return ["`names` must be a list of objects with `name` and `heard`."]
    return []


def _name_lines(payload: dict[str, Any], transcript: str) -> str:
    lines = []
    for item in payload["names"]:
        heard = [h for h in item["heard"] if isinstance(h, str) and h.strip() and h in transcript]
        if item["name"].strip() and heard:
            lines.append(f"- {item['name'].strip()} (in the transcript: {', '.join(heard)})")
    return "\n".join(lines)


def _prompt(
    title: str, chunks: list[list[Paragraph]], index: int, feedback: str, names: str = ""
) -> str:
    parts = [f"Video title: {title}"]
    if feedback:
        parts.append(f"=== REQUESTS FROM THE USER FOR THIS RUN ===\n{feedback}")
    if len(chunks) > 1:
        parts.append(
            f"This is part {index + 1} of {len(chunks)} of one video. Section counts in the "
            "instructions are for the whole video; use a proportional number here."
        )
    if names:
        parts.append(f"=== SPELLING OF NAMES, for all parts ===\n{names}")
    if index:
        before = chunks[index - 1][-1]["text"]
        parts.append(f"=== PRECEDING PARAGRAPH (context only, do not include) ===\n{before}")
    body = "\n\n".join(f"[{p['id']}] {p['text']}" for p in chunks[index])
    parts.append(f"=== TRANSCRIPT ===\n{body}")
    return "\n\n".join(parts)


async def _ask(
    call: Callable[..., Awaitable[Any]],
    system_prompt: str,
    prompt: str,
    label: str,
    where: str,
    check: Callable[[Any], list[str]],
    concerns: Callable[[Any], list[str]] = lambda _payload: [],
) -> tuple[Any, list[str]]:
    """One call plus at most one repair. Returns the answer and the concerns left in it."""
    request, usable = prompt, None
    for attempt in ("", " (repair)"):
        payload: Any = None
        try:
            payload = await call(system_prompt=system_prompt, user_prompt=request, label=label + attempt)
            errors = check(payload)
        except ValueError as exc:  # the answer was not JSON
            errors = [f"The output could not be read as JSON: {str(exc)[:200]}"]
        remaining = [] if errors else concerns(payload)
        if not errors:
            # A repair that leaves more concerns than it solved is not used.
            if usable is None or len(remaining) <= len(usable[1]):
                usable = (payload, remaining)
            if not remaining:
                break
        previous = json.dumps(payload, ensure_ascii=False) if payload is not None else "(unreadable)"
        request = (
            f"{prompt}\n\n=== YOUR PREVIOUS OUTPUT ===\n{previous}\n\n"
            "=== PROBLEMS TO FIX ===\n" + "\n".join(f"- {e}" for e in errors + remaining)
            + "\n\nReturn the complete corrected JSON. Change only what these problems concern and copy "
            "everything else from your previous output word for word."
        )
    if usable is None:
        raise NotesError(f"{where} still failed the checks after a repair: {' '.join(errors[:5])}")
    return usable


async def generate_notes(
    work_dir: Path,
    template: Template,
    *,
    profile_id: str,
    client: ChatClient,
    model: str = "",
    feedback: str = "",
    workspace_id: str = "",
    progress: Progress = lambda _message, _fraction: None,
) -> dict[str, Any]:
    """Create a new version. Nothing is saved unless every chunk passes."""
    transcript = read_json(work_dir / "parsed" / "transcript.json")
    paragraphs = (transcript or {}).get("paragraphs")
    if not paragraphs:
        raise NotesError("There is no finished transcript to work from.")
    meta = read_json(work_dir / "raw" / "meta.json") or {}
    title = str(meta.get("title") or "")
    feedback = feedback.strip()
    chunks = chunk_paragraphs(paragraphs, template)
    split = len(chunks) > 1 and bool(template.names)
    steps = len(chunks) + split + bool(template.summary)
    done = 0
    call = partial(
        client.chat_json, profile_id=profile_id, module_type="video_notes", workspace_id=workspace_id
    )

    def advance() -> None:
        nonlocal done
        done += 1
        progress(f"{done}/{steps}", done / steps)

    names = ""
    if split:
        text = "\n\n".join(p["text"] for p in paragraphs)
        try:
            payload, _ = await _ask(
                call, template.names, f"Video title: {title}\nAuthor: {meta.get('author') or ''}\n\n{text}",
                f"{template.name} names", "The list of names", _check_names,
            )
            names = _name_lines(payload, text)
        except NotesError:
            pass  # only a help for the parts, which can be edited without it
        advance()

    async def run(index: int) -> tuple[Any, list[str]]:
        chunk = chunks[index]
        span = f"{format_timestamp(chunk[0]['start'])}–{format_timestamp(chunk[-1]['end'])}"
        payload, left = await _ask(
            call,
            f"{template.instructions}\n\n{template.output_guide()}",
            _prompt(title, chunks, index, feedback, names),
            f"{template.name} {index + 1}/{len(chunks)}",
            f"The part at {span}",
            lambda answer: validate(chunk, answer, template),
            lambda answer: template.concerns(chunk, answer) if template.concerns else [],
        )
        advance()
        return payload, [f"{span}: {c}" for c in left]

    # The client limits how many calls run at once for each model.
    tasks = [asyncio.create_task(run(i)) for i in range(len(chunks))]
    try:
        results = await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    body = assemble(template, chunks, [payload for payload, _ in results])
    if not body["sections"]:
        raise NotesError("Nothing was left of this video after editing.")
    if summary := template.summary:
        body["summary"], _ = await _ask(
            call, summary.instructions, summary.prompt(body), f"{template.name} summary",
            "The summary", lambda answer: summary.check(body, answer),
        )
        advance()

    return NotesStore(work_dir).add(template.id, {
        "template_name": template.name,
        "model": model,
        "feedback": feedback,
        "transcript_hash": transcript_hash(paragraphs),
        "transcript_source": str(transcript.get("source") or ""),
        "language": str(transcript.get("language") or ""),
        "warnings": [w for _, left in results for w in left],
        **body,
    })
