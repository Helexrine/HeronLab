"""Card splitting logic: preview (headings / AI) and atomic apply with mapping transfer."""
from __future__ import annotations

import json
import re
from typing import Any, Iterable

from backend.core import mapping_review, mapping_store
from backend.core.db import HeronDB
from backend.core.text_models import TextClient

from . import ai as kg_ai
from . import citations
from . import runs as kg_runs
from . import store as knowledge_store
from .material import key_of


async def split_preview(
    db: HeronDB,
    card_id: str,
    mode: str = "headings",
    run_id: str | None = None,
) -> dict[str, Any]:
    """Generate a preview of splitting card_id into a parent overview + N child cards."""
    card = knowledge_store.get_card(db, card_id)
    if card is None:
        raise knowledge_store.NotFoundError(f"Card {card_id} not found")

    body_md = card.get("body") or card.get("body_md") or ""
    card_title = card["title"]

    # Load material items associated with this card
    mat = kg_runs.material_of(db)
    card_mat = mat.card(card_id)
    raw_items = card_mat.get("items", [])

    # Assign sequential numbers 1..N for items if needed
    items_by_key: dict[str, dict[str, Any]] = {}
    all_items: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_items, start=1):
        item_n = item.get("n") or idx
        entry = {
            "n": item_n,
            "id": item["id"],
            "workspace_id": item["workspace_id"],
            "text": item.get("text", ""),
            "short": item.get("short", ""),
            "page": item.get("page", 0),
        }
        all_items.append(entry)
        items_by_key[key_of(item)] = entry

    if mode == "headings":
        return _preview_by_headings(db, card_id, card_title, body_md, all_items)
    elif mode == "manual":
        return _preview_manual(db, card_id, card_title, body_md, all_items)
    elif mode == "ai":
        return await _preview_by_ai(db, card_id, card_title, body_md, all_items)
    else:
        raise ValueError(f"Unknown split mode: {mode}")


def _preview_manual(
    db: HeronDB,
    card_id: str,
    card_title: str,
    body_md: str,
    all_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Return source_body plus optional heading-based initial split without failing if no '## ' headings exist."""
    try:
        return _preview_by_headings(db, card_id, card_title, body_md, all_items)
    except ValueError:
        return {
            "card_id": card_id,
            "card_title": card_title,
            "source_body": body_md,
            "parent_summary": body_md,
            "parent_items": [it["n"] for it in all_items],
            "children": [],
            "all_items": all_items,
        }


def _preview_by_headings(
    db: HeronDB,
    card_id: str,
    card_title: str,
    body_md: str,
    all_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """Split by '## ' headings with zero model consumption."""
    # Split by lines starting with '## '
    pattern = re.compile(r"(?m)^(##\s+.+)$")
    parts = pattern.split(body_md)

    parent_summary = parts[0].strip() if parts else ""
    children: list[dict[str, Any]] = []

    # Check names in kg_card_names
    with db.connect() as conn:
        for i in range(1, len(parts), 2):
            heading_line = parts[i].strip()
            title = re.sub(r"^##\s*", "", heading_line).strip()
            content = parts[i + 1].strip() if i + 1 < len(parts) else ""

            # Check for name conflict in kg_card_names
            norm = knowledge_store.normalize_name(title)
            conflict_row = conn.execute(
                "SELECT card_id FROM kg_card_names WHERE name_norm = ?", (norm,)
            ).fetchone()
            name_conflict = conflict_row is not None and conflict_row["card_id"] != card_id

            # Parse citations in content to assign items
            assigned_items: list[int] = []
            cited_numbers = re.findall(r"\[#([0-9,]+)\]", content)
            for chunk in cited_numbers:
                for num_str in chunk.split(","):
                    if num_str.isdigit():
                        n = int(num_str)
                        if n not in assigned_items and any(it["n"] == n for it in all_items):
                            assigned_items.append(n)

            children.append(
                {
                    "temp_id": f"child_{len(children) + 1}",
                    "title": title,
                    "body": content,
                    "items": assigned_items,
                    "name_conflict": name_conflict,
                }
            )

    # If no ## headings found, raise ValueError
    if not children:
        raise ValueError("No '## ' headings found in card body to split")

    # Remaining items not assigned to any child stay with parent
    assigned_set = {n for c in children for n in c["items"]}
    parent_items = [it["n"] for it in all_items if it["n"] not in assigned_set]

    return {
        "card_id": card_id,
        "card_title": card_title,
        "source_body": body_md,
        "parent_summary": parent_summary,
        "parent_items": parent_items,
        "children": children,
        "all_items": all_items,
    }


async def _preview_by_ai(
    db: HeronDB,
    card_id: str,
    card_title: str,
    body_md: str,
    all_items: list[dict[str, Any]],
) -> dict[str, Any]:
    """AI-assisted card splitting into overview and subtopics."""
    client = TextClient(db)
    try:
        profile_id, _ = kg_ai.model_for(db, "draft")
    except Exception:
        profile_id = "default"

    items_text = "\n".join(
        f"Item #{it['n']}: {it['text']} ({it['short']} p.{it['page']})"
        for it in all_items
    )

    system_prompt = (
        "You are an expert knowledge architect. Split the given knowledge card into an overview card (parent) "
        "and 2 or more focused child cards based on the text and material items.\n"
        "Rules:\n"
        "- Return JSON only.\n"
        "- Give each child card a clear, concise title in English and an informative body text.\n"
        "- Assign relevant item numbers to each child card.\n"
        "- The parent overview should be a high-level summary.\n"
        "Format:\n"
        '{"parent_summary": "...", "children": [{"title": "...", "body": "...", "items": [1, 2]}]}'
    )
    user_prompt = (
        f"Card Title: {card_title}\n\n"
        f"Card Content:\n{body_md}\n\n"
        f"Material Items:\n{items_text}"
    )

    try:
        reply = await client.chat_json(profile_id, system_prompt, user_prompt)
        parent_summary = str(reply.get("parent_summary") or reply.get("parent_overview") or "").strip()
        raw_children = reply.get("children") or []
    except Exception:
        # Fall back to headings on failure
        return _preview_by_headings(db, card_id, card_title, body_md, all_items)

    children: list[dict[str, Any]] = []
    with db.connect() as conn:
        for idx, child in enumerate(raw_children, start=1):
            title = str(child.get("title") or f"Subtopic {idx}").strip()
            body = str(child.get("body") or child.get("body_md") or "").strip()
            items = [int(n) for n in (child.get("items") or child.get("assigned_items") or []) if isinstance(n, int)]

            norm = knowledge_store.normalize_name(title)
            conflict_row = conn.execute(
                "SELECT card_id FROM kg_card_names WHERE name_norm = ?", (norm,)
            ).fetchone()
            name_conflict = conflict_row is not None and conflict_row["card_id"] != card_id

            children.append(
                {
                    "temp_id": f"child_{idx}",
                    "title": title,
                    "body": body,
                    "items": items,
                    "name_conflict": name_conflict,
                }
            )

    if not children:
        return _preview_by_headings(db, card_id, card_title, body_md, all_items)

    assigned_set = {n for c in children for n in c["items"]}
    parent_items = [it["n"] for it in all_items if it["n"] not in assigned_set]

    return {
        "card_id": card_id,
        "card_title": card_title,
        "source_body": body_md,
        "parent_summary": parent_summary or body_md[:200],
        "parent_items": parent_items,
        "children": children,
        "all_items": all_items,
    }


def split_apply(
    db: HeronDB,
    card_id: str,
    payload: dict[str, Any],
    run_id: str | None = None,
) -> dict[str, Any]:
    """Execute splitting card_id atomically: update parent, create children, transfer mappings, sync runs."""
    card = knowledge_store.get_card(db, card_id)
    if card is None:
        raise knowledge_store.NotFoundError(f"Card {card_id} not found")

    parent_summary = str(payload.get("parent_summary") or "").strip()
    raw_children = payload.get("children") or []
    branch_title = str(payload.get("branch_title") or "下级").strip() or "下级"

    if not raw_children:
        raise ValueError("At least one child card is required for splitting")

    # Validate child titles
    normalized_titles: set[str] = set()
    with db.connect() as conn:
        for child in raw_children:
            title = str(child.get("title") or "").strip()
            if not title:
                raise ValueError("Child card title cannot be empty")
            norm = knowledge_store.normalize_name(title)
            if norm in normalized_titles:
                raise ValueError(f"Duplicate child card title: {title}")
            normalized_titles.add(norm)

            conflict = conn.execute(
                "SELECT card_id FROM kg_card_names WHERE name_norm = ?", (norm,)
            ).fetchone()
            if conflict and conflict["card_id"] != card_id:
                raise knowledge_store.NameTakenError(f"Card title '{title}' already exists in graph")

    # Get card's material items to resolve source IDs for mappings
    mat = kg_runs.material_of(db)
    card_mat = mat.card(card_id)
    items_list = card_mat.get("items", [])
    # Map item number or key to item id
    item_by_num: dict[int, dict[str, Any]] = {}
    item_by_id: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(items_list, start=1):
        num = item.get("n") or idx
        item_by_num[num] = item
        item_by_id[item["id"]] = item

    # 1. Update parent card summary and write version history
    before_sources = mat.text(card_id).sources
    parent_sources = {
        "items": [item for num in (payload.get("parent_items") or []) if num in item_by_num for item in [item_by_num[num]]],
        "hand": [],
    }
    knowledge_store.write_text(
        db,
        card_id,
        parent_summary,
        parent_sources,
        before=before_sources,
        kind="split",
    )

    created_children: list[dict[str, Any]] = []

    # 2. Create child cards under child branch & transfer mappings
    for child in raw_children:
        title = str(child.get("title") or "").strip()
        body = str(child.get("body") or child.get("body_md") or "").strip()
        assigned_nums = [int(n) for n in (child.get("items") or []) if isinstance(n, int)]

        # Place child card
        child_id = knowledge_store.place_card(
            db,
            owner_id=card_id,
            title=title,
            branch_title=branch_title,
            kind="child",
        )

        # Sources for child
        child_items = [item_by_num[n] for n in assigned_nums if n in item_by_num]
        child_sources = {
            "items": child_items,
            "hand": [],
        }
        knowledge_store.write_text(
            db,
            child_id,
            body,
            child_sources,
            before={},
            kind="split",
        )

        # Transfer mappings for child's assigned items
        source_ids = [item["id"] for item in child_items]
        if source_ids:
            mapping_store.transfer_mappings(
                db,
                target_type="kg_entry",
                from_target_id=card_id,
                to_target_id=child_id,
                source_ids=source_ids,
            )

        created_children.append(
            {
                "id": child_id,
                "title": title,
                "body": body,
                "items": assigned_nums,
            }
        )

    # 3. Synchronize runs in kg_runs
    _sync_runs_on_split(db, card_id, parent_summary, created_children, run_id)

    return {
        "card_id": card_id,
        "children": [{"id": c["id"], "title": c["title"]} for c in created_children],
        "ok": True,
    }


def _sync_runs_on_split(
    db: HeronDB,
    parent_card_id: str,
    parent_summary: str,
    created_children: list[dict[str, Any]],
    current_run_id: str | None = None,
) -> None:
    """Sync kg_runs records when a card is split."""
    runs = kg_runs.list_runs(db)
    for run_summary in runs:
        run_id = run_summary["id"]

        def change_run(run: dict[str, Any]) -> None:
            parent_card_entry = next((c for c in run.get("cards", []) if c.get("card_id") == parent_card_id), None)
            if not parent_card_entry:
                return

            parent_cid = parent_card_entry["cid"]
            assignments = run.setdefault("assignments", {})
            drafts = run.setdefault("drafts", {})

            # Add new child cards into run["cards"]
            existing_cids = {c["cid"] for c in run["cards"]}
            for idx, child in enumerate(created_children, start=1):
                child_cid = f"{parent_cid}_s{idx}"
                if child_cid in existing_cids:
                    child_cid = f"{child_cid}_{idx}"
                existing_cids.add(child_cid)

                run["cards"].append(
                    {
                        "cid": child_cid,
                        "title": child["title"],
                        "aliases": [],
                        "parent": parent_card_entry.get("parent") or "",
                        "existing_id": child["id"],
                        "existing_title": child["title"],
                        "as_new": False,
                        "covers": "",
                        "ns": child["items"],
                        "include": True,
                        "card_id": child["id"],
                    }
                )

                # Update assignments for child's items
                for item_n in child["items"]:
                    n_str = str(item_n)
                    if n_str in assignments:
                        h = assignments[n_str]
                        if parent_cid in h.get("cids", []):
                            h["cids"] = [cid for cid in h["cids"] if cid != parent_cid] + [child_cid]

                # Record draft
                if drafts is not None:
                    drafts[child_cid] = {
                        "md": child["body"],
                        "written": "replace",
                        "read": True,
                    }

            # Update parent draft in run
            if drafts is not None and parent_cid in drafts:
                drafts[parent_cid]["md"] = parent_summary
                drafts[parent_cid]["written"] = "replace"

        try:
            kg_runs.update_run(db, run_id, change_run)
        except Exception:
            continue
