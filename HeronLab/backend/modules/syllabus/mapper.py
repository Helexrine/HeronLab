"""Syllabus-side multi-book Mapping engine and Obsidian outline publisher (ADR-007).

All mapping reads and writes go exclusively through ``backend.core.mapping_store``
using global immutable ``point_id`` targets and stable ``source_id`` keys. The
material comes from whatever offers the kinds the syllabus accepts (ADR-014).
The model's suggestions are stored at once; ``review`` lets the user go through them.
"""
from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from backend.core import mapping_review, mapping_store, materials
from backend.core.db import HeronDB, get_db
from backend.core.llm_client import LLMClient
from backend.core.vault_publisher import publish_workspace_output
from backend.modules.syllabus.library import (
    _safe_folder_name,
    load_library_syllabus,
    syllabus_dir,
)
from backend.modules.syllabus import records, sources, store
from backend.modules.syllabus.settings import auto_confirm_on, resolve_mapping_profile_id

ProgressCallback = Callable[..., None]


def _emit_progress(
    on_progress: ProgressCallback | None,
    message: str,
    progress: float | None = None,
    stage: str | None = None,
    *,
    indeterminate: bool | None = None,
    current: int | None = None,
    total: int | None = None,
    unit: str | None = None,
) -> None:
    if not on_progress:
        return
    try:
        on_progress(
            message,
            progress,
            stage,
            indeterminate=indeterminate,
            current=current,
            total=total,
            unit=unit,
        )
    except TypeError:
        try:
            on_progress(message, progress, stage)
        except TypeError:
            on_progress(message)


class _Written:
    """What one job wrote, so that rolling it back leaves alone what the user did meanwhile."""

    def __init__(self) -> None:
        # Row id -> the row as it was before the job (None if new) and as the job left it.
        self.changes: dict[str, tuple[dict[str, Any] | None, dict[str, Any]]] = {}

    def add(self, before: dict[str, dict[str, Any]], saved: list[dict[str, Any]]) -> None:
        for row in saved:
            # A model only suggests, and the rule confirms: anything else is a decision the write kept.
            if row["status"] != "suggested" and not mapping_store.is_auto(row):
                self.changes.pop(row["id"], None)
                continue
            old = before.get(row["id"])
            first, last = self.changes.get(row["id"], (old, None))
            if last is not None and old != last:
                first = old  # changed by someone between two writes of this job
            self.changes[row["id"]] = (first, row)

    def counts(self) -> dict[str, int]:
        """How many mappings the job left confirmed automatically, and how many for the user."""
        auto = sum(mapping_store.is_auto(row) for _, row in self.changes.values())
        return {"auto_confirmed": auto, "to_review": len(self.changes) - auto}


COARSE_MAPPING_PROMPT = """You are a curriculum alignment specialist.
Map each Syllabus Point to the matching Textbook Chapters/Sections based on the textbook Table of Contents.
Return STRICT JSON:
{
  "matches": [
    {
      "point_id": "spt-xxxxxxxx",
      "chapter_no": "1",
      "section_label": "§1.1 Proof by contradiction (pp. 2-5)",
      "role": "primary",
      "confident": true,
      "note": "Brief alignment note"
    }
  ],
  "unassigned": [{"chapter_no": "7", "reason": "..."}]
}
Rules:
- `confident` is true only if there is no doubt about the match.
- List every chapter that matches no syllabus point in `unassigned`, with a short reason in Chinese.
- Always use the exact `point_id` from the provided syllabus points list.
- A syllabus point may map to 0, 1, or multiple chapters/sections.
- `role` must be one of: "primary", "secondary", "example", "prerequisite".
- If a syllabus point does NOT appear anywhere in this textbook's TOC, omit it from `matches`.
- Output ONLY valid JSON."""

CHAPTER_KP_MAPPING_PROMPT = """You are a curriculum alignment specialist.
Align the refined Knowledge Points (KPs) extracted from ONE textbook chapter against the Syllabus Point list.
Return STRICT JSON:
{
  "alignments": [
    {
      "point_id": "spt-xxxxxxxx",
      "kp_id": "KP-BOOK-5.1-1",
      "role": "primary",
      "confident": true,
      "note": "Brief alignment note"
    }
  ],
  "unassigned": [{"kp_id": "KP-BOOK-5.1-2", "reason": "..."}]
}
Rules:
- `confident` is true only if there is no doubt about the match.
- List every KP that addresses no syllabus point in `unassigned`, with a short reason in Chinese.
- Always use exact `point_id` values from the provided syllabus points and exact `kp_id` values from the provided chapter KPs.
- `role` must be one of: "primary", "secondary", "example", "prerequisite".
- Map each KP to every syllabus point it genuinely addresses.
- Output ONLY valid JSON."""

def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _chapter_sort_key(ch_no: str) -> tuple[int, int, str]:
    text = str(ch_no or "").strip()
    if text.isdigit():
        return (0, int(text), text)
    return (1, 0, text.casefold())


def _pad_chapter_no(ch_no: str) -> str:
    text = str(ch_no or "").strip()
    return text.zfill(2) if text.isdigit() else text


def _format_pages_str(pages: list[Any]) -> str:
    cleaned = [str(p).strip() for p in pages if str(p).strip()]
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return f"p. {cleaned[0]}"
    return f"pp. {cleaned[0]}–{cleaned[-1]}"


def _load_syllabus_points_for_mapping(
    syllabus_id: str,
    database: HeronDB,
    *,
    route_id: str = "",
) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
    """Return (syllabus_row, mapping_points, is_multi_part)."""
    row = store.get_syllabus(database, syllabus_id)
    if not row:
        raise LookupError(f"Syllabus '{syllabus_id}' not found.")
    parts = store.list_syllabus_parts(database, syllabus_id)
    if parts:
        is_multi_part = len(parts) > 1
        part_code_by_id = {str(p["id"]): str(p.get("part_code") or "") for p in parts}
        selected_part_ids: list[str] | None = None
        if route_id:
            route = store.get_syllabus_route(database, route_id)
            if not route or str(route.get("syllabus_id") or "") != syllabus_id:
                raise LookupError(f"Syllabus route '{route_id}' not found.")
            selected_part_ids = list(route.get("part_ids") or [])
        raw_pts = store.list_syllabus_library_points(database, syllabus_id, part_ids=selected_part_ids)
        points: list[dict[str, Any]] = []
        for pt in raw_pts:
            part_id = str(pt.get("part_id") or "")
            part_code = str(pt.get("part_code") or part_code_by_id.get(part_id, "")).strip()
            code = str(pt.get("code") or "").strip()
            display_code = f"{part_code}:{code}" if (is_multi_part and part_code and code) else code
            point_id = str(pt.get("point_id") or "").strip()
            if not point_id:
                continue
            points.append(
                {
                    "point_id": point_id,
                    "part_id": part_id,
                    "part_code": part_code,
                    "code": code,
                    "display_code": display_code,
                    "title": str(pt.get("title") or "").strip(),
                    "description": str(pt.get("description") or "").strip(),
                }
            )
        return row, points, is_multi_part

    library = load_library_syllabus(syllabus_id, database) or {"points": []}
    points = []
    for pt in library.get("points") or []:
        code = str(pt.get("code") or "").strip()
        point_id = str(pt.get("point_id") or code).strip()
        if not point_id:
            continue
        points.append(
            {
                "point_id": point_id,
                "part_id": "",
                "part_code": "",
                "code": code,
                "display_code": code,
                "title": str(pt.get("title") or "").strip(),
                "description": str(pt.get("description") or "").strip(),
            }
        )
    return row, points, False


def _build_point_resolver(
    points: list[dict[str, Any]], *, is_multi_part: bool
) -> tuple[set[str], dict[str, str]]:
    valid_ids: set[str] = set()
    code_to_pid: dict[str, str] = {}
    ambiguous_codes: set[str] = set()
    for pt in points:
        pid = pt["point_id"]
        valid_ids.add(pid)
        candidates = [pt["display_code"]]
        if not is_multi_part and pt["code"] and pt["code"] != pt["display_code"]:
            candidates.append(pt["code"])
        for c in candidates:
            sc = str(c or "").strip()
            if not sc:
                continue
            if sc in code_to_pid and code_to_pid[sc] != pid:
                ambiguous_codes.add(sc)
            else:
                code_to_pid[sc] = pid
    for ac in ambiguous_codes:
        code_to_pid.pop(ac, None)
    return valid_ids, code_to_pid


def _resolve_target_point_id(
    item: dict[str, Any], valid_ids: set[str], code_to_pid: dict[str, str]
) -> str:
    raw_pid = str(item.get("point_id") or "").strip()
    if raw_pid in valid_ids:
        return raw_pid
    for field in ("syllabus_code", "code"):
        raw_code = str(item.get(field) or "").strip()
        if raw_code in code_to_pid:
            return code_to_pid[raw_code]
    if raw_pid in code_to_pid:
        return code_to_pid[raw_pid]
    return ""


def _safe_role(raw_role: Any) -> str:
    role = str(raw_role or "primary").strip()
    return role if role in mapping_store.VALID_ROLES else "primary"


@dataclass
class _Batch:
    """What one call of the model is about: one chapter, or one book's contents."""

    module: str
    source: materials.MaterialSource
    container_id: str
    title: str
    keys: list[str]


def _container(db: HeronDB, source: materials.MaterialSource, container_id: str) -> materials.Container | None:
    return next((c for c in source.list_containers(db) if c.id == container_id), None)


def _batches(module: str, source: materials.MaterialSource, container: materials.Container, keys: list[str]) -> list[_Batch]:
    """Refined material is asked about row by row, coarse material as a whole."""
    groups = [[key] for key in keys] if source.match_level == "refined" else [keys] if keys else []
    return [_Batch(module, source, container.id, container.title, group) for group in groups]


def _point_digest(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "point_id": pt["point_id"],
            "code": pt["display_code"],
            "part_code": pt["part_code"],
            "title": pt["title"],
            "description": pt["description"],
        }
        for pt in points
    ]


def _spellings(number: str) -> list[str]:
    """A chapter number as a model may write it back."""
    found = [number, _pad_chapter_no(number)]
    if number.isdigit():
        found.append(str(int(number)))
    return found


def _report_counts(on_progress: ProgressCallback | None, written: _Written) -> None:
    """The last message of a job, which stays with it."""
    counts = written.counts()
    _emit_progress(on_progress, mapping_review.outcome(counts["auto_confirmed"], counts["to_review"]), 1.0, "done")


async def _map_batch(
    syllabus_id: str,
    batch: _Batch,
    profile_id: str,
    *,
    route_id: str,
    client: LLMClient,
    db: HeronDB,
    written: _Written,
    auto_confirm: bool,
    on_progress: ProgressCallback | None = None,
) -> dict[str, Any]:
    """Ask a model which points one batch of material belongs to, and store that as suggestions.

    With ``auto_confirm`` those that pass ``mapping_review.passes_rule`` are confirmed at once.
    """
    _row, points, is_multi_part = _load_syllabus_points_for_mapping(syllabus_id, db, route_id=route_id)
    if not points:
        raise ValueError("Syllabus has no points to map.")

    refined = batch.source.match_level == "refined"
    items = batch.source.load_items(db, batch.container_id, batch.keys)
    result: dict[str, Any] = {
        "workspace_id": batch.container_id,
        "workspace_title": batch.title,
        "match_level": batch.source.match_level,
        "chapter_no": batch.keys[0] if refined else "",
        "source_version": items[0].version if items else "",
        "created": 0,
        "updated": 0,
        "total": 0,
        "items": [],
    }
    if not items:
        return result

    lookup: dict[str, materials.MaterialItem] = {}
    digest: list[dict[str, Any]] = []
    for item in items:
        if refined:
            name = str(item.evidence.get("kp_id") or item.id)
            lookup[name] = lookup[item.id] = item
            digest.append(
                {
                    "kp_id": name,
                    "title": item.details.get("title", ""),
                    "section": item.details.get("section", ""),
                    "core_statement": str(item.details.get("statement", ""))[:300],
                }
            )
        else:
            for spelling in _spellings(item.chapter_no):
                lookup.setdefault(spelling, item)
            digest.append(
                {
                    "chapter_no": item.chapter_no,
                    "title": item.details.get("title", ""),
                    "pages": item.details.get("pages", ""),
                    "sections": item.details.get("sections", []),
                }
            )

    chapter = batch.keys[0]
    heading = f"Chapter {chapter} Knowledge Points" if refined else "Table of Contents"
    label = f"Refine Map ({batch.title} Ch.{chapter})" if refined else f"Coarse Map ({batch.title})"
    _emit_progress(
        on_progress,
        f"Refined KP mapping: {batch.title} Ch.{chapter}..." if refined else f"Coarse TOC mapping: {batch.title}...",
        None,
        "refined_mapping" if refined else "coarse_mapping",
        indeterminate=True,
    )
    data = await client.chat_json(
        profile_id=profile_id,
        system_prompt=CHAPTER_KP_MAPPING_PROMPT if refined else COARSE_MAPPING_PROMPT,
        user_prompt=(
            f"Syllabus Points:\n{json.dumps(_point_digest(points), ensure_ascii=False, indent=2)}\n\n"
            f"Textbook ({batch.title}) {heading}:\n{json.dumps(digest, ensure_ascii=False, indent=2)}"
        ),
        temperature=0.1,
        label=label,
        module_type="syllabus",
        workspace_id=syllabus_id,
    )
    data = data if isinstance(data, dict) else {}

    def named(entry: dict[str, Any]) -> materials.MaterialItem | None:
        if refined:
            return lookup.get(str(entry.get("kp_id") or entry.get("source_id") or "").strip())
        number = entry.get("chapter_no")
        return lookup.get(str(number if number is not None else "").strip())

    valid_ids, code_to_pid = _build_point_resolver(points, is_multi_part=is_multi_part)
    found: dict[tuple[str, str], dict[str, Any]] = {}
    for match in data.get("alignments" if refined else "matches") or []:
        if not isinstance(match, dict):
            continue
        item = named(match)
        point_id = _resolve_target_point_id(match, valid_ids, code_to_pid)
        if item is None or not point_id:
            continue
        note = str(match.get("note") or "").strip()
        extra = {"note": note}
        if not refined:
            extra = {"section_label": str(match.get("section_label") or "").strip(), "note": note}
        sure = match.get("confident") is True
        if (item.id, point_id) in found:
            evidence = found[item.id, point_id]["evidence"]
            for key, value in extra.items():
                if value and value not in evidence.get(key, ""):
                    evidence[key] = f"{evidence[key]}; {value}" if evidence.get(key) else value
            evidence["confident"] = evidence["confident"] and sure
            continue
        found[item.id, point_id] = {
            "source_type": batch.source.mapping_source_type,
            "source_workspace_id": batch.container_id,
            "source_id": item.id,
            "source_version": item.version,
            "source_chapter_no": item.chapter_no,
            "target_type": "syllabus_point",
            "target_scope_id": syllabus_id,
            "target_id": point_id,
            "match_level": batch.source.match_level,
            "role": _safe_role(match.get("role")),
            "status": "suggested",
            "evidence": {**item.evidence, **extra, "confident": sure},
        }

    # What the user has decided is not written again.
    rows = mapping_store.list_by_target(db, target_type="syllabus_point", target_scope_id=syllabus_id)
    decided = {
        (row["source_type"], row["source_id"], row["target_id"]): row
        for row in rows
        if row["status"] in ("confirmed", "rejected") and not mapping_store.is_auto(row)
    }
    if auto_confirm:
        # Read again: the material may have changed while the model was busy.
        present = {i.id: i for i in batch.source.load_items(db, batch.container_id, batch.keys)}
        turned_down = {
            (row["source_type"], row["source_id"], row["target_id"]) for row in rows if row["evidence"].get("no_auto")
        }
        for record in found.values():
            pair = record["source_type"], record["source_id"], record["target_id"]
            if pair not in turned_down and mapping_review.passes_rule(record, present.get(record["source_id"])):
                record["status"] = "confirmed"
                record["evidence"]["confirmed_by"] = mapping_store.AUTO

    def keeps(record: dict[str, Any]) -> bool:
        old = decided.get((record["source_type"], record["source_id"], record["target_id"]))
        return old is not None and (
            old["status"] == "rejected" or old["source_version"] == record["source_version"]
        )

    upserted = mapping_store.upsert_mappings(
        db, [r for r in found.values() if not keeps(r)], preserve_rejected=True
    )
    written.add({row["id"]: row for row in rows}, upserted["items"])

    why = {}
    for entry in data.get("unassigned") or []:
        if isinstance(entry, dict) and (item := named(entry)) is not None:
            why[item.id] = str(entry.get("reason") or "").strip()
    matched = {item_id for item_id, _ in found}
    records.remember(
        db,
        syllabus_id,
        [
            records.unit_mark(batch.module, batch.source.kind, batch.container_id, key, route_id)
            for key in batch.keys
        ],
        {
            mapping_review.item_key({"workspace_id": batch.container_id, "item_id": item.id}):
                why.get(item.id) or "AI 没有给出归属"
            for item in items
            if item.id not in matched
        },
    )
    result.update(
        created=upserted["created"], updated=upserted["updated"], total=upserted["total"], items=upserted["items"]
    )
    return result


async def recompute_stale_mappings(
    syllabus_id: str,
    *,
    workspace_ids: list[str] | None = None,
    profile_id: str = "",
    llm_client: LLMClient | None = None,
    db: HeronDB | None = None,
    on_progress: ProgressCallback | None = None,
    cancel_event: asyncio.Event | None = None,
    should_rollback: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Ask again about the chapters and books whose mappings are out of date."""
    database = db or get_db()
    resolved_pid = resolve_mapping_profile_id(profile_id, database)
    if not resolved_pid:
        raise ValueError("No mapping or extract LLM profile configured for syllabus module.")

    stale = mapping_store.list_by_target(
        database, target_type="syllabus_point", target_scope_id=syllabus_id, statuses=["stale"]
    )
    wanted = {str(w).strip() for w in (workspace_ids or []) if str(w).strip()}
    if wanted:
        stale = [r for r in stale if r["source_workspace_id"] in wanted]
    groups: dict[tuple[str, str], set[str]] = {}
    for row in stale:
        groups.setdefault((row["source_workspace_id"], row["source_chapter_no"]), set()).add(row["match_level"])
    ordered = sorted(groups, key=lambda g: (g[0], _chapter_sort_key(g[1])))

    written = _Written()
    auto_confirm = auto_confirm_on(database)
    record_before = records.ensure(database, syllabus_id)

    client = llm_client or LLMClient(db=database)
    total_groups = len(ordered)
    total_created = 0
    total_updated = 0
    results: list[dict[str, Any]] = []
    warnings: list[str] = []

    def report(message: str, current: int) -> None:
        _emit_progress(
            on_progress, message, None, "recompute_stale",
            indeterminate=False, current=current, total=total_groups, unit="units",
        )

    try:
        for idx, (ws_id, ch_no) in enumerate(ordered):
            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError()
            report(f"Recomputing stale mapping {idx + 1}/{total_groups} ({ws_id} {ch_no or 'TOC'})...", idx)
            level = "coarse" if not ch_no or groups[ws_id, ch_no] == {"coarse"} else "refined"
            holders = [
                (module, source, container)
                for module, source in sources.accepted()
                if source.match_level == level and (container := _container(database, source, ws_id))
            ]
            if not holders:
                warnings.append(f"Material '{ws_id}' not found; skipped stale recompute.")
                continue
            for module, source, container in holders:
                try:
                    ready = sources.ready_keys(database, source, ws_id)
                    if level == "refined" and ch_no not in ready:
                        raise LookupError("No refined knowledge points any more.")
                    keys = [ch_no] if level == "refined" else ready
                    for batch in _batches(module, source, container, keys):
                        res = await _map_batch(
                            syllabus_id, batch, resolved_pid,
                            route_id="", client=client, db=database, written=written, auto_confirm=auto_confirm,
                        )
                        total_created += int(res["created"])
                        total_updated += int(res["updated"])
                        results.append(
                            {
                                "workspace_id": ws_id,
                                "chapter_no": ch_no,
                                "match_level": res["match_level"],
                                "created": res["created"],
                                "updated": res["updated"],
                                "total": res["total"],
                            }
                        )
                except Exception as exc:
                    warnings.append(f"{container.title} ({ch_no or 'TOC'}): {exc}")
            report(f"Recomputed stale mapping {idx + 1}/{total_groups} ({ws_id} {ch_no or 'TOC'}).", idx + 1)
    except asyncio.CancelledError:
        if should_rollback and should_rollback():
            mapping_store.revert_mappings(database, written.changes.values())
            records.restore(database, syllabus_id, record_before)
            _emit_progress(on_progress, "Rolled back partial mappings.", None, "cancelled")
        else:
            _emit_progress(on_progress, "Cancelled; kept completed mappings.", None, "cancelled")
        raise

    _report_counts(on_progress, written)
    remaining_stale = len(
        mapping_store.list_by_target(
            database, target_type="syllabus_point", target_scope_id=syllabus_id, statuses=["stale"]
        )
    )
    return {
        "syllabus_id": syllabus_id,
        "mode": "stale_only",
        **written.counts(),
        "profile_id": resolved_pid,
        "recomputed_groups": len(results),
        "total_created": total_created,
        "total_updated": total_updated,
        "total_processed": total_created + total_updated,
        "remaining_stale": remaining_stale,
        "results": results,
        "warnings": warnings,
    }


def _plan_units(db: HeronDB, units: list[dict[str, str]]) -> list[_Batch]:
    """The batches of units chosen in the picker."""
    chosen: dict[tuple[str, str, str], list[str]] = {}
    for unit in units:
        chosen.setdefault((unit["workspace_id"], unit["module"], unit["kind"]), []).append(unit["key"])
    batches: list[_Batch] = []
    for (container_id, module, kind), keys in chosen.items():
        source = materials.require_source(module, kind)
        container = _container(db, source, container_id)
        if container is None:
            raise LookupError("所选的材料已不存在。")
        batches += _batches(module, source, container, keys)
    return batches


def _plan_containers(
    db: HeronDB,
    workspace_ids: list[str],
    mode: str,
    chapter_nos_by_workspace: dict[str, list[str]],
    warnings: list[str],
) -> list[_Batch]:
    """The batches of whole books: their contents first, then their refined chapters."""
    levels = [level for level in ("coarse", "refined") if mode in (level, "both")]
    batches: list[_Batch] = []
    for ws_id in workspace_ids:
        holders = [
            (module, source, container)
            for module, source in sources.accepted()
            if (container := _container(db, source, ws_id))
        ]
        if not holders:
            warnings.append(f"Material '{ws_id}' not found; skipped.")
            continue
        for level in levels:
            for module, source, container in holders:
                if source.match_level != level:
                    continue
                ready = sources.ready_keys(db, source, ws_id)
                if level == "refined":
                    named = [str(c).strip() for c in chapter_nos_by_workspace.get(ws_id) or [] if str(c).strip()]
                    if missing := [c for c in named if c not in ready]:
                        raise FileNotFoundError(
                            f"Refined chapter '{missing[0]}' of '{container.title}' not found."
                        )
                    ready = sorted(dict.fromkeys(named), key=_chapter_sort_key) if named else ready
                    if not ready and mode == "refined":
                        warnings.append(f"{container.title}: no refined chapters found.")
                elif not ready:
                    if mode == "coarse":
                        raise ValueError(f"'{container.title}' has no table of contents yet.")
                    warnings.append(f"{container.title}: no table of contents yet; skipped coarse mapping.")
                batches += _batches(module, source, container, ready)
    return batches


async def run_mappings_for_syllabus(
    syllabus_id: str,
    workspace_ids: list[str],
    *,
    mode: str = "both",
    chapter_nos_by_workspace: dict[str, list[str]] | None = None,
    units: list[dict[str, str]] | None = None,
    profile_id: str = "",
    route_id: str = "",
    llm_client: LLMClient | None = None,
    db: HeronDB | None = None,
    on_progress: ProgressCallback | None = None,
    cancel_event: asyncio.Event | None = None,
    should_rollback: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    """Run coarse, refined, both, or stale_only mapping across 1..N books.

    ``units`` names what to ask about instead of whole books.
    """
    database = db or get_db()
    if mode not in ("coarse", "refined", "both", "stale_only"):
        raise ValueError(f"Unsupported mapping mode: {mode!r}")

    if mode == "stale_only":
        return await recompute_stale_mappings(
            syllabus_id,
            workspace_ids=workspace_ids,
            profile_id=profile_id,
            llm_client=llm_client,
            db=database,
            on_progress=on_progress,
            cancel_event=cancel_event,
            should_rollback=should_rollback,
        )

    resolved_pid = resolve_mapping_profile_id(profile_id, database)
    if not resolved_pid:
        raise ValueError("No mapping or extract LLM profile configured for syllabus module.")

    warnings: list[str] = []
    if units:
        batches = _plan_units(database, units)
        dedup_ws_ids = list(dict.fromkeys(b.container_id for b in batches))
    else:
        dedup_ws_ids = list(dict.fromkeys(w for wid in workspace_ids or [] if (w := str(wid or "").strip())))
        batches = _plan_containers(database, dedup_ws_ids, mode, chapter_nos_by_workspace or {}, warnings)

    written = _Written()
    auto_confirm = auto_confirm_on(database)
    record_before = records.ensure(database, syllabus_id)

    client = llm_client or LLMClient(db=database)
    total_units = len(batches)
    total_created = 0
    total_updated = 0
    books: dict[str, dict[str, Any]] = {}

    def report(message: str, stage: str, current: int) -> None:
        _emit_progress(
            on_progress, message, None, stage,
            indeterminate=False, current=current, total=total_units, unit="units",
        )

    try:
        for index, batch in enumerate(batches):
            if cancel_event is not None and cancel_event.is_set():
                raise asyncio.CancelledError()
            refined = batch.source.match_level == "refined"
            stage = "refined_mapping" if refined else "coarse_mapping"
            name = f"{batch.title} Ch.{batch.keys[0]}" if refined else batch.title
            verb = "Refined" if refined else "Coarse"
            report(f"{verb} mapping {name} ({index + 1}/{total_units})...", stage, index)
            res = await _map_batch(
                syllabus_id, batch, resolved_pid,
                route_id=route_id, client=client, db=database, written=written, auto_confirm=auto_confirm,
            )
            total_created += int(res["created"])
            total_updated += int(res["updated"])
            book = books.setdefault(
                batch.container_id,
                {"workspace_id": batch.container_id, "workspace_title": batch.title, "coarse": None, "refined": []},
            )
            counts = {key: res[key] for key in ("created", "updated", "total")}
            if refined:
                book["refined"].append(
                    {"chapter_no": batch.keys[0], "source_version": res["source_version"], **counts}
                )
            else:
                book["coarse"] = counts
            report(f"{verb} mapped {name} ({index + 1}/{total_units}).", stage, index + 1)
    except asyncio.CancelledError:
        if should_rollback and should_rollback():
            mapping_store.revert_mappings(database, written.changes.values())
            records.restore(database, syllabus_id, record_before)
            _emit_progress(on_progress, "Rolled back partial mappings.", None, "cancelled")
        else:
            _emit_progress(on_progress, "Cancelled; kept completed mappings.", None, "cancelled")
        raise

    _report_counts(on_progress, written)
    return {
        "syllabus_id": syllabus_id,
        "mode": mode,
        **written.counts(),
        "profile_id": resolved_pid,
        "total_created": total_created,
        "total_updated": total_updated,
        "total_processed": total_created + total_updated,
        "results": list(books.values()),
        "warnings": warnings,
    }


def render_syllabus_mapping_outline(
    syllabus_id: str,
    *,
    route_id: str = "",
    workspace_ids: list[str] | None = None,
    include_unconfirmed: bool = True,
    db: HeronDB | None = None,
) -> tuple[str, dict[str, Any]]:
    """Render syllabus-centric Mapping Outline Markdown with heron_managed: true frontmatter."""
    database = db or get_db()
    row = store.get_syllabus(database, syllabus_id)
    if not row:
        raise LookupError(f"Syllabus '{syllabus_id}' not found.")

    title = str(row.get("title") or syllabus_id).strip()
    subject = str(row.get("subject") or "General").strip() or "General"
    parts = store.list_syllabus_parts(database, syllabus_id)
    route_name = ""
    effective_route_id = ""

    if parts:
        target_route = None
        if route_id:
            cand = store.get_syllabus_route(database, route_id)
            if not cand or str(cand.get("syllabus_id") or "") != syllabus_id:
                raise LookupError(f"Syllabus route '{route_id}' not found.")
            target_route = cand
        else:
            target_route = store.get_active_syllabus_route(database, syllabus_id)
        if target_route is not None:
            selected_part_ids = list(target_route.get("part_ids") or [])
            effective_route_id = str(target_route.get("id") or "")
            route_name = str(target_route.get("name") or "")
        else:
            selected_part_ids = [str(p["id"]) for p in parts]
        selected_set = set(selected_part_ids)
        part_code_by_id = {str(p["id"]): str(p.get("part_code") or "") for p in parts}
        is_multi_part = len(parts) > 1
        raw_pts = store.list_syllabus_library_points(database, syllabus_id, part_ids=selected_part_ids)
        grouped_parts: list[tuple[dict[str, Any] | None, list[dict[str, Any]]]] = []
        pts_by_part: dict[str, list[dict[str, Any]]] = {}
        for pt in raw_pts:
            pid = str(pt.get("part_id") or "")
            pcode = str(pt.get("part_code") or part_code_by_id.get(pid, "")).strip()
            code = str(pt.get("code") or "").strip()
            pts_by_part.setdefault(pid, []).append(
                {
                    "point_id": str(pt.get("point_id") or ""),
                    "code": code,
                    "display_code": f"{pcode}:{code}" if (is_multi_part and pcode and code) else code,
                    "title": str(pt.get("title") or "").strip(),
                    "description": str(pt.get("description") or "").strip(),
                }
            )
        for p in parts:
            pid = str(p["id"])
            if pid in selected_set:
                grouped_parts.append((p, pts_by_part.get(pid, [])))
    else:
        library = load_library_syllabus(syllabus_id, database) or {"points": []}
        flat_pts = [
            {
                "point_id": str(pt.get("point_id") or pt.get("code") or "").strip(),
                "code": str(pt.get("code") or "").strip(),
                "display_code": str(pt.get("code") or "").strip(),
                "title": str(pt.get("title") or "").strip(),
                "description": str(pt.get("description") or "").strip(),
            }
            for pt in (library.get("points") or [])
        ]
        grouped_parts = [(None, flat_pts)]

    ws_titles = {
        str(ws["id"]): str(ws.get("title") or ws.get("slug") or ws["id"])
        for ws in database.list_workspaces()
    }
    raw_mappings = mapping_store.list_by_target(
        database,
        target_type="syllabus_point",
        target_scope_id=syllabus_id,
        exclude_statuses=["rejected"],
    )
    ws_filter = {str(w).strip() for w in (workspace_ids or []) if str(w).strip()}
    if ws_filter:
        raw_mappings = [m for m in raw_mappings if str(m.get("source_workspace_id") or "") in ws_filter]
    if not include_unconfirmed:
        raw_mappings = [m for m in raw_mappings if m.get("status") == "confirmed"]

    by_point: dict[str, list[dict[str, Any]]] = {}
    for m in raw_mappings:
        by_point.setdefault(str(m.get("target_id") or ""), []).append(m)

    now = _now_iso()
    doc_id = f"doc-sylmap-{syllabus_id}"
    lines: list[str] = [
        "---",
        "heron_managed: true",
        f'heron_doc_id: "{doc_id}"',
        'module: "syllabus_map"',
        f'subject: "{subject}"',
        f'syllabus_id: "{syllabus_id}"',
    ]
    if effective_route_id:
        lines.append(f'route_id: "{effective_route_id}"')
    lines.extend(
        [
            f'updated_at: "{now}"',
            "---",
            "",
            f"# Syllabus Mapping Outline: {title}",
            "",
        ]
    )
    if route_name:
        lines.append(f"> **Route:** {route_name}")
        lines.append("")

    total_points = 0
    covered_points = 0
    refined_points = 0
    coarse_points = 0
    mapping_count = 0
    uncovered_points: list[dict[str, Any]] = []
    all_point_ids: list[str] = []

    for part, pts in grouped_parts:
        if part is not None:
            pcode = str(part.get("part_code") or "")
            ptitle = str(part.get("title") or pcode)
            lines.append(f"## {pcode} — {ptitle}")
            lines.append("")
        else:
            lines.append("## Syllabus Knowledge Points & Textbook Mapping")
            lines.append("")

        for pt in pts:
            total_points += 1
            pid = pt["point_id"]
            if pid:
                all_point_ids.append(pid)
            hits = by_point.get(pid) or []
            if not hits:
                uncovered_points.append(pt)
                continue

            covered_points += 1
            if any(h.get("match_level") in ("refined", "direct") for h in hits):
                refined_points += 1
            else:
                coarse_points += 1

            lines.append(f"### [{pt['display_code']}] {pt['title']}")
            if pt.get("description"):
                lines.append(f"*{pt['description']}*")
            lines.append("")

            hits_sorted = sorted(
                hits,
                key=lambda h: (
                    0 if h.get("match_level") == "refined" else 1,
                    ws_titles.get(str(h.get("source_workspace_id") or ""), "").casefold(),
                    _chapter_sort_key(str(h.get("source_chapter_no") or "")),
                    str(h.get("source_id") or ""),
                ),
            )
            for idx, h in enumerate(hits_sorted, start=1):
                mapping_count += 1
                ev = h.get("evidence") if isinstance(h.get("evidence"), dict) else {}
                ws_id = str(h.get("source_workspace_id") or "")
                book_label = str(ev.get("workspace_title") or ws_titles.get(ws_id) or ws_id)
                ch_no = str(h.get("source_chapter_no") or ev.get("chapter_no") or "")
                ml = str(h.get("match_level") or "coarse")
                status = str(h.get("status") or "suggested")
                role = str(h.get("role") or "primary")
                tag = f"`[{ml} · {status} · {role}]`"
                if ml == "refined":
                    link = str(ev.get("obsidian_link") or ev.get("kp_title") or h.get("source_id") or "")
                    pg = str(ev.get("pages_str") or "")
                    if not pg and isinstance(ev.get("pages"), list):
                        pg = _format_pages_str(ev["pages"])
                    pg_part = f" ({pg})" if pg else ""
                    note_part = f" — {ev['note']}" if ev.get("note") else ""
                    ch_part = f" Ch.{ch_no}" if ch_no else ""
                    lines.append(f"{idx}. {tag} **{book_label}**{ch_part}: {link}{pg_part}{note_part}")
                else:
                    sec_label = str(ev.get("section_label") or ev.get("chapter_title") or f"Chapter {ch_no}")
                    note_part = f" — {ev['note']}" if ev.get("note") else ""
                    ch_part = f"Chapter {ch_no} · " if ch_no else ""
                    lines.append(f"{idx}. {tag} **{book_label}**: {ch_part}{sec_label}{note_part}")
            lines.append("")

    lines.append("## Uncovered Syllabus Points")
    lines.append("")
    if uncovered_points:
        for idx, pt in enumerate(uncovered_points, start=1):
            desc = f" — {pt['description']}" if pt.get("description") else ""
            lines.append(f"{idx}. **[{pt['display_code']}] {pt['title']}**{desc}")
    else:
        lines.append("*All syllabus points in scope have at least one matching textbook reference.*")
    lines.append("")

    stats = {
        "total_points": total_points,
        "covered_points": covered_points,
        "refined_points": refined_points,
        "coarse_points": coarse_points,
        "uncovered_points": len(uncovered_points),
        "mapping_count": mapping_count,
        "route_id": effective_route_id,
        "route_name": route_name,
        "syllabus_refs": all_point_ids,
    }
    return "\n".join(lines).strip() + "\n", stats


def generate_and_publish_syllabus_outline(
    syllabus_id: str,
    *,
    route_id: str = "",
    workspace_ids: list[str] | None = None,
    include_unconfirmed: bool = True,
    db: HeronDB | None = None,
) -> dict[str, Any]:
    """Generate <syllabus_dir>/output/Syllabus_Mapping_Outline.md + manifest.json (ADR-002) and publish to Vault."""
    database = db or get_db()
    row = store.get_syllabus(database, syllabus_id)
    if not row:
        raise LookupError(f"Syllabus '{syllabus_id}' not found.")

    outline_md, stats = render_syllabus_mapping_outline(
        syllabus_id,
        route_id=route_id,
        workspace_ids=workspace_ids,
        include_unconfirmed=include_unconfirmed,
        db=database,
    )
    syllabus_refs = stats.pop("syllabus_refs", [])

    sdir = syllabus_dir(syllabus_id, database)
    out_dir = sdir / "output"
    os.makedirs(out_dir, exist_ok=True)
    outline_path = out_dir / "Syllabus_Mapping_Outline.md"
    outline_path.write_text(outline_md, encoding="utf-8")

    title = str(row.get("title") or syllabus_id).strip()
    subject = str(row.get("subject") or "General").strip() or "General"
    safe_title = _safe_folder_name(title, syllabus_id)
    doc_id = f"doc-sylmap-{syllabus_id}"
    vault_rel_path = f"{subject}/00_Syllabus_Maps/{safe_title} - Syllabus Mapping Outline.md"

    manifest = {
        "schema": 1,
        "workspace_id": syllabus_id,
        "module_type": "syllabus",
        "slug": safe_title,
        "title": title,
        "subject": subject,
        "updated_at": _now_iso(),
        "documents": [
            {
                "doc_id": doc_id,
                "doc_type": "syllabus_map",
                "source_rel_path": "Syllabus_Mapping_Outline.md",
                "vault_rel_path": vault_rel_path,
                "syllabus_refs": syllabus_refs,
            }
        ],
    }
    manifest_path = out_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    pub_result = publish_workspace_output(out_dir, db=database)
    return {
        "syllabus_id": syllabus_id,
        "output_path": str(outline_path),
        "manifest_path": str(manifest_path),
        "manifest": manifest,
        "stats": stats,
        "publish": pub_result,
    }
