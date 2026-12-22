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


def _prompt(title: str, chunks: list[list[Paragraph]], index: int, feedback: str) -> str:
    parts = [f"Video title: {title}"]
    if feedback:
        parts.append(f"=== REQUESTS FROM THE USER FOR THIS RUN ===\n{feedback}")
    if len(chunks) > 1:
        parts.append(
            f"This is part {index + 1} of {len(chunks)} of one video. Section counts in the "
            "instructions are for the whole video; use a proportional number here."
        )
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
            usable = (payload, remaining)
            if not remaining:
                break
        previous = json.dumps(payload, ensure_ascii=False) if payload is not None else "(unreadable)"
        request = (
            f"{prompt}\n\n=== YOUR PREVIOUS OUTPUT ===\n{previous}\n\n"
            "=== PROBLEMS TO FIX ===\n" + "\n".join(f"- {e}" for e in errors + remaining)
            + "\n\nReturn the complete corrected JSON."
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
    title = str((read_json(work_dir / "raw" / "meta.json") or {}).get("title") or "")
    feedback = feedback.strip()
    chunks = chunk_paragraphs(paragraphs, template)
    steps = len(chunks) + (1 if template.summary else 0)
    done = 0
    call = partial(
        client.chat_json, profile_id=profile_id, module_type="video_notes", workspace_id=workspace_id
    )

    def advance() -> None:
        nonlocal done
        done += 1
        progress(f"{done}/{steps}", done / steps)

    async def run(index: int) -> tuple[Any, list[str]]:
        chunk = chunks[index]
        span = f"{format_timestamp(chunk[0]['start'])}–{format_timestamp(chunk[-1]['end'])}"
        payload, left = await _ask(
            call,
            f"{template.instructions}\n\n{template.output_guide()}",
            _prompt(title, chunks, index, feedback),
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
