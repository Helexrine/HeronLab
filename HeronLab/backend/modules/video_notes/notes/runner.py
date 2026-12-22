"""Run a template over a transcript: one model call per chunk plus at most one repair."""
from __future__ import annotations

import asyncio
import hashlib
import json
from pathlib import Path
from typing import Any, Callable, Protocol

from ..files import read_json
from ..transcribe.segment import format_timestamp
from .contract import OUTPUT_GUIDE, NotesError, Paragraph, Template, assemble, chunk_paragraphs, validate
from .store import NotesStore

Progress = Callable[[str, float], None]


class ChatClient(Protocol):
    async def chat_json(self, profile_id: str, system_prompt: str, user_prompt: str, **kwargs: Any) -> Any: ...


def transcript_hash(paragraphs: list[Paragraph]) -> str:
    """Tells whether notes were made from the current transcript."""
    text = json.dumps([[p["id"], p["text"]] for p in paragraphs], ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _prompt(title: str, chunk: list[Paragraph], before: str, feedback: str) -> str:
    parts = [f"Video title: {title}"]
    if feedback:
        parts.append(f"=== REQUESTS FROM THE USER FOR THIS RUN ===\n{feedback}")
    if before:
        parts.append(f"=== PRECEDING PARAGRAPH (context only, do not include) ===\n{before}")
    body = "\n\n".join(f"[{p['id']}] {p['text']}" for p in chunk)
    parts.append(f"=== TRANSCRIPT ===\n{body}")
    return "\n\n".join(parts)


async def _run_chunk(
    client: ChatClient, profile_id: str, template: Template, chunk: list[Paragraph], prompt: str,
    label: str, workspace_id: str,
) -> dict[str, Any]:
    errors: list[str] = []
    request = prompt
    for attempt in ("", " (repair)"):
        payload: Any = None
        try:
            payload = await client.chat_json(
                profile_id=profile_id,
                system_prompt=f"{template.instructions}\n\n{OUTPUT_GUIDE}",
                user_prompt=request,
                label=label + attempt,
                module_type="video_notes",
                workspace_id=workspace_id,
            )
            errors = validate(chunk, payload, template)
        except ValueError as exc:  # the answer was not JSON
            errors = [f"The output could not be read as JSON: {str(exc)[:200]}"]
        if not errors:
            return payload
        previous = json.dumps(payload, ensure_ascii=False) if payload is not None else "(unreadable)"
        request = (
            f"{prompt}\n\n=== YOUR PREVIOUS OUTPUT ===\n{previous}\n\n"
            "=== PROBLEMS TO FIX ===\n" + "\n".join(f"- {e}" for e in errors)
            + "\n\nReturn the complete corrected JSON."
        )
    span = f"{format_timestamp(chunk[0]['start'])}–{format_timestamp(chunk[-1]['end'])}"
    raise NotesError(f"The part at {span} still failed the checks after a repair: {' '.join(errors[:5])}")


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
    chunks = chunk_paragraphs(paragraphs, template.chunk_chars)
    done = 0

    async def run(index: int) -> dict[str, Any]:
        nonlocal done
        before = chunks[index - 1][-1]["text"] if index else ""
        result = await _run_chunk(
            client, profile_id, template, chunks[index],
            _prompt(title, chunks[index], before, feedback),
            f"{template.name} {index + 1}/{len(chunks)}", workspace_id,
        )
        done += 1
        progress(f"{done}/{len(chunks)}", done / len(chunks))
        return result

    # The client limits how many calls run at once for each model.
    tasks = [asyncio.create_task(run(i)) for i in range(len(chunks))]
    try:
        payloads = await asyncio.gather(*tasks)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    return NotesStore(work_dir).add(template.id, {
        "template_name": template.name,
        "model": model,
        "feedback": feedback,
        "transcript_hash": transcript_hash(paragraphs),
        **assemble(chunks, payloads),
    })
