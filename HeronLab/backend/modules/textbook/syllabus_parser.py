"""Syllabus ingestion and structured specification point extraction."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from backend.core.db import HeronDB, get_db
from backend.core.llm_client import LLMClient

SYLLABUS_SYSTEM_PROMPT = """You are an academic curriculum parser.
Extract every examinable syllabus specification point from the provided syllabus text.
Return STRICT JSON matching this schema:
{
  "syllabus_title": "string",
  "points": [
    {
      "code": "string (e.g. 1.1, 2.3.1, A1)",
      "parent_code": "string (e.g. 1 or empty)",
      "title": "concise English topic/subtopic title",
      "description": "specific examinable learning objectives and scope in English"
    }
  ]
}
Rules:
- Preserve the official numbering/coding from the syllabus verbatim.
- Do NOT skip sub-points; keep each examinable unit distinct and atomic.
- Exclude administrative pages (exam rules, copyright, grade boundaries, contact info).
- Output ONLY valid JSON, no markdown fences or commentary."""


async def extract_syllabus_points(
    syllabus_md: str,
    subject: str,
    profile_id: str,
    llm_client: LLMClient | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Pure LLM extraction (no persistence): returns (syllabus_title, points[code,parent_code,title,description])."""
    client = llm_client or LLMClient()
    chunk_size = 45000
    chunks = [syllabus_md[i : i + chunk_size] for i in range(0, len(syllabus_md), chunk_size)] or [""]
    points: list[dict[str, Any]] = []
    seen: set[str] = set()
    title = ""
    for idx, chunk in enumerate(chunks, start=1):
        data = await client.chat_json(
            profile_id=profile_id,
            system_prompt=SYLLABUS_SYSTEM_PROMPT,
            user_prompt=f"Subject: {subject}\nChunk {idx}/{len(chunks)} of the syllabus Markdown:\n\n{chunk}",
            temperature=0.1,
        )
        if not title and isinstance(data, dict) and data.get("syllabus_title"):
            title = str(data["syllabus_title"]).strip()
        for pt in (data.get("points") if isinstance(data, dict) else []) or []:
            if not isinstance(pt, dict) or not pt.get("code") or not pt.get("title"):
                continue
            code = str(pt["code"]).strip()
            if code in seen:
                continue
            seen.add(code)
            points.append(
                {
                    "code": code,
                    "parent_code": str(pt.get("parent_code") or "").strip(),
                    "title": str(pt["title"]).strip(),
                    "description": str(pt.get("description") or "").strip(),
                }
            )
    return title, points


async def parse_syllabus_markdown(
    workspace_id: str,
    workspace_dir: Path,
    subject: str,
    syllabus_md: str,
    profile_id: str,
    llm_client: LLMClient | None = None,
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Extract structured syllabus points from syllabus Markdown and persist to workspace & SQLite."""
    client = llm_client or LLMClient(db=db)
    database = db or get_db()

    # Chunk long syllabi safely by character count (~45k chars per call)
    chunk_size = 45000
    chunks = [syllabus_md[i : i + chunk_size] for i in range(0, len(syllabus_md), chunk_size)] or [""]

    all_points: list[dict[str, Any]] = []
    seen_codes: set[str] = set()
    syllabus_title = ""

    for idx, chunk in enumerate(chunks, start=1):
        user_prompt = (
            f"Subject: {subject}\n"
            f"Chunk {idx}/{len(chunks)} of the syllabus Markdown:\n\n{chunk}"
        )
        data = await client.chat_json(
            profile_id=profile_id,
            system_prompt=SYLLABUS_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            temperature=0.1,
        )
        if not syllabus_title and isinstance(data, dict) and data.get("syllabus_title"):
            syllabus_title = str(data["syllabus_title"]).strip()
        pts = data.get("points") if isinstance(data, dict) else []
        for pt in pts or []:
            if not isinstance(pt, dict) or not pt.get("code") or not pt.get("title"):
                continue
            code = str(pt["code"]).strip()
            if code in seen_codes:
                continue
            seen_codes.add(code)
            all_points.append(
                {
                    "id": f"sp-{workspace_id}-{code}",
                    "code": code,
                    "parent_code": str(pt.get("parent_code") or "").strip(),
                    "title": str(pt["title"]).strip(),
                    "description": str(pt.get("description") or "").strip(),
                }
            )

    parsed_dir = workspace_dir / "parsed"
    os.makedirs(parsed_dir, exist_ok=True)
    result = {
        "syllabus_id": f"syl-{workspace_id}",
        "syllabus_title": syllabus_title or f"{subject} Syllabus",
        "subject": subject,
        "points": all_points,
    }
    (parsed_dir / "syllabus.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    database.replace_syllabus_points(
        workspace_id=workspace_id,
        syllabus_id=result["syllabus_id"],
        subject=subject,
        points=all_points,
    )
    return result


def load_syllabus(workspace_dir: Path) -> dict[str, Any] | None:
    path = workspace_dir / "parsed" / "syllabus.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_syllabus_manual(
    workspace_id: str,
    workspace_dir: Path,
    subject: str,
    syllabus_title: str,
    points: list[dict[str, Any]],
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Allow the user to edit/confirm the syllabus points directly in the UI."""
    database = db or get_db()
    normalized = []
    for pt in points:
        code = str(pt.get("code", "")).strip()
        title = str(pt.get("title", "")).strip()
        if not code or not title:
            continue
        normalized.append(
            {
                "id": pt.get("id") or f"sp-{workspace_id}-{code}",
                "code": code,
                "parent_code": str(pt.get("parent_code", "")).strip(),
                "title": title,
                "description": str(pt.get("description", "")).strip(),
            }
        )
    parsed_dir = workspace_dir / "parsed"
    os.makedirs(parsed_dir, exist_ok=True)
    result = {
        "syllabus_id": f"syl-{workspace_id}",
        "syllabus_title": syllabus_title or f"{subject} Syllabus",
        "subject": subject,
        "points": normalized,
    }
    (parsed_dir / "syllabus.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    database.replace_syllabus_points(
        workspace_id=workspace_id,
        syllabus_id=result["syllabus_id"],
        subject=subject,
        points=normalized,
    )
    return result
