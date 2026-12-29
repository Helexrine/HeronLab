"""Card splitting logic: preview (headings / AI) and atomic apply with mapping transfer."""
from __future__ import annotations

import json
import logging
import re
import sqlite3
from dataclasses import dataclass
from typing import Any, Callable, Iterable

from backend.core import mapping_review, mapping_store
from backend.core.db import HeronDB
from backend.core.text_models import TextClient

from . import ai as kg_ai
from . import citations
from . import runs as kg_runs
from . import store as knowledge_store
from . import updates
from . import workspaces as kg_workspaces
from .material import CardText, key_of, source_entry

logger = logging.getLogger(__name__)


class BlockBoundaryBrokenError(ValueError):
    """Raised when re-splitting joined moved blocks does not match expected boundaries."""

    def __init__(self, message: str, blocks: list[str] | None = None) -> None:
        super().__init__(message)
        self.blocks = list(blocks or [])


@dataclass(frozen=True)
class BlockPiece:
    markdown: str
    indent: str
    orig_gap_after: str
    origin: str
    orig_index: int
    locked: bool
    label: str


@dataclass(frozen=True)
class JoinedBlocks:
    markdown: str
    blocks: list[str]
    hand_blocks: list[str]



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
            name_conflict = conflict_row is not None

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
            name_conflict = conflict_row is not None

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


def _parent_hand_sets(before_text: CardText) -> tuple[set[str], set[str]]:
    """Collect exact and stripped handwritten block forms, including text after single-newline '## ' headings."""
    exact = set(before_text.hand)
    stripped = {h.strip() for h in before_text.hand if h.strip()}
    for h in before_text.hand:
        s = h.strip()
        if re.match(r"^##\s+[^\n]+\n", s):
            tail = re.sub(r"^##\s+[^\n]+\n+", "", s).strip()
            if tail:
                stripped.add(tail)
    return exact, stripped


def _kept_hand_blocks(rendered_md: str, exact: set[str], stripped: set[str]) -> list[str]:
    """Return plain blocks of ``rendered_md`` that matched handwritten blocks on the parent card."""
    kept: list[str] = []
    for block in citations.split_blocks(rendered_md)[0]:
        plain_block = citations.plain(block)
        if plain_block.strip() and (plain_block in exact or plain_block.strip() in stripped):
            kept.append(plain_block)
    return list(dict.fromkeys(kept))


def _legacy_cited_keys(markdown: str, before_known: dict[str, dict[str, Any]]) -> set[str]:
    """Resolve legacy page-only ``#src/<book>/<page>`` links using ``before_known``."""
    legacy_pages = {(x.book, int(x.page)) for x in citations.links(markdown) if not x.items}
    if not legacy_pages:
        return set()
    matched: set[str] = set()
    for k, entry in before_known.items():
        if not entry.get("cited") or "/" not in k:
            continue
        book = k.split("/", 1)[0]
        if (book, int(entry.get("page") or 0)) in legacy_pages:
            matched.add(k)
    return matched


def block_leading_indent(blocks: list[updates.Block], index: int) -> str:
    """Leading horizontal whitespace belonging to ``blocks[index]`` from the preceding gap."""
    if index <= 0 or index - 1 >= len(blocks):
        return ""
    prev_gap = blocks[index - 1].gap
    nl = prev_gap.rfind("\n")
    return prev_gap[nl + 1 :] if nl >= 0 else ""


def make_block_pieces(
    blocks: list[updates.Block],
    indices: Iterable[int],
    *,
    origin: str,
    label_prefix: str = "B",
) -> list[BlockPiece]:
    """Build ordered ``BlockPiece`` list from 1-indexed block numbers without stripping markdown."""
    pieces: list[BlockPiece] = []
    for n in indices:
        idx = n - 1
        blk = blocks[idx]
        pieces.append(
            BlockPiece(
                markdown=blk.markdown,
                indent=block_leading_indent(blocks, idx),
                orig_gap_after=blk.gap,
                origin=origin,
                orig_index=idx,
                locked=bool(blk.locked),
                label=f"{label_prefix}{n}",
            )
        )
    return pieces


def join_moved_blocks(pieces: list[BlockPiece]) -> JoinedBlocks:
    """Join block pieces preserving indents and original adjacent gaps, then verify by re-splitting."""
    if not pieces:
        return JoinedBlocks("", [], [])

    parts: list[str] = [pieces[0].indent + pieces[0].markdown]
    for k in range(1, len(pieces)):
        prev = pieces[k - 1]
        curr = pieces[k]
        if prev.origin == curr.origin and curr.orig_index == prev.orig_index + 1:
            parts.append(prev.orig_gap_after + curr.markdown)
        else:
            if parts[-1] and parts[-1][-1] in ("\r", "\n"):
                parts[-1] = parts[-1].rstrip("\r\n")
            parts.append("\n\n" + curr.indent + curr.markdown)

    joined = "".join(parts)
    resplit_blocks, resplit_gaps = citations.split_blocks(joined)

    def _suspect_labels(first_bad_idx: int | None = None) -> list[str]:
        suspects: list[str] = []
        for p in pieces:
            if p.markdown.count("```") % 2 != 0 or p.markdown.count("$$") % 2 != 0:
                if p.label not in suspects:
                    suspects.append(p.label)
        if first_bad_idx is not None and 0 <= first_bad_idx < len(pieces):
            lbl = pieces[first_bad_idx].label
            if lbl not in suspects:
                suspects.append(lbl)
        if not suspects:
            suspects.append(pieces[0].label)
        return suspects

    if len(resplit_blocks) != len(pieces):
        bad = _suspect_labels()
        raise BlockBoundaryBrokenError(
            f"段落搬运或拆分后边界发生变化（预期 {len(pieces)} 段，重新切分为 {len(resplit_blocks)} 段，涉及 {', '.join(bad)}）。"
            "请把未闭合的代码块或公式连同后续段落一起搬运，或先修好原文后再试。",
            blocks=bad,
        )

    for k, piece in enumerate(pieces):
        if k == 0:
            actual_indent = ""
        else:
            prev_gap = resplit_gaps[k - 1]
            nl = prev_gap.rfind("\n")
            actual_indent = prev_gap[nl + 1 :] if nl >= 0 else ""
        actual_full = actual_indent + resplit_blocks[k]
        expected_full = piece.indent + piece.markdown
        ok = actual_full == expected_full
        if not ok and k < len(pieces) - 1 and expected_full and expected_full[-1] in ("\r", "\n"):
            ok = actual_full == expected_full.rstrip("\r\n")
        if not ok and k > 0 and piece.orig_index == 0 and piece.markdown and piece.markdown[0] in ("\r", "\n"):
            ok = actual_full == expected_full.lstrip("\r\n")
        if not ok:
            bad = _suspect_labels(k)
            raise BlockBoundaryBrokenError(
                f"段落搬运或拆分后第 {k + 1} 段（{piece.label}）内容或缩进发生变化（涉及 {', '.join(bad)}）。"
                "请把未闭合的代码块或公式连同后续段落一起搬运，或先修好原文后再试。",
                blocks=bad,
            )

    hand_blocks = list(
        dict.fromkeys(
            citations.plain(resplit_blocks[k])
            for k, p in enumerate(pieces)
            if p.locked and resplit_blocks[k].strip()
        )
    )
    return JoinedBlocks(joined, resplit_blocks, hand_blocks)


def resolve_block_numbers(
    before_blocks: list[updates.Block],
    raw_blocks: Any,
    *,
    label: str,
) -> tuple[list[int], str, list[str], set[str]]:
    """Validate 1-indexed block numbers, join pieces losslessly, and return ``(nums, md, hand, cited_keys)``."""
    if not isinstance(raw_blocks, list) or not raw_blocks:
        raise ValueError(f"{label} must be a non-empty list of 1-indexed block numbers")
    nums: list[int] = []
    seen: set[int] = set()
    total = len(before_blocks)
    for raw in raw_blocks:
        if isinstance(raw, bool) or not isinstance(raw, int):
            raise ValueError(f"{label} contains non-integer block number: {raw!r}")
        if raw < 1 or raw > total:
            raise ValueError(f"{label} block B{raw} is out of range (1..{total})")
        if raw in seen:
            raise ValueError(f"{label} contains duplicate block B{raw}")
        if not before_blocks[raw - 1].markdown.strip():
            raise ValueError(f"{label} references empty block B{raw}")
        seen.add(raw)
        nums.append(raw)
    pieces = make_block_pieces(before_blocks, nums, origin="source", label_prefix="B")
    joined = join_moved_blocks(pieces)
    return nums, joined.markdown, joined.hand_blocks, citations.cited_keys(joined.markdown)


def _build_split_sources(
    rendered_md: str,
    assigned_items: list[dict[str, Any]],
    item_by_key: dict[str, dict[str, Any]],
    before_known: dict[str, dict[str, Any]],
    hand_blocks: list[str],
) -> dict[str, Any]:
    """Build valid ``sources`` dict using ``material.source_entry`` and ``key_of``."""
    cited = citations.cited_keys(rendered_md)
    legacy_cited = _legacy_cited_keys(rendered_md, before_known)
    all_cited = cited | legacy_cited
    entries: dict[str, dict[str, Any]] = {}

    def record_key(k: str, item: dict[str, Any] | None) -> None:
        if item is not None and item.get("state") != "gone" and "source" in item and "key" in item:
            entries[k] = source_entry(item, k in all_cited)
        elif k in before_known:
            entries[k] = {**before_known[k], "cited": k in all_cited}
        elif item is not None:
            entries[k] = {
                "key": k,
                "book": item.get("book", ""),
                "item_kind": item.get("kind", "other"),
                "page": item.get("page", 0),
                "text": item.get("text", ""),
                "cited": k in all_cited,
            }

    for item in assigned_items:
        record_key(key_of(item), item)
    for k in sorted(all_cited):
        if k not in entries:
            record_key(k, item_by_key.get(k))

    return {"items": list(entries.values()), "hand": list(dict.fromkeys(hand_blocks))}


def _parse_item_nums(raw: Any) -> list[int]:
    return [n for n in (raw or []) if isinstance(n, int) and not isinstance(n, bool)]


def _resolve_split_assigned_items(
    raw_keys: Any,
    raw_nums: Any,
    item_by_key: dict[str, dict[str, Any]],
    item_by_num: dict[int, dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[int]]:
    if isinstance(raw_keys, list):
        assigned = [item_by_key[str(k)] for k in raw_keys if str(k) in item_by_key]
        nums = [int(it["n"]) for it in assigned if isinstance(it.get("n"), int)]
        return assigned, nums
    nums = _parse_item_nums(raw_nums)
    assigned = [item_by_num[n] for n in nums if n in item_by_num]
    return assigned, nums


def _summary_pieces(
    rendered_summary: str,
    hand_exact: set[str],
    hand_stripped: set[str],
) -> list[BlockPiece]:
    if not rendered_summary:
        return []
    blocks_raw, gaps_raw = citations.split_blocks(rendered_summary)
    summary_blocks = [
        updates.Block(
            blk,
            gap,
            bool(
                citations.plain(blk).strip()
                and (citations.plain(blk) in hand_exact or citations.plain(blk).strip() in hand_stripped)
            ),
        )
        for blk, gap in zip(blocks_raw, [*gaps_raw, ""])
    ]
    indices = [i for i, b in enumerate(summary_blocks, start=1) if b.markdown.strip()]
    return make_block_pieces(summary_blocks, indices, origin="summary", label_prefix="S")


def split_apply(
    db: HeronDB,
    card_id: str,
    payload: dict[str, Any],
    run_id: str | None = None,
    *,
    verify_basis: Callable[[sqlite3.Connection], None] | None = None,
) -> dict[str, Any]:
    """Execute splitting card_id atomically: update parent, create children, distribute mappings, sync runs."""
    parent_summary = str(payload.get("parent_summary") or "").strip()
    parent_blocks_raw = payload.get("parent_blocks")
    raw_children = payload.get("children") or []
    branch_title = str(payload.get("branch_title") or "下级").strip() or "下级"
    parent_item_nums = _parse_item_nums(payload.get("parent_items"))
    parent_item_keys = payload.get("parent_item_keys")

    if not raw_children:
        raise ValueError("At least one child card is required for splitting")

    # 1. Validate inputs and check title uniqueness (read-only, before any write or materialization)
    parsed_children: list[dict[str, Any]] = []
    normalized_titles: set[str] = set()
    for child in raw_children:
        title = str(child.get("title") or "").strip()
        norm = knowledge_store.normalize_name(title)
        if not norm:
            raise ValueError("Child card title cannot be empty")
        if norm in normalized_titles:
            raise ValueError(f"Duplicate child card title: {title}")
        normalized_titles.add(norm)
        raw_body = str(child.get("body") or child.get("body_md") or "").strip()
        has_blocks = child.get("blocks") is not None
        if has_blocks and raw_body:
            raise ValueError(f"Child card '{title}' cannot specify both 'blocks' and 'body'")
        parsed_children.append(
            {
                "title": title,
                "norm": norm,
                "raw_body": raw_body,
                "blocks": child.get("blocks") if has_blocks else None,
                "items": _parse_item_nums(child.get("items")),
                "item_keys": child.get("item_keys"),
            }
        )

    card = knowledge_store.get_card(db, card_id)
    if card is None:
        raise knowledge_store.NotFoundError(f"Card {card_id} not found")

    with db.connect() as conn:
        for child in parsed_children:
            conflict = conn.execute(
                "SELECT card_id FROM kg_card_names WHERE name_norm = ?", (child["norm"],)
            ).fetchone()
            if conflict is not None:
                raise knowledge_store.NameTakenError(
                    f"Card title '{child['title']}' already exists in graph"
                )

    # 2. Prepare material items, rendered citations, lossless block joins, hand locks, and sources (read-only)
    mat = kg_runs.material_of(db)
    before_text = mat.text(card_id)
    before_sources = before_text.sources
    before_blocks = updates.split(before_text) if before_text.body.strip() else []
    card_mat = mat.card(card_id)
    items_list = card_mat.get("items", [])

    item_by_num: dict[int, dict[str, Any]] = {}
    item_by_key: dict[str, dict[str, Any]] = {}
    for idx, item in enumerate(items_list, start=1):
        num = item.get("n") or idx
        item_entry = {**item, "n": num} if "n" not in item else item
        item_by_num[num] = item_entry
        item_by_key[key_of(item_entry)] = item_entry

    confirmed_keys = {k for k, it in item_by_key.items() if it.get("state") != "gone"}
    hand_exact, hand_stripped = _parent_hand_sets(before_text)

    if parent_blocks_raw is not None and (not isinstance(parent_blocks_raw, list) or len(parent_blocks_raw) > 0):
        p_nums, p_blocks_md, p_blocks_hand, _ = resolve_block_numbers(
            before_blocks, parent_blocks_raw, label="parent_blocks"
        )
        if parent_summary:
            rendered_summary = citations.render(parent_summary, item_by_num)
            combined_pieces = [
                *_summary_pieces(rendered_summary, hand_exact, hand_stripped),
                *make_block_pieces(before_blocks, p_nums, origin="parent", label_prefix="B"),
            ]
            joined_parent = join_moved_blocks(combined_pieces)
            rendered_parent = joined_parent.markdown
            parent_hand = joined_parent.hand_blocks
        else:
            rendered_parent = p_blocks_md
            parent_hand = p_blocks_hand
    else:
        rendered_parent = citations.render(parent_summary, item_by_num)
        parent_hand = _kept_hand_blocks(rendered_parent, hand_exact, hand_stripped)

    parent_assigned_items, _ = _resolve_split_assigned_items(
        parent_item_keys, parent_item_nums, item_by_key, item_by_num
    )
    parent_cited_confirmed = (
        citations.cited_keys(rendered_parent) | _legacy_cited_keys(rendered_parent, before_text.known)
    ) & confirmed_keys
    parent_keep_keys = list(
        dict.fromkeys([*(key_of(it) for it in parent_assigned_items if key_of(it) in confirmed_keys), *sorted(parent_cited_confirmed)])
    )
    parent_sources = _build_split_sources(
        rendered_parent,
        parent_assigned_items,
        item_by_key,
        before_text.known,
        parent_hand,
    )

    prepared_children: list[dict[str, Any]] = []
    for child in parsed_children:
        if child["blocks"] is not None:
            _c_nums, rendered_body, child_hand, child_cited = resolve_block_numbers(
                before_blocks, child["blocks"], label=f"child '{child['title']}'"
            )
        else:
            rendered_body = citations.render(child["raw_body"], item_by_num)
            child_hand = _kept_hand_blocks(rendered_body, hand_exact, hand_stripped)
            child_cited = citations.cited_keys(rendered_body)
        assigned_items, resolved_nums = _resolve_split_assigned_items(
            child["item_keys"], child["items"], item_by_key, item_by_num
        )
        child_cited_confirmed = (
            child_cited | _legacy_cited_keys(rendered_body, before_text.known)
        ) & confirmed_keys
        child_keys = list(
            dict.fromkeys([*(key_of(it) for it in assigned_items if key_of(it) in confirmed_keys), *sorted(child_cited_confirmed)])
        )
        child_sources = _build_split_sources(
            rendered_body,
            assigned_items,
            item_by_key,
            before_text.known,
            child_hand,
        )
        prepared_children.append(
            {
                **child,
                "items": resolved_nums,
                "item_keys": child_keys,
                "rendered_body": rendered_body,
                "assigned_items": assigned_items,
                "sources": child_sources,
            }
        )

    # 3. Materialize default workspace BEFORE starting the outer write transaction
    kg_workspaces.ensure_default_workspace_materialized(db)

    created_children: list[dict[str, Any]] = []

    # 4. Execute all graph & mapping writes in a single BEGIN IMMEDIATE transaction
    with db.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if verify_basis is not None:
            verify_basis(conn)
        knowledge_store._get_row(conn, "kg_cards", card_id)
        for child in prepared_children:
            conflict = conn.execute(
                "SELECT card_id FROM kg_card_names WHERE name_norm = ?", (child["norm"],)
            ).fetchone()
            if conflict is not None:
                raise knowledge_store.NameTakenError(
                    f"Card title '{child['title']}' already exists in graph"
                )

        owner_ws_row = conn.execute(
            "SELECT workspace_id FROM kg_workspace_cards WHERE card_id = ?", (card_id,)
        ).fetchone()
        owner_ws_id = str(owner_ws_row["workspace_id"]) if owner_ws_row else None

        knowledge_store.write_text_conn(
            conn,
            card_id,
            rendered_parent,
            parent_sources,
            before=before_sources,
            kind="split",
        )

        for child in prepared_children:
            child_id = knowledge_store.create_card_conn(
                conn,
                child["title"],
                workspace_id=owner_ws_id,
            )
            knowledge_store.place_card_conn(
                conn,
                owner_id=card_id,
                card_id=child_id,
                branch_title=branch_title,
                kind="child",
            )
            knowledge_store.write_text_conn(
                conn,
                child_id,
                child["rendered_body"],
                child["sources"],
                before={},
                kind="split",
            )
            created_children.append(
                {
                    "id": child_id,
                    "title": child["title"],
                    "body": child["rendered_body"],
                    "items": child["items"],
                    "item_keys": child["item_keys"],
                }
            )

        dist_stats = mapping_store.distribute_mappings_conn(
            conn,
            target_type="kg_entry",
            from_target_id=card_id,
            keep_keys_on_source=parent_keep_keys,
            assignments={c["id"]: c["item_keys"] for c in created_children if c["item_keys"]},
        )

    # 5. Post-commit inspect real counts/locks and sync kg_runs; failures warn without rolling back
    after_mat = kg_runs.material_of(db)
    parent_rows = mapping_store.list_by_target(db, target_type="kg_entry", target_id=card_id, statuses=["confirmed"])
    parent_final_keys = [f"{r['source_workspace_id']}/{r['source_id']}" for r in parent_rows]
    parent_after_text = after_mat.text(card_id)
    parent_after_blocks = updates.split(parent_after_text) if parent_after_text.body.strip() else []

    sync_warnings = _sync_runs_on_split(
        db,
        card_id,
        rendered_parent,
        created_children,
        run_id,
        parent_final_keys=set(parent_final_keys),
    )

    children_out: list[dict[str, Any]] = []
    for c in created_children:
        c_rows = mapping_store.list_by_target(db, target_type="kg_entry", target_id=c["id"], statuses=["confirmed"])
        c_final_keys = [f"{r['source_workspace_id']}/{r['source_id']}" for r in c_rows]
        c_text = after_mat.text(c["id"])
        c_blocks = updates.split(c_text) if c_text.body.strip() else []
        children_out.append(
            {
                "id": c["id"],
                "title": c["title"],
                "block_count": sum(1 for b in c_blocks if b.markdown.strip()),
                "locked_blocks": [n for n, b in enumerate(c_blocks, start=1) if b.locked and b.markdown.strip()],
                "material_count": len(c_final_keys),
                "item_keys": c_final_keys,
            }
        )

    result: dict[str, Any] = {
        "card_id": card_id,
        "parent": {
            "id": card_id,
            "block_count": sum(1 for b in parent_after_blocks if b.markdown.strip()),
            "locked_blocks": [n for n, b in enumerate(parent_after_blocks, start=1) if b.locked and b.markdown.strip()],
            "material_count": len(parent_final_keys),
            "item_keys": parent_final_keys,
        },
        "children": children_out,
        "mapping_stats": dist_stats,
        "ok": True,
    }
    if sync_warnings:
        result["warnings"] = sync_warnings
    return result


def _sync_runs_on_split(
    db: HeronDB,
    parent_card_id: str,
    parent_summary: str,
    created_children: list[dict[str, Any]],
    current_run_id: str | None = None,
    *,
    parent_final_keys: set[str] | None = None,
) -> list[str]:
    """Sync kg_runs records after split commits using exact item-key -> run_n mapping."""
    warnings: list[str] = []
    try:
        runs = kg_runs.list_runs(db)
    except Exception as exc:
        logger.warning("Failed to list kg_runs while syncing split for %s: %s", parent_card_id, exc)
        return [f"映射记录同步失败：{exc}"]

    for run_summary in runs:
        run_id = run_summary["id"]

        def change_run(run: dict[str, Any]) -> None:
            parent_card_entry = next((c for c in run.get("cards", []) if c.get("card_id") == parent_card_id), None)
            if not parent_card_entry:
                return

            parent_cid = parent_card_entry["cid"]
            assignments = run.setdefault("assignments", {})
            drafts = run.setdefault("drafts", {})

            key_to_run_n = {
                mapping_review.item_key(ref): ref["n"]
                for ref in [*run.get("items", []), *run.get("others", [])]
            }
            parent_kept_run_ns: set[int] = set()
            if parent_final_keys is not None:
                parent_kept_run_ns = {key_to_run_n[k] for k in parent_final_keys if k in key_to_run_n}

            child_cids_by_run_n: dict[int, list[str]] = {}
            existing_cids = {c["cid"] for c in run["cards"]}
            for idx, child in enumerate(created_children, start=1):
                child_cid = f"{parent_cid}_s{idx}"
                if child_cid in existing_cids:
                    child_cid = f"{child_cid}_{idx}"
                existing_cids.add(child_cid)

                child_keys = list(child.get("item_keys") or [])
                child_run_ns = list(dict.fromkeys(key_to_run_n[k] for k in child_keys if k in key_to_run_n))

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
                        "ns": child_run_ns,
                        "include": True,
                        "card_id": child["id"],
                    }
                )

                for run_n in child_run_ns:
                    child_cids_by_run_n.setdefault(run_n, []).append(child_cid)

                if drafts is not None:
                    drafts[child_cid] = {
                        "md": child["body"],
                        "written": "replace",
                        "read": True,
                    }

            moved_exclusive_ns: set[int] = set()
            for run_n, target_cids in child_cids_by_run_n.items():
                keep_parent = run_n in parent_kept_run_ns
                if not keep_parent:
                    moved_exclusive_ns.add(run_n)
                n_str = str(run_n)
                if n_str in assignments:
                    h = assignments[n_str]
                    cur_cids = list(h.get("cids") or [])
                    if parent_cid in cur_cids:
                        base_cids = cur_cids if keep_parent else [cid for cid in cur_cids if cid != parent_cid]
                        h["cids"] = list(dict.fromkeys([*base_cids, *target_cids]))

            if isinstance(parent_card_entry.get("ns"), list) and moved_exclusive_ns:
                parent_card_entry["ns"] = [n for n in parent_card_entry["ns"] if n not in moved_exclusive_ns]

            if drafts is not None and parent_cid in drafts:
                drafts[parent_cid]["md"] = parent_summary
                drafts[parent_cid]["written"] = "replace"

        try:
            kg_runs.update_run(db, run_id, change_run)
        except Exception as exc:
            logger.warning("Failed to sync kg_run %s after splitting %s: %s", run_id, parent_card_id, exc)
            warnings.append(f"映射记录 {run_id} 同步失败：{exc}")

    return warnings

