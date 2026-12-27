"""Unified per-module AI tool & MCP tool metadata and policy registry.

Stores only delta overrides in ``global_settings`` under ``agent_tools.<module_id>``
and ``mcp_tools.<module_id>``. Zero SQLite schema changes and zero business-module imports.
"""
from __future__ import annotations

import json
from typing import Any, Literal

from .db import HeronDB
from .material_agent_tools import get_material_tool_specs
from .module_registry import AgentToolSpec, ModuleManifest, get_module

SHARED_FILE_TOOL_SPECS: tuple[AgentToolSpec, ...] = (
    AgentToolSpec(
        name="list_files",
        group="shared_file",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="列出工作区文件",
        label_en="List Workspace Files",
        description_zh="列出工作区目录中的文件结构。",
        description_en="List files and directories inside the workspace.",
    ),
    AgentToolSpec(
        name="read_file",
        group="shared_file",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="读取工作区文件",
        label_en="Read Workspace File",
        description_zh="按行号读取工作区内的文本、Markdown 或 JSON 文件。",
        description_en="Read a text, Markdown, or JSON file inside the workspace.",
    ),
    AgentToolSpec(
        name="search_files",
        group="shared_file",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="搜索工作区文件",
        label_en="Search Workspace Files",
        description_zh="在工作区文本文件中搜索关键词。",
        description_en="Search text queries across workspace files.",
    ),
    AgentToolSpec(
        name="get_workspace_summary",
        group="shared_file",
        access="read",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="获取工作区摘要",
        label_en="Get Workspace Summary",
        description_zh="获取当前工作区的元信息与状态摘要。",
        description_en="Get metadata and status summary for the current workspace.",
    ),
    AgentToolSpec(
        name="write_file",
        group="shared_file",
        access="write",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="写入工作区文件",
        label_en="Write Workspace File",
        description_zh="在工作区内创建或覆盖文件。",
        description_en="Create or overwrite a file inside the workspace.",
    ),
    AgentToolSpec(
        name="edit_file",
        group="shared_file",
        access="write",
        destructive=False,
        default_enabled=True,
        default_policy="auto",
        min_policy="auto",
        label_zh="编辑工作区文件",
        label_en="Edit Workspace File",
        description_zh="精确替换工作区文件中的指定文本块。",
        description_en="Replace an exact text block inside an existing workspace file.",
    ),
    AgentToolSpec(
        name="run_command",
        group="shared_file",
        access="write",
        destructive=False,
        default_enabled=True,
        default_policy="ask",
        min_policy="auto",
        label_zh="执行工作区命令",
        label_en="Run Workspace Command",
        description_zh="在工作区根目录执行 Shell 命令。",
        description_en="Run a shell command inside the workspace root directory.",
    ),
)

_READ_NAME_MARKERS = ("_get_", "_list_", "_search_", "_read_", "_validate_")


def _agent_settings_key(module_id: str) -> str:
    return f"agent_tools.{module_id}"


def _mcp_settings_key(module_id: str) -> str:
    return f"mcp_tools.{module_id}"


def _load_overrides(db: HeronDB, key: str) -> dict[str, dict[str, Any]]:
    try:
        raw = db.get_global_settings().get(key, "")
        if not raw:
            return {}
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return {}
        return {
            str(k): dict(v)
            for k, v in parsed.items()
            if isinstance(k, str) and isinstance(v, dict)
        }
    except Exception:
        return {}


def _save_overrides(db: HeronDB, key: str, data: dict[str, dict[str, Any]]) -> None:
    db.set_global_setting(key, json.dumps(data, ensure_ascii=False))


def _synthesize_module_tool_specs(manifest: ModuleManifest) -> list[AgentToolSpec]:
    if manifest.agent.tool_specs is not None:
        return list(manifest.agent.tool_specs())
    if manifest.agent.list_tools is None:
        return []
    specs: list[AgentToolSpec] = []
    for entry in manifest.agent.list_tools():
        fn = entry.get("function") if isinstance(entry, dict) else None
        if not isinstance(fn, dict):
            continue
        name = str(fn.get("name") or "").strip()
        if not name:
            continue
        desc = str(fn.get("description") or "").strip()
        is_read = any(marker in name for marker in _READ_NAME_MARKERS)
        specs.append(
            AgentToolSpec(
                name=name,
                group="module",
                access="read" if is_read else "write",
                destructive=False,
                default_enabled=True,
                default_policy="auto",
                min_policy="auto",
                label_zh=name,
                label_en=name,
                description_zh=desc,
                description_en=desc,
            )
        )
    return specs


def get_module_agent_tool_specs(manifest: ModuleManifest) -> list[AgentToolSpec]:
    """Return module-declared, shared file, and (when mapping_target) shared material specs."""
    if not manifest.supports_ai_agent():
        return []
    specs: list[AgentToolSpec] = []
    specs.extend(_synthesize_module_tool_specs(manifest))
    specs.extend(SHARED_FILE_TOOL_SPECS)
    if manifest.mapping_target is not None:
        specs.extend(get_material_tool_specs())
    return specs


def _command_policy_pair(command_policy: str | None) -> tuple[bool, str] | None:
    if command_policy == "disabled":
        return False, "ask"
    if command_policy == "ask":
        return True, "ask"
    if command_policy == "auto":
        return True, "auto"
    return None


def _compute_defaults(
    manifest: ModuleManifest,
    spec: AgentToolSpec,
    *,
    command_policy: str | None = None,
) -> tuple[bool, str]:
    """Compute effective default (enabled, policy) before applying explicit user overrides."""
    if spec.name == "run_command":
        base = _command_policy_pair(command_policy)
        enabled, policy = base if base is not None else (spec.default_enabled, spec.default_policy)
    else:
        enabled, policy = spec.default_enabled, spec.default_policy

    mod_ov = manifest.agent.default_shared_tool_overrides.get(spec.name)
    if isinstance(mod_ov, dict):
        if "enabled" in mod_ov:
            enabled = bool(mod_ov["enabled"])
        if "policy" in mod_ov:
            policy = str(mod_ov["policy"])

    policy = "auto" if policy == "auto" else "ask"
    if spec.min_policy == "ask":
        policy = "ask"
    return bool(enabled), policy


def resolve_agent_tool_policy(
    db: HeronDB,
    module_id: str,
    tool_name: str,
    *,
    command_policy: str | None = None,
) -> tuple[bool, str]:
    """Resolve effective ``(enabled, policy)`` for ``tool_name`` inside ``module_id``.

    For ``run_command``, fallback order is strictly:
    explicit module override -> ``default_shared_tool_overrides`` -> request ``command_policy`` -> spec default.
    """
    manifest = get_module(module_id)
    if manifest is None:
        return False, "ask"
    spec = next((s for s in get_module_agent_tool_specs(manifest) if s.name == tool_name), None)
    if spec is None:
        return False, "ask"

    enabled, policy = _compute_defaults(manifest, spec, command_policy=command_policy)
    overrides = _load_overrides(db, _agent_settings_key(module_id))
    ov = overrides.get(tool_name)
    if isinstance(ov, dict):
        if "enabled" in ov:
            enabled = bool(ov["enabled"])
        if "policy" in ov:
            policy = str(ov["policy"])

    policy = "auto" if policy == "auto" else "ask"
    if spec.min_policy == "ask":
        policy = "ask"
    return bool(enabled), policy


def resolve_run_command_mode(
    db: HeronDB,
    module_id: str,
    *,
    command_policy: str | None = None,
) -> Literal["disabled", "ask", "auto"]:
    """Map effective ``run_command`` tool policy to ``disabled | ask | auto``."""
    enabled, policy = resolve_agent_tool_policy(
        db, module_id, "run_command", command_policy=command_policy
    )
    if not enabled:
        return "disabled"
    return "auto" if policy == "auto" else "ask"


def is_mcp_tool_enabled(db: HeronDB, module_id: str, tool_name: str) -> bool:
    """Return whether an external MCP tool is enabled for ``module_id``."""
    overrides = _load_overrides(db, _mcp_settings_key(module_id))
    ov = overrides.get(tool_name)
    if isinstance(ov, dict) and "enabled" in ov:
        return bool(ov["enabled"])
    return True


def _require_manifest(module_id: str) -> ModuleManifest:
    manifest = get_module(module_id)
    if manifest is None:
        raise LookupError(f"Module '{module_id}' not found")
    return manifest


def list_module_ai_tools(
    db: HeronDB,
    module_id: str,
    *,
    command_policy: str | None = None,
) -> dict[str, Any]:
    """Build the full AI tools & MCP policy payload for Module Manager."""
    manifest = _require_manifest(module_id)
    has_agent = manifest.supports_ai_agent()
    agent_overrides = _load_overrides(db, _agent_settings_key(module_id)) if has_agent else {}
    mcp_overrides = _load_overrides(db, _mcp_settings_key(module_id)) if manifest.mcp else {}

    agent_items: list[dict[str, Any]] = []
    if has_agent:
        for spec in get_module_agent_tool_specs(manifest):
            def_enabled, def_policy = _compute_defaults(
                manifest, spec, command_policy=command_policy
            )
            eff_enabled, eff_policy = resolve_agent_tool_policy(
                db, module_id, spec.name, command_policy=command_policy
            )
            agent_items.append(
                {
                    "name": spec.name,
                    "group": spec.group,
                    "access": spec.access,
                    "destructive": spec.destructive,
                    "enabled": eff_enabled,
                    "policy": eff_policy,
                    "default_enabled": def_enabled,
                    "default_policy": def_policy,
                    "min_policy": spec.min_policy,
                    "overridden": spec.name in agent_overrides,
                    "label_zh": spec.label_zh or spec.name,
                    "label_en": spec.label_en or spec.name,
                    "description_zh": spec.description_zh,
                    "description_en": spec.description_en,
                }
            )

    mcp_server_name = ""
    mcp_items: list[dict[str, Any]] = []
    if manifest.mcp is not None:
        mcp_mod = manifest.mcp()
        mcp_server_name = mcp_mod.name
        for tool in mcp_mod.server.tools():
            tname = str(tool.get("name") or "")
            if not tname:
                continue
            ov = mcp_overrides.get(tname)
            enabled = bool(ov["enabled"]) if (isinstance(ov, dict) and "enabled" in ov) else True
            mcp_items.append(
                {
                    "name": tname,
                    "description": str(tool.get("description") or ""),
                    "enabled": enabled,
                    "default_enabled": True,
                    "overridden": tname in mcp_overrides,
                }
            )

    return {
        "module_id": module_id,
        "has_agent_tools": has_agent,
        "has_mcp": manifest.mcp is not None,
        "mcp_server_name": mcp_server_name,
        "effective_command_policy": (
            resolve_run_command_mode(db, module_id, command_policy=command_policy)
            if has_agent
            else None
        ),
        "agent_tools": agent_items,
        "mcp_tools": mcp_items,
    }


def update_module_agent_tool(
    db: HeronDB,
    module_id: str,
    tool_name: str,
    *,
    enabled: bool | None = None,
    policy: str | None = None,
    command_policy: str | None = None,
) -> dict[str, Any]:
    """Persist a delta override for one Agent tool in ``module_id``."""
    manifest = _require_manifest(module_id)
    spec = next((s for s in get_module_agent_tool_specs(manifest) if s.name == tool_name), None)
    if spec is None:
        raise ValueError(f"Agent tool '{tool_name}' does not belong to module '{module_id}'")

    if policy is not None:
        if policy not in ("auto", "ask"):
            raise ValueError(f"Invalid policy '{policy}'; expected 'auto' or 'ask'")
        if spec.min_policy == "ask" and policy != "ask":
            raise ValueError(
                f"Tool '{tool_name}' requires approval (min_policy='ask') and cannot be set to 'auto'."
            )

    def_enabled, def_policy = _compute_defaults(manifest, spec, command_policy=command_policy)
    cur_enabled, cur_policy = resolve_agent_tool_policy(
        db, module_id, tool_name, command_policy=command_policy
    )
    new_enabled = cur_enabled if enabled is None else bool(enabled)
    new_policy = cur_policy if policy is None else policy
    if spec.min_policy == "ask":
        new_policy = "ask"

    overrides = _load_overrides(db, _agent_settings_key(module_id))
    if tool_name == "run_command":
        # Always persist explicit run_command choices so they override global fallback cleanly.
        overrides[tool_name] = {"enabled": new_enabled, "policy": new_policy}
    elif (new_enabled, new_policy) == (def_enabled, def_policy):
        overrides.pop(tool_name, None)
    else:
        overrides[tool_name] = {"enabled": new_enabled, "policy": new_policy}

    _save_overrides(db, _agent_settings_key(module_id), overrides)
    return list_module_ai_tools(db, module_id, command_policy=command_policy)


def update_module_mcp_tool(
    db: HeronDB,
    module_id: str,
    tool_name: str,
    *,
    enabled: bool,
    command_policy: str | None = None,
) -> dict[str, Any]:
    """Persist enable/disable state for one external MCP tool in ``module_id``."""
    manifest = _require_manifest(module_id)
    if manifest.mcp is None:
        raise ValueError(f"Module '{module_id}' does not expose MCP tools")
    mcp_mod = manifest.mcp()
    valid_names = {str(t.get("name") or "") for t in mcp_mod.server.tools()}
    if tool_name not in valid_names:
        raise ValueError(f"MCP tool '{tool_name}' does not belong to module '{module_id}'")

    overrides = _load_overrides(db, _mcp_settings_key(module_id))
    if enabled:
        overrides.pop(tool_name, None)
    else:
        overrides[tool_name] = {"enabled": False}
    _save_overrides(db, _mcp_settings_key(module_id), overrides)
    return list_module_ai_tools(db, module_id, command_policy=command_policy)


def reset_module_ai_tools(
    db: HeronDB,
    module_id: str,
    *,
    command_policy: str | None = None,
) -> dict[str, Any]:
    """Reset all Agent and MCP tool overrides for ``module_id`` back to defaults."""
    _require_manifest(module_id)
    _save_overrides(db, _agent_settings_key(module_id), {})
    _save_overrides(db, _mcp_settings_key(module_id), {})
    return list_module_ai_tools(db, module_id, command_policy=command_policy)
