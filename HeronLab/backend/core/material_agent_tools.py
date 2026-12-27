"""Shared 3-step progressive read-only material retrieval tools for mapping targets.

Strictly routes through ``backend.core.materials`` with zero business-module imports.
"""
from __future__ import annotations

import copy
import json
import re
from typing import Any

from . import materials
from .module_registry import AgentToolContext, AgentToolSpec

SNIPPET_MAX_CHARS = 160
DEFAULT_SEARCH_LIMIT = 12
MAX_SEARCH_LIMIT = 50
DEFAULT_READ_MAX_CHARS = 4000
MIN_READ_MAX_CHARS = 500
MAX_READ_MAX_CHARS = 10000

MATERIAL_TOOL_SPECS: tuple[AgentToolSpec, ...] = (
    AgentToolSpec(
        name="materials_list_sources",
        group="shared_material",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="浏览材料来源与目录",
        label_en="Browse Material Sources",
        description_zh="列出可用材料来源与书目；指定 module、kind 和 container_id 时返回该书的目录树。",
        description_en="List available material sources and containers; pass module, kind, and container_id for its unit tree.",
    ),
    AgentToolSpec(
        name="materials_search_items",
        group="shared_material",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="检索指定书目材料摘要",
        label_en="Search Material Items",
        description_zh="在指定书目（必须传 module、kind、container_id）的就绪单元内按关键词检索，仅返回紧凑摘要。",
        description_en="Search ready units inside a specific container (module, kind, container_id required) and return compact snippets.",
    ),
    AgentToolSpec(
        name="materials_read_item",
        group="shared_material",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="读取单条材料详情",
        label_en="Read Material Item Detail",
        description_zh="按 container_id、item_id、source_type、match_level 读取单条材料分段正文，支持 max_chars 截断。",
        description_en="Read sectioned markdown detail for one material item with max_chars truncation.",
    ),
)

MATERIAL_TOOL_NAMES: frozenset[str] = frozenset(spec.name for spec in MATERIAL_TOOL_SPECS)

_OPENAI_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "materials_list_sources",
            "description": (
                "Step 1 of material lookup. Without container_id, lists available material sources "
                "and containers. With module, kind, and container_id all provided, returns that "
                "container's unit tree (unit_key, label, page, state, item_count)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "module": {"type": "string", "description": "Optional source module id."},
                    "kind": {"type": "string", "description": "Optional material kind inside module."},
                    "container_id": {
                        "type": "string",
                        "description": "Optional container/book id. Must be passed together with module and kind.",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "materials_search_items",
            "description": (
                "Step 2 of material lookup. Search ready units within one specific container/book. "
                "module, kind, and container_id are REQUIRED. Returns compact snippets (<=160 chars) "
                "and total_matched."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query text."},
                    "module": {"type": "string", "description": "Source module id (required)."},
                    "kind": {"type": "string", "description": "Material kind (required)."},
                    "container_id": {"type": "string", "description": "Container/book id (required)."},
                    "unit_key": {"type": "string", "description": "Optional unit key to restrict search scope."},
                    "limit": {
                        "type": "integer",
                        "description": f"Maximum items to return (1..{MAX_SEARCH_LIMIT}, default {DEFAULT_SEARCH_LIMIT}).",
                    },
                },
                "required": ["query", "module", "kind", "container_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "materials_read_item",
            "description": (
                "Step 3 of material lookup. Read the full sectioned content of one material item "
                "returned by materials_search_items, truncated to max_chars."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "container_id": {"type": "string", "description": "Container/book id."},
                    "item_id": {"type": "string", "description": "Material item id."},
                    "source_type": {"type": "string", "description": "mapping source_type from search result."},
                    "match_level": {"type": "string", "description": "match_level from search result."},
                    "max_chars": {
                        "type": "integer",
                        "description": (
                            f"Max total markdown characters ({MIN_READ_MAX_CHARS}..{MAX_READ_MAX_CHARS}, "
                            f"default {DEFAULT_READ_MAX_CHARS})."
                        ),
                    },
                },
                "required": ["container_id", "item_id", "source_type", "match_level"],
            },
        },
    },
]


def get_material_tool_specs() -> list[AgentToolSpec]:
    return list(MATERIAL_TOOL_SPECS)


def get_material_openai_tools() -> list[dict[str, Any]]:
    return copy.deepcopy(_OPENAI_TOOL_SCHEMAS)


def _dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _serialize_unit(unit: materials.Unit) -> dict[str, Any]:
    out: dict[str, Any] = {
        "unit_key": unit.key,
        "label": unit.label,
        "page": unit.page,
        "state": unit.state,
        "item_count": unit.item_count,
    }
    if unit.children:
        out["children"] = [_serialize_unit(child) for child in unit.children]
    return out


def _find_unit(units: list[materials.Unit], target_key: str) -> materials.Unit | None:
    for unit in units:
        if unit.key == target_key:
            return unit
        found = _find_unit(unit.children, target_key)
        if found is not None:
            return found
    return None


def _clamp_int(raw: Any, default: int, minimum: int, maximum: int) -> int:
    try:
        value = int(raw) if raw is not None and str(raw).strip() != "" else default
    except (TypeError, ValueError):
        value = default
    return max(minimum, min(value, maximum))


def _make_snippet(text: str, query_lower: str, tokens: list[str]) -> str:
    collapsed = re.sub(r"\s+", " ", text or "").strip()
    if len(collapsed) <= SNIPPET_MAX_CHARS:
        return collapsed
    hay = collapsed.lower()
    pos = hay.find(query_lower)
    if pos < 0:
        for tok in tokens:
            idx = hay.find(tok)
            if idx >= 0:
                pos = idx
                break
    if pos < 0:
        return collapsed[: SNIPPET_MAX_CHARS - 3].rstrip() + "..."
    start = max(0, pos - 40)
    end = min(len(collapsed), start + SNIPPET_MAX_CHARS)
    if end == len(collapsed):
        start = max(0, end - SNIPPET_MAX_CHARS)
    snippet = collapsed[start:end].strip()
    if start > 0:
        snippet = "..." + snippet.lstrip()
    if end < len(collapsed):
        snippet = snippet.rstrip() + "..."
    if len(snippet) > SNIPPET_MAX_CHARS:
        if snippet.endswith("..."):
            snippet = snippet[: SNIPPET_MAX_CHARS - 3].rstrip() + "..."
        else:
            snippet = snippet[:SNIPPET_MAX_CHARS]
    return snippet


def _handle_list_sources(ctx: AgentToolContext, args: dict[str, Any]) -> str:
    module = str(args.get("module") or "").strip()
    kind = str(args.get("kind") or "").strip()
    container_id = str(args.get("container_id") or "").strip()

    if container_id:
        if not module or not kind:
            return _dump(
                {
                    "ok": False,
                    "error": "SOURCE_REQUIRED",
                    "message": "Provide module, kind, and container_id together to inspect a container's unit tree.",
                }
            )
        source = materials.get_source(module, kind)
        if source is None:
            return _dump(
                {
                    "ok": False,
                    "error": "SOURCE_NOT_FOUND",
                    "message": f"Material source '{module}:{kind}' is not available.",
                }
            )
        containers = source.list_containers(ctx.db)
        container = next((c for c in containers if c.id == container_id), None)
        if container is None:
            return _dump(
                {
                    "ok": False,
                    "error": "CONTAINER_NOT_FOUND",
                    "message": f"Container '{container_id}' not found in '{module}:{kind}'.",
                }
            )
        units = source.list_units(ctx.db, container_id)
        return _dump(
            {
                "ok": True,
                "module": module,
                "kind": kind,
                "source_type": source.mapping_source_type,
                "match_level": source.match_level,
                "container_id": container.id,
                "container_title": container.title,
                "units": [_serialize_unit(u) for u in units],
            }
        )

    sources_out: list[dict[str, Any]] = []
    for src_module, source in materials.list_sources():
        if module and src_module != module:
            continue
        if kind and source.kind != kind:
            continue
        containers = source.list_containers(ctx.db)
        sources_out.append(
            {
                "module": src_module,
                "kind": source.kind,
                "label_zh": source.label[0],
                "label_en": source.label[1],
                "source_type": source.mapping_source_type,
                "match_level": source.match_level,
                "containers": [
                    {
                        "container_id": c.id,
                        "title": c.title,
                        "folder_id": c.folder_id,
                    }
                    for c in containers
                ],
            }
        )
    return _dump({"ok": True, "sources": sources_out})


def _handle_search_items(ctx: AgentToolContext, args: dict[str, Any]) -> str:
    module = str(args.get("module") or "").strip()
    kind = str(args.get("kind") or "").strip()
    container_id = str(args.get("container_id") or "").strip()
    if not module or not kind or not container_id:
        return _dump(
            {
                "ok": False,
                "error": "CONTAINER_REQUIRED",
                "message": (
                    "materials_search_items requires module, kind, and container_id. "
                    "Call materials_list_sources first to choose a specific book/container."
                ),
            }
        )

    query = str(args.get("query") or "").strip()
    if not query:
        return _dump(
            {
                "ok": False,
                "error": "VALIDATION_ERROR",
                "message": "query must be a non-empty string.",
            }
        )

    limit = _clamp_int(args.get("limit"), DEFAULT_SEARCH_LIMIT, 1, MAX_SEARCH_LIMIT)
    unit_key = str(args.get("unit_key") or "").strip()

    source = materials.get_source(module, kind)
    if source is None:
        return _dump(
            {
                "ok": False,
                "error": "SOURCE_NOT_FOUND",
                "message": f"Material source '{module}:{kind}' is not available.",
            }
        )
    containers = source.list_containers(ctx.db)
    if not any(c.id == container_id for c in containers):
        return _dump(
            {
                "ok": False,
                "error": "CONTAINER_NOT_FOUND",
                "message": f"Container '{container_id}' not found in '{module}:{kind}'.",
            }
        )

    units = source.list_units(ctx.db, container_id)
    if unit_key:
        root = _find_unit(units, unit_key)
        if root is None:
            return _dump(
                {
                    "ok": False,
                    "error": "UNIT_NOT_FOUND",
                    "message": f"Unit '{unit_key}' not found in container '{container_id}'.",
                }
            )
        scope_units = materials.walk([root])
    else:
        scope_units = materials.walk(units)

    ready_keys = [u.key for u in scope_units if u.key and u.state == "ready"]
    cache = ctx.turn_state.setdefault("_material_items_cache", {})
    cache_key = (module, kind, container_id, tuple(ready_keys))
    if cache_key in cache:
        items = cache[cache_key]
    else:
        items = source.load_items(ctx.db, container_id, ready_keys) if ready_keys else []
        cache[cache_key] = items

    query_lower = query.lower()
    tokens = [tok for tok in query_lower.split() if tok]

    exact_matches: list[materials.MaterialItem] = []
    token_matches: list[materials.MaterialItem] = []
    for item in items:
        title = str(item.details.get("title") or "").strip()
        haystack = f"{title} {item.text}".lower()
        if query_lower in haystack:
            exact_matches.append(item)
        elif tokens and all(tok in haystack for tok in tokens):
            token_matches.append(item)

    matched = [*exact_matches, *token_matches]
    out_items: list[dict[str, Any]] = []
    for item in matched[:limit]:
        title = str(item.details.get("title") or "").strip()
        raw_text = f"{title}: {item.text}" if title and title not in item.text else item.text
        out_items.append(
            {
                "item_id": item.id,
                "source_type": source.mapping_source_type,
                "match_level": source.match_level,
                "container_id": item.container_id,
                "container_title": item.container_title,
                "unit_key": item.unit_key,
                "page": item.page,
                "item_kind": item.item_kind,
                "snippet": _make_snippet(raw_text, query_lower, tokens),
            }
        )

    return _dump(
        {
            "ok": True,
            "module": module,
            "kind": kind,
            "container_id": container_id,
            "total_matched": len(matched),
            "returned": len(out_items),
            "items": out_items,
        }
    )


def _handle_read_item(ctx: AgentToolContext, args: dict[str, Any]) -> str:
    container_id = str(args.get("container_id") or "").strip()
    item_id = str(args.get("item_id") or "").strip()
    source_type = str(args.get("source_type") or "").strip()
    match_level = str(args.get("match_level") or "").strip()
    if not container_id or not item_id or not source_type or not match_level:
        return _dump(
            {
                "ok": False,
                "error": "VALIDATION_ERROR",
                "message": "container_id, item_id, source_type, and match_level are all required.",
            }
        )

    max_chars = _clamp_int(
        args.get("max_chars"), DEFAULT_READ_MAX_CHARS, MIN_READ_MAX_CHARS, MAX_READ_MAX_CHARS
    )
    try:
        detail = materials.item_detail(ctx.db, source_type, match_level, container_id, item_id)
    except LookupError as exc:
        return _dump({"ok": False, "error": "ITEM_NOT_FOUND", "message": str(exc)})

    sections_in = detail.get("sections") or []
    total_chars = sum(len(str(s.get("markdown") or "")) for s in sections_in)
    used = 0
    truncated = False
    sections_out: list[dict[str, str]] = []
    marker = "\n... [truncated]"

    for sec in sections_in:
        key = str(sec.get("key") or "")
        md = str(sec.get("markdown") or "")
        remaining = max_chars - used
        if remaining <= 0:
            truncated = True
            break
        if len(md) <= remaining:
            sections_out.append({"key": key, "markdown": md})
            used += len(md)
        else:
            slice_len = max(0, remaining - len(marker))
            sections_out.append({"key": key, "markdown": md[:slice_len] + marker})
            used = max_chars
            truncated = True
            break

    return _dump(
        {
            "ok": True,
            "module": detail.get("module", ""),
            "container_id": container_id,
            "container_title": detail.get("container_title", ""),
            "item_id": item_id,
            "source_type": source_type,
            "match_level": match_level,
            "version": detail.get("version", ""),
            "page": detail.get("page", 0),
            "chapter_no": detail.get("chapter_no", ""),
            "title": detail.get("title", ""),
            "sections": sections_out,
            "truncated": truncated,
            "max_chars": max_chars,
            "total_chars": total_chars,
        }
    )


def execute_material_tool(ctx: AgentToolContext, name: str, args: dict[str, Any]) -> str | None:
    """Dispatch a shared material retrieval tool; returns ``None`` for unrelated tool names."""
    if name not in MATERIAL_TOOL_NAMES:
        return None
    if name == "materials_list_sources":
        return _handle_list_sources(ctx, args)
    if name == "materials_search_items":
        return _handle_search_items(ctx, args)
    return _handle_read_item(ctx, args)
