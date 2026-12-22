"""Workspaces of the module: one per video, with its transcript and notes on disk."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from backend.core.db import HeronDB
from backend.core.jobs import JobRecord, job_manager
from backend.core.llm_client import LLMClient

from .files import read_json
from .notes import NotesError, NotesStore, Template, generate_notes
from .notes.runner import transcript_hash
from .settings import MODULE_ID, get_toolchain
from .transcribe import TranscribeOptions, VideoInfo, resolve_video, transcribe
from .transcribe.source import parse_source

JOB_KIND = "video_notes_run"
_ACTIVE = ("queued", "running", "cancelling")


def workspaces_root(db: HeronDB) -> Path:
    return db.get_data_root() / "workspaces" / MODULE_ID


def work_dir(ws: dict[str, Any]) -> Path:
    return Path(ws["workspace_path"])


def _find(db: HeronDB, key: str) -> dict[str, Any] | None:
    # Not by slug: an archive can be restored under another name.
    rows = db.list_workspaces(module_type=MODULE_ID)
    return next((w for w in rows if (w["meta"].get("video") or {}).get("key") == key), None)


async def open_video(db: HeronDB, source: str) -> tuple[dict[str, Any], bool]:
    """The workspace of a video, and whether it was there before."""
    info = await resolve_video(parse_source(source), get_toolchain(db))
    if existing := _find(db, info.key):
        # The file may have been moved, and subtitles may have been added.
        db.update_workspace_status(existing["id"], existing["status"], {"video": info.to_dict()})
        return db.get_workspace(existing["id"]) or existing, True
    root = workspaces_root(db) / info.key
    root.mkdir(parents=True, exist_ok=True)
    try:
        return db.create_workspace(
            module_type=MODULE_ID, slug=info.key, title=info.title, subject="",
            workspace_path=root, output_path=root / "output", meta={"video": info.to_dict()},
        ), False
    except sqlite3.IntegrityError:  # the same link was sent twice
        if existing := _find(db, info.key):
            return existing, True
        raise


def is_busy(workspace_id: str) -> bool:
    return any(j["status"] in _ACTIVE for j in job_manager.list_jobs(workspace_id))


def details(ws: dict[str, Any]) -> dict[str, Any]:
    root = work_dir(ws)
    data = read_json(root / "parsed" / "transcript.json")
    transcript, digest = None, ""
    if data and data.get("paragraphs"):
        digest = transcript_hash(data["paragraphs"])
        transcript = {k: data.get(k) for k in ("source", "language", "model", "device", "warnings", "paragraphs")}
    try:
        notes, notes_error = NotesStore(root).index(), ""
    except NotesError as exc:
        notes, notes_error = {}, str(exc)
    for entry in notes.values():
        for version in entry["versions"]:
            version["outdated"] = version["transcript_hash"] != digest
    return {**ws, "transcript": transcript, "notes": notes, "notes_error": notes_error}


def start_run(
    db: HeronDB,
    ws: dict[str, Any],
    options: TranscribeOptions,
    template: Template | None,
    profile_id: str,
    feedback: str,
) -> JobRecord:
    """Transcribe unless that is done already, then write notes if a template is given."""
    info = VideoInfo(**ws["meta"]["video"])
    root, tools = work_dir(ws), get_toolchain(db)
    model = (db.get_llm_profile(profile_id) or {}).get("model", "")

    async def run(rec: JobRecord) -> dict[str, Any]:
        last: tuple[str, str, int | None] | None = None

        def report(stage: str, message: str, fraction: float | None) -> None:
            nonlocal last
            state = (stage, message, None if fraction is None else int(fraction * 100))
            if state != last:  # the tools print many lines for each percent
                last = state
                job_manager.log(rec, message, fraction, stage, indeterminate=fraction is None)

        result = await transcribe(info, root, tools, options, report)
        if not result.reused:
            db.update_workspace_status(ws["id"], "transcribed")
        if template is None:
            return {"reused": result.reused}
        report("notes", "Writing notes", None)
        notes = await generate_notes(
            root, template, profile_id=profile_id, client=LLMClient(db), model=model,
            feedback=feedback, workspace_id=ws["id"],
            progress=lambda message, fraction: report("notes", f"Writing notes {message}", fraction),
        )
        db.update_workspace_status(ws["id"], "done")
        return {"template": template.id, "version": notes["version"]}

    return job_manager.submit(JOB_KIND, ws["id"], ws["title"], run)
