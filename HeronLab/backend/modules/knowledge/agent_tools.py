"""Knowledge graph Agent tools, dry-run validation, basis verification, and guardrails (M6 Batch 4b-2)."""
from __future__ import annotations

import copy
import difflib
import hashlib
import json
import sqlite3
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Iterable

from backend.core import mapping_store
from backend.core.agent_tools import MAX_TOOL_OUTPUT_CHARS
from backend.core.db import HeronDB
from backend.core.material_agent_tools import (
    MAX_READ_MAX_CHARS as MAT_MAX_READ_CHARS,
    MAX_SEARCH_LIMIT as MAT_MAX_SEARCH_LIMIT,
    MIN_READ_MAX_CHARS as MAT_MIN_READ_CHARS,
)
from backend.core.module_registry import (
    AgentToolContext,
    AgentToolSpec,
    RiskLevel,
    ToolApprovalSpec,
    ToolCallPlan,
)

from . import ai as kg_ai
from . import citations
from . import runs as kg_runs
from . import split as kg_split
from . import store as knowledge_store
from . import text_search
from . import updates
from . import workspaces as kg_workspaces
from .material import CardText, key_of, source_entry

DEFAULT_SEARCH_LIMIT = 20
MAX_READ_BLOCKS_CHARS = 10_000
SAFE_TOOL_JSON_CHARS = MAX_TOOL_OUTPUT_CHARS - 800
MAX_UI_CONTEXT_CHARS = 300
EXTERNAL_CHANGES_RESERVED_CHARS = 120
VERSION_PREVIEW_CHARS = 200
MATERIAL_COMPACT_PREVIEW_CHARS = 100
MAX_RECEIPT_CITATIONS = 50
MAX_TRACKED_SESSIONS = 200
MAX_TRACKED_CARDS_PER_SESSION = 64
_VALID_MATERIAL_MODES = frozenset({"full", "compact"})
_VALID_MATERIAL_STATES = frozenset({"all", "written", "changed", "new", "unused", "gone"})

_RISK_RANK: dict[RiskLevel, int] = {
    "normal": 0,
    "cross_workspace": 1,
    "locked_override": 2,
    "destructive": 3,
}

_TOOL_SPECS: tuple[AgentToolSpec, ...] = (
    AgentToolSpec(
        name="kg_list_workspaces",
        group="module",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="列出图谱工作区",
        label_en="List Workspaces",
        description_zh="列出所有知识图谱工作区及其卡片数量，并标出当前工作区。",
        description_en="List all knowledge graph workspaces with card counts and current marker.",
    ),
    AgentToolSpec(
        name="kg_search_cards",
        group="module",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="搜索知识卡片",
        label_en="Search Cards",
        description_zh="按标题、别名或正文检索卡片，仅返回紧凑摘要列表（不含全文）。",
        description_en="Search cards by title, alias, or body and return compact summaries only.",
    ),
    AgentToolSpec(
        name="kg_get_card_neighborhood",
        group="module",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="查看卡片邻域",
        label_en="Get Card Neighborhood",
        description_zh="读取单张卡片的分支、子卡、上级卡与入向关联摘要（不含全文）。",
        description_en="Read one card's branches, children, parents, and incoming links without full text.",
    ),
    AgentToolSpec(
        name="kg_read_card",
        group="module",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="读取卡片短文",
        label_en="Read Card Body",
        description_zh="按 [B1, locked] 编号段落读取卡片短文，支持按段落分页。",
        description_en="Read card markdown in numbered [B1, locked] blocks with block-boundary pagination.",
    ),
    AgentToolSpec(
        name="kg_get_card_materials",
        group="module",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="查看卡片材料",
        label_en="Get Card Materials",
        description_zh="返回卡片已确认映射的材料条目（带 [#1..N] 编号、缩写、页码与引用状态）。",
        description_en="Return confirmed material items mapped to a card with [#1..N] numbers and citation state.",
    ),
    AgentToolSpec(
        name="kg_list_card_versions",
        group="module",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="查看卡片历史版本",
        label_en="List Card Versions",
        description_zh="返回卡片的历史版本元数据与简短预览。",
        description_en="List historical version metadata and short previews for a card.",
    ),
    AgentToolSpec(
        name="kg_create_card",
        group="module",
        access="write",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="创建卡片",
        label_en="Create Card",
        description_zh="创建一张知识卡片，可选别名、初稿并直接挂入指定分支。",
        description_en="Create a knowledge card with optional aliases, initial body, and branch placement.",
    ),
    AgentToolSpec(
        name="kg_update_card_meta",
        group="module",
        access="write",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="修改卡片标题别名",
        label_en="Update Card Metadata",
        description_zh="修改卡片标题与别名（全库查重）。",
        description_en="Rename a card and update its aliases with global uniqueness check.",
    ),
    AgentToolSpec(
        name="kg_manage_branch",
        group="module",
        access="write",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="管理分支与挂卡",
        label_en="Manage Branch",
        description_zh="新建分支、改名、切换下级/关联、调整分支顺序、挂入或移出卡片。",
        description_en="Create/rename branches, change kind, reorder branches, or place/remove cards.",
    ),
    AgentToolSpec(
        name="kg_move_card_workspace",
        group="module",
        access="write",
        destructive=False,
        default_enabled=True,
        default_policy="ask",
        min_policy="ask",
        label_zh="移动卡片工作区",
        label_en="Move Card Workspace",
        description_zh="将卡片移动到另一个知识图谱工作区（需审批）。",
        description_en="Move a card into another knowledge graph workspace (approval required).",
    ),
    AgentToolSpec(
        name="kg_write_card_body",
        group="module",
        access="write",
        destructive=False,
        default_enabled=True,
        default_policy="ask",
        min_policy="ask",
        label_zh="写入卡片短文",
        label_en="Write Card Body",
        description_zh="按段落补丁（edits）或全文覆盖（body_md）更新卡片短文，检查出处与锁定段落。",
        description_en="Update card body via block edits or full overwrite with citation and lock checks.",
    ),
    AgentToolSpec(
        name="kg_apply_changes",
        group="module",
        access="write",
        destructive=False,
        default_enabled=True,
        default_policy="ask",
        min_policy="ask",
        label_zh="批量提交变更单",
        label_en="Apply Batch Changes",
        description_zh="干跑校验并生成单张汇总审批卡，批准后在单事务内原子执行多项图谱修改。",
        description_en="Dry-run and apply multiple graph mutations atomically after one approval card.",
    ),
    AgentToolSpec(
        name="kg_split_card",
        group="module",
        access="write",
        destructive=False,
        default_enabled=True,
        default_policy="ask",
        min_policy="ask",
        label_zh="拆分长卡片",
        label_en="Split Card",
        description_zh="将长卡片拆分为上级摘要与多张子卡，迁出对应材料映射并保留手写锁定。",
        description_en="Split a long card into a parent summary and child cards, transferring mappings atomically.",
    ),
    AgentToolSpec(
        name="kg_delete_card",
        group="module",
        access="write",
        destructive=True,
        default_enabled=True,
        default_policy="ask",
        min_policy="ask",
        label_zh="删除卡片",
        label_en="Delete Card",
        description_zh="删除卡片及其历史版本、映射和复习排期（重启应用前可撤销）。",
        description_en="Delete a card along with its versions, mappings, and review schedule (undoable until restart).",
    ),
    AgentToolSpec(
        name="kg_delete_branch",
        group="module",
        access="write",
        destructive=True,
        default_enabled=True,
        default_policy="ask",
        min_policy="ask",
        label_zh="删除分支",
        label_en="Delete Branch",
        description_zh="删除分支（分支内的卡片保留，不能撤销）。",
        description_en="Delete a branch while keeping its cards (cannot be undone).",
    ),
    AgentToolSpec(
        name="kg_merge_cards",
        group="module",
        access="write",
        destructive=True,
        default_enabled=True,
        default_policy="ask",
        min_policy="ask",
        label_zh="合并卡片",
        label_en="Merge Cards",
        description_zh="将一张卡片合并入另一张卡片（保留两张旧短文版本，不能撤销）。",
        description_en="Merge one card into another, retaining both old texts in versions (cannot be undone).",
    ),
)

_TOOL_SPEC_BY_NAME: dict[str, AgentToolSpec] = {spec.name: spec for spec in _TOOL_SPECS}
KG_TOOL_NAMES: frozenset[str] = frozenset(_TOOL_SPEC_BY_NAME.keys())

_OPENAI_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "kg_list_workspaces",
            "description": "List all knowledge graph workspaces with card counts and is_current marker.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_search_cards",
            "description": (
                "Search knowledge cards by title, alias, or body text. Returns compact summaries "
                "only (never full bodies)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search keyword or formula."},
                    "scope": {
                        "type": "string",
                        "enum": ["current", "all"],
                        "description": "Search current workspace (default) or all workspaces.",
                    },
                    "workspace_id": {
                        "type": "string",
                        "description": "Optional specific workspace id to search.",
                    },
                    "limit": {"type": "integer", "description": "Maximum results to return."},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_get_card_neighborhood",
            "description": (
                "Read one card's metadata, workspace, branches with child/related card summaries, "
                "parent cards, incoming related cards, and has_body flag."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "card_id": {"type": "string", "description": "Target card id."},
                },
                "required": ["card_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_read_card",
            "description": (
                "Read a card's text in numbered [B1, locked] blocks with block-boundary pagination. "
                "Returns `rev` for current bodies (pass it to kg_write_card_body). Pass `version_id` "
                "to read an earlier version in full, and `char_offset` to continue an oversized block."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "card_id": {"type": "string", "description": "Target card id."},
                    "from_block": {
                        "type": "integer",
                        "description": "1-indexed block number to start reading from (default 1).",
                    },
                    "max_chars": {
                        "type": "integer",
                        "description": "Soft character budget for blocks returned in this page.",
                    },
                    "version_id": {
                        "type": "string",
                        "description": "Optional historical version id from kg_list_card_versions.",
                    },
                    "char_offset": {
                        "type": "integer",
                        "description": "0-indexed character offset for continuing an oversized single block (requires from_block).",
                    },
                },
                "required": ["card_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_get_card_materials",
            "description": (
                "Return confirmed material items mapped to a card, numbered [#1..N] with book short "
                "name, page, citation state, and text or compact preview. Supports pagination and state filtering."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "card_id": {"type": "string", "description": "Target card id."},
                    "from_item": {
                        "type": "integer",
                        "description": "1-indexed position in the filtered list (not [#n]), default 1.",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Optional maximum number of items to return on this page.",
                    },
                    "max_chars": {
                        "type": "integer",
                        "description": "Optional soft character budget for item texts/previews on this page.",
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["full", "compact"],
                        "description": "Return full item text (default) or compact single-line previews.",
                    },
                    "state": {
                        "type": "string",
                        "enum": ["all", "written", "changed", "new", "unused", "gone"],
                        "description": "Optional state filter (default 'all').",
                    },
                },
                "required": ["card_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_list_card_versions",
            "description": (
                "List earlier saved versions of a card with metadata, block counts, and short previews. "
                "Pass any `version_id` to `kg_read_card` to read the complete historical version."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "card_id": {"type": "string", "description": "Target card id."},
                    "from_index": {
                        "type": "integer",
                        "description": "1-indexed version list position to start from (default 1).",
                    },
                },
                "required": ["card_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_create_card",
            "description": "Create a new knowledge card with optional aliases, initial body, and branch placement.",
            "parameters": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "Card title (globally unique)."},
                    "aliases": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Optional aliases (globally unique).",
                    },
                    "body_md": {"type": "string", "description": "Optional initial markdown body."},
                    "workspace_id": {
                        "type": "string",
                        "description": "Optional target workspace id (defaults to active workspace).",
                    },
                    "owner_id": {
                        "type": "string",
                        "description": "Optional parent/owner card id to place the new card under.",
                    },
                    "branch_id": {"type": "string", "description": "Optional existing branch id on owner_id."},
                    "branch_title": {"type": "string", "description": "Optional branch title on owner_id."},
                    "branch_kind": {
                        "type": "string",
                        "enum": ["child", "related"],
                        "description": "Branch relation kind when creating a branch (default 'child').",
                    },
                },
                "required": ["title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_update_card_meta",
            "description": "Update a card's title and aliases with global uniqueness checking.",
            "parameters": {
                "type": "object",
                "properties": {
                    "card_id": {"type": "string"},
                    "title": {"type": "string"},
                    "aliases": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["card_id", "title"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_manage_branch",
            "description": "Manage branches or place/remove cards in one branch operation.",
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [
                            "create_branch",
                            "rename_branch",
                            "set_branch_kind",
                            "reorder_branches",
                            "place_card",
                            "remove_from_branch",
                        ],
                    },
                    "owner_id": {"type": "string"},
                    "branch_id": {"type": "string"},
                    "branch_title": {"type": "string"},
                    "title": {"type": "string"},
                    "kind": {"type": "string", "enum": ["child", "related"]},
                    "branch_ids": {"type": "array", "items": {"type": "string"}},
                    "card_id": {"type": "string"},
                    "from_branch_id": {"type": "string"},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_move_card_workspace",
            "description": "Move a card to a different knowledge graph workspace (requires approval).",
            "parameters": {
                "type": "object",
                "properties": {
                    "card_id": {"type": "string"},
                    "target_workspace_id": {"type": "string"},
                },
                "required": ["card_id", "target_workspace_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_write_card_body",
            "description": (
                "Update a card's markdown body using either block `edits` (`after`/`replace`) "
                "or full `body_md`. Preserves citations and flags locked blocks for approval. "
                "Pass `rev` from the latest `kg_read_card` when using `edits` or overwriting non-empty bodies."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "card_id": {"type": "string"},
                    "rev": {
                        "type": "string",
                        "description": "Revision token from kg_read_card (required for edits and non-empty body_md overwrites).",
                    },
                    "edits": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "after": {"type": "integer"},
                                "replace": {"type": "integer"},
                                "markdown": {"type": "string"},
                            },
                            "required": ["markdown"],
                        },
                        "description": "Block patch edits referencing [B1..N] numbers.",
                    },
                    "body_md": {
                        "type": "string",
                        "description": "Full replacement body (requires reading all blocks in this turn first).",
                    },
                    "drop_citations": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Explicitly authorized citations to remove during full overwrite.",
                    },
                },
                "required": ["card_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_apply_changes",
            "description": (
                "Dry-run and apply multiple graph mutations atomically in one transaction with "
                "one consolidated approval card. Supports temp_id chaining."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string", "description": "Short summary of the change batch."},
                    "operations": {
                        "type": "array",
                        "items": {"type": "object"},
                        "description": (
                            "List of ops: create_card, update_card_meta, write_card_body (requires `rev` for edits or non-empty overwrites), "
                            "create_branch, update_branch, reorder_branches, delete_branch, "
                            "place_card, remove_from_branch, move_card_workspace, merge_cards, delete_card."
                        ),
                    },
                },
                "required": ["summary", "operations"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_split_card",
            "description": (
                "Split a card into a parent overview plus child cards, transferring mapped materials "
                "and keeping handwritten block locks."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "card_id": {"type": "string"},
                    "parent_summary": {"type": "string"},
                    "parent_items": {"type": "array", "items": {"type": "integer"}},
                    "children": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "title": {"type": "string"},
                                "body": {"type": "string"},
                                "items": {"type": "array", "items": {"type": "integer"}},
                            },
                            "required": ["title", "body"],
                        },
                    },
                    "branch_title": {"type": "string"},
                },
                "required": ["card_id", "parent_summary", "children"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_delete_card",
            "description": "Delete a card and its versions/mappings/review schedule (undoable until app restart).",
            "parameters": {
                "type": "object",
                "properties": {"card_id": {"type": "string"}},
                "required": ["card_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_delete_branch",
            "description": "Delete a branch while keeping its cards (cannot be undone).",
            "parameters": {
                "type": "object",
                "properties": {"branch_id": {"type": "string"}},
                "required": ["branch_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "kg_merge_cards",
            "description": "Merge source card into target card, retaining both texts in versions (cannot be undone).",
            "parameters": {
                "type": "object",
                "properties": {
                    "source_id": {"type": "string"},
                    "target_id": {"type": "string"},
                },
                "required": ["source_id", "target_id"],
            },
        },
    },
]


def get_tool_specs() -> list[AgentToolSpec]:
    return list(_TOOL_SPECS)


def list_tools() -> list[dict[str, Any]]:
    return copy.deepcopy(_OPENAI_TOOLS)


def _dump(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def _sha256(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _error_payload(code: str, message: str, **extra: Any) -> dict[str, Any]:
    return {"ok": False, "error": code, "message": message, **extra}


def _error_json(code: str, message: str, **extra: Any) -> str:
    return _dump(_error_payload(code, message, **extra))


def _error_plan(code: str, message: str, **extra: Any) -> ToolCallPlan:
    return ToolCallPlan(action="error", error=_error_json(code, message, **extra))


def _not_found_extra(entity_type: str, entity_id: str) -> dict[str, Any]:
    hints = {
        "card": "该卡片可能已被删除或合并，请重新搜索确认。",
        "branch": "该分支可能已被删除，请重新查看卡片邻域。",
        "workspace": "该工作区不存在或已归档，请先调用 kg_list_workspaces 确认。",
        "version": "该历史版本不存在，请先调用 kg_list_card_versions 确认。",
    }
    return {
        "entity_type": entity_type,
        "entity_id": entity_id,
        "hint": hints.get(entity_type, "请重新读取最新状态后再试。"),
    }


@dataclass
class _CardTrackState:
    snapshot_initialized: bool = False
    title: str = ""
    updated_at: str = ""
    body_sha: str = ""
    read_rev: str = ""
    read_blocks: set[int] = field(default_factory=set)
    partial_block_progress: dict[int, int] = field(default_factory=dict)
    material_initialized: bool = False
    material_num_to_key: dict[int, str] = field(default_factory=dict)
    material_key_to_num: dict[str, int] = field(default_factory=dict)
    material_next_num: int = 1
    material_removed_nums: set[int] = field(default_factory=set)


@dataclass
class _SessionTrackState:
    db_path: str
    cards: "OrderedDict[str, _CardTrackState]" = field(default_factory=OrderedDict)


_SESSION_TRACK_LOCK = threading.Lock()
_SESSION_TRACKED_CARDS: "OrderedDict[str, _SessionTrackState]" = OrderedDict()


def clear_session_tracking(session_id: str | None = None) -> None:
    """Clear in-memory session tracking state (all sessions when ``session_id`` is None)."""
    with _SESSION_TRACK_LOCK:
        if session_id is None:
            _SESSION_TRACKED_CARDS.clear()
        else:
            _SESSION_TRACKED_CARDS.pop(str(session_id), None)


def _get_session_bucket_locked(ctx: AgentToolContext) -> _SessionTrackState:
    db_path = str(ctx.db.db_path)
    sid = str(ctx.session_id or "").strip()
    if not sid:
        local = ctx.turn_state.get("_kg_local_session_track")
        if not isinstance(local, _SessionTrackState) or local.db_path != db_path:
            local = _SessionTrackState(db_path=db_path)
            ctx.turn_state["_kg_local_session_track"] = local
        return local
    bucket = _SESSION_TRACKED_CARDS.get(sid)
    if bucket is None or bucket.db_path != db_path:
        bucket = _SessionTrackState(db_path=db_path)
        _SESSION_TRACKED_CARDS[sid] = bucket
    _SESSION_TRACKED_CARDS.move_to_end(sid)
    while len(_SESSION_TRACKED_CARDS) > MAX_TRACKED_SESSIONS:
        _SESSION_TRACKED_CARDS.popitem(last=False)
    return bucket


def _touch_card_entry_locked(bucket: _SessionTrackState, card_id: str) -> _CardTrackState:
    entry = bucket.cards.get(card_id)
    if entry is None:
        entry = _CardTrackState()
        bucket.cards[card_id] = entry
    bucket.cards.move_to_end(card_id)
    while len(bucket.cards) > MAX_TRACKED_CARDS_PER_SESSION:
        bucket.cards.popitem(last=False)
    return entry


def _record_card_snapshot(
    ctx: AgentToolContext,
    card_id: str,
    *,
    title: str,
    updated_at: str,
    body_md: str,
    overwrite: bool,
) -> None:
    """Register a card snapshot; only overwrite an existing snapshot when full body was read or self-written."""
    with _SESSION_TRACK_LOCK:
        bucket = _get_session_bucket_locked(ctx)
        entry = _touch_card_entry_locked(bucket, card_id)
        if overwrite or not entry.snapshot_initialized:
            entry.title = str(title)
            entry.updated_at = str(updated_at)
            entry.body_sha = _sha256(body_md)
            entry.snapshot_initialized = True


def _refresh_card_meta_snapshot_only(
    ctx: AgentToolContext,
    card_id: str,
    *,
    title: str,
    updated_at: str,
    body_md: str,
) -> None:
    """Refresh title and updated_at after metadata/branch self-write without hiding concurrent body edits."""
    with _SESSION_TRACK_LOCK:
        bucket = _get_session_bucket_locked(ctx)
        entry = _touch_card_entry_locked(bucket, card_id)
        if not entry.snapshot_initialized:
            entry.title = str(title)
            entry.updated_at = str(updated_at)
            entry.body_sha = _sha256(body_md)
            entry.snapshot_initialized = True
        else:
            entry.title = str(title)
            entry.updated_at = str(updated_at)


def _untrack_cards(ctx: AgentToolContext, card_ids: Iterable[str]) -> None:
    cids = [str(c).strip() for c in card_ids if str(c).strip()]
    if not cids:
        return
    with _SESSION_TRACK_LOCK:
        bucket = _get_session_bucket_locked(ctx)
        for cid in cids:
            bucket.cards.pop(cid, None)
    turn_read = ctx.turn_state.get("_kg_turn_read")
    if isinstance(turn_read, dict):
        for cid in cids:
            turn_read.pop(cid, None)


def _compute_card_rev(card_text: CardText, blocks: list[updates.Block]) -> str:
    lock_sig = "".join("1" if b.locked else "0" for b in blocks if b.markdown.strip())
    return _sha256(f"{card_text.marked}\x00{lock_sig}")[:12]


def _card_text_from_version(version: dict[str, Any]) -> CardText:
    """Reconstruct historical CardText using version body as authoritative and marked only to patch legacy links."""
    body = str(version.get("body") or "")
    if not body:
        return CardText("", "")
    sources = version.get("sources") if isinstance(version.get("sources"), dict) else {}
    known = {
        str(item["key"]): item
        for item in (sources.get("items") or [])
        if isinstance(item, dict) and item.get("key")
    }
    hand = {str(h) for h in (sources.get("hand") or [])}
    marked_source = str(sources.get("marked") or "") or body
    blocks, gaps = citations.split_blocks(body)
    named = {citations.plain(b): b for b in citations.split_blocks(marked_source)[0]}
    marked = [
        named.get(citations.plain(b), b) if any(not link.items for link in citations.links(b)) else b
        for b in blocks
    ]
    own = {citations.plain(b) for b in marked if b.strip()} & (set(named) - hand)
    return CardText(body, citations.join_blocks(marked, gaps), known, own)


def _blocks_from_version(version: dict[str, Any]) -> list[updates.Block]:
    card_text = _card_text_from_version(version)
    return updates.split(card_text) if card_text.body.strip() else []


def _get_turn_read_entry(ctx: AgentToolContext, card_id: str, current_rev: str) -> dict[str, Any]:
    turn_map = ctx.turn_state.setdefault("_kg_turn_read", {})
    rec = turn_map.get(card_id)
    if not isinstance(rec, dict) or rec.get("rev") != current_rev:
        rec = {"rev": current_rev, "blocks": set(), "partial": {}}
        turn_map[card_id] = rec
    return rec


def _prepare_read_rev_state(ctx: AgentToolContext, card_id: str, current_rev: str) -> bool:
    """Sync session/turn read tracking with ``current_rev``. Returns True if an existing read_rev changed."""
    rev_changed = False
    with _SESSION_TRACK_LOCK:
        bucket = _get_session_bucket_locked(ctx)
        entry = _touch_card_entry_locked(bucket, card_id)
        if entry.read_rev and entry.read_rev != current_rev:
            rev_changed = True
            entry.read_blocks.clear()
            entry.partial_block_progress.clear()
        entry.read_rev = current_rev
    _get_turn_read_entry(ctx, card_id, current_rev)
    return rev_changed


def _mark_blocks_read(
    ctx: AgentToolContext,
    card_id: str,
    current_rev: str,
    complete_blocks: Iterable[int],
    partial_update: tuple[int, int, int, int] | None = None,
) -> None:
    """Update session & turn read sets; ``partial_update`` is ``(block_n, start, end, total_chars)``."""
    done_list = list(complete_blocks)

    def _apply_partial(read_set: set[int], partial_map: dict[int, int]) -> None:
        for bn in done_list:
            read_set.add(bn)
            partial_map.pop(bn, None)
        if partial_update is not None:
            bn, start, end, total_chars = partial_update
            expected_start = partial_map.get(bn, 0)
            if end >= total_chars:
                if start <= expected_start:
                    read_set.add(bn)
                    partial_map.pop(bn, None)
            elif start <= expected_start and end > expected_start:
                partial_map[bn] = end

    with _SESSION_TRACK_LOCK:
        bucket = _get_session_bucket_locked(ctx)
        entry = _touch_card_entry_locked(bucket, card_id)
        if entry.read_rev != current_rev:
            entry.read_rev = current_rev
            entry.read_blocks.clear()
            entry.partial_block_progress.clear()
        _apply_partial(entry.read_blocks, entry.partial_block_progress)
    turn_rec = _get_turn_read_entry(ctx, card_id, current_rev)
    _apply_partial(turn_rec["blocks"], turn_rec["partial"])


def _get_session_read_blocks(ctx: AgentToolContext, card_id: str, current_rev: str) -> set[int]:
    with _SESSION_TRACK_LOCK:
        bucket = _get_session_bucket_locked(ctx)
        entry = bucket.cards.get(card_id)
        if entry is None or entry.read_rev != current_rev:
            return set()
        return set(entry.read_blocks)


def _get_turn_read_blocks(ctx: AgentToolContext, card_id: str, current_rev: str) -> set[int]:
    turn_map = ctx.turn_state.get("_kg_turn_read")
    if not isinstance(turn_map, dict):
        return set()
    rec = turn_map.get(card_id)
    if not isinstance(rec, dict) or rec.get("rev") != current_rev:
        return set()
    return set(rec.get("blocks") or ())


def _sync_session_material_numbers(
    ctx: AgentToolContext,
    card_id: str,
    items_list: list[dict[str, Any]],
) -> tuple[dict[int, str], dict[str, int]]:
    """Maintain stable session-scoped material numbering; removed numbers are retired permanently."""
    present_keys = [key_of(it) for it in items_list]
    present_set = set(present_keys)
    with _SESSION_TRACK_LOCK:
        bucket = _get_session_bucket_locked(ctx)
        entry = _touch_card_entry_locked(bucket, card_id)
        if not entry.material_initialized:
            entry.material_num_to_key = {idx: k for idx, k in enumerate(present_keys, start=1)}
            entry.material_key_to_num = {k: idx for idx, k in enumerate(present_keys, start=1)}
            entry.material_next_num = len(present_keys) + 1
            entry.material_removed_nums.clear()
            entry.material_initialized = True
        else:
            for num, key in list(entry.material_num_to_key.items()):
                if key not in present_set:
                    del entry.material_num_to_key[num]
                    entry.material_key_to_num.pop(key, None)
                    entry.material_removed_nums.add(num)
            for key in present_keys:
                if key not in entry.material_key_to_num:
                    num = entry.material_next_num
                    entry.material_next_num += 1
                    entry.material_num_to_key[num] = key
                    entry.material_key_to_num[key] = num
        return dict(entry.material_num_to_key), dict(entry.material_key_to_num)


def _get_session_material_numbers(
    ctx: AgentToolContext, card_id: str
) -> tuple[bool, dict[int, str], dict[str, int], set[int]]:
    """Read session material numbering without falling back to current snapshot order."""
    with _SESSION_TRACK_LOCK:
        bucket = _get_session_bucket_locked(ctx)
        entry = bucket.cards.get(card_id)
        if entry is None or not entry.material_initialized:
            return False, {}, {}, set()
        return (
            True,
            dict(entry.material_num_to_key),
            dict(entry.material_key_to_num),
            set(entry.material_removed_nums),
        )


def _compact_preview(text: Any) -> str:
    for line in str(text or "").splitlines():
        clean = " ".join(line.split())
        if clean:
            return _short(clean, MATERIAL_COMPACT_PREVIEW_CHARS)
    return ""


def _card_summary_stats(db: HeronDB, card_ids: Iterable[str]) -> dict[str, dict[str, Any]]:
    unique_ids = list(dict.fromkeys(str(cid).strip() for cid in card_ids if str(cid).strip()))
    if not unique_ids:
        return {}
    snaps = knowledge_store.list_card_snapshots(db, unique_ids)
    mat_counts = mapping_store.count_by_targets(db, "kg_entry", unique_ids, statuses=["confirmed"])
    out: dict[str, dict[str, Any]] = {}
    for cid in unique_ids:
        snap = snaps.get(cid)
        if snap is None:
            continue
        body_md = str(snap.get("body_md") or "")
        has_body = bool(body_md.strip())
        block_count = (
            sum(1 for b in citations.split_blocks(body_md)[0] if b.strip())
            if has_body
            else 0
        )
        out[cid] = {
            "has_body": has_body,
            "block_count": block_count,
            "material_count": int(mat_counts.get(cid, 0)),
            "updated_at": str(snap.get("updated_at") or ""),
        }
    return out


def _refresh_snapshots_after_write(
    ctx: AgentToolContext,
    overwrite_ids: Iterable[str] = (),
    meta_only_ids: Iterable[str] = (),
) -> None:
    over_set = {str(cid).strip() for cid in overwrite_ids if str(cid).strip()}
    meta_set = {str(cid).strip() for cid in meta_only_ids if str(cid).strip()} - over_set
    all_ids = sorted(over_set | meta_set)
    if not all_ids:
        return
    snaps = knowledge_store.list_card_snapshots(ctx.db, all_ids)
    for cid in over_set:
        snap = snaps.get(cid)
        if snap is not None:
            _record_card_snapshot(
                ctx,
                cid,
                title=snap["title"],
                updated_at=snap["updated_at"],
                body_md=snap["body_md"],
                overwrite=True,
            )
    for cid in meta_set:
        snap = snaps.get(cid)
        if snap is not None:
            _refresh_card_meta_snapshot_only(
                ctx,
                cid,
                title=snap["title"],
                updated_at=snap["updated_at"],
                body_md=snap["body_md"],
            )


def _finalize_body_write(
    ctx: AgentToolContext,
    card_id: str,
    write_meta: dict[str, Any],
) -> dict[str, Any]:
    """Re-read truth after commit, verify whole body before carrying read state, and build receipt."""
    actual_text = kg_runs.material_of(ctx.db).text(card_id)
    actual_blocks = updates.split(actual_text) if actual_text.body.strip() else []
    new_rev = _compute_card_rev(actual_text, actual_blocks)
    snap = knowledge_store.list_card_snapshots(ctx.db, [card_id]).get(card_id)

    expected_body = str(write_meta.get("expected_body") or "")
    expected_block_count = int(write_meta.get("expected_block_count") or 0)
    body_matches = (
        actual_text.body == expected_body
        and len(actual_blocks) == expected_block_count
    )
    mode = str(write_meta.get("mode") or "body_md")
    old_rev = str(write_meta.get("old_rev") or "")

    if body_matches:
        if snap is not None:
            _record_card_snapshot(
                ctx,
                card_id,
                title=snap["title"],
                updated_at=snap["updated_at"],
                body_md=snap["body_md"],
                overwrite=True,
            )
        if mode == "body_md":
            non_empty_ns = [n for n, b in enumerate(actual_blocks, start=1) if b.markdown.strip()]
            _mark_blocks_read(ctx, card_id, new_rev, non_empty_ns)
        else:
            mapping_exact = bool(write_meta.get("mapping_exact"))
            old_to_new: dict[int, int] = dict(write_meta.get("old_to_new") or {})
            newly_written: set[int] = set(write_meta.get("newly_written_blocks") or ())
            if mapping_exact:
                with _SESSION_TRACK_LOCK:
                    bucket = _get_session_bucket_locked(ctx)
                    entry = _touch_card_entry_locked(bucket, card_id)
                    if entry.read_rev == old_rev:
                        remapped = {
                            old_to_new[n] for n in entry.read_blocks if n in old_to_new
                        } | newly_written
                        entry.read_blocks = remapped
                    else:
                        entry.read_blocks.clear()
                    entry.partial_block_progress.clear()
                    entry.read_rev = new_rev
                turn_map = ctx.turn_state.setdefault("_kg_turn_read", {})
                old_turn = turn_map.get(card_id)
                if isinstance(old_turn, dict) and old_turn.get("rev") == old_rev:
                    remapped_turn = {
                        old_to_new[n] for n in (old_turn.get("blocks") or ()) if n in old_to_new
                    } | newly_written
                    turn_map[card_id] = {"rev": new_rev, "blocks": remapped_turn, "partial": {}}
                else:
                    turn_map[card_id] = {"rev": new_rev, "blocks": set(), "partial": {}}
            else:
                with _SESSION_TRACK_LOCK:
                    bucket = _get_session_bucket_locked(ctx)
                    entry = _touch_card_entry_locked(bucket, card_id)
                    entry.read_rev = new_rev
                    entry.read_blocks.clear()
                    entry.partial_block_progress.clear()
                ctx.turn_state.setdefault("_kg_turn_read", {})[card_id] = {
                    "rev": new_rev,
                    "blocks": set(),
                    "partial": {},
                }
    else:
        # Concurrent external edit changed the body right after commit: clear read state and keep our written body_sha so Focus warns next turn.
        with _SESSION_TRACK_LOCK:
            bucket = _get_session_bucket_locked(ctx)
            entry = _touch_card_entry_locked(bucket, card_id)
            entry.read_rev = new_rev
            entry.read_blocks.clear()
            entry.partial_block_progress.clear()
            if snap is not None and not entry.snapshot_initialized:
                entry.title = snap["title"]
                entry.updated_at = snap["updated_at"]
            entry.body_sha = _sha256(expected_body)
            entry.snapshot_initialized = True
        ctx.turn_state.setdefault("_kg_turn_read", {})[card_id] = {
            "rev": new_rev,
            "blocks": set(),
            "partial": {},
        }

    resolved_all = list(write_meta.get("resolved_citations") or [])
    locked_blocks = [n for n, b in enumerate(actual_blocks, start=1) if b.locked and b.markdown.strip()]
    total_blocks = sum(1 for b in actual_blocks if b.markdown.strip())
    receipt: dict[str, Any] = {
        "card_id": card_id,
        "rev": new_rev,
        "total_blocks": total_blocks,
        "locked_blocks": locked_blocks,
        "locked_override_applied": bool(write_meta.get("touched_locked")),
        "resolved_citations": resolved_all[:MAX_RECEIPT_CITATIONS],
        "resolved_citation_count": len(resolved_all),
        "dropped_citations": list(write_meta.get("dropped_labels") or []),
        "version_saved": bool(write_meta.get("version_saved")),
    }
    if mode == "edits":
        receipt["block_number_map"] = list(write_meta.get("block_number_map") or [])
    return receipt


def _fit_write_receipt(payload: dict[str, Any], limit: int = SAFE_TOOL_JSON_CHARS) -> dict[str, Any]:
    """Ensure write/batch receipts stay strictly within ``limit`` valid JSON chars."""
    out = dict(payload)
    if len(_dump(out)) <= limit:
        return out
    out["truncated"] = True
    if "resolved_citations" in out:
        targets = [out]
    elif isinstance(out.get("results"), list):
        out["results"] = [dict(r) if isinstance(r, dict) else r for r in out["results"]]
        targets = [
            r
            for r in out["results"]
            if isinstance(r, dict)
            and any(k in r for k in ("resolved_citations", "dropped_citations", "block_number_map", "locked_blocks"))
        ]
    else:
        targets = []

    def _trim_array_field(field_name: str, trunc_flag: str, count_field: str | None = None) -> None:
        if len(_dump(out)) <= limit or not targets:
            return
        originals = [
            (t, list(t[field_name]))
            for t in targets
            if isinstance(t.get(field_name), list) and t[field_name]
        ]
        if not originals:
            return
        if count_field is not None:
            for t, orig in originals:
                t.setdefault(count_field, len(orig))
        max_len = max(len(orig) for _, orig in originals)
        lo, hi, best = 0, max_len, -1
        while lo <= hi:
            mid = (lo + hi) // 2
            for t, orig in originals:
                t[field_name] = orig[:mid]
                if len(orig) > mid:
                    t[trunc_flag] = True
                else:
                    t.pop(trunc_flag, None)
            if len(_dump(out)) <= limit:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        final_cap = max(0, best)
        for t, orig in originals:
            t[field_name] = orig[:final_cap]
            if len(orig) > final_cap:
                t[trunc_flag] = True
            else:
                t.pop(trunc_flag, None)

    _trim_array_field("resolved_citations", "resolved_citations_truncated")
    _trim_array_field("dropped_citations", "dropped_citations_truncated", "dropped_citation_count")
    _trim_array_field("block_number_map", "block_number_map_truncated", "block_number_map_total")
    _trim_array_field("locked_blocks", "locked_blocks_truncated", "locked_block_count")

    if len(_dump(out)) > limit and isinstance(out.get("results"), list):
        orig_results = list(out["results"])
        lo, hi, best = 0, len(orig_results), 0
        while lo <= hi:
            mid = (lo + hi) // 2
            out["results"] = orig_results[:mid]
            out["results_truncated"] = True
            out["omitted_results"] = len(orig_results) - mid
            if len(_dump(out)) <= limit:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        out["results"] = orig_results[:best]
        out["results_truncated"] = True
        out["omitted_results"] = len(orig_results) - best
    return out


def _max_risk(a: RiskLevel, b: RiskLevel) -> RiskLevel:
    return a if _RISK_RANK[a] >= _RISK_RANK[b] else b


def _clamp_int(raw: Any, default: int, lo: int, hi: int) -> int:
    try:
        val = int(raw) if raw is not None and str(raw).strip() != "" else default
    except (TypeError, ValueError):
        val = default
    return max(lo, min(hi, val))


def _load_graph_readonly(db: HeronDB) -> dict[str, Any]:
    return knowledge_store.get_graph(db)


def _card_workspace_map(graph: dict[str, Any]) -> dict[str, str]:
    return {
        str(c["id"]): str(c.get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID)
        for c in graph.get("cards", [])
    }


def _card_map(graph: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(c["id"]): c for c in graph.get("cards", [])}


def _branch_owner_map(graph: dict[str, Any]) -> dict[str, tuple[dict[str, Any], dict[str, Any]]]:
    out: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    for card in graph.get("cards", []):
        for branch in card.get("branches", []):
            out[str(branch["id"])] = (card, branch)
    return out


def _ws_title_map(graph: dict[str, Any]) -> dict[str, str]:
    return {str(w["id"]): str(w.get("title") or w["id"]) for w in graph.get("workspaces", [])}


def _undo_action_for(token: str, title: str) -> dict[str, Any]:
    return {
        "id": token,
        "label": f"撤销删除「{title}」",
        "method": "POST",
        "endpoint": "/api/knowledge/cards/restore",
        "body": {"undo_token": token},
    }


def _card_material_snapshot(
    db: HeronDB, card_id: str
) -> tuple[list[dict[str, Any]], dict[int, dict[str, Any]], dict[str, dict[str, Any]], dict[str, int]]:
    mat = kg_runs.material_of(db)
    card_mat = mat.card(card_id)
    raw_items = card_mat.get("items", [])
    items_list: list[dict[str, Any]] = []
    by_num: dict[int, dict[str, Any]] = {}
    by_key: dict[str, dict[str, Any]] = {}
    key_to_num: dict[str, int] = {}
    for idx, item in enumerate(raw_items, start=1):
        entry = {**item, "n": idx} if item.get("n") != idx else dict(item)
        k = key_of(entry)
        items_list.append(entry)
        by_num[idx] = entry
        by_key[k] = entry
        key_to_num[k] = idx
    return items_list, by_num, by_key, key_to_num


def _get_card_state_for_basis(conn: sqlite3.Connection, card_id: str) -> dict[str, Any]:
    row = conn.execute("SELECT id, title, body_md FROM kg_cards WHERE id = ?", (card_id,)).fetchone()
    if row is None:
        return {"exists": False}
    title = str(row["title"])
    body = str(row["body_md"])
    aliases = [
        str(r["name"])
        for r in conn.execute(
            "SELECT name, name_norm FROM kg_card_names WHERE card_id = ? ORDER BY rowid",
            (card_id,),
        ).fetchall()
        if r["name_norm"] != knowledge_store.normalize_name(title)
    ]
    ws_row = conn.execute(
        "SELECT workspace_id FROM kg_workspace_cards WHERE card_id = ?", (card_id,)
    ).fetchone()
    if ws_row:
        ws_id = str(ws_row["workspace_id"])
    else:
        migrated = kg_workspaces.is_migrated(conn)
        if not migrated:
            ws_id = kg_workspaces.DEFAULT_WORKSPACE_ID
        else:
            def_row = conn.execute(
                "SELECT id FROM kg_workspaces ORDER BY is_default DESC, sort_order, created_at LIMIT 1"
            ).fetchone()
            ws_id = str(def_row["id"]) if def_row else kg_workspaces.DEFAULT_WORKSPACE_ID

    branches: list[dict[str, Any]] = []
    for br in conn.execute(
        "SELECT id, title, kind, sort_order FROM kg_branches WHERE card_id = ? ORDER BY sort_order, rowid",
        (card_id,),
    ).fetchall():
        cids = [
            str(ir["card_id"])
            for ir in conn.execute(
                "SELECT card_id FROM kg_branch_items WHERE branch_id = ? ORDER BY sort_order, rowid",
                (br["id"],),
            ).fetchall()
        ]
        branches.append(
            {
                "id": str(br["id"]),
                "title": str(br["title"]),
                "kind": str(br["kind"]),
                "sort_order": int(br["sort_order"]),
                "card_ids": cids,
            }
        )
    ver_row = conn.execute(
        "SELECT id FROM kg_card_versions WHERE card_id = ? ORDER BY rowid DESC LIMIT 1",
        (card_id,),
    ).fetchone()
    mapped_keys = sorted(
        f"{r['source_workspace_id']}/{r['source_id']}"
        for r in conn.execute(
            "SELECT source_workspace_id, source_id FROM knowledge_mappings"
            " WHERE target_type = 'kg_entry' AND target_id = ? AND status = 'confirmed'",
            (card_id,),
        ).fetchall()
    )
    return {
        "exists": True,
        "title": title,
        "aliases": aliases,
        "body_sha": _sha256(body),
        "workspace_id": ws_id,
        "branches": branches,
        "latest_version_id": str(ver_row["id"]) if ver_row else "",
        "mapped_item_keys": mapped_keys,
    }


def _get_branch_state_for_basis(conn: sqlite3.Connection, branch_id: str) -> dict[str, Any]:
    row = conn.execute(
        "SELECT id, card_id, title, kind FROM kg_branches WHERE id = ?", (branch_id,)
    ).fetchone()
    if row is None:
        return {"exists": False}
    cids = [
        str(ir["card_id"])
        for ir in conn.execute(
            "SELECT card_id FROM kg_branch_items WHERE branch_id = ? ORDER BY sort_order, rowid",
            (branch_id,),
        ).fetchall()
    ]
    return {
        "exists": True,
        "card_id": str(row["card_id"]),
        "title": str(row["title"]),
        "kind": str(row["kind"]),
        "card_ids": cids,
    }


def _material_item_hash(item: dict[str, Any]) -> str:
    return _sha256(f"{item.get('page', 0)}|{item.get('text', '')}")


def _capture_basis(
    db: HeronDB,
    *,
    card_ids: set[str] | None = None,
    branch_ids: set[str] | None = None,
    absent_names: set[str] | None = None,
    material_items: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cids = sorted({c for c in (card_ids or set()) if c})
    bids = sorted({b for b in (branch_ids or set()) if b})
    norms = sorted({knowledge_store.normalize_name(n) for n in (absent_names or set()) if knowledge_store.normalize_name(n)})
    cards_snap: dict[str, Any] = {}
    branches_snap: dict[str, Any] = {}
    with db.connect() as conn:
        for cid in cids:
            cards_snap[cid] = _get_card_state_for_basis(conn, cid)
        for bid in bids:
            branches_snap[bid] = _get_branch_state_for_basis(conn, bid)
    mat_snap = {k: _material_item_hash(v) for k, v in sorted((material_items or {}).items())}
    return {
        "cards": cards_snap,
        "branches": branches_snap,
        "absent_names": norms,
        "material_items": mat_snap,
    }


def _verify_db_basis(conn: sqlite3.Connection, basis: dict[str, Any] | None) -> None:
    if not basis:
        return
    for cid, expected in (basis.get("cards") or {}).items():
        actual = _get_card_state_for_basis(conn, cid)
        if actual != expected:
            raise knowledge_store.PlanStaleError(f"卡片 {cid} 的内容或结构已变化，请重新读取后再提交。")
    for bid, expected in (basis.get("branches") or {}).items():
        actual = _get_branch_state_for_basis(conn, bid)
        if actual != expected:
            raise knowledge_store.PlanStaleError(f"分支 {bid} 已变化，请重新读取后再提交。")
    for norm in basis.get("absent_names") or []:
        row = conn.execute("SELECT card_id FROM kg_card_names WHERE name_norm = ?", (norm,)).fetchone()
        if row is not None:
            raise knowledge_store.PlanStaleError(f"名称 '{norm}' 已被其他卡片占用，请重新规划后再提交。")


def _verify_material_basis(db: HeronDB, basis: dict[str, Any] | None) -> None:
    expected_mats = (basis or {}).get("material_items") or {}
    if not expected_mats:
        return
    card_ids = list((basis or {}).get("cards", {}).keys())
    if not card_ids:
        return
    mat = kg_runs.material_of(db)
    by_card = mat.items(card_ids)
    current_by_key: dict[str, dict[str, Any]] = {}
    for cmap in by_card.values():
        current_by_key.update(cmap)
    for k, expected_hash in expected_mats.items():
        item = current_by_key.get(k)
        if item is None or _material_item_hash(item) != expected_hash:
            raise knowledge_store.PlanStaleError(f"材料条目 {k} 已变化或失效，请重新读取后再提交。")


def _format_plain_block_list(markdown: str) -> list[str]:
    return [citations.plain(b) for b in citations.split_blocks(markdown)[0] if b.strip()]


def _legacy_links_counter(markdown: str) -> dict[tuple[str, int], tuple[int, str]]:
    counts: dict[tuple[str, int], tuple[int, str]] = {}
    for link in citations.links(markdown):
        if not link.items:
            pair = (link.book, link.page)
            prev_n, prev_label = counts.get(pair, (0, link.label))
            counts[pair] = (prev_n + 1, prev_label)
    return counts


class _StructuredToolError(Exception):
    def __init__(self, payload: dict[str, Any]) -> None:
        super().__init__(str(payload.get("message") or payload.get("error") or ""))
        self.payload = payload


def _resolve_and_render_marks(
    text: str,
    card_id: str,
    *,
    mat_initialized: bool,
    num_to_key: dict[int, str],
    removed_nums: set[int],
    cur_item_by_key: dict[str, dict[str, Any]],
    is_new_card: bool = False,
) -> tuple[str, list[dict[str, Any]], list[dict[str, Any]], dict[str, Any] | None]:
    """Replace ``[#n]`` marks with canonical ``#src/...`` links using session-fixed numbering."""
    if is_new_card:
        cited_nums = sorted(set(citations.cited_numbers(text)))
        if cited_nums:
            return (
                text,
                [],
                [],
                _error_payload(
                    "CITATION_ERROR",
                    "新建卡片还没有任何已映射材料，不能使用编号引用（如 [#1]）。请先创建卡片并完成材料映射后再引用。",
                    card_id=card_id,
                    is_new_card=True,
                    invalid_numbers=cited_nums,
                ),
            )
        return text, [], [], None

    referenced: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    resolved_citations: list[dict[str, Any]] = []
    seen_resolved: set[int] = set()

    def _replace(match: Any) -> str:
        nums = list(dict.fromkeys(citations.numbers(match.group(1))))
        if not nums:
            return match.group(0)
        places: dict[tuple[str, int], list[dict[str, Any]]] = {}
        for n in nums:
            if not mat_initialized:
                raise _StructuredToolError(
                    _error_payload(
                        "STALE_ITEM_NUMBERS",
                        f"本会话尚未建立卡片 {card_id} 的材料编号表，请先调用 kg_get_card_materials 或 kg_read_card 重新读取材料编号。",
                        card_id=card_id,
                        invalid_numbers=[n],
                    )
                )
            if n in removed_nums:
                raise _StructuredToolError(
                    _error_payload(
                        "STALE_ITEM_NUMBERS",
                        f"材料编号 [#{n}] 已从卡片移走并作废，不会复用；请重新调用 kg_get_card_materials 或 kg_read_card 获取当前编号。",
                        card_id=card_id,
                        invalid_numbers=[n],
                    )
                )
            key = num_to_key.get(n)
            if not key:
                raise _StructuredToolError(
                    _error_payload(
                        "CITATION_ERROR",
                        f"材料编号 [#{n}] 不存在，请先调用 kg_get_card_materials 确认。",
                        card_id=card_id,
                        invalid_numbers=[n],
                    )
                )
            item = cur_item_by_key.get(key)
            if item is None or item.get("state") == "gone":
                raise _StructuredToolError(
                    _error_payload(
                        "STALE_ITEM_NUMBERS",
                        f"材料条目 {key}（[#{n}]）已失效或不在该卡片上，请重新调用 kg_get_card_materials 或 kg_read_card 获取当前编号。",
                        card_id=card_id,
                        invalid_numbers=[n],
                    )
                )
            if key not in seen_keys:
                seen_keys.add(key)
                referenced.append(item)
            page = int(item.get("page") or 0)
            short = str(item.get("short") or "")
            label = f"{short} p. {page}" if page else short
            if n not in seen_resolved:
                seen_resolved.add(n)
                resolved_citations.append({"n": n, "key": key, "label": label, "page": page})
            places.setdefault((str(item["workspace_id"]), page), []).append(item)
        shown = [
            str(
                citations.Link(
                    f"{found[0]['short']} p. {page}",
                    book,
                    page,
                    tuple(str(i["id"]) for i in found if i.get("id")),
                )
            )
            if page
            else f"[{found[0]['short']}]"
            for (book, page), found in places.items()
        ]
        return " ".join(shown)

    try:
        rendered = citations.MARK.sub(_replace, text)
    except _StructuredToolError as exc:
        return text, [], [], exc.payload
    return rendered, referenced, resolved_citations, None


def _build_sources_for_text(
    rendered_body: str,
    before_known: dict[str, dict[str, Any]],
    cur_item_by_key: dict[str, dict[str, Any]],
    hand_blocks: list[str],
) -> dict[str, Any]:
    cited = citations.cited_keys(rendered_body)
    entries: dict[str, dict[str, Any]] = {}
    for k, old in before_known.items():
        if k in cur_item_by_key and cur_item_by_key[k].get("state") != "gone":
            item = cur_item_by_key[k]
            if "source" in item and "key" in item:
                entries[k] = source_entry(item, k in cited)
            else:
                entries[k] = {**old, "cited": k in cited}
        else:
            entries[k] = {**old, "cited": k in cited}
    for k in sorted(cited):
        if k not in entries:
            item = cur_item_by_key.get(k)
            if item and item.get("state") != "gone" and "source" in item and "key" in item:
                entries[k] = source_entry(item, True)
    return {"items": list(entries.values()), "hand": list(dict.fromkeys(hand_blocks))}


def _normalize_drop_list(
    raw_drop: Any,
    card_id: str,
    *,
    mat_initialized: bool,
    num_to_key: dict[int, str],
    removed_nums: set[int],
) -> tuple[set[str], set[str], dict[str, Any] | None]:
    keys: set[str] = set()
    labels: set[str] = set()
    if not isinstance(raw_drop, list):
        return keys, labels, None
    for entry in raw_drop:
        s = str(entry or "").strip()
        if not s:
            continue
        num: int | None = None
        if s.startswith("#") and s[1:].isdigit():
            num = int(s[1:])
        elif s.isdigit():
            num = int(s)
        if num is not None:
            if not mat_initialized:
                return (
                    keys,
                    labels,
                    _error_payload(
                        "STALE_ITEM_NUMBERS",
                        f"本会话尚未建立卡片 {card_id} 的材料编号表，请先调用 kg_get_card_materials 或 kg_read_card 重新读取材料编号。",
                        card_id=card_id,
                        invalid_numbers=[num],
                    ),
                )
            if num in removed_nums:
                return (
                    keys,
                    labels,
                    _error_payload(
                        "STALE_ITEM_NUMBERS",
                        f"材料编号 [#{num}] 已从卡片移走并作废，不会复用；请重新调用 kg_get_card_materials 或 kg_read_card 获取当前编号。",
                        card_id=card_id,
                        invalid_numbers=[num],
                    ),
                )
            if num not in num_to_key:
                return (
                    keys,
                    labels,
                    _error_payload(
                        "CITATION_ERROR",
                        f"drop_citations 中的材料编号 [#{num}] 不存在，请先调用 kg_get_card_materials 确认。",
                        card_id=card_id,
                        invalid_numbers=[num],
                    ),
                )
            keys.add(num_to_key[num])
            labels.add(f"#{num}")
        elif "/" in s:
            keys.add(s)
        else:
            labels.add(s.casefold())
    return keys, labels, None


def _count_split_blocks(markdown: str) -> int:
    sub, _ = citations.split_blocks(markdown)
    return len(sub)


def _prepare_body_write(
    db: HeronDB,
    ctx: AgentToolContext,
    card_id: str,
    *,
    edits: Any = None,
    body_md: Any = None,
    drop_citations: Any = None,
    rev: Any = None,
    is_new_card: bool = False,
    card_title: str = "",
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    has_edits = edits is not None
    has_body = body_md is not None
    if has_edits == has_body:
        return None, _error_payload("VALIDATION_ERROR", "请二选一提供 `edits`（段落补丁）或 `body_md`（全文覆盖）。")

    if is_new_card:
        before_body = ""
        before_marked = ""
        before_known: dict[str, dict[str, Any]] = {}
        before_sources: dict[str, Any] = {}
        blocks: list[updates.Block] = []
        current_rev = ""
        cur_item_by_key: dict[str, dict[str, Any]] = {}
        mat_initialized = False
        num_to_key: dict[int, str] = {}
        removed_nums: set[int] = set()
    else:
        mat = kg_runs.material_of(db)
        before_text = mat.text(card_id)
        before_body = before_text.body
        before_marked = before_text.marked
        before_known = dict(before_text.known)
        before_sources = before_text.sources
        blocks = updates.split(before_text) if before_body.strip() else []
        current_rev = _compute_card_rev(before_text, blocks)
        _, _, cur_item_by_key, _ = _card_material_snapshot(db, card_id)
        mat_initialized, num_to_key, _, removed_nums = _get_session_material_numbers(ctx, card_id)

    req_rev = "" if rev is None else str(rev).strip()
    before_cited_keys = citations.cited_keys(before_marked)
    referenced_items: dict[str, dict[str, Any]] = {}
    resolved_citations: list[dict[str, Any]] = []
    seen_resolved_ns: set[int] = set()
    touched_locked = False
    dropped_labels: list[str] = []
    block_number_map: list[dict[str, int]] = []
    old_to_new: dict[int, int] = {}
    newly_written_blocks: set[int] = set()
    mapping_exact = False

    def _add_resolved(entries: list[dict[str, Any]]) -> None:
        for entry in entries:
            n = int(entry["n"])
            if n not in seen_resolved_ns:
                seen_resolved_ns.add(n)
                resolved_citations.append(entry)

    def _validate_new_link_keys(rendered_text: str) -> dict[str, Any] | None:
        for link in citations.links(rendered_text):
            for k in link.keys():
                if is_new_card:
                    return _error_payload(
                        "CITATION_ERROR",
                        f"新建卡片还没有任何已映射材料，不能引用条目：{k}。",
                        card_id=card_id,
                        is_new_card=True,
                    )
                if k not in cur_item_by_key and k not in before_cited_keys:
                    return _error_payload("CITATION_ERROR", f"引用了不存在或不在该卡片上的材料条目：{k}。", card_id=card_id)
                if k in cur_item_by_key and cur_item_by_key[k].get("state") == "gone" and k not in before_cited_keys:
                    return _error_payload("CITATION_ERROR", f"材料条目 {k} 已失效，不能引用。", card_id=card_id)
                if k in cur_item_by_key:
                    referenced_items[k] = cur_item_by_key[k]
        return None

    if has_edits:
        if not isinstance(edits, list) or not edits:
            return None, _error_payload("VALIDATION_ERROR", "`edits` 必须是非空数组。")
        if is_new_card or not blocks:
            return None, _error_payload("VALIDATION_ERROR", "空白或新建卡片没有可编辑段落，请使用 `body_md` 写入初稿。")
        if not req_rev or req_rev != current_rev:
            return (
                None,
                _error_payload(
                    "STALE_BLOCK_NUMBERS",
                    f"卡片 {card_id} 的 `rev` 缺失或已过期，请先调用 kg_read_card 重新读取当前正文与 rev。",
                    card_id=card_id,
                    current_rev=current_rev,
                ),
            )
        replaced: set[int] = set()
        resolved_edits: list[dict[str, Any]] = []
        session_read_set = _get_session_read_blocks(ctx, card_id, current_rev)
        missing_read: list[int] = []
        for edit in edits:
            if not isinstance(edit, dict) or ("replace" in edit) == ("after" in edit):
                return None, _error_payload("VALIDATION_ERROR", "每条 edit 必须且只能包含 `after` 或 `replace`。")
            text = edit.get("markdown")
            at = edit.get("replace", edit.get("after"))
            if not isinstance(text, str) or not text.strip():
                return None, _error_payload("VALIDATION_ERROR", "每条 edit 的 `markdown` 不能为空。")
            if (
                not isinstance(at, int)
                or isinstance(at, bool)
                or not (("after" in edit and at == 0) or 1 <= at <= len(blocks))
            ):
                return None, _error_payload("VALIDATION_ERROR", f"不存在段落 B{at}（有效范围 1..{len(blocks)}）。", card_id=card_id)
            if at >= 1 and at not in session_read_set:
                missing_read.append(at)
        if missing_read:
            missing_sorted = sorted(set(missing_read))
            return (
                None,
                _error_payload(
                    "UNREAD_CARD_OVERWRITE",
                    f"卡片 {card_id} 的目标段落尚未在本会话读取（未读段落：{missing_sorted[:20]}），请先用 kg_read_card(from_block={missing_sorted[0]}) 读取后再提交。",
                    card_id=card_id,
                    missing_blocks=missing_sorted[:20],
                    next_from_block=missing_sorted[0],
                ),
            )

        for edit in edits:
            text = edit["markdown"]
            at = edit.get("replace", edit.get("after"))
            rendered_chunk, ref_list, res_cits, err = _resolve_and_render_marks(
                text.strip(),
                card_id,
                mat_initialized=mat_initialized,
                num_to_key=num_to_key,
                removed_nums=removed_nums,
                cur_item_by_key=cur_item_by_key,
                is_new_card=False,
            )
            if err:
                return None, err
            link_err = _validate_new_link_keys(rendered_chunk)
            if link_err:
                return None, link_err
            _add_resolved(res_cits)
            for ref in ref_list:
                referenced_items[key_of(ref)] = ref
            if "after" in edit:
                resolved_edits.append({"after": at, "markdown": rendered_chunk})
                continue
            block = blocks[at - 1]
            if at in replaced:
                return None, _error_payload("VALIDATION_ERROR", f"段落 B{at} 被重复替换。", card_id=card_id)
            replaced.add(at)
            old_keys = citations.cited_keys(block.markdown)
            new_keys = citations.cited_keys(rendered_chunk)
            missing_keys = sorted(old_keys - new_keys)
            if missing_keys:
                return None, _error_payload("CITATION_ERROR", f"替换段落 B{at} 丢失了原有出处：{', '.join(missing_keys)}。", card_id=card_id)
            old_leg = _legacy_links_counter(block.markdown)
            new_leg = _legacy_links_counter(rendered_chunk)
            for pair, (cnt, label) in old_leg.items():
                if new_leg.get(pair, (0, ""))[0] < cnt:
                    return None, _error_payload("CITATION_ERROR", f"替换段落 B{at} 丢失了原有链接出处：{label}。", card_id=card_id)
            if block.locked:
                touched_locked = True
            resolved_edits.append({"replace": at, "markdown": rendered_chunk})

        new_blocks = updates.apply(resolved_edits, blocks)
        rendered_new = updates.join(new_blocks)
        hand_blocks: list[str] = []
        for b in new_blocks:
            if b.locked and b.markdown.strip():
                for sub in citations.split_blocks(b.markdown)[0]:
                    if sub.strip():
                        hand_blocks.append(citations.plain(sub))

        after_map: dict[int, list[str]] = {}
        replaced_map: dict[int, str] = {}
        for ed in resolved_edits:
            md = ed["markdown"].strip()
            if "replace" in ed:
                replaced_map[ed["replace"]] = md
            else:
                after_map.setdefault(ed["after"], []).append(md)

        cursor = 1
        mapping_exact = True
        for md in after_map.get(0, []):
            cnt = _count_split_blocks(md)
            if cnt <= 0:
                mapping_exact = False
            for off in range(cnt):
                newly_written_blocks.add(cursor + off)
            cursor += cnt
        for old_n, blk in enumerate(blocks, start=1):
            if old_n in replaced_map:
                cnt = _count_split_blocks(replaced_map[old_n])
                if cnt <= 0:
                    mapping_exact = False
                elif cnt == 1:
                    old_to_new[old_n] = cursor
                    newly_written_blocks.add(cursor)
                else:
                    for off in range(cnt):
                        newly_written_blocks.add(cursor + off)
                cursor += cnt
            else:
                cnt = _count_split_blocks(blk.markdown)
                if cnt == 1:
                    old_to_new[old_n] = cursor
                else:
                    mapping_exact = False
                cursor += cnt
            for md in after_map.get(old_n, []):
                cnt = _count_split_blocks(md)
                if cnt <= 0:
                    mapping_exact = False
                for off in range(cnt):
                    newly_written_blocks.add(cursor + off)
                cursor += cnt

        expected_block_count = _count_split_blocks(rendered_new) if rendered_new else 0
        if expected_block_count != cursor - 1:
            mapping_exact = False
        if mapping_exact:
            block_number_map = [
                {"old_n": o, "new_n": n} for o, n in sorted(old_to_new.items()) if o != n
            ]
    else:
        if not isinstance(body_md, str):
            return None, _error_payload("VALIDATION_ERROR", "`body_md` 必须是字符串。")
        if not is_new_card and before_body.strip():
            if not req_rev or req_rev != current_rev:
                return (
                    None,
                    _error_payload(
                        "STALE_BLOCK_NUMBERS",
                        f"卡片 {card_id} 的 `rev` 缺失或已过期，请先在本轮调用 kg_read_card 重新读取全文与 rev。",
                        card_id=card_id,
                        current_rev=current_rev,
                    ),
                )
            non_empty_indices = {n for n, b in enumerate(blocks, start=1) if b.markdown.strip()}
            read_set = _get_turn_read_blocks(ctx, card_id, current_rev)
            if not non_empty_indices.issubset(read_set):
                missing = sorted(non_empty_indices - read_set)
                return (
                    None,
                    _error_payload(
                        "UNREAD_CARD_OVERWRITE",
                        f"卡片 {card_id} 尚未在本轮读完全部段落（未读段落：{missing[:20]}），禁止直接全文覆盖。请先用 kg_read_card(from_block={missing[0]}) 分页读完后再提交。",
                        card_id=card_id,
                        missing_blocks=missing[:20],
                        next_from_block=missing[0],
                    ),
                )
        elif not is_new_card and req_rev and req_rev != current_rev:
            return (
                None,
                _error_payload(
                    "STALE_BLOCK_NUMBERS",
                    f"卡片 {card_id} 的 `rev` 已过期，请先调用 kg_read_card 重新读取。",
                    card_id=card_id,
                    current_rev=current_rev,
                ),
            )

        rendered_new, ref_list, res_cits, err = _resolve_and_render_marks(
            body_md,
            card_id,
            mat_initialized=mat_initialized,
            num_to_key=num_to_key,
            removed_nums=removed_nums,
            cur_item_by_key=cur_item_by_key,
            is_new_card=is_new_card,
        )
        if err:
            return None, err
        link_err = _validate_new_link_keys(rendered_new)
        if link_err:
            return None, link_err
        _add_resolved(res_cits)
        for ref in ref_list:
            referenced_items[key_of(ref)] = ref

        # Check lost citations vs explicit drop_citations
        if not is_new_card and before_body.strip():
            drop_keys, drop_labels, drop_err = _normalize_drop_list(
                drop_citations,
                card_id,
                mat_initialized=mat_initialized,
                num_to_key=num_to_key,
                removed_nums=removed_nums,
            )
            if drop_err:
                return None, drop_err
            new_cited_keys = citations.cited_keys(rendered_new)
            lost_keys = sorted(before_cited_keys - new_cited_keys)
            key_labels = {
                k: link.label for link in citations.links(before_marked) for k in link.keys()
            }
            unauthorized_keys: list[str] = []
            for k in lost_keys:
                lbl = key_labels.get(k, k)
                if k in drop_keys or lbl.casefold() in drop_labels:
                    dropped_labels.append(f"{lbl} ({k})")
                else:
                    unauthorized_keys.append(f"{lbl} ({k})")
            if unauthorized_keys:
                return (
                    None,
                    _error_payload(
                        "CITATION_ERROR",
                        f"全文覆盖丢失了原有出处：{', '.join(unauthorized_keys)}。若确实要移除，请在 `drop_citations` 参数中明确列出。",
                        card_id=card_id,
                    ),
                )
            old_leg = _legacy_links_counter(before_marked)
            new_leg = _legacy_links_counter(rendered_new)
            unauthorized_leg: list[str] = []
            for pair, (cnt, label) in old_leg.items():
                if new_leg.get(pair, (0, ""))[0] < cnt:
                    if label.casefold() in drop_labels:
                        dropped_labels.append(label)
                    else:
                        unauthorized_leg.append(label)
            if unauthorized_leg:
                return (
                    None,
                    _error_payload(
                        "CITATION_ERROR",
                        f"全文覆盖丢失了原有链接出处：{', '.join(unauthorized_leg)}。若确实要移除，请在 `drop_citations` 参数中明确列出。",
                        card_id=card_id,
                    ),
                )

        # Detect touched locked blocks and preserve lock on untouched & rewritten locked blocks
        old_non_empty = [b for b in blocks if b.markdown.strip()]
        old_plains = [citations.plain(b.markdown) for b in old_non_empty]
        old_locked_plains = {citations.plain(b.markdown) for b in old_non_empty if b.locked}
        new_plains = _format_plain_block_list(rendered_new)
        new_plain_set = set(new_plains)
        hand_set: set[str] = {p for p in new_plains if p in old_locked_plains}
        if not old_locked_plains.issubset(new_plain_set):
            touched_locked = True
        if old_non_empty and new_plains:
            sm = difflib.SequenceMatcher(None, old_plains, new_plains, autojunk=False)
            for tag, a, b, c, d in sm.get_opcodes():
                if tag != "replace":
                    continue
                old_slice = old_non_empty[a:b]
                if not any(blk.locked for blk in old_slice):
                    continue
                if b - a == d - c:
                    for old_blk, new_plain in zip(old_slice, new_plains[c:d]):
                        if old_blk.locked:
                            hand_set.add(new_plain)
                elif all(blk.locked for blk in old_slice):
                    hand_set.update(new_plains[c:d])
        hand_blocks = [p for p in new_plains if p in hand_set]
        expected_block_count = _count_split_blocks(rendered_new) if rendered_new.strip() else 0

    sources = _build_sources_for_text(rendered_new, before_known, cur_item_by_key, hand_blocks)
    return {
        "card_id": card_id,
        "rendered_body": rendered_new,
        "before_body": before_body,
        "sources": sources,
        "before_sources": before_sources,
        "touched_locked": touched_locked,
        "dropped_labels": dropped_labels,
        "referenced_items": referenced_items,
        "diff": {
            "title": card_title or card_id,
            "before": before_body,
            "after": rendered_new,
        },
        "version_kind": "written",
        "write_meta": {
            "mode": "edits" if has_edits else "body_md",
            "old_rev": current_rev,
            "expected_body": rendered_new,
            "expected_block_count": expected_block_count,
            "mapping_exact": mapping_exact,
            "old_to_new": old_to_new,
            "newly_written_blocks": sorted(newly_written_blocks),
            "block_number_map": block_number_map,
            "touched_locked": touched_locked,
            "resolved_citations": resolved_citations,
            "dropped_labels": dropped_labels,
            "version_saved": rendered_new != before_body,
        },
    }, None


def _keep_sources_snapshot_for_merge(db: HeronDB, card_id: str) -> dict[str, Any] | None:
    mat = kg_runs.material_of(db)
    text = mat.text(card_id)
    if not text.body.strip():
        return None
    now = mat.items([card_id]).get(card_id, {})
    for k, entry in text.known.items():
        if not entry.get("text") and k in now:
            entry["text"] = now[k]["text"]
    return text.sources


def _check_cross_ws_write(
    ctx: AgentToolContext,
    touched_workspaces: set[str],
    guardrails: dict[str, Any],
) -> tuple[bool, bool, str | None]:
    """Return (is_cross_ws, needs_approval_for_cross_ws, error_message)."""
    other = sorted(ws for ws in touched_workspaces if ws and ws != ctx.workspace_id)
    if not other:
        return False, False, None
    mode = guardrails["cross_workspace_write_mode"]
    if mode == "disabled":
        return True, False, f"跨工作区写入已被设置禁用（目标工作区：{', '.join(other)}）。"
    if mode == "ask":
        return True, True, None
    return True, False, None


def _prepare_material_guardrails(
    ctx: AgentToolContext,
    tool_name: str,
    arguments: dict[str, Any],
) -> ToolCallPlan:
    guardrails = kg_ai.get_agent_guardrails(ctx.db)
    prepared = dict(arguments)
    if tool_name == "materials_search_items":
        cap = int(guardrails["material_search_limit"])
        raw_lim = arguments.get("limit")
        prepared["limit"] = _clamp_int(raw_lim, cap, 1, min(cap, MAT_MAX_SEARCH_LIMIT))
    elif tool_name == "materials_read_item":
        cap = int(guardrails["material_read_max_chars"])
        raw_chars = arguments.get("max_chars")
        prepared["max_chars"] = _clamp_int(
            raw_chars,
            cap,
            min(MAT_MIN_READ_CHARS, cap),
            min(cap, MAT_MAX_READ_CHARS),
        )
    return ToolCallPlan(action="run", prepared_args=prepared)


def _check_cross_ws_read_plan(
    ctx: AgentToolContext,
    tool_name: str,
    card_id: str,
    card_title: str,
    card_ws: str,
    ws_title: str,
    guardrails: dict[str, Any],
    *,
    estimated_chars: int = 0,
    explicit_max_chars: int | None = None,
) -> tuple[ToolCallPlan | None, int | None]:
    """Check cross-workspace read guardrail. Returns (blocking_plan, auto_budget_override)."""
    if card_ws == ctx.workspace_id:
        return None, None
    mode = guardrails["cross_workspace_read_mode"]
    if mode == "disabled":
        return (
            _error_plan(
                "CROSS_WORKSPACE_DISABLED",
                f"跨工作区读取已被设置禁用（卡片「{card_title}」位于「{ws_title}」）。",
                card_id=card_id,
                workspace_id=card_ws,
            ),
            None,
        )
    if mode == "always_ask":
        return (
            ToolCallPlan(
                action="approve",
                approval=ToolApprovalSpec(
                    title=f"跨工作区读取：{card_title}",
                    summary=f"将从工作区「{ws_title}」读取卡片「{card_title}」的内容（工具：{tool_name}）。",
                    risk_level="cross_workspace",
                    warnings=[f"该卡片属于其他工作区「{ws_title}」。"],
                    operations=[{"action": tool_name, "target": card_title, "risk": "cross_workspace"}],
                ),
            ),
            None,
        )
    # capped_auto
    max_cards = int(guardrails["cross_workspace_read_max_cards"])
    max_chars = int(guardrails["cross_workspace_read_max_chars"])
    used_cards: set[str] = set(ctx.turn_state.get("_kg_cross_ws_read_cards") or set())
    used_chars = int(ctx.turn_state.get("_kg_cross_ws_read_chars") or 0)
    remaining = max(0, max_chars - used_chars)

    reasons: list[str] = []
    if card_id not in used_cards and len(used_cards) >= max_cards:
        reasons.append(f"本轮跨工作区自动读取卡数已达上限（{len(used_cards)}/{max_cards}）")
    if explicit_max_chars is not None and explicit_max_chars > remaining:
        reasons.append(f"请求字符数 {explicit_max_chars} 超出本轮剩余额度（{remaining}/{max_chars}）")
    elif estimated_chars > remaining:
        reasons.append(f"预计字符数 {estimated_chars} 超出本轮剩余额度（{remaining}/{max_chars}）")

    if reasons:
        return (
            ToolCallPlan(
                action="approve",
                approval=ToolApprovalSpec(
                    title=f"跨工作区读取超限确认：{card_title}",
                    summary=f"读取工作区「{ws_title}」中的「{card_title}」超出自动读取额度。",
                    risk_level="cross_workspace",
                    warnings=reasons,
                    operations=[{"action": tool_name, "target": card_title, "risk": "cross_workspace"}],
                ),
            ),
            None,
        )
    return None, remaining


def _is_above_virtual(
    owner_id: str,
    candidate_above_id: str,
    child_edges: dict[str, set[str]],
) -> bool:
    """Return True if ``candidate_above_id`` is ``owner_id`` or an ancestor via child edges."""
    if owner_id == candidate_above_id:
        return True
    stack = [candidate_above_id]
    seen: set[str] = set()
    while stack:
        cur = stack.pop()
        if cur == owner_id:
            return True
        if cur in seen:
            continue
        seen.add(cur)
        stack.extend(child_edges.get(cur, ()))
    return False


def _dry_run_batch(
    ctx: AgentToolContext,
    summary: str,
    operations: Any,
    guardrails: dict[str, Any],
) -> ToolCallPlan:
    if not isinstance(operations, list) or not operations:
        return _error_plan("VALIDATION_ERROR", "`operations` 必须是非空数组。")

    graph = _load_graph_readonly(ctx.db)
    ws_titles = _ws_title_map(graph)
    existing_ws_ids = set(ws_titles.keys())

    # Virtual state snapshot
    v_cards: dict[str, dict[str, Any]] = {}
    v_names: dict[str, str] = {}
    v_branches: dict[str, dict[str, Any]] = {}
    child_edges: dict[str, set[str]] = {}
    for c in graph.get("cards", []):
        cid = str(c["id"])
        title = str(c["title"])
        aliases = list(c.get("aliases") or [])
        v_cards[cid] = {
            "id": cid,
            "title": title,
            "aliases": aliases,
            "workspace_id": str(c.get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID),
            "has_body": bool(c.get("has_body")),
            "is_new": False,
        }
        for name in (title, *aliases):
            norm = knowledge_store.normalize_name(name)
            if norm:
                v_names[norm] = cid
        for br in c.get("branches", []):
            bid = str(br["id"])
            cids = list(br.get("card_ids") or [])
            v_branches[bid] = {
                "id": bid,
                "card_id": cid,
                "title": str(br["title"]),
                "kind": str(br["kind"]),
                "card_ids": cids,
            }
            if br["kind"] == "child":
                child_edges.setdefault(cid, set()).update(cids)

    temp_cards: set[str] = set()
    temp_branches: set[str] = set()
    basis_card_ids: set[str] = set()
    basis_branch_ids: set[str] = set()
    basis_absent_names: set[str] = set()
    basis_material_items: dict[str, dict[str, Any]] = {}
    touched_workspaces: set[str] = set()
    meta_touched_cards: set[str] = set()
    body_op_by_card: dict[str, tuple[int, str]] = {}
    batch_write_meta: dict[str, dict[str, Any]] = {}
    prepared_ops: list[dict[str, Any]] = []
    op_summaries: list[dict[str, Any]] = []
    diffs: list[dict[str, Any]] = []
    warnings: list[str] = []
    risk: RiskLevel = "normal"

    def _touch_card_ws(cid: str) -> None:
        if cid in v_cards and not v_cards[cid]["is_new"]:
            touched_workspaces.add(v_cards[cid]["workspace_id"])
            basis_card_ids.add(cid)
        elif cid in v_cards:
            touched_workspaces.add(v_cards[cid]["workspace_id"])

    def _mark_meta_touched(cid: str) -> None:
        if cid in v_cards and not v_cards[cid]["is_new"]:
            meta_touched_cards.add(cid)

    def _register_body_op(cid: str, op_index: int, category: str) -> ToolCallPlan | None:
        existing = body_op_by_card.get(cid)
        if existing is not None:
            first_idx, first_cat = existing
            # Consecutive merges preserve all bodies in store.merge_cards_conn; only block write+write/write+merge/merge+write.
            if first_cat == "merge" and category == "merge":
                return None
            return _error_plan(
                "DUPLICATE_BODY_OP",
                f"同一变更单不能重复修改卡片 {cid} 的正文（第 {first_idx} 项与第 {op_index} 项冲突），请合并为一次修改或分单提交。",
                card_id=cid,
                first_op_index=first_idx,
                duplicate_op_index=op_index,
            )
        body_op_by_card[cid] = (op_index, category)
        return None

    def _check_names_free(card_id: str, names: list[str]) -> str | None:
        for nm in names:
            norm = knowledge_store.normalize_name(nm)
            if not norm:
                continue
            holder = v_names.get(norm)
            if holder is not None and holder != card_id:
                return f"卡片名称或别名 '{nm}' 已被占用。"
            if holder is None and card_id in temp_cards:
                basis_absent_names.add(norm)
        return None

    def _assign_names(card_id: str, title: str, aliases: list[str]) -> None:
        for k in [k for k, v in v_names.items() if v == card_id]:
            del v_names[k]
        for nm in (title, *aliases):
            norm = knowledge_store.normalize_name(nm)
            if norm:
                v_names[norm] = card_id

    for idx, raw_op in enumerate(operations):
        op_num = idx + 1
        if not isinstance(raw_op, dict):
            return _error_plan("VALIDATION_ERROR", f"第 {op_num} 项操作必须是对象。")
        kind = str(raw_op.get("op") or "").strip()
        op = dict(raw_op)

        if kind == "create_card":
            title = str(op.get("title") or "").strip()
            if not knowledge_store.normalize_name(title):
                return _error_plan("VALIDATION_ERROR", f"create_card(#{op_num}) 缺少标题。")
            aliases = [str(a).strip() for a in (op.get("aliases") or []) if str(a).strip()]
            temp_id = str(op.get("temp_id") or "").strip()
            if temp_id and (temp_id in v_cards or temp_id in temp_cards):
                return _error_plan("NAME_CONFLICT", f"重复的 temp_id：{temp_id}", temp_id=temp_id)
            vid = temp_id or f"__tmp_card_{idx}"
            target_ws = str(op.get("workspace_id") or ctx.workspace_id).strip()
            if target_ws not in existing_ws_ids:
                return _error_plan("NOT_FOUND", f"目标工作区不存在：{target_ws}", **_not_found_extra("workspace", target_ws))
            err = _check_names_free(vid, [title, *aliases])
            if err:
                return _error_plan("NAME_CONFLICT", err)
            for nm in (title, *aliases):
                norm = knowledge_store.normalize_name(nm)
                if norm:
                    basis_absent_names.add(norm)
            v_cards[vid] = {
                "id": vid,
                "title": title,
                "aliases": aliases,
                "workspace_id": target_ws,
                "has_body": False,
                "is_new": True,
            }
            if temp_id:
                temp_cards.add(temp_id)
            _assign_names(vid, title, aliases)
            touched_workspaces.add(target_ws)
            op_out: dict[str, Any] = {
                "op": "create_card",
                "title": title,
                "aliases": aliases,
                "workspace_id": target_ws,
            }
            if temp_id:
                op_out["temp_id"] = temp_id
            raw_body = op.get("body_md") or op.get("body")
            if raw_body is not None and str(raw_body).strip():
                b_plan, b_err = _prepare_body_write(
                    ctx.db, ctx, vid, body_md=str(raw_body), is_new_card=True, card_title=title
                )
                if b_err:
                    return ToolCallPlan(action="error", error=_dump(b_err))
                assert b_plan is not None
                dup_plan = _register_body_op(vid, op_num, "write")
                if dup_plan is not None:
                    return dup_plan
                op_out["body_md"] = b_plan["rendered_body"]
                op_out["sources"] = b_plan["sources"]
                v_cards[vid]["has_body"] = True
                diffs.append(b_plan["diff"])
            prepared_ops.append(op_out)
            op_summaries.append({"action": "create_card", "target": title, "summary": f"工作区：{ws_titles.get(target_ws, target_ws)}"})

        elif kind == "update_card_meta":
            cid = str(op.get("card_id") or "").strip()
            if cid not in v_cards:
                return _error_plan("NOT_FOUND", f"update_card_meta: 卡片不存在 {cid}", **_not_found_extra("card", cid))
            title = str(op.get("title") or "").strip()
            if not knowledge_store.normalize_name(title):
                return _error_plan("VALIDATION_ERROR", f"update_card_meta({cid}) 缺少标题。", card_id=cid)
            aliases = [str(a).strip() for a in (op.get("aliases") or []) if str(a).strip()]
            err = _check_names_free(cid, [title, *aliases])
            if err:
                return _error_plan("NAME_CONFLICT", err, card_id=cid)
            _touch_card_ws(cid)
            _mark_meta_touched(cid)
            old_title = v_cards[cid]["title"]
            v_cards[cid]["title"] = title
            v_cards[cid]["aliases"] = aliases
            _assign_names(cid, title, aliases)
            prepared_ops.append({"op": "update_card_meta", "card_id": cid, "title": title, "aliases": aliases})
            op_summaries.append({"action": "update_card_meta", "target": title, "summary": f"{old_title} → {title}"})

        elif kind == "write_card_body":
            cid = str(op.get("card_id") or "").strip()
            if cid not in v_cards:
                return _error_plan("NOT_FOUND", f"write_card_body: 卡片不存在 {cid}", **_not_found_extra("card", cid))
            dup_plan = _register_body_op(cid, op_num, "write")
            if dup_plan is not None:
                return dup_plan
            _touch_card_ws(cid)
            b_plan, b_err = _prepare_body_write(
                ctx.db,
                ctx,
                cid,
                edits=op.get("edits"),
                body_md=op.get("body_md"),
                drop_citations=op.get("drop_citations"),
                rev=op.get("rev"),
                is_new_card=v_cards[cid]["is_new"],
                card_title=v_cards[cid]["title"],
            )
            if b_err:
                return ToolCallPlan(action="error", error=_dump(b_err))
            assert b_plan is not None
            basis_material_items.update(b_plan["referenced_items"])
            v_cards[cid]["has_body"] = bool(b_plan["rendered_body"].strip())
            op_risk: RiskLevel = "normal"
            if b_plan["touched_locked"]:
                op_risk = "locked_override"
                risk = _max_risk(risk, "locked_override")
                warnings.append(f"将修改卡片「{v_cards[cid]['title']}」的手写/锁定段落（批准后仍保持锁定）。")
            if b_plan["dropped_labels"]:
                warnings.append(f"卡片「{v_cards[cid]['title']}」将移除出处：{', '.join(b_plan['dropped_labels'])}。")
            diffs.append(b_plan["diff"])
            batch_write_meta[str(len(prepared_ops))] = b_plan["write_meta"]
            prepared_ops.append(
                {
                    "op": "write_card_body",
                    "card_id": cid,
                    "body_md": b_plan["rendered_body"],
                    "sources": b_plan["sources"],
                    "before": b_plan["before_sources"],
                    "version_kind": b_plan["version_kind"],
                }
            )
            op_summaries.append({"action": "write_card_body", "target": v_cards[cid]["title"], "risk": op_risk})

        elif kind == "create_branch":
            owner_id = str(op.get("card_id") or op.get("owner_id") or "").strip()
            if owner_id not in v_cards:
                return _error_plan("NOT_FOUND", f"create_branch: 卡片不存在 {owner_id}", **_not_found_extra("card", owner_id))
            btitle = str(op.get("title") or "").strip()
            if not knowledge_store.normalize_name(btitle):
                return _error_plan("VALIDATION_ERROR", f"create_branch({owner_id}) 缺少分支标题。", card_id=owner_id)
            bkind = str(op.get("kind") or "child")
            if bkind not in knowledge_store.BRANCH_KINDS:
                return _error_plan("VALIDATION_ERROR", f"未知分支类型：{bkind}")
            if any(b["card_id"] == owner_id and b["title"] == btitle for b in v_branches.values()):
                return _error_plan("NAME_CONFLICT", f"卡片「{v_cards[owner_id]['title']}」已有同名分支 '{btitle}'。", card_id=owner_id)
            temp_id = str(op.get("temp_id") or "").strip()
            if temp_id and (temp_id in v_branches or temp_id in temp_branches):
                return _error_plan("NAME_CONFLICT", f"重复的分支 temp_id：{temp_id}", temp_id=temp_id)
            bid = temp_id or f"__tmp_br_{idx}"
            if temp_id:
                temp_branches.add(temp_id)
            _touch_card_ws(owner_id)
            _mark_meta_touched(owner_id)
            v_branches[bid] = {"id": bid, "card_id": owner_id, "title": btitle, "kind": bkind, "card_ids": []}
            op_out = {"op": "create_branch", "card_id": owner_id, "title": btitle, "kind": bkind}
            if temp_id:
                op_out["temp_id"] = temp_id
            prepared_ops.append(op_out)
            op_summaries.append({"action": "create_branch", "target": f"{v_cards[owner_id]['title']} / {btitle}", "summary": bkind})

        elif kind == "update_branch":
            bid = str(op.get("branch_id") or "").strip()
            if bid not in v_branches:
                return _error_plan("NOT_FOUND", f"update_branch: 分支不存在 {bid}", **_not_found_extra("branch", bid))
            br = v_branches[bid]
            owner_id = br["card_id"]
            if bid not in temp_branches:
                basis_branch_ids.add(bid)
            _touch_card_ws(owner_id)
            _mark_meta_touched(owner_id)
            new_title = str(op["title"]).strip() if op.get("title") is not None else None
            new_kind = str(op["kind"]) if op.get("kind") is not None else None
            if new_title is None and new_kind is None:
                return _error_plan("VALIDATION_ERROR", f"update_branch({bid}) 无可更新字段。", branch_id=bid)
            if new_title is not None:
                if not knowledge_store.normalize_name(new_title):
                    return _error_plan("VALIDATION_ERROR", "分支标题不能为空。", branch_id=bid)
                if any(b["card_id"] == owner_id and b["title"] == new_title and b["id"] != bid for b in v_branches.values()):
                    return _error_plan("NAME_CONFLICT", f"已有同名分支 '{new_title}'。", card_id=owner_id)
            if new_kind is not None:
                if new_kind not in knowledge_store.BRANCH_KINDS:
                    return _error_plan("VALIDATION_ERROR", f"未知分支类型：{new_kind}")
                if new_kind == "child" and br["kind"] != "child":
                    for item_id in br["card_ids"]:
                        if _is_above_virtual(owner_id, item_id, child_edges):
                            return _error_plan(
                                "CYCLE_DETECTED",
                                f"切换为 child 会导致成环：{owner_id} ↔ {item_id}",
                                owner_id=owner_id,
                                card_id=item_id,
                            )
                    child_edges.setdefault(owner_id, set()).update(br["card_ids"])
                elif new_kind == "related" and br["kind"] == "child":
                    for item_id in br["card_ids"]:
                        other_child = any(
                            b["id"] != bid and b["card_id"] == owner_id and b["kind"] == "child" and item_id in b["card_ids"]
                            for b in v_branches.values()
                        )
                        if not other_child:
                            child_edges.get(owner_id, set()).discard(item_id)
            if new_title is not None:
                br["title"] = new_title
            if new_kind is not None:
                br["kind"] = new_kind
            prepared_ops.append({"op": "update_branch", "branch_id": bid, "title": new_title, "kind": new_kind})
            op_summaries.append({"action": "update_branch", "target": br["title"], "summary": new_kind or ""})

        elif kind == "reorder_branches":
            owner_id = str(op.get("card_id") or op.get("owner_id") or "").strip()
            if owner_id not in v_cards:
                return _error_plan("NOT_FOUND", f"reorder_branches: 卡片不存在 {owner_id}", **_not_found_extra("card", owner_id))
            req_ids = [str(b).strip() for b in (op.get("branch_ids") or [])]
            owned = [b["id"] for b in v_branches.values() if b["card_id"] == owner_id]
            if len(req_ids) != len(set(req_ids)) or set(req_ids) != set(owned):
                return _error_plan("VALIDATION_ERROR", "reorder_branches 的 branch_ids 必须完整匹配该卡片的分支。", card_id=owner_id)
            _touch_card_ws(owner_id)
            _mark_meta_touched(owner_id)
            prepared_ops.append({"op": "reorder_branches", "card_id": owner_id, "branch_ids": req_ids})
            op_summaries.append({"action": "reorder_branches", "target": v_cards[owner_id]["title"]})

        elif kind == "delete_branch":
            bid = str(op.get("branch_id") or "").strip()
            if bid not in v_branches:
                return _error_plan("NOT_FOUND", f"delete_branch: 分支不存在 {bid}", **_not_found_extra("branch", bid))
            br = v_branches[bid]
            owner_id = br["card_id"]
            if bid not in temp_branches:
                basis_branch_ids.add(bid)
            _touch_card_ws(owner_id)
            _mark_meta_touched(owner_id)
            if br["kind"] == "child":
                for item_id in br["card_ids"]:
                    other_child = any(
                        b["id"] != bid and b["card_id"] == owner_id and b["kind"] == "child" and item_id in b["card_ids"]
                        for b in v_branches.values()
                    )
                    if not other_child:
                        child_edges.get(owner_id, set()).discard(item_id)
            del v_branches[bid]
            risk = _max_risk(risk, "destructive")
            warnings.append(f"删除分支「{br['title']}」不能撤销（分支内卡片本身会保留）。")
            prepared_ops.append({"op": "delete_branch", "branch_id": bid})
            op_summaries.append({"action": "delete_branch", "target": br["title"], "risk": "destructive"})

        elif kind == "place_card":
            owner_id = str(op.get("owner_id") or "").strip()
            if owner_id not in v_cards:
                return _error_plan("NOT_FOUND", f"place_card: 上级卡片不存在 {owner_id}", **_not_found_extra("card", owner_id))
            cid = str(op.get("card_id") or "").strip()
            if cid not in v_cards:
                return _error_plan("NOT_FOUND", f"place_card: 目标卡片不存在 {cid}", **_not_found_extra("card", cid))
            if cid == owner_id:
                return _error_plan("CYCLE_DETECTED", "不能将卡片放入自身分支。", owner_id=owner_id, card_id=cid)
            bid = str(op.get("branch_id") or "").strip()
            btitle = str(op.get("branch_title") or "").strip()
            bkind = str(op.get("kind") or "child")
            if bkind not in knowledge_store.BRANCH_KINDS:
                return _error_plan("VALIDATION_ERROR", f"未知分支类型：{bkind}")
            if bid:
                if bid not in v_branches or v_branches[bid]["card_id"] != owner_id:
                    return _error_plan("VALIDATION_ERROR", f"place_card: 分支 {bid} 不属于卡片 {owner_id}。", owner_id=owner_id, branch_id=bid)
                bkind = v_branches[bid]["kind"]
                target_br = v_branches[bid]
            else:
                if not knowledge_store.normalize_name(btitle):
                    return _error_plan("VALIDATION_ERROR", "place_card 必须提供 branch_id 或 branch_title。")
                existing_br = next((b for b in v_branches.values() if b["card_id"] == owner_id and b["title"] == btitle), None)
                if existing_br:
                    if existing_br["kind"] != bkind:
                        return _error_plan("NAME_CONFLICT", f"分支 '{btitle}' 已存在且类型为 {existing_br['kind']}。", owner_id=owner_id)
                    target_br = existing_br
                else:
                    nbid = f"__tmp_place_br_{idx}"
                    target_br = {"id": nbid, "card_id": owner_id, "title": btitle, "kind": bkind, "card_ids": []}
                    v_branches[nbid] = target_br
            if bkind == "child" and _is_above_virtual(owner_id, cid, child_edges):
                return _error_plan(
                    "CYCLE_DETECTED",
                    f"放置会形成上下级循环：{v_cards[cid]['title']} 已在 {v_cards[owner_id]['title']} 上方。",
                    owner_id=owner_id,
                    card_id=cid,
                )
            from_bid = str(op.get("from_branch_id") or "").strip()
            if from_bid and from_bid != target_br["id"]:
                if from_bid not in v_branches:
                    return _error_plan("NOT_FOUND", f"from_branch_id 不存在：{from_bid}", **_not_found_extra("branch", from_bid))
                fbr = v_branches[from_bid]
                if cid in fbr["card_ids"]:
                    fbr["card_ids"].remove(cid)
                if fbr["kind"] == "child":
                    child_edges.get(fbr["card_id"], set()).discard(cid)
                _touch_card_ws(fbr["card_id"])
                _mark_meta_touched(fbr["card_id"])
            if cid not in target_br["card_ids"]:
                target_br["card_ids"].append(cid)
            if bkind == "child":
                child_edges.setdefault(owner_id, set()).add(cid)
            _touch_card_ws(owner_id)
            _mark_meta_touched(owner_id)
            if not v_cards[cid]["is_new"]:
                basis_card_ids.add(cid)
            prepared_ops.append(
                {
                    "op": "place_card",
                    "owner_id": owner_id,
                    "card_id": cid,
                    "branch_id": bid,
                    "branch_title": btitle,
                    "kind": bkind,
                    "from_branch_id": from_bid,
                }
            )
            op_summaries.append({"action": "place_card", "target": f"{v_cards[owner_id]['title']} › {v_cards[cid]['title']}"})

        elif kind == "remove_from_branch":
            bid = str(op.get("branch_id") or "").strip()
            cid = str(op.get("card_id") or "").strip()
            if bid not in v_branches:
                return _error_plan("NOT_FOUND", f"remove_from_branch: 分支不存在 {bid}", **_not_found_extra("branch", bid))
            br = v_branches[bid]
            if bid not in temp_branches:
                basis_branch_ids.add(bid)
            _touch_card_ws(br["card_id"])
            _mark_meta_touched(br["card_id"])
            if cid in br["card_ids"]:
                br["card_ids"].remove(cid)
                if br["kind"] == "child":
                    child_edges.get(br["card_id"], set()).discard(cid)
            prepared_ops.append({"op": "remove_from_branch", "branch_id": bid, "card_id": cid})
            op_summaries.append({"action": "remove_from_branch", "target": br["title"]})

        elif kind == "move_card_workspace":
            cid = str(op.get("card_id") or "").strip()
            target_ws = str(op.get("target_workspace_id") or "").strip()
            if cid not in v_cards:
                return _error_plan("NOT_FOUND", f"move_card_workspace: 卡片不存在 {cid}", **_not_found_extra("card", cid))
            if target_ws not in existing_ws_ids:
                return _error_plan("NOT_FOUND", f"目标工作区不存在：{target_ws}", **_not_found_extra("workspace", target_ws))
            _touch_card_ws(cid)
            _mark_meta_touched(cid)
            touched_workspaces.add(target_ws)
            old_ws = v_cards[cid]["workspace_id"]
            v_cards[cid]["workspace_id"] = target_ws
            prepared_ops.append({"op": "move_card_workspace", "card_id": cid, "target_workspace_id": target_ws})
            op_summaries.append(
                {
                    "action": "move_card_workspace",
                    "target": v_cards[cid]["title"],
                    "summary": f"{ws_titles.get(old_ws, old_ws)} → {ws_titles.get(target_ws, target_ws)}",
                    "risk": "cross_workspace" if target_ws != ctx.workspace_id or old_ws != ctx.workspace_id else "normal",
                }
            )

        elif kind == "merge_cards":
            src = str(op.get("source_id") or "").strip()
            dst = str(op.get("target_id") or "").strip()
            if src not in v_cards:
                return _error_plan("NOT_FOUND", f"merge_cards: 源卡片不存在 {src}", **_not_found_extra("card", src))
            if dst not in v_cards:
                return _error_plan("NOT_FOUND", f"merge_cards: 目标卡片不存在 {dst}", **_not_found_extra("card", dst))
            if src == dst:
                return _error_plan("VALIDATION_ERROR", "不能将卡片合并到自身。", card_id=src)
            for mcid in (src, dst):
                dup_plan = _register_body_op(mcid, op_num, "merge")
                if dup_plan is not None:
                    return dup_plan
            _touch_card_ws(src)
            _touch_card_ws(dst)
            keep_sources: dict[str, Any] = {}
            for mid in (src, dst):
                if not v_cards[mid]["is_new"]:
                    snap = _keep_sources_snapshot_for_merge(ctx.db, mid)
                    if snap is not None:
                        keep_sources[mid] = snap
            # Simulate merge edges in memory for subsequent cycle checks
            for br in list(v_branches.values()):
                if src in br["card_ids"]:
                    br["card_ids"] = [dst if x == src else x for x in br["card_ids"]]
                    br["card_ids"] = list(dict.fromkeys(br["card_ids"]))
                    if br["kind"] == "child":
                        child_edges.get(br["card_id"], set()).discard(src)
                        child_edges.setdefault(br["card_id"], set()).add(dst)
                if br["card_id"] == src:
                    br["card_id"] = dst
            if src in child_edges:
                child_edges.setdefault(dst, set()).update(child_edges.pop(src))
            child_edges.get(dst, set()).discard(dst)
            for item_id in child_edges.get(dst, set()):
                if _is_above_virtual(dst, item_id, child_edges):
                    return _error_plan(
                        "CYCLE_DETECTED",
                        "这两张卡片处于同一上下级路径中，合并会成环。",
                        source_id=src,
                        target_id=dst,
                    )
            risk = _max_risk(risk, "destructive")
            warnings.append(f"合并「{v_cards[src]['title']}」→「{v_cards[dst]['title']}」不能撤销；两张卡片的旧短文会保留在历史版本中。")
            prepared_ops.append({"op": "merge_cards", "source_id": src, "target_id": dst, "keep_sources": keep_sources})
            op_summaries.append(
                {
                    "action": "merge_cards",
                    "target": f"{v_cards[src]['title']} → {v_cards[dst]['title']}",
                    "risk": "destructive",
                }
            )
            del v_cards[src]

        elif kind == "delete_card":
            cid = str(op.get("card_id") or "").strip()
            if cid not in v_cards:
                return _error_plan("NOT_FOUND", f"delete_card: 卡片不存在 {cid}", **_not_found_extra("card", cid))
            title = v_cards[cid]["title"]
            _touch_card_ws(cid)
            risk = _max_risk(risk, "destructive")
            warnings.append(f"删除卡片「{title}」会连同历史版本一起删除；重启应用前可以撤销。")
            for bid in [k for k, b in v_branches.items() if b["card_id"] == cid]:
                del v_branches[bid]
            for b in v_branches.values():
                if cid in b["card_ids"]:
                    b["card_ids"].remove(cid)
            child_edges.pop(cid, None)
            for s in child_edges.values():
                s.discard(cid)
            for k in [k for k, v in v_names.items() if v == cid]:
                del v_names[k]
            del v_cards[cid]
            prepared_ops.append({"op": "delete_card", "card_id": cid})
            op_summaries.append({"action": "delete_card", "target": title, "risk": "destructive"})

        else:
            return _error_plan("VALIDATION_ERROR", f"不支持的批量操作类型：{kind}")

    is_cross_ws, _, cross_err = _check_cross_ws_write(ctx, touched_workspaces, guardrails)
    if cross_err:
        return _error_plan(
            "CROSS_WORKSPACE_DISABLED",
            cross_err,
            workspace_ids=sorted(w for w in touched_workspaces if w and w != ctx.workspace_id),
        )
    if is_cross_ws:
        risk = _max_risk(risk, "cross_workspace")
        other_names = [ws_titles.get(w, w) for w in sorted(touched_workspaces) if w != ctx.workspace_id]
        warnings.insert(0, f"此变更单将跨工作区写入：{', '.join(other_names)}。")

    basis = _capture_basis(
        ctx.db,
        card_ids=basis_card_ids,
        branch_ids=basis_branch_ids,
        absent_names=basis_absent_names,
        material_items=basis_material_items,
    )
    prepared_payload: dict[str, Any] = {"summary": summary, "operations": prepared_ops}
    if batch_write_meta:
        prepared_payload["_batch_write_meta"] = batch_write_meta
    if meta_touched_cards:
        prepared_payload["_meta_touched_cards"] = sorted(meta_touched_cards)
    return ToolCallPlan(
        action="approve",
        approval=ToolApprovalSpec(
            title=f"确认批量变更：{summary or f'{len(prepared_ops)} 项操作'}",
            summary=summary or f"共 {len(prepared_ops)} 项图谱操作，将在单个事务内原子执行。",
            risk_level=risk,
            warnings=list(dict.fromkeys(warnings)),
            operations=op_summaries,
            diffs=diffs,
            details={"operation_count": len(prepared_ops)},
        ),
        prepared_args=prepared_payload,
        basis=basis,
    )


def _parse_strict_int(raw: Any, default: int, field_name: str, *, min_value: int = 0) -> tuple[int, dict[str, Any] | None]:
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return default, None
    if isinstance(raw, bool):
        return default, _error_payload("VALIDATION_ERROR", f"{field_name} 必须是整数。")
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default, _error_payload("VALIDATION_ERROR", f"{field_name} 必须是整数。")
    if val < min_value:
        return default, _error_payload("VALIDATION_ERROR", f"{field_name} 必须 >= {min_value}。")
    return val, None


def _check_split_item_number(
    raw_n: int,
    card_id: str,
    *,
    mat_initialized: bool,
    num_to_key: dict[int, str],
    removed_nums: set[int],
    cur_by_key: dict[str, dict[str, Any]],
    context_label: str,
) -> tuple[str | None, dict[str, Any] | None]:
    if not mat_initialized:
        return None, _error_payload(
            "STALE_ITEM_NUMBERS",
            f"本会话尚未建立卡片 {card_id} 的材料编号表，请先调用 kg_get_card_materials 或 kg_read_card 重新读取材料编号。",
            card_id=card_id,
            invalid_numbers=[raw_n],
        )
    if raw_n in removed_nums:
        return None, _error_payload(
            "STALE_ITEM_NUMBERS",
            f"{context_label} 中的材料编号 [#{raw_n}] 已从卡片移走并作废，不会复用；请重新调用 kg_get_card_materials 或 kg_read_card 获取当前编号。",
            card_id=card_id,
            invalid_numbers=[raw_n],
        )
    key = num_to_key.get(raw_n)
    if not key:
        return None, _error_payload(
            "CITATION_ERROR",
            f"{context_label} 中的材料编号 [#{raw_n}] 不存在。",
            card_id=card_id,
            invalid_numbers=[raw_n],
        )
    item = cur_by_key.get(key)
    if item is None or item.get("state") == "gone":
        return None, _error_payload(
            "STALE_ITEM_NUMBERS",
            f"{context_label} 中的材料条目 {key}（[#{raw_n}]）已失效或不在该卡片上，请重新调用 kg_get_card_materials 或 kg_read_card 获取当前编号。",
            card_id=card_id,
            invalid_numbers=[raw_n],
        )
    return key, None


def prepare_tool_call(
    ctx: AgentToolContext,
    tool_name: str,
    arguments: dict[str, Any],
    policy: str,
) -> ToolCallPlan | None:
    if tool_name in ("materials_search_items", "materials_read_item"):
        return _prepare_material_guardrails(ctx, tool_name, arguments)
    if tool_name not in KG_TOOL_NAMES:
        return None

    guardrails = kg_ai.get_agent_guardrails(ctx.db)
    graph = _load_graph_readonly(ctx.db)
    cards = _card_map(graph)
    branches = _branch_owner_map(graph)
    ws_titles = _ws_title_map(graph)
    existing_ws_ids = set(ws_titles.keys())

    # ---- read tools ----
    if tool_name == "kg_list_workspaces":
        return ToolCallPlan(action="run", prepared_args=dict(arguments))

    if tool_name == "kg_search_cards":
        query = str(arguments.get("query") or "").strip()
        if not query:
            return _error_plan("VALIDATION_ERROR", "query 不能为空。")
        scope = str(arguments.get("scope") or "current").strip()
        target_ws = str(arguments.get("workspace_id") or "").strip()
        is_cross = scope == "all" or (bool(target_ws) and target_ws != ctx.workspace_id)
        if is_cross and not guardrails["cross_workspace_search_enabled"]:
            return _error_plan("CROSS_WORKSPACE_DISABLED", "跨工作区搜索已被设置禁用。")
        prepared = dict(arguments)
        if is_cross:
            cap = int(guardrails["cross_workspace_search_limit"])
            prepared["limit"] = _clamp_int(arguments.get("limit"), cap, 1, cap)
        else:
            prepared["limit"] = _clamp_int(arguments.get("limit"), DEFAULT_SEARCH_LIMIT, 1, 50)
        return ToolCallPlan(action="run", prepared_args=prepared)

    if tool_name == "kg_get_card_neighborhood":
        card_id = str(arguments.get("card_id") or "").strip()
        if card_id not in cards:
            return _error_plan("NOT_FOUND", f"卡片不存在：{card_id}", **_not_found_extra("card", card_id))
        return ToolCallPlan(action="run", prepared_args={"card_id": card_id})

    if tool_name in ("kg_read_card", "kg_get_card_materials", "kg_list_card_versions"):
        card_id = str(arguments.get("card_id") or "").strip()
        if card_id not in cards:
            return _error_plan("NOT_FOUND", f"卡片不存在：{card_id}", **_not_found_extra("card", card_id))
        card = cards[card_id]
        card_ws = str(card.get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID)
        ws_title = ws_titles.get(card_ws, card_ws)
        prepared = dict(arguments)
        prepared["card_id"] = card_id

        if tool_name == "kg_read_card":
            has_explicit_from = arguments.get("from_block") is not None and str(arguments.get("from_block")).strip() != ""
            from_block, fb_err = _parse_strict_int(arguments.get("from_block"), 1, "from_block", min_value=1)
            if fb_err:
                return ToolCallPlan(action="error", error=_dump(fb_err))
            char_offset, co_err = _parse_strict_int(arguments.get("char_offset"), 0, "char_offset", min_value=0)
            if co_err:
                return ToolCallPlan(action="error", error=_dump(co_err))
            if char_offset > 0 and not has_explicit_from:
                return _error_plan("VALIDATION_ERROR", "使用 char_offset 续读时必须同时传入 from_block。")
            version_id = str(arguments.get("version_id") or "").strip()
            prepared["from_block"] = from_block
            prepared["char_offset"] = char_offset
            if version_id:
                prepared["version_id"] = version_id
                ver = knowledge_store.get_version(ctx.db, card_id, version_id)
                if ver is None:
                    return _error_plan("NOT_FOUND", f"历史版本不存在：{version_id}", **_not_found_extra("version", version_id))
                blocks_for_est = _blocks_from_version(ver)
            else:
                mat = kg_runs.material_of(ctx.db)
                btext = mat.text(card_id)
                blocks_for_est = updates.split(btext) if btext.body.strip() else []
            non_empty_est = [(n, b) for n, b in enumerate(blocks_for_est, start=1) if b.markdown.strip()]
            first_blk = next(((n, b) for n, b in non_empty_est if n >= from_block), None)
            first_shown_len = 0
            if first_blk is not None:
                if version_id:
                    _, _, est_k2n, _ = _get_session_material_numbers(ctx, card_id)
                else:
                    mat_init, _, est_k2n, _ = _get_session_material_numbers(ctx, card_id)
                    if not mat_init:
                        est_items, _, _, _ = _card_material_snapshot(ctx.db, card_id)
                        est_k2n = {key_of(it): idx for idx, it in enumerate(est_items, start=1)}
                first_shown_len = len(updates.shown(first_blk[1].markdown, est_k2n))
            if char_offset > 0:
                if first_blk is None or first_blk[0] != from_block or char_offset >= first_shown_len:
                    return _error_plan(
                        "VALIDATION_ERROR",
                        f"char_offset={char_offset} 超出段落 B{from_block} 范围或段落不存在。",
                        card_id=card_id,
                    )
            if card_ws != ctx.workspace_id:
                raw_max = arguments.get("max_chars")
                explicit_max: int | None = None
                if raw_max is not None and str(raw_max).strip() != "":
                    explicit_max, m_err = _parse_strict_int(raw_max, MAX_READ_BLOCKS_CHARS, "max_chars", min_value=1)
                    if m_err:
                        return ToolCallPlan(action="error", error=_dump(m_err))
                est_chars = max(0, first_shown_len - char_offset) if first_blk else 0
                block_plan, budget = _check_cross_ws_read_plan(
                    ctx, tool_name, card_id, card["title"], card_ws, ws_title, guardrails,
                    estimated_chars=est_chars, explicit_max_chars=explicit_max,
                )
                if block_plan is not None:
                    prepared["_cross_ws_approved"] = True
                    block_plan.prepared_args = prepared
                    return block_plan
                if budget is not None and explicit_max is None and budget >= 1:
                    prepared["max_chars"] = budget

        elif tool_name == "kg_get_card_materials":
            from_item, fi_err = _parse_strict_int(arguments.get("from_item"), 1, "from_item", min_value=1)
            if fi_err:
                return ToolCallPlan(action="error", error=_dump(fi_err))
            mode = str(arguments.get("mode") or "full").strip()
            if mode not in _VALID_MATERIAL_MODES:
                return _error_plan("VALIDATION_ERROR", f"无效的 mode：{mode}（可选 full / compact）。")
            state = str(arguments.get("state") or "all").strip()
            if state not in _VALID_MATERIAL_STATES:
                return _error_plan("VALIDATION_ERROR", f"无效的 state：{state}。")
            raw_lim = arguments.get("limit")
            limit_val: int | None = None
            if raw_lim is not None and str(raw_lim).strip() != "":
                limit_val, l_err = _parse_strict_int(raw_lim, 1, "limit", min_value=1)
                if l_err:
                    return ToolCallPlan(action="error", error=_dump(l_err))
            raw_max = arguments.get("max_chars")
            explicit_max = None
            if raw_max is not None and str(raw_max).strip() != "":
                explicit_max, mc_err = _parse_strict_int(raw_max, SAFE_TOOL_JSON_CHARS, "max_chars", min_value=1)
                if mc_err:
                    return ToolCallPlan(action="error", error=_dump(mc_err))
            prepared["from_item"] = from_item
            prepared["mode"] = mode
            prepared["state"] = state
            if limit_val is not None:
                prepared["limit"] = limit_val
            if explicit_max is not None:
                prepared["max_chars"] = explicit_max

            if card_ws != ctx.workspace_id:
                items_list, _, _, _ = _card_material_snapshot(ctx.db, card_id)
                matched = items_list if state == "all" else [it for it in items_list if it.get("state") == state]
                sliced = matched[from_item - 1 :]
                if limit_val is not None:
                    sliced = sliced[:limit_val]
                if mode == "compact":
                    raw_est = sum(len(_compact_preview(it.get("text"))) + 60 for it in sliced)
                else:
                    raw_est = sum(len(str(it.get("text") or "")) + 80 for it in sliced)
                est_chars = min(raw_est, explicit_max) if explicit_max is not None else raw_est
                block_plan, budget = _check_cross_ws_read_plan(
                    ctx, tool_name, card_id, card["title"], card_ws, ws_title, guardrails,
                    estimated_chars=est_chars, explicit_max_chars=explicit_max,
                )
                if block_plan is not None:
                    prepared["_cross_ws_approved"] = True
                    block_plan.prepared_args = prepared
                    return block_plan
                if budget is not None and explicit_max is None and budget >= 1:
                    prepared["max_chars"] = budget

        else:
            from_index, idx_err = _parse_strict_int(arguments.get("from_index"), 1, "from_index", min_value=1)
            if idx_err:
                return ToolCallPlan(action="error", error=_dump(idx_err))
            prepared["from_index"] = from_index
            if card_ws != ctx.workspace_id:
                versions = knowledge_store.list_versions(ctx.db, card_id)[from_index - 1 :]
                est_chars = sum(min(VERSION_PREVIEW_CHARS, len(str(v.get("body") or ""))) + 80 for v in versions)
                block_plan, _ = _check_cross_ws_read_plan(
                    ctx, tool_name, card_id, card["title"], card_ws, ws_title, guardrails,
                    estimated_chars=est_chars,
                )
                if block_plan is not None:
                    prepared["_cross_ws_approved"] = True
                    block_plan.prepared_args = prepared
                    return block_plan

        if policy == "ask":
            return ToolCallPlan(
                action="approve",
                approval=ToolApprovalSpec(
                    title=f"确认执行：{tool_name}",
                    summary=f"读取卡片「{card['title']}」",
                    risk_level="normal",
                    operations=[{"action": tool_name, "target": card["title"]}],
                ),
                prepared_args=prepared,
            )
        return ToolCallPlan(action="run", prepared_args=prepared)

    # ---- single-point write tools ----
    if tool_name == "kg_create_card":
        title = str(arguments.get("title") or "").strip()
        if not knowledge_store.normalize_name(title):
            return _error_plan("VALIDATION_ERROR", "卡片标题不能为空。")
        aliases = [str(a).strip() for a in (arguments.get("aliases") or []) if str(a).strip()]
        target_ws = str(arguments.get("workspace_id") or ctx.workspace_id).strip()
        if target_ws not in existing_ws_ids:
            return _error_plan("NOT_FOUND", f"目标工作区不存在：{target_ws}", **_not_found_extra("workspace", target_ws))
        with ctx.db.connect() as conn:
            for nm in (title, *aliases):
                if knowledge_store._find_id(conn, nm) is not None:
                    return _error_plan("NAME_CONFLICT", f"卡片名称或别名 '{nm}' 已存在。")
        owner_id = str(arguments.get("owner_id") or "").strip()
        branch_id = str(arguments.get("branch_id") or "").strip()
        branch_title = str(arguments.get("branch_title") or "").strip()
        branch_kind = str(arguments.get("branch_kind") or "child")
        if branch_kind not in knowledge_store.BRANCH_KINDS:
            return _error_plan("VALIDATION_ERROR", f"未知分支类型：{branch_kind}")
        touched_ws = {target_ws}
        basis_cards: set[str] = set()
        basis_branches: set[str] = set()
        if owner_id:
            if owner_id not in cards:
                return _error_plan("NOT_FOUND", f"上级卡片不存在：{owner_id}", **_not_found_extra("card", owner_id))
            touched_ws.add(str(cards[owner_id].get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID))
            basis_cards.add(owner_id)
            if branch_id:
                if branch_id not in branches or branches[branch_id][0]["id"] != owner_id:
                    return _error_plan("VALIDATION_ERROR", f"分支 {branch_id} 不属于卡片 {owner_id}。", owner_id=owner_id, branch_id=branch_id)
                basis_branches.add(branch_id)
            elif not knowledge_store.normalize_name(branch_title):
                return _error_plan("VALIDATION_ERROR", "指定 owner_id 时必须提供 branch_id 或 branch_title。")
        is_cross, cross_ask, cross_err = _check_cross_ws_write(ctx, touched_ws, guardrails)
        if cross_err:
            return _error_plan(
                "CROSS_WORKSPACE_DISABLED",
                cross_err,
                workspace_ids=sorted(w for w in touched_ws if w and w != ctx.workspace_id),
            )
        prepared = {
            "title": title,
            "aliases": aliases,
            "workspace_id": target_ws,
            "owner_id": owner_id,
            "branch_id": branch_id,
            "branch_title": branch_title,
            "branch_kind": branch_kind,
        }
        diffs: list[dict[str, Any]] = []
        raw_body = arguments.get("body_md")
        if raw_body is not None and str(raw_body).strip():
            b_plan, b_err = _prepare_body_write(
                ctx.db, ctx, "__new__", body_md=str(raw_body), is_new_card=True, card_title=title
            )
            if b_err:
                return ToolCallPlan(action="error", error=_dump(b_err))
            assert b_plan is not None
            prepared["body_md"] = b_plan["rendered_body"]
            prepared["sources"] = b_plan["sources"]
            diffs.append(b_plan["diff"])
        basis = _capture_basis(
            ctx.db,
            card_ids=basis_cards,
            branch_ids=basis_branches,
            absent_names={title, *aliases},
        )
        if cross_ask or policy == "ask":
            risk: RiskLevel = "cross_workspace" if is_cross else "normal"
            warnings = [f"将跨工作区创建/挂载卡片（{ws_titles.get(target_ws, target_ws)}）。"] if is_cross else []
            return ToolCallPlan(
                action="approve",
                approval=ToolApprovalSpec(
                    title=f"确认创建卡片：{title}",
                    summary=f"将在工作区「{ws_titles.get(target_ws, target_ws)}」创建卡片「{title}」。",
                    risk_level=risk,
                    warnings=warnings,
                    operations=[{"action": "create_card", "target": title, "risk": risk}],
                    diffs=diffs,
                ),
                prepared_args=prepared,
                basis=basis,
            )
        return ToolCallPlan(action="run", prepared_args=prepared, basis=basis)

    if tool_name == "kg_update_card_meta":
        card_id = str(arguments.get("card_id") or "").strip()
        if card_id not in cards:
            return _error_plan("NOT_FOUND", f"卡片不存在：{card_id}", **_not_found_extra("card", card_id))
        title = str(arguments.get("title") or "").strip()
        if not knowledge_store.normalize_name(title):
            return _error_plan("VALIDATION_ERROR", "卡片标题不能为空。", card_id=card_id)
        aliases = [str(a).strip() for a in (arguments.get("aliases") or []) if str(a).strip()]
        with ctx.db.connect() as conn:
            for nm in (title, *aliases):
                found = knowledge_store._find_id(conn, nm)
                if found not in (None, card_id):
                    return _error_plan("NAME_CONFLICT", f"卡片名称或别名 '{nm}' 已被占用。", card_id=card_id)
        card_ws = str(cards[card_id].get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID)
        is_cross, cross_ask, cross_err = _check_cross_ws_write(ctx, {card_ws}, guardrails)
        if cross_err:
            return _error_plan("CROSS_WORKSPACE_DISABLED", cross_err, card_id=card_id, workspace_id=card_ws)
        basis = _capture_basis(ctx.db, card_ids={card_id})
        prepared = {"card_id": card_id, "title": title, "aliases": aliases}
        if cross_ask or policy == "ask":
            risk = "cross_workspace" if is_cross else "normal"
            return ToolCallPlan(
                action="approve",
                approval=ToolApprovalSpec(
                    title=f"确认修改卡片名称：{cards[card_id]['title']} → {title}",
                    summary=f"别名：{', '.join(aliases) or '无'}",
                    risk_level=risk,
                    warnings=[f"卡片位于其他工作区「{ws_titles.get(card_ws, card_ws)}」。"] if is_cross else [],
                    operations=[{"action": "update_card_meta", "target": title, "risk": risk}],
                ),
                prepared_args=prepared,
                basis=basis,
            )
        return ToolCallPlan(action="run", prepared_args=prepared, basis=basis)

    if tool_name == "kg_manage_branch":
        action = str(arguments.get("action") or "").strip()
        op_map = {
            "create_branch": "create_branch",
            "rename_branch": "update_branch",
            "set_branch_kind": "update_branch",
            "reorder_branches": "reorder_branches",
            "place_card": "place_card",
            "remove_from_branch": "remove_from_branch",
        }
        if action not in op_map:
            return _error_plan("VALIDATION_ERROR", f"不支持的分支操作：{action}")
        batch_op: dict[str, Any] = {"op": op_map[action]}
        if action == "create_branch":
            batch_op["card_id"] = arguments.get("owner_id") or arguments.get("card_id")
            batch_op["title"] = arguments.get("title") or arguments.get("branch_title")
            batch_op["kind"] = arguments.get("kind") or "child"
        elif action == "rename_branch":
            batch_op["branch_id"] = arguments.get("branch_id")
            batch_op["title"] = arguments.get("title") or arguments.get("branch_title")
        elif action == "set_branch_kind":
            batch_op["branch_id"] = arguments.get("branch_id")
            batch_op["kind"] = arguments.get("kind")
        elif action == "reorder_branches":
            batch_op["card_id"] = arguments.get("owner_id") or arguments.get("card_id")
            batch_op["branch_ids"] = arguments.get("branch_ids") or []
        elif action == "place_card":
            batch_op["owner_id"] = arguments.get("owner_id")
            batch_op["card_id"] = arguments.get("card_id")
            batch_op["branch_id"] = arguments.get("branch_id")
            batch_op["branch_title"] = arguments.get("branch_title")
            batch_op["kind"] = arguments.get("kind") or "child"
            batch_op["from_branch_id"] = arguments.get("from_branch_id")
        elif action == "remove_from_branch":
            batch_op["branch_id"] = arguments.get("branch_id")
            batch_op["card_id"] = arguments.get("card_id")
        dry = _dry_run_batch(ctx, action, [batch_op], guardrails)
        if dry.action == "error":
            return dry
        # Unwrap auto execution if not cross-workspace and policy == "auto"
        assert dry.approval is not None and dry.prepared_args is not None
        is_cross = dry.approval.risk_level == "cross_workspace"
        cross_ask = is_cross and guardrails["cross_workspace_write_mode"] == "ask"
        if not cross_ask and policy == "auto":
            return ToolCallPlan(action="run", prepared_args=dry.prepared_args, basis=dry.basis)
        dry.approval.title = f"确认分支操作：{action}"
        return dry

    if tool_name == "kg_move_card_workspace":
        card_id = str(arguments.get("card_id") or "").strip()
        target_ws = str(arguments.get("target_workspace_id") or "").strip()
        dry = _dry_run_batch(
            ctx,
            "移动卡片工作区",
            [{"op": "move_card_workspace", "card_id": card_id, "target_workspace_id": target_ws}],
            guardrails,
        )
        if dry.action == "error":
            return dry
        assert dry.approval is not None
        dry.approval.title = f"确认移动卡片工作区：{cards[card_id]['title']}"
        return dry

    if tool_name == "kg_write_card_body":
        card_id = str(arguments.get("card_id") or "").strip()
        if card_id not in cards:
            return _error_plan("NOT_FOUND", f"卡片不存在：{card_id}", **_not_found_extra("card", card_id))
        card_ws = str(cards[card_id].get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID)
        is_cross, _, cross_err = _check_cross_ws_write(ctx, {card_ws}, guardrails)
        if cross_err:
            return _error_plan("CROSS_WORKSPACE_DISABLED", cross_err, card_id=card_id, workspace_id=card_ws)
        b_plan, b_err = _prepare_body_write(
            ctx.db,
            ctx,
            card_id,
            edits=arguments.get("edits"),
            body_md=arguments.get("body_md"),
            drop_citations=arguments.get("drop_citations"),
            rev=arguments.get("rev"),
            is_new_card=False,
            card_title=cards[card_id]["title"],
        )
        if b_err:
            return ToolCallPlan(action="error", error=_dump(b_err))
        assert b_plan is not None
        risk: RiskLevel = "normal"
        warnings: list[str] = []
        if is_cross:
            risk = _max_risk(risk, "cross_workspace")
            warnings.append(f"将跨工作区修改卡片「{cards[card_id]['title']}」（位于「{ws_titles.get(card_ws, card_ws)}」）。")
        if b_plan["touched_locked"]:
            risk = _max_risk(risk, "locked_override")
            warnings.append("将修改手写/锁定段落；批准后改写段落仍保持锁定，并会写入历史版本快照。")
        if b_plan["dropped_labels"]:
            warnings.append(f"将移除原有出处：{', '.join(b_plan['dropped_labels'])}。")
        basis = _capture_basis(ctx.db, card_ids={card_id}, material_items=b_plan["referenced_items"])
        prepared = {
            "card_id": card_id,
            "body_md": b_plan["rendered_body"],
            "sources": b_plan["sources"],
            "before": b_plan["before_sources"],
            "version_kind": b_plan["version_kind"],
            "_write_meta": b_plan["write_meta"],
        }
        return ToolCallPlan(
            action="approve",
            approval=ToolApprovalSpec(
                title=f"确认写入卡片短文：{cards[card_id]['title']}",
                summary=f"更新卡片「{cards[card_id]['title']}」的正文并留底历史版本。",
                risk_level=risk,
                warnings=warnings,
                operations=[{"action": "write_card_body", "target": cards[card_id]["title"], "risk": risk}],
                diffs=[b_plan["diff"]],
            ),
            prepared_args=prepared,
            basis=basis,
        )

    # ---- compound & destructive tools ----
    if tool_name == "kg_apply_changes":
        return _dry_run_batch(
            ctx,
            str(arguments.get("summary") or "").strip(),
            arguments.get("operations"),
            guardrails,
        )

    if tool_name == "kg_split_card":
        card_id = str(arguments.get("card_id") or "").strip()
        if card_id not in cards:
            return _error_plan("NOT_FOUND", f"卡片不存在：{card_id}", **_not_found_extra("card", card_id))
        card_ws = str(cards[card_id].get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID)
        is_cross, _, cross_err = _check_cross_ws_write(ctx, {card_ws}, guardrails)
        if cross_err:
            return _error_plan("CROSS_WORKSPACE_DISABLED", cross_err, card_id=card_id, workspace_id=card_ws)
        raw_children = arguments.get("children") or []
        if not isinstance(raw_children, list) or not raw_children:
            return _error_plan("VALIDATION_ERROR", "拆分至少需要 1 张子卡片。", card_id=card_id)
        parent_summary_raw = str(arguments.get("parent_summary") or "").strip()
        branch_title = str(arguments.get("branch_title") or "下级").strip() or "下级"

        _, _, cur_by_key, _ = _card_material_snapshot(ctx.db, card_id)
        mat_initialized, num_to_key, _, removed_nums = _get_session_material_numbers(ctx, card_id)

        mat = kg_runs.material_of(ctx.db)
        before_text = mat.text(card_id)
        hand_exact, hand_stripped = kg_split._parent_hand_sets(before_text)

        parent_summary_rendered, p_refs, _, err = _resolve_and_render_marks(
            parent_summary_raw,
            card_id,
            mat_initialized=mat_initialized,
            num_to_key=num_to_key,
            removed_nums=removed_nums,
            cur_item_by_key=cur_by_key,
            is_new_card=False,
        )
        if err:
            return ToolCallPlan(action="error", error=_dump(err))
        parent_item_keys: list[str] = []
        all_refs: dict[str, dict[str, Any]] = {key_of(r): r for r in p_refs}
        for raw_n in arguments.get("parent_items") or []:
            if isinstance(raw_n, int) and not isinstance(raw_n, bool):
                k, k_err = _check_split_item_number(
                    raw_n,
                    card_id,
                    mat_initialized=mat_initialized,
                    num_to_key=num_to_key,
                    removed_nums=removed_nums,
                    cur_by_key=cur_by_key,
                    context_label="parent_items",
                )
                if k_err:
                    return ToolCallPlan(action="error", error=_dump(k_err))
                assert k is not None
                parent_item_keys.append(k)
                if k in cur_by_key:
                    all_refs[k] = cur_by_key[k]

        seen_norms: set[str] = set()
        absent_names: set[str] = set()
        prepared_children: list[dict[str, Any]] = []
        diffs: list[dict[str, Any]] = [
            {"title": f"{cards[card_id]['title']}（母卡概览）", "before": before_text.body, "after": parent_summary_rendered}
        ]
        kept_hand_texts = set(kg_split._kept_hand_blocks(parent_summary_rendered, hand_exact, hand_stripped))
        with ctx.db.connect() as conn:
            for child in raw_children:
                if not isinstance(child, dict):
                    return _error_plan("VALIDATION_ERROR", "children 条目必须是对象。", card_id=card_id)
                ctitle = str(child.get("title") or "").strip()
                cnorm = knowledge_store.normalize_name(ctitle)
                if not cnorm:
                    return _error_plan("VALIDATION_ERROR", "子卡片标题不能为空。", card_id=card_id)
                if cnorm in seen_norms:
                    return _error_plan("NAME_CONFLICT", f"子卡片标题重复：{ctitle}", card_id=card_id)
                if knowledge_store._find_id(conn, ctitle) is not None:
                    return _error_plan("NAME_CONFLICT", f"子卡片标题 '{ctitle}' 与现有卡片（含母卡或别名）重名。", card_id=card_id)
                seen_norms.add(cnorm)
                absent_names.add(cnorm)
                cbody_raw = str(child.get("body") or "").strip()
                cbody_rendered, c_refs, _, c_err = _resolve_and_render_marks(
                    cbody_raw,
                    card_id,
                    mat_initialized=mat_initialized,
                    num_to_key=num_to_key,
                    removed_nums=removed_nums,
                    cur_item_by_key=cur_by_key,
                    is_new_card=False,
                )
                if c_err:
                    return ToolCallPlan(action="error", error=_dump(c_err))
                for r in c_refs:
                    all_refs[key_of(r)] = r
                c_keys: list[str] = []
                for raw_n in child.get("items") or []:
                    if isinstance(raw_n, int) and not isinstance(raw_n, bool):
                        k, k_err = _check_split_item_number(
                            raw_n,
                            card_id,
                            mat_initialized=mat_initialized,
                            num_to_key=num_to_key,
                            removed_nums=removed_nums,
                            cur_by_key=cur_by_key,
                            context_label=f"子卡「{ctitle}」",
                        )
                        if k_err:
                            return ToolCallPlan(action="error", error=_dump(k_err))
                        assert k is not None
                        c_keys.append(k)
                        if k in cur_by_key:
                            all_refs[k] = cur_by_key[k]
                kept_hand_texts.update(kg_split._kept_hand_blocks(cbody_rendered, hand_exact, hand_stripped))
                prepared_children.append(
                    {"title": ctitle, "body": cbody_rendered, "item_keys": c_keys}
                )
                diffs.append({"title": f"新建子卡：{ctitle}", "before": "", "after": cbody_rendered})

        warnings: list[str] = []
        risk = "cross_workspace" if is_cross else "normal"
        if is_cross:
            warnings.append(f"将跨工作区拆分卡片「{cards[card_id]['title']}」（位于「{ws_titles.get(card_ws, card_ws)}」）。")
        orig_hand = {h.strip() for h in before_text.hand if h.strip()}
        kept_stripped = {h.strip() for h in kept_hand_texts if h.strip()}
        if orig_hand and not orig_hand.issubset(kept_stripped):
            risk = _max_risk(risk, "locked_override")
            warnings.append("拆分后有部分手写/锁定段落未原样保留在母卡或子卡中，请仔细核对 diff。")

        basis = _capture_basis(
            ctx.db,
            card_ids={card_id},
            absent_names=absent_names,
            material_items=all_refs,
        )
        return ToolCallPlan(
            action="approve",
            approval=ToolApprovalSpec(
                title=f"确认拆分卡片：{cards[card_id]['title']}",
                summary=f"拆分为上级概览 + {len(prepared_children)} 张子卡片（分支：{branch_title}）。",
                risk_level=risk,
                warnings=warnings,
                operations=[
                    {"action": "split_parent", "target": cards[card_id]["title"]},
                    *[{"action": "create_child", "target": c["title"]} for c in prepared_children],
                ],
                diffs=diffs,
            ),
            prepared_args={
                "card_id": card_id,
                "parent_summary": parent_summary_rendered,
                "parent_item_keys": parent_item_keys,
                "children": prepared_children,
                "branch_title": branch_title,
            },
            basis=basis,
        )

    if tool_name == "kg_delete_card":
        card_id = str(arguments.get("card_id") or "").strip()
        if card_id not in cards:
            return _error_plan("NOT_FOUND", f"卡片不存在：{card_id}", **_not_found_extra("card", card_id))
        card_ws = str(cards[card_id].get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID)
        is_cross, _, cross_err = _check_cross_ws_write(ctx, {card_ws}, guardrails)
        if cross_err:
            return _error_plan("CROSS_WORKSPACE_DISABLED", cross_err, card_id=card_id, workspace_id=card_ws)
        ref_branches = [
            f"{owner['title']} / {br['title']}"
            for owner, br in branches.values()
            if card_id in br.get("card_ids", [])
        ]
        warnings = ["删除卡片会连同历史版本、映射和复习排期一起删除；重启应用前可以撤销。"]
        if is_cross:
            warnings.insert(0, f"卡片位于其他工作区「{ws_titles.get(card_ws, card_ws)}」。")
        if ref_branches:
            warnings.append(f"该卡片当前被以下分支引用：{', '.join(ref_branches[:6])}。")
        basis = _capture_basis(ctx.db, card_ids={card_id})
        return ToolCallPlan(
            action="approve",
            approval=ToolApprovalSpec(
                title=f"确认删除卡片：{cards[card_id]['title']}",
                summary="删除卡片会连同历史版本一起删除；重启应用前可以撤销。",
                risk_level="destructive",
                warnings=warnings,
                operations=[{"action": "delete_card", "target": cards[card_id]["title"], "risk": "destructive"}],
            ),
            prepared_args={"card_id": card_id, "title": cards[card_id]["title"]},
            basis=basis,
        )

    if tool_name == "kg_delete_branch":
        branch_id = str(arguments.get("branch_id") or "").strip()
        if branch_id not in branches:
            return _error_plan("NOT_FOUND", f"分支不存在：{branch_id}", **_not_found_extra("branch", branch_id))
        owner, br = branches[branch_id]
        card_ws = str(owner.get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID)
        is_cross, _, cross_err = _check_cross_ws_write(ctx, {card_ws}, guardrails)
        if cross_err:
            return _error_plan("CROSS_WORKSPACE_DISABLED", cross_err, branch_id=branch_id, workspace_id=card_ws)
        warnings = ["删除分支不能撤销（分支内的卡片本身会保留）。"]
        if is_cross:
            warnings.insert(0, f"分支所属卡片位于其他工作区「{ws_titles.get(card_ws, card_ws)}」。")
        basis = _capture_basis(ctx.db, card_ids={owner["id"]}, branch_ids={branch_id})
        return ToolCallPlan(
            action="approve",
            approval=ToolApprovalSpec(
                title=f"确认删除分支：{owner['title']} / {br['title']}",
                summary=f"删除分支（含 {len(br.get('card_ids', []))} 个引用，卡片本身保留）。此操作不能撤销。",
                risk_level="destructive",
                warnings=warnings,
                operations=[{"action": "delete_branch", "target": f"{owner['title']} / {br['title']}", "risk": "destructive"}],
            ),
            prepared_args={"branch_id": branch_id, "owner_id": owner["id"]},
            basis=basis,
        )

    if tool_name == "kg_merge_cards":
        src = str(arguments.get("source_id") or "").strip()
        dst = str(arguments.get("target_id") or "").strip()
        dry = _dry_run_batch(
            ctx,
            "合并卡片",
            [{"op": "merge_cards", "source_id": src, "target_id": dst}],
            guardrails,
        )
        if dry.action == "error":
            return dry
        assert dry.approval is not None
        dry.approval.title = f"确认合并卡片：{cards[src]['title']} → {cards[dst]['title']}"
        dry.approval.summary = "合并卡片不能撤销；两张卡片的旧短文会保留在历史版本中。"
        return dry

    return None


def _exec_search_cards(ctx: AgentToolContext, args: dict[str, Any]) -> str:
    query = str(args.get("query") or "").strip()
    if not query:
        return _error_json("VALIDATION_ERROR", "query 不能为空。")
    guardrails = kg_ai.get_agent_guardrails(ctx.db)
    scope = str(args.get("scope") or "current").strip()
    target_ws = str(args.get("workspace_id") or "").strip()
    is_cross = scope == "all" or (bool(target_ws) and target_ws != ctx.workspace_id)
    if is_cross and not guardrails["cross_workspace_search_enabled"]:
        return _error_json("CROSS_WORKSPACE_DISABLED", "跨工作区搜索已被设置禁用。")
    limit = (
        _clamp_int(args.get("limit"), guardrails["cross_workspace_search_limit"], 1, guardrails["cross_workspace_search_limit"])
        if is_cross
        else _clamp_int(args.get("limit"), DEFAULT_SEARCH_LIMIT, 1, 50)
    )

    graph = _load_graph_readonly(ctx.db)
    ws_titles = _ws_title_map(graph)
    body_hits = {h["card_id"]: h for h in text_search.search_texts(ctx.db, query)}
    q_norm = knowledge_store.normalize_name(query)

    results: list[tuple[int, dict[str, Any]]] = []
    for card in graph.get("cards", []):
        cid = str(card["id"])
        ws_id = str(card.get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID)
        if target_ws and ws_id != target_ws:
            continue
        if not target_ws and scope != "all" and ws_id != ctx.workspace_id:
            continue
        title = str(card["title"])
        aliases = list(card.get("aliases") or [])
        title_hit = q_norm in knowledge_store.normalize_name(title)
        alias_hit = any(q_norm in knowledge_store.normalize_name(a) for a in aliases)
        b_hit = body_hits.get(cid)
        if not (title_hit or alias_hit or b_hit):
            continue
        score = (100 if title_hit else 0) + (50 if alias_hit else 0) + (int(b_hit["count"]) if b_hit else 0)
        entry: dict[str, Any] = {
            "id": cid,
            "title": title,
            "aliases": aliases,
            "workspace_id": ws_id,
            "workspace_title": ws_titles.get(ws_id, ws_id),
            "has_body": bool(card.get("has_body")),
        }
        if b_hit:
            entry["snippet"] = f"{b_hit['before']}{b_hit['match']}{b_hit['after']}"
        results.append((score, entry))

    results.sort(key=lambda pair: (-pair[0], pair[1]["title"].casefold()))
    candidates = [entry for _, entry in results[:limit]]
    stats_map = _card_summary_stats(ctx.db, [c["id"] for c in candidates])
    for entry in candidates:
        st = stats_map.get(entry["id"])
        if st is not None:
            entry["has_body"] = st["has_body"]
            entry["block_count"] = st["block_count"]
            entry["material_count"] = st["material_count"]
            entry["updated_at"] = st["updated_at"]

    def _build_search_payload(items: list[dict[str, Any]], *, truncated: bool, budget_truncated: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": True,
            "total_matched": len(results),
            "returned_count": len(items),
            "truncated": truncated,
        }
        if budget_truncated:
            payload["budget_truncated"] = True
        payload["items"] = items
        return payload

    packed: list[dict[str, Any]] = []
    budget_truncated = False
    for entry in candidates:
        cand_items = [*packed, entry]
        probe = _build_search_payload(cand_items, truncated=True, budget_truncated=True)
        if len(_dump(probe)) <= SAFE_TOOL_JSON_CHARS:
            packed.append(entry)
            continue
        if not packed:
            # First result alone exceeds budget: trim snippet/aliases so response remains valid and bounded.
            trimmed = dict(entry)
            if "snippet" in trimmed:
                raw_snip = str(trimmed["snippet"])
                lo, hi, best = 0, len(raw_snip), 0
                while lo <= hi:
                    mid = (lo + hi) // 2
                    trimmed["snippet"] = raw_snip[:mid] + ("…" if mid < len(raw_snip) else "")
                    if len(_dump(_build_search_payload([trimmed], truncated=True, budget_truncated=True))) <= SAFE_TOOL_JSON_CHARS:
                        best = mid
                        lo = mid + 1
                    else:
                        hi = mid - 1
                trimmed["snippet"] = raw_snip[:best] + ("…" if best < len(raw_snip) else "")
            if len(_dump(_build_search_payload([trimmed], truncated=True, budget_truncated=True))) > SAFE_TOOL_JSON_CHARS:
                orig_aliases = list(trimmed.get("aliases") or [])
                lo, hi, best = 0, len(orig_aliases), 0
                while lo <= hi:
                    mid = (lo + hi) // 2
                    trimmed["aliases"] = orig_aliases[:mid]
                    if len(_dump(_build_search_payload([trimmed], truncated=True, budget_truncated=True))) <= SAFE_TOOL_JSON_CHARS:
                        best = mid
                        lo = mid + 1
                    else:
                        hi = mid - 1
                trimmed["aliases"] = orig_aliases[:best]
            packed.append(trimmed)
        budget_truncated = True
        break

    final_truncated = len(packed) < len(results)
    if not budget_truncated:
        final_payload = _build_search_payload(packed, truncated=final_truncated, budget_truncated=False)
        if len(_dump(final_payload)) > SAFE_TOOL_JSON_CHARS:
            budget_truncated = True
            final_payload = _build_search_payload(packed, truncated=final_truncated, budget_truncated=True)
    else:
        final_payload = _build_search_payload(packed, truncated=final_truncated, budget_truncated=True)
    return _dump(final_payload)


def _exec_neighborhood(ctx: AgentToolContext, args: dict[str, Any]) -> str:
    card_id = str(args.get("card_id") or "").strip()
    graph = _load_graph_readonly(ctx.db)
    cards = _card_map(graph)
    ws_titles = _ws_title_map(graph)
    card = cards.get(card_id)
    if card is None:
        return _error_json("NOT_FOUND", f"卡片不存在：{card_id}", **_not_found_extra("card", card_id))

    ws_id = str(card.get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID)
    branches_raw: list[dict[str, Any]] = []
    stat_ids: set[str] = {card_id}
    for br in card.get("branches", []):
        br_cards: list[dict[str, Any]] = []
        for cid in br.get("card_ids", []):
            if cid in cards:
                stat_ids.add(cid)
                br_cards.append(
                    {
                        "id": cid,
                        "title": cards[cid]["title"],
                        "workspace_id": cards[cid].get("workspace_id", kg_workspaces.DEFAULT_WORKSPACE_ID),
                        "has_body": bool(cards[cid].get("has_body")),
                    }
                )
        branches_raw.append(
            {
                "id": br["id"],
                "title": br["title"],
                "kind": br["kind"],
                "cards": br_cards,
            }
        )
    parents_raw: list[dict[str, Any]] = []
    incoming_raw: list[dict[str, Any]] = []
    for other in graph.get("cards", []):
        if other["id"] == card_id:
            continue
        for br in other.get("branches", []):
            if card_id in br.get("card_ids", []):
                stat_ids.add(other["id"])
                info = {
                    "id": other["id"],
                    "title": other["title"],
                    "workspace_id": other.get("workspace_id", kg_workspaces.DEFAULT_WORKSPACE_ID),
                    "branch_id": br["id"],
                    "branch_title": br["title"],
                }
                if br["kind"] == "child":
                    parents_raw.append(info)
                else:
                    incoming_raw.append(info)

    stats_map = _card_summary_stats(ctx.db, stat_ids)
    center_snap = knowledge_store.list_card_snapshots(ctx.db, [card_id]).get(card_id)
    if center_snap is not None:
        # First-time registration only; never overwrite an existing snapshot without reading the full body.
        _record_card_snapshot(
            ctx,
            card_id,
            title=center_snap["title"],
            updated_at=center_snap["updated_at"],
            body_md=center_snap["body_md"],
            overwrite=False,
        )

    def _enrich(entry: dict[str, Any]) -> dict[str, Any]:
        st = stats_map.get(entry["id"])
        if st is not None:
            entry["has_body"] = st["has_body"]
            entry["block_count"] = st["block_count"]
            entry["material_count"] = st["material_count"]
            entry["updated_at"] = st["updated_at"]
        return entry

    center_stats = stats_map.get(card_id) or {
        "has_body": bool(card.get("has_body")),
        "block_count": 0,
        "material_count": 0,
        "updated_at": "",
    }
    for br in branches_raw:
        for entry in br["cards"]:
            _enrich(entry)
    for entry in parents_raw:
        _enrich(entry)
    for entry in incoming_raw:
        _enrich(entry)

    full_payload: dict[str, Any] = {
        "ok": True,
        "id": card_id,
        "title": card["title"],
        "aliases": card.get("aliases", []),
        "workspace_id": ws_id,
        "workspace_title": ws_titles.get(ws_id, ws_id),
        "has_body": center_stats["has_body"],
        "block_count": center_stats["block_count"],
        "material_count": center_stats["material_count"],
        "updated_at": center_stats["updated_at"],
        "truncated": False,
        "branches": branches_raw,
        "parents": parents_raw,
        "incoming_related": incoming_raw,
    }
    if len(_dump(full_payload)) <= SAFE_TOOL_JSON_CHARS:
        return _dump(full_payload)

    center_aliases = list(card.get("aliases") or [])
    omitted_aliases = 0

    def _make_nb_payload(
        branches_out: list[dict[str, Any]],
        parents_out: list[dict[str, Any]],
        incoming_out: list[dict[str, Any]],
        *,
        omitted_branches: int,
        omitted_branch_cards: int,
        omitted_parents: int,
        omitted_incoming: int,
        aliases_out: list[str] | None = None,
        omitted_aliases_count: int | None = None,
    ) -> dict[str, Any]:
        eff_omitted_aliases = omitted_aliases if omitted_aliases_count is None else omitted_aliases_count
        payload: dict[str, Any] = {
            "ok": True,
            "id": card_id,
            "title": card["title"],
            "aliases": center_aliases if aliases_out is None else aliases_out,
            "workspace_id": ws_id,
            "workspace_title": ws_titles.get(ws_id, ws_id),
            "has_body": center_stats["has_body"],
            "block_count": center_stats["block_count"],
            "material_count": center_stats["material_count"],
            "updated_at": center_stats["updated_at"],
            "truncated": True,
            "omitted_branches": omitted_branches,
            "omitted_branch_cards": omitted_branch_cards,
            "omitted_parents": omitted_parents,
            "omitted_incoming_related": omitted_incoming,
            "branches": branches_out,
            "parents": parents_out,
            "incoming_related": incoming_out,
        }
        if eff_omitted_aliases > 0:
            payload["omitted_aliases"] = eff_omitted_aliases
        return payload

    total_br_cards = sum(len(b["cards"]) for b in branches_raw)
    packed_branches: list[dict[str, Any]] = []
    packed_parents: list[dict[str, Any]] = []
    packed_incoming: list[dict[str, Any]] = []

    # 0. Guard against oversized center card aliases before packing branch shells.
    empty_probe = _make_nb_payload(
        [],
        [],
        [],
        omitted_branches=len(branches_raw),
        omitted_branch_cards=total_br_cards,
        omitted_parents=len(parents_raw),
        omitted_incoming=len(incoming_raw),
        aliases_out=center_aliases,
        omitted_aliases_count=0,
    )
    if len(_dump(empty_probe)) > SAFE_TOOL_JSON_CHARS and center_aliases:
        orig_aliases = center_aliases
        lo, hi, best = 0, len(orig_aliases), 0
        while lo <= hi:
            mid = (lo + hi) // 2
            probe = _make_nb_payload(
                [],
                [],
                [],
                omitted_branches=len(branches_raw),
                omitted_branch_cards=total_br_cards,
                omitted_parents=len(parents_raw),
                omitted_incoming=len(incoming_raw),
                aliases_out=orig_aliases[:mid],
                omitted_aliases_count=len(orig_aliases) - mid,
            )
            if len(_dump(probe)) <= SAFE_TOOL_JSON_CHARS:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        center_aliases = orig_aliases[:best]
        omitted_aliases = len(orig_aliases) - best

    # 1. Pack branch shells first so the model always sees branch structure.
    for br in branches_raw:
        shell = {
            "id": br["id"],
            "title": br["title"],
            "kind": br["kind"],
            "total_cards": len(br["cards"]),
            "omitted_cards": len(br["cards"]),
            "cards": [],
        }
        cand_branches = [*packed_branches, shell]
        probe = _make_nb_payload(
            cand_branches,
            packed_parents,
            packed_incoming,
            omitted_branches=len(branches_raw) - len(cand_branches),
            omitted_branch_cards=total_br_cards,
            omitted_parents=len(parents_raw),
            omitted_incoming=len(incoming_raw),
        )
        if len(_dump(probe)) <= SAFE_TOOL_JSON_CHARS:
            packed_branches.append(shell)
        else:
            break

    # 2. Round-robin fill parents, each branch's cards, and incoming_related.
    p_idx = 0
    i_idx = 0
    br_cursors = [0] * len(packed_branches)
    total_packed_br_cards = 0
    while True:
        added_any = False
        if p_idx < len(parents_raw):
            cand_p = [*packed_parents, parents_raw[p_idx]]
            probe = _make_nb_payload(
                packed_branches,
                cand_p,
                packed_incoming,
                omitted_branches=len(branches_raw) - len(packed_branches),
                omitted_branch_cards=total_br_cards - total_packed_br_cards,
                omitted_parents=len(parents_raw) - len(cand_p),
                omitted_incoming=len(incoming_raw) - len(packed_incoming),
            )
            if len(_dump(probe)) <= SAFE_TOOL_JSON_CHARS:
                packed_parents.append(parents_raw[p_idx])
                p_idx += 1
                added_any = True
            else:
                p_idx = len(parents_raw)
        for bi in range(len(packed_branches)):
            src_cards = branches_raw[bi]["cards"]
            ci = br_cursors[bi]
            if ci >= len(src_cards):
                continue
            shell = packed_branches[bi]
            prev_omitted = shell["omitted_cards"]
            shell["cards"].append(src_cards[ci])
            shell["omitted_cards"] = len(src_cards) - len(shell["cards"])
            probe = _make_nb_payload(
                packed_branches,
                packed_parents,
                packed_incoming,
                omitted_branches=len(branches_raw) - len(packed_branches),
                omitted_branch_cards=total_br_cards - (total_packed_br_cards + 1),
                omitted_parents=len(parents_raw) - len(packed_parents),
                omitted_incoming=len(incoming_raw) - len(packed_incoming),
            )
            if len(_dump(probe)) <= SAFE_TOOL_JSON_CHARS:
                br_cursors[bi] += 1
                total_packed_br_cards += 1
                added_any = True
            else:
                shell["cards"].pop()
                shell["omitted_cards"] = prev_omitted
                br_cursors[bi] = len(src_cards)
        if i_idx < len(incoming_raw):
            cand_i = [*packed_incoming, incoming_raw[i_idx]]
            probe = _make_nb_payload(
                packed_branches,
                packed_parents,
                cand_i,
                omitted_branches=len(branches_raw) - len(packed_branches),
                omitted_branch_cards=total_br_cards - total_packed_br_cards,
                omitted_parents=len(parents_raw) - len(packed_parents),
                omitted_incoming=len(incoming_raw) - len(cand_i),
            )
            if len(_dump(probe)) <= SAFE_TOOL_JSON_CHARS:
                packed_incoming.append(incoming_raw[i_idx])
                i_idx += 1
                added_any = True
            else:
                i_idx = len(incoming_raw)
        if not added_any:
            break

    final_payload = _make_nb_payload(
        packed_branches,
        packed_parents,
        packed_incoming,
        omitted_branches=len(branches_raw) - len(packed_branches),
        omitted_branch_cards=total_br_cards - total_packed_br_cards,
        omitted_parents=len(parents_raw) - len(packed_parents),
        omitted_incoming=len(incoming_raw) - len(packed_incoming),
    )
    return _dump(final_payload)


def _record_cross_ws_read(ctx: AgentToolContext, card_id: str, card_ws: str, char_count: int) -> None:
    if card_ws == ctx.workspace_id:
        return
    used_cards = ctx.turn_state.setdefault("_kg_cross_ws_read_cards", set())
    used_cards.add(card_id)
    ctx.turn_state["_kg_cross_ws_read_chars"] = int(ctx.turn_state.get("_kg_cross_ws_read_chars") or 0) + max(0, char_count)


def _exec_read_card(ctx: AgentToolContext, args: dict[str, Any]) -> str:
    card_id = str(args.get("card_id") or "").strip()
    graph = _load_graph_readonly(ctx.db)
    card = _card_map(graph).get(card_id)
    if card is None:
        return _error_json("NOT_FOUND", f"卡片不存在：{card_id}", **_not_found_extra("card", card_id))

    card_ws = str(card.get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID)
    has_explicit_from = args.get("from_block") is not None and str(args.get("from_block")).strip() != ""
    from_block, fb_err = _parse_strict_int(args.get("from_block"), 1, "from_block", min_value=1)
    if fb_err:
        return _dump(fb_err)
    char_offset, co_err = _parse_strict_int(args.get("char_offset"), 0, "char_offset", min_value=0)
    if co_err:
        return _dump(co_err)
    if char_offset > 0 and not has_explicit_from:
        return _error_json("VALIDATION_ERROR", "使用 char_offset 续读时必须同时传入 from_block。")
    max_chars = _clamp_int(args.get("max_chars"), MAX_READ_BLOCKS_CHARS, 1, MAX_READ_BLOCKS_CHARS)
    version_id = str(args.get("version_id") or "").strip()

    is_historical = bool(version_id)
    current_rev = ""
    rev_changed = False
    version_info: dict[str, Any] | None = None
    if is_historical:
        version_info = knowledge_store.get_version(ctx.db, card_id, version_id)
        if version_info is None:
            return _error_json("NOT_FOUND", f"历史版本不存在：{version_id}", **_not_found_extra("version", version_id))
        card_text = _card_text_from_version(version_info)
        blocks = updates.split(card_text) if card_text.body.strip() else []
        _, existing_num_to_key, existing_key_to_num, _ = _get_session_material_numbers(ctx, card_id)
        num_to_key = existing_num_to_key
        key_to_num = existing_key_to_num
    else:
        mat = kg_runs.material_of(ctx.db)
        card_text = mat.text(card_id)
        blocks = updates.split(card_text) if card_text.body.strip() else []
        current_rev = _compute_card_rev(card_text, blocks)
        items_list, _, _, _ = _card_material_snapshot(ctx.db, card_id)
        num_to_key, key_to_num = _sync_session_material_numbers(ctx, card_id, items_list)
        snap = knowledge_store.list_card_snapshots(ctx.db, [card_id]).get(card_id)
        if snap is not None:
            _record_card_snapshot(
                ctx,
                card_id,
                title=snap["title"],
                updated_at=snap["updated_at"],
                body_md=snap["body_md"],
                overwrite=True,
            )
        rev_changed = _prepare_read_rev_state(ctx, card_id, current_rev)

    version_count = len(knowledge_store.list_versions(ctx.db, card_id))
    non_empty = [(n, b) for n, b in enumerate(blocks, start=1) if b.markdown.strip()]
    remaining = [(n, b) for n, b in non_empty if n >= from_block]

    if char_offset > 0:
        if not remaining or remaining[0][0] != from_block:
            return _error_json("VALIDATION_ERROR", f"段落 B{from_block} 不存在，无法使用 char_offset={char_offset}。", card_id=card_id)
        first_shown_check = updates.shown(remaining[0][1].markdown, key_to_num)
        if char_offset >= len(first_shown_check):
            return _error_json(
                "VALIDATION_ERROR",
                f"char_offset={char_offset} 超出段落 B{from_block} 长度（{len(first_shown_check)}）。",
                card_id=card_id,
            )

    def _page_material_numbers(sel: list[dict[str, Any]]) -> dict[str, str]:
        cited = sorted({n for blk in sel for n in citations.cited_numbers(blk["markdown"]) if n in num_to_key})
        return {str(n): num_to_key[n] for n in cited}

    def _build_read_payload(
        sel: list[dict[str, Any]],
        *,
        truncated: bool,
        next_from: int | None,
        block_truncated: bool = False,
        next_char_offset: int | None = None,
        total_block_chars: int | None = None,
        include_rev_notice: bool = False,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": True,
            "card_id": card_id,
            "title": card["title"],
            "workspace_id": card_ws,
        }
        if is_historical and version_info is not None:
            payload["is_historical_version"] = True
            payload["version_id"] = version_info["id"]
            payload["version_kind"] = version_info["kind"]
            payload["version_created_at"] = version_info["created_at"]
        else:
            payload["rev"] = current_rev
            payload["version_count"] = version_count
            if include_rev_notice:
                payload["rev_changed"] = True
                payload["notice"] = "卡片正文在翻页期间已发生变化，已清空旧的已读记录，请从 from_block=1 重新读取。"
        payload["total_blocks"] = len(non_empty)
        payload["from_block"] = sel[0]["n"] if sel else from_block
        payload["to_block"] = sel[-1]["n"] if sel else 0
        payload["truncated"] = truncated
        payload["next_from_block"] = next_from
        if block_truncated or char_offset > 0:
            payload["block_truncated"] = block_truncated
            payload["char_offset"] = char_offset
            payload["next_char_offset"] = next_char_offset
            payload["total_block_chars"] = total_block_chars
        payload["blocks"] = sel
        payload["material_numbers"] = _page_material_numbers(sel)
        return payload

    include_rev_notice = (not is_historical) and rev_changed and from_block > 1
    selected: list[dict[str, Any]] = []
    complete_ns: list[int] = []
    partial_update: tuple[int, int, int, int] | None = None
    block_truncated = False
    next_char_offset: int | None = None
    total_block_chars: int | None = None
    truncated = False
    next_from: int | None = None
    used_soft = 0

    for idx_rem, (n, blk) in enumerate(remaining):
        shown_md = updates.shown(blk.markdown, key_to_num)
        if idx_rem == 0 and char_offset > 0:
            full_len = len(shown_md)
            total_block_chars = full_len
            lo, hi, best = char_offset + 1, full_len, char_offset
            while lo <= hi:
                mid = (lo + hi) // 2
                cand_blk = {"n": n, "locked": blk.locked, "markdown": shown_md[char_offset:mid]}
                probe = _build_read_payload(
                    [cand_blk],
                    truncated=True,
                    next_from=n,
                    block_truncated=True,
                    next_char_offset=mid,
                    total_block_chars=full_len,
                    include_rev_notice=include_rev_notice,
                )
                if len(_dump(probe)) <= SAFE_TOOL_JSON_CHARS:
                    best = mid
                    lo = mid + 1
                else:
                    hi = mid - 1
            if best <= char_offset:
                best = min(full_len, char_offset + 1)
            selected.append({"n": n, "locked": blk.locked, "markdown": shown_md[char_offset:best]})
            partial_update = (n, char_offset, best, full_len)
            if best < full_len:
                block_truncated = True
                next_char_offset = best
                truncated = True
                next_from = n
            else:
                has_more = idx_rem + 1 < len(remaining)
                truncated = has_more
                next_from = remaining[idx_rem + 1][0] if has_more else None
            break

        cand_blk = {"n": n, "locked": blk.locked, "markdown": shown_md}
        part_len = len(f"[B{n}{', locked' if blk.locked else ''}]\n{shown_md}")
        if selected and used_soft + part_len > max_chars:
            truncated = True
            next_from = n
            break
        probe = _build_read_payload(
            [*selected, cand_blk],
            truncated=True,
            next_from=n + 1,
            include_rev_notice=include_rev_notice,
        )
        if len(_dump(probe)) <= SAFE_TOOL_JSON_CHARS:
            selected.append(cand_blk)
            complete_ns.append(n)
            used_soft += part_len
            continue

        if selected:
            truncated = True
            next_from = n
            break

        # First block alone exceeds SAFE_TOOL_JSON_CHARS: binary search prefix slice.
        full_len = len(shown_md)
        total_block_chars = full_len
        lo, hi, best = 1, full_len, 0
        while lo <= hi:
            mid = (lo + hi) // 2
            slice_blk = {"n": n, "locked": blk.locked, "markdown": shown_md[:mid]}
            probe_slice = _build_read_payload(
                [slice_blk],
                truncated=True,
                next_from=n,
                block_truncated=True,
                next_char_offset=mid,
                total_block_chars=full_len,
                include_rev_notice=include_rev_notice,
            )
            if len(_dump(probe_slice)) <= SAFE_TOOL_JSON_CHARS:
                best = mid
                lo = mid + 1
            else:
                hi = mid - 1
        if best < 1:
            best = 1
        selected.append({"n": n, "locked": blk.locked, "markdown": shown_md[:best]})
        partial_update = (n, 0, best, full_len)
        if best < full_len:
            block_truncated = True
            next_char_offset = best
            truncated = True
            next_from = n
        else:
            has_more = idx_rem + 1 < len(remaining)
            truncated = has_more
            next_from = remaining[idx_rem + 1][0] if has_more else None
        break

    if not is_historical:
        _mark_blocks_read(ctx, card_id, current_rev, complete_ns, partial_update=partial_update)

    _record_cross_ws_read(ctx, card_id, card_ws, sum(len(b["markdown"]) for b in selected))
    payload = _build_read_payload(
        selected,
        truncated=truncated,
        next_from=next_from,
        block_truncated=block_truncated,
        next_char_offset=next_char_offset,
        total_block_chars=total_block_chars,
        include_rev_notice=include_rev_notice,
    )
    return _dump(payload)


def _exec_get_card_materials(ctx: AgentToolContext, args: dict[str, Any]) -> str:
    card_id = str(args.get("card_id") or "").strip()
    graph = _load_graph_readonly(ctx.db)
    card = _card_map(graph).get(card_id)
    if card is None:
        return _error_json("NOT_FOUND", f"卡片不存在：{card_id}", **_not_found_extra("card", card_id))
    card_ws = str(card.get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID)

    from_item, fi_err = _parse_strict_int(args.get("from_item"), 1, "from_item", min_value=1)
    if fi_err:
        return _dump(fi_err)
    mode = str(args.get("mode") or "full").strip()
    if mode not in _VALID_MATERIAL_MODES:
        return _error_json("VALIDATION_ERROR", f"无效的 mode：{mode}（可选 full / compact）。")
    state = str(args.get("state") or "all").strip()
    if state not in _VALID_MATERIAL_STATES:
        return _error_json("VALIDATION_ERROR", f"无效的 state：{state}。")
    raw_lim = args.get("limit")
    limit_val: int | None = None
    if raw_lim is not None and str(raw_lim).strip() != "":
        limit_val, l_err = _parse_strict_int(raw_lim, 1, "limit", min_value=1)
        if l_err:
            return _dump(l_err)
    raw_max = args.get("max_chars")
    soft_max_chars: int | None = None
    if raw_max is not None and str(raw_max).strip() != "":
        soft_max_chars, mc_err = _parse_strict_int(raw_max, SAFE_TOOL_JSON_CHARS, "max_chars", min_value=1)
        if mc_err:
            return _dump(mc_err)

    mat = kg_runs.material_of(ctx.db)
    card_mat = mat.card(card_id)
    raw_items = list(card_mat.get("items") or [])
    counts = dict(card_mat.get("counts") or {})
    _, key_to_num = _sync_session_material_numbers(ctx, card_id, raw_items)
    snap = knowledge_store.list_card_snapshots(ctx.db, [card_id]).get(card_id)
    if snap is not None:
        # First-time registration only; never overwrite an existing snapshot without reading the full body.
        _record_card_snapshot(
            ctx,
            card_id,
            title=snap["title"],
            updated_at=snap["updated_at"],
            body_md=snap["body_md"],
            overwrite=False,
        )

    numbered_items = [{**it, "n": key_to_num[key_of(it)]} for it in raw_items if key_of(it) in key_to_num]
    matched = numbered_items if state == "all" else [it for it in numbered_items if it.get("state") == state]
    start_idx = from_item - 1
    sliced = matched[start_idx:]

    def _format_item(it: dict[str, Any]) -> dict[str, Any]:
        if mode == "compact":
            return {
                "n": it["n"],
                "key": key_of(it),
                "short": it.get("short", ""),
                "page": it.get("page", 0),
                "kind": it.get("kind", ""),
                "state": it.get("state", ""),
                "cited": bool(it.get("cited")),
                "preview": _compact_preview(it.get("text")),
            }
        return {
            "n": it["n"],
            "key": key_of(it),
            "id": it.get("id", ""),
            "workspace_id": it.get("workspace_id", ""),
            "book": it.get("book", ""),
            "short": it.get("short", ""),
            "kind": it.get("kind", ""),
            "page": it.get("page", 0),
            "state": it.get("state", ""),
            "cited": bool(it.get("cited")),
            "text": str(it.get("text") or ""),
        }

    def _build_mat_payload(
        items_out: list[dict[str, Any]],
        *,
        truncated: bool,
        next_from_item: int | None,
    ) -> dict[str, Any]:
        return {
            "ok": True,
            "card_id": card_id,
            "title": card["title"],
            "workspace_id": card_ws,
            "mode": mode,
            "state": state,
            "counts": counts,
            "total_items": len(raw_items),
            "matched_items": len(matched),
            "from_item": from_item if items_out else from_item,
            "to_item": (from_item + len(items_out) - 1) if items_out else 0,
            "truncated": truncated,
            "next_from_item": next_from_item,
            "items": items_out,
        }

    packed: list[dict[str, Any]] = []
    any_text_truncated = False
    used_soft = 0
    for it in sliced:
        if limit_val is not None and len(packed) >= limit_val:
            break
        entry = _format_item(it)
        entry_len = len(str(entry.get("preview") if mode == "compact" else entry.get("text") or ""))
        if packed and soft_max_chars is not None and used_soft + entry_len > soft_max_chars:
            break
        probe = _build_mat_payload(
            [*packed, entry],
            truncated=True,
            next_from_item=len(matched) + 1,
        )
        if len(_dump(probe)) <= SAFE_TOOL_JSON_CHARS:
            packed.append(entry)
            used_soft += entry_len
            continue
        if packed:
            break
        if mode == "full":
            full_text = str(entry.get("text") or "")
            lo, hi, best = 0, len(full_text), 0
            while lo <= hi:
                mid = (lo + hi) // 2
                cand = {
                    **entry,
                    "text": full_text[:mid],
                    "text_truncated": True,
                    "total_text_chars": len(full_text),
                    "hint": "条目正文过长已截断，请调用 materials_read_item 读取全文。",
                }
                probe_one = _build_mat_payload(
                    [cand],
                    truncated=True,
                    next_from_item=len(matched) + 1,
                )
                if len(_dump(probe_one)) <= SAFE_TOOL_JSON_CHARS:
                    best = mid
                    lo = mid + 1
                else:
                    hi = mid - 1
            packed.append(
                {
                    **entry,
                    "text": full_text[:best],
                    "text_truncated": True,
                    "total_text_chars": len(full_text),
                    "hint": "条目正文过长已截断，请调用 materials_read_item 读取全文。",
                }
            )
            any_text_truncated = True
        else:
            packed.append(entry)
        break

    has_more = (start_idx + len(packed)) < len(matched)
    truncated = has_more or any_text_truncated
    next_from_item = (from_item + len(packed)) if has_more else None
    payload = _build_mat_payload(packed, truncated=truncated, next_from_item=next_from_item)
    _record_cross_ws_read(
        ctx,
        card_id,
        card_ws,
        sum(len(str(it.get("preview") if mode == "compact" else it.get("text") or "")) for it in packed),
    )
    return _dump(payload)


def _exec_list_card_versions(ctx: AgentToolContext, args: dict[str, Any]) -> str:
    card_id = str(args.get("card_id") or "").strip()
    graph = _load_graph_readonly(ctx.db)
    card = _card_map(graph).get(card_id)
    if card is None:
        return _error_json("NOT_FOUND", f"卡片不存在：{card_id}", **_not_found_extra("card", card_id))
    from_index, idx_err = _parse_strict_int(args.get("from_index"), 1, "from_index", min_value=1)
    if idx_err:
        return _dump(idx_err)

    card_ws = str(card.get("workspace_id") or kg_workspaces.DEFAULT_WORKSPACE_ID)
    snap = knowledge_store.list_card_snapshots(ctx.db, [card_id]).get(card_id)
    if snap is not None:
        # First-time registration only; never overwrite an existing snapshot without reading the full body.
        _record_card_snapshot(
            ctx,
            card_id,
            title=snap["title"],
            updated_at=snap["updated_at"],
            body_md=snap["body_md"],
            overwrite=False,
        )

    versions = knowledge_store.list_versions(ctx.db, card_id)
    start_idx = from_index - 1
    sliced = versions[start_idx:]

    def _build_ver_payload(
        ver_out: list[dict[str, Any]],
        *,
        truncated: bool,
        next_from_index: int | None,
    ) -> dict[str, Any]:
        return {
            "ok": True,
            "card_id": card_id,
            "title": card["title"],
            "workspace_id": card_ws,
            "total_versions": len(versions),
            "from_index": from_index,
            "to_index": (from_index + len(ver_out) - 1) if ver_out else 0,
            "truncated": truncated,
            "next_from_index": next_from_index,
            "versions": ver_out,
        }

    packed: list[dict[str, Any]] = []
    for v in sliced:
        body = str(v.get("body") or "")
        blks = _blocks_from_version(v)
        non_empty_blks = [b for b in blks if b.markdown.strip()]
        entry = {
            "version_id": v["id"],
            "kind": v["kind"],
            "created_at": v["created_at"],
            "block_count": len(non_empty_blks),
            "locked_block_count": sum(1 for b in non_empty_blks if b.locked),
            "char_count": len(body),
            "preview": body.strip()[:VERSION_PREVIEW_CHARS],
        }
        probe = _build_ver_payload(
            [*packed, entry],
            truncated=True,
            next_from_index=len(versions) + 1,
        )
        if len(_dump(probe)) <= SAFE_TOOL_JSON_CHARS:
            packed.append(entry)
        else:
            break

    has_more = (start_idx + len(packed)) < len(versions)
    next_from_index = (from_index + len(packed)) if has_more else None
    _record_cross_ws_read(ctx, card_id, card_ws, sum(len(v["preview"]) for v in packed))
    return _dump(_build_ver_payload(packed, truncated=has_more, next_from_index=next_from_index))


def _stale_response(exc: Exception) -> str:
    return _dump(
        {
            "ok": False,
            "error": "PLAN_STALE",
            "message": str(exc) or "内容在等待期间已变化，请重新读取后再提交。",
            "workspace_mutated": False,
        }
    )


def execute_tool(ctx: AgentToolContext, name: str, args: dict[str, Any]) -> str | None:
    if name not in KG_TOOL_NAMES:
        return None

    if name == "kg_list_workspaces":
        wss = kg_workspaces.list_workspaces(ctx.db)
        return _dump(
            {
                "ok": True,
                "workspaces": [
                    {
                        "id": w["id"],
                        "title": w["title"],
                        "slug": w["slug"],
                        "card_count": w.get("card_count", 0),
                        "is_default": bool(w.get("is_default")),
                        "is_current": w["id"] == ctx.workspace_id,
                    }
                    for w in wss
                ],
            }
        )
    if name == "kg_search_cards":
        return _exec_search_cards(ctx, args)
    if name == "kg_get_card_neighborhood":
        return _exec_neighborhood(ctx, args)
    if name == "kg_read_card":
        return _exec_read_card(ctx, args)
    if name == "kg_get_card_materials":
        return _exec_get_card_materials(ctx, args)
    if name == "kg_list_card_versions":
        return _exec_list_card_versions(ctx, args)

    def _verify(conn: sqlite3.Connection) -> None:
        _verify_db_basis(conn, ctx.basis)

    try:
        _verify_material_basis(ctx.db, ctx.basis)

        if name == "kg_create_card":
            create_op: dict[str, Any] = {
                "op": "create_card",
                "temp_id": "__created__",
                "title": args["title"],
                "aliases": args.get("aliases") or [],
                "workspace_id": args.get("workspace_id") or ctx.workspace_id,
            }
            if args.get("body_md"):
                create_op["body_md"] = args["body_md"]
                create_op["sources"] = args.get("sources") or {"items": [], "hand": []}
            ops: list[dict[str, Any]] = [create_op]
            if args.get("owner_id"):
                ops.append(
                    {
                        "op": "place_card",
                        "owner_id": args["owner_id"],
                        "card_id": "__created__",
                        "branch_id": args.get("branch_id") or "",
                        "branch_title": args.get("branch_title") or "",
                        "kind": args.get("branch_kind") or "child",
                    }
                )
            res = knowledge_store.apply_batch_changes(
                ctx.db, ops, default_workspace_id=ctx.workspace_id, verify_basis=_verify
            )
            new_cid = res["created_cards"].get("__created__", "")
            _refresh_snapshots_after_write(
                ctx,
                overwrite_ids=[new_cid] if new_cid else (),
                meta_only_ids=[str(args["owner_id"])] if args.get("owner_id") else (),
            )
            return _dump(
                {
                    "ok": True,
                    "card_id": new_cid,
                    "workspace_id": create_op["workspace_id"],
                    "workspace_mutated": True,
                }
            )

        if name == "kg_update_card_meta":
            knowledge_store.apply_batch_changes(
                ctx.db,
                [{"op": "update_card_meta", "card_id": args["card_id"], "title": args["title"], "aliases": args.get("aliases") or []}],
                default_workspace_id=ctx.workspace_id,
                verify_basis=_verify,
            )
            _refresh_snapshots_after_write(ctx, meta_only_ids=[str(args["card_id"])])
            return _dump({"ok": True, "card_id": args["card_id"], "workspace_mutated": True})

        if name in ("kg_manage_branch", "kg_move_card_workspace", "kg_apply_changes", "kg_merge_cards"):
            ops = args.get("operations") or []
            batch_write_meta = args.get("_batch_write_meta") if isinstance(args.get("_batch_write_meta"), dict) else {}
            meta_touched = args.get("_meta_touched_cards") if isinstance(args.get("_meta_touched_cards"), list) else []
            res = knowledge_store.apply_batch_changes(
                ctx.db,
                ops,
                default_workspace_id=ctx.workspace_id,
                verify_basis=_verify,
            )
            results_list = list(res.get("results") or [])
            removed_ids: set[str] = set()
            overwrite_ids: set[str] = set()
            finalized_ids: set[str] = set()
            for r in results_list:
                rop = r.get("op")
                if rop == "delete_card" and r.get("card_id"):
                    removed_ids.add(str(r["card_id"]))
                elif rop == "merge_cards":
                    if r.get("source_id"):
                        removed_ids.add(str(r["source_id"]))
                    if r.get("target_id"):
                        overwrite_ids.add(str(r["target_id"]))
                elif rop == "create_card" and r.get("card_id"):
                    overwrite_ids.add(str(r["card_id"]))

            _untrack_cards(ctx, removed_ids)

            for idx_str, wmeta in sorted(batch_write_meta.items(), key=lambda kv: int(kv[0])):
                op_idx = int(idx_str)
                if not (0 <= op_idx < len(results_list)):
                    continue
                res_entry = results_list[op_idx]
                cid = str(res_entry.get("card_id") or "")
                if not cid or cid in removed_ids or not isinstance(wmeta, dict):
                    continue
                receipt = _finalize_body_write(ctx, cid, wmeta)
                res_entry.update(receipt)
                finalized_ids.add(cid)

            overwrite_ids -= removed_ids
            overwrite_ids -= finalized_ids
            meta_only_ids = [
                str(cid)
                for cid in meta_touched
                if str(cid) not in removed_ids and str(cid) not in finalized_ids and str(cid) not in overwrite_ids
            ]
            _refresh_snapshots_after_write(ctx, overwrite_ids=overwrite_ids, meta_only_ids=meta_only_ids)

            out: dict[str, Any] = {**res, "results": results_list, "workspace_mutated": True}
            if res.get("deleted_cards"):
                out["undo_actions"] = [
                    _undo_action_for(d["undo_token"], d["title"])
                    for d in res["deleted_cards"]
                ]
            return _dump(_fit_write_receipt(out))

        if name == "kg_write_card_body":
            card_id = str(args["card_id"])
            body_md = str(args["body_md"])
            write_meta = args.get("_write_meta") if isinstance(args.get("_write_meta"), dict) else None
            knowledge_store.apply_batch_changes(
                ctx.db,
                [
                    {
                        "op": "write_card_body",
                        "card_id": card_id,
                        "body_md": body_md,
                        "sources": args.get("sources") or {"items": [], "hand": []},
                        "before": args.get("before") or {},
                        "version_kind": args.get("version_kind") or "written",
                    }
                ],
                default_workspace_id=ctx.workspace_id,
                verify_basis=_verify,
            )
            if write_meta is None:
                actual_text = kg_runs.material_of(ctx.db).text(card_id)
                actual_blocks = updates.split(actual_text) if actual_text.body.strip() else []
                write_meta = {
                    "mode": "body_md",
                    "old_rev": "",
                    "expected_body": body_md,
                    "expected_block_count": len(actual_blocks),
                    "mapping_exact": False,
                    "touched_locked": False,
                    "resolved_citations": [],
                    "dropped_labels": [],
                    "version_saved": True,
                }
            receipt = _finalize_body_write(ctx, card_id, write_meta)
            return _dump(_fit_write_receipt({"ok": True, **receipt, "workspace_mutated": True}))

        if name == "kg_split_card":
            res = kg_split.split_apply(
                ctx.db,
                str(args["card_id"]),
                {
                    "parent_summary": args.get("parent_summary", ""),
                    "parent_item_keys": args.get("parent_item_keys", []),
                    "children": args.get("children", []),
                    "branch_title": args.get("branch_title") or "下级",
                },
                verify_basis=_verify,
            )
            refresh_ids = [str(args["card_id"]), *[str(c["id"]) for c in (res.get("children") or []) if c.get("id")]]
            _refresh_snapshots_after_write(ctx, overwrite_ids=refresh_ids)
            return _dump({**res, "workspace_mutated": True})

        if name == "kg_delete_card":
            res = knowledge_store.apply_batch_changes(
                ctx.db,
                [{"op": "delete_card", "card_id": args["card_id"]}],
                default_workspace_id=ctx.workspace_id,
                verify_basis=_verify,
            )
            _untrack_cards(ctx, [str(args["card_id"])])
            deleted = (res.get("deleted_cards") or [{}])[0]
            token = str(deleted.get("undo_token") or "")
            title = str(deleted.get("title") or args.get("title") or args["card_id"])
            return _dump(
                {
                    "ok": True,
                    "card_id": args["card_id"],
                    "title": title,
                    "undo_token": token,
                    "undo_actions": [_undo_action_for(token, title)] if token else [],
                    "workspace_mutated": True,
                }
            )

        if name == "kg_delete_branch":
            knowledge_store.apply_batch_changes(
                ctx.db,
                [{"op": "delete_branch", "branch_id": args["branch_id"]}],
                default_workspace_id=ctx.workspace_id,
                verify_basis=_verify,
            )
            if args.get("owner_id"):
                _refresh_snapshots_after_write(ctx, meta_only_ids=[str(args["owner_id"])])
            return _dump({"ok": True, "branch_id": args["branch_id"], "workspace_mutated": True})

    except knowledge_store.PlanStaleError as exc:
        return _stale_response(exc)
    except Exception as exc:
        return _dump({"ok": False, "error": type(exc).__name__, "message": str(exc), "workspace_mutated": False})

    return None


def _short(text: str, limit: int) -> str:
    clean = " ".join(str(text or "").split())
    if limit <= 0:
        return ""
    if len(clean) <= limit:
        return clean
    if limit == 1:
        return "…"
    return clean[: limit - 1] + "…"


def _detect_external_changes(
    ctx: AgentToolContext,
) -> list[tuple[str, str, dict[str, Any] | None, str]]:
    """Return ``(card_id, 'deleted'|'changed', latest_snap_or_none, title)`` most recent first."""
    with _SESSION_TRACK_LOCK:
        bucket = _get_session_bucket_locked(ctx)
        tracked = [
            (cid, entry.title, entry.updated_at, entry.body_sha)
            for cid, entry in reversed(list(bucket.cards.items()))
            if entry.snapshot_initialized
        ]
    if not tracked:
        return []
    snaps = knowledge_store.list_card_snapshots(ctx.db, [t[0] for t in tracked])
    changes: list[tuple[str, str, dict[str, Any] | None, str]] = []
    for cid, old_title, old_updated_at, old_body_sha in tracked:
        snap = snaps.get(cid)
        if snap is None:
            changes.append((cid, "deleted", None, old_title))
        elif (
            snap["updated_at"] != old_updated_at
            or _sha256(snap["body_md"]) != old_body_sha
            or snap["title"] != old_title
        ):
            changes.append((cid, "changed", snap, snap["title"] or old_title))
    return changes


def _acknowledge_emitted_changes(
    ctx: AgentToolContext,
    emitted: list[tuple[str, str, dict[str, Any] | None, str]],
) -> None:
    if not emitted:
        return
    with _SESSION_TRACK_LOCK:
        bucket = _get_session_bucket_locked(ctx)
        for cid, kind, snap, _ in emitted:
            if kind == "deleted":
                bucket.cards.pop(cid, None)
            elif snap is not None and cid in bucket.cards:
                entry = bucket.cards[cid]
                entry.title = snap["title"]
                entry.updated_at = snap["updated_at"]
                entry.body_sha = _sha256(snap["body_md"])
                entry.snapshot_initialized = True


def _pack_external_changes(
    changes: list[tuple[str, str, dict[str, Any] | None, str]],
    budget: int,
    *,
    prefix_overhead: int,
) -> tuple[str, list[tuple[str, str, dict[str, Any] | None, str]]]:
    """Pack ``外部变更:...`` strictly within ``budget`` without truncating any card ID."""
    if not changes or budget <= prefix_overhead + len("外部变更:"):
        return "", []
    inner_limit = budget - prefix_overhead
    shown: list[str] = []
    emitted: list[tuple[str, str, dict[str, Any] | None, str]] = []
    for idx, ch in enumerate(changes):
        cid, kind, _snap, title = ch
        tag = "已删" if kind == "deleted" else "已改"
        remaining_after = len(changes) - (idx + 1)
        suffix = f",另有{remaining_after}张" if remaining_after > 0 else ""
        placed = False
        for max_t in (16, 8, 0):
            item = f"{tag}{cid}({_short(title, max_t)})" if max_t else f"{tag}{cid}"
            cand = f"外部变更:{','.join([*shown, item])}{suffix}"
            if len(cand) <= inner_limit:
                shown.append(item)
                emitted.append(ch)
                placed = True
                break
        if not placed:
            break
    if shown:
        leftover = len(changes) - len(emitted)
        suffix = f",另有{leftover}张" if leftover > 0 else ""
        return f"外部变更:{','.join(shown)}{suffix}", emitted
    only_more = f"外部变更:另有{len(changes)}张"
    if len(only_more) <= inner_limit:
        return only_more, []
    return "", []


def format_ui_context(ctx: AgentToolContext, ui_context: dict[str, Any]) -> str:
    """Format transient canvas focus and external-change alerts strictly within 300 chars without truncating IDs."""
    ui_dict = ui_context if isinstance(ui_context, dict) else {}
    ext_changes = _detect_external_changes(ctx)
    if not ui_dict and not ext_changes:
        return ""

    if not ui_dict:
        ext_seg, emitted = _pack_external_changes(
            ext_changes,
            MAX_UI_CONTEXT_CHARS,
            prefix_overhead=len("[Focus] "),
        )
        if not ext_seg:
            return ""
        _acknowledge_emitted_changes(ctx, emitted)
        return f"[Focus] {ext_seg}"

    ext_seg, emitted = _pack_external_changes(
        ext_changes,
        EXTERNAL_CHANGES_RESERVED_CHARS,
        prefix_overhead=len(" | "),
    )
    focus_limit = MAX_UI_CONTEXT_CHARS - (len(f" | {ext_seg}") if ext_seg else 0)

    guardrails = kg_ai.get_agent_guardrails(ctx.db)
    max_open = int(guardrails["focus_max_open_cards"])

    graph = _load_graph_readonly(ctx.db)
    cards = _card_map(graph)
    ws_titles = _ws_title_map(graph)
    ws_title = _short(ws_titles.get(ctx.workspace_id, ctx.workspace_id), 24)

    segments: list[str] = [f"区:{ws_title}"]

    def _joined(parts: list[str]) -> str:
        return f"[Focus] {' | '.join(parts)}"

    if len(_joined(segments)) > focus_limit:
        segments = [f"区:{_short(ws_title, 10)}"]
        if len(_joined(segments)) > focus_limit:
            segments = ["区:"]

    center_id = str(ui_dict.get("center_card_id") or "").strip()
    center = cards.get(center_id) if center_id else None
    if center is not None:
        title = str(center.get("title") or "")
        for max_t in (28, 16, 8, 0):
            label = f"中心:{center_id}" + (f"({_short(title, max_t)})" if max_t else "")
            if len(_joined([*segments, label])) <= focus_limit:
                segments.append(label)
                break

        br_names = [str(b.get("title") or "") for b in center.get("branches", []) if b.get("title")]
        if br_names:
            rem = focus_limit - len(_joined(segments)) - len(" | 分支:")
            if rem >= 4:
                packed: list[str] = []
                for idx, bn in enumerate(br_names):
                    short_bn = _short(bn, 12)
                    cand = ",".join([*packed, short_bn])
                    if len(cand) <= rem:
                        packed.append(short_bn)
                    else:
                        left = len(br_names) - idx
                        more = f"+{left}"
                        if packed and len(",".join([*packed, more])) <= rem:
                            packed.append(more)
                        break
                if packed:
                    segments.append(f"分支:{','.join(packed)}")

    raw_open = ui_dict.get("open_card_ids") or []
    open_ids: list[str] = []
    if isinstance(raw_open, list):
        for x in raw_open:
            sid = str(x or "").strip()
            if sid and sid in cards and sid not in open_ids:
                open_ids.append(sid)

    if open_ids:
        shown: list[str] = []
        shown_count = 0
        for cid in open_ids[:max_open]:
            ctitle = str(cards[cid].get("title") or "")
            placed = False
            for max_t in (18, 10, 0):
                item = f"{cid}({_short(ctitle, max_t)})" if max_t else cid
                remaining_after = len(open_ids) - (shown_count + 1)
                suffix = f",另有{remaining_after}张" if remaining_after > 0 else ""
                cand_seg = f"展开:{','.join([*shown, item])}{suffix}"
                if len(_joined([*segments, cand_seg])) <= focus_limit:
                    shown.append(item)
                    shown_count += 1
                    placed = True
                    break
            if not placed:
                break
        leftover = len(open_ids) - shown_count
        if shown:
            suffix = f",另有{leftover}张" if leftover > 0 else ""
            segments.append(f"展开:{','.join(shown)}{suffix}")
        elif leftover > 0:
            only_more = f"展开:另有{leftover}张"
            if len(_joined([*segments, only_more])) <= focus_limit:
                segments.append(only_more)

    if ext_seg:
        segments.append(ext_seg)
        _acknowledge_emitted_changes(ctx, emitted)
    return _joined(segments)[:MAX_UI_CONTEXT_CHARS]
