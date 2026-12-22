"""Workspace-sandboxed tools for the Heron Framework Agent."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

from .db import HeronDB
from .module_registry import get_module, resolve_module_workspace_dir

MAX_READ_CHARS = 24_000
MAX_TOOL_OUTPUT_CHARS = 12_000
IGNORE_DIRS = {".git", "__pycache__", "node_modules", ".venv"}
SEARCHABLE_EXTS = {".md", ".txt", ".json", ".yaml", ".yml", ".csv", ".py", ".ts", ".tsx"}


def resolve_workspace_root(db: HeronDB, module_type: str, workspace_id: str) -> Path:
    """Resolve the filesystem root for a given module_type and workspace_id."""
    root = resolve_module_workspace_dir(db, module_type, workspace_id, create=True)
    if root is None:
        raise ValueError(f"{module_type} '{workspace_id}' not found")
    return root


def get_agents_md_path(ws_root: Path) -> Path:
    return ws_root / "Agents.md"


def read_agents_md(ws_root: Path) -> tuple[bool, str]:
    p = get_agents_md_path(ws_root)
    if not p.is_file():
        return False, ""
    return True, p.read_text(encoding="utf-8", errors="replace")


def write_agents_md(ws_root: Path, content: str) -> Path:
    p = get_agents_md_path(ws_root)
    os.makedirs(p.parent, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


def _validate_folder_segment(value: str, label: str) -> str:
    raw = (value or "").strip()
    if not raw or raw in (".", "..") or "/" in raw or "\\" in raw:
        raise ValueError(f"Invalid {label}: {value!r}")
    return raw


def get_folder_agents_md_path(data_root: Path, module_type: str, folder_id: str) -> Path:
    """Return <data_root>/folders/<module_type>/<folder_id>/Agents.md."""
    mod = _validate_folder_segment(module_type, "module_type")
    fid = _validate_folder_segment(folder_id, "folder_id")
    return Path(data_root) / "folders" / mod / fid / "Agents.md"


def read_folder_agents_md(
    data_root: Path, module_type: str, folder_id: str
) -> tuple[bool, str]:
    p = get_folder_agents_md_path(data_root, module_type, folder_id)
    if not p.is_file():
        return False, ""
    try:
        return True, p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False, ""


def write_folder_agents_md(
    data_root: Path, module_type: str, folder_id: str, content: str
) -> Path:
    p = get_folder_agents_md_path(data_root, module_type, folder_id)
    os.makedirs(p.parent, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


def delete_folder_agents_md(data_root: Path, module_type: str, folder_id: str) -> None:
    """Best-effort removal of a folder's Agents.md and its now-empty directories.

    Missing files/directories are ignored, and the shared ``folders`` root is kept.
    """
    try:
        p = get_folder_agents_md_path(data_root, module_type, folder_id)
    except ValueError:
        return
    try:
        p.unlink(missing_ok=True)
    except OSError:
        pass

    folders_root = Path(data_root) / "folders"
    cur = p.parent
    while cur != folders_root and cur != cur.parent:
        try:
            cur.rmdir()
        except OSError:
            break
        cur = cur.parent


def read_folder_agents_md_for_workspace(
    db: HeronDB, module_type: str, workspace_id: str
) -> tuple[bool, str]:
    """Read the folder Agents.md inherited by any registered module's workspace."""
    mod = (module_type or "").strip()
    wid = (workspace_id or "").strip()
    if not mod or not wid:
        return False, ""
    manifest = get_module(mod)
    if manifest is None or manifest.list_workspaces is None:
        return False, ""
    item = next(
        (w for w in manifest.list_workspaces(db) if str(w.get("id") or "") == wid), None
    )
    if not item:
        return False, ""
    folder_id = str(item.get("folder_id") or "").strip()
    if not folder_id:
        return False, ""
    folder = db.get_folder(folder_id)
    if not folder or folder.get("module_type") != mod:
        return False, ""
    try:
        return read_folder_agents_md(db.get_data_root(), mod, folder_id)
    except ValueError:
        return False, ""


def resolve_safe_path(ws_root: Path, rel_path: str = ".") -> Path:
    """Resolve rel_path strictly inside ws_root, blocking traversal and absolute paths."""
    root_resolved = ws_root.resolve()
    raw = (rel_path or ".").strip()
    if not raw or raw == ".":
        return root_resolved
    cand = Path(raw)
    if cand.is_absolute():
        raise ValueError(f"Absolute paths are not allowed: '{rel_path}'. Use a path relative to workspace root.")
    target = (root_resolved / cand).resolve()
    if not target.is_relative_to(root_resolved):
        raise ValueError(f"Path traversal blocked: '{rel_path}' escapes workspace root.")
    return target


def _truncate(text: str, limit: int = MAX_TOOL_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated {len(text) - limit} chars]"


def tool_list_files(ws_root: Path, path: str = ".", max_depth: int = 3) -> str:
    base = resolve_safe_path(ws_root, path)
    if not base.exists():
        return f"Path does not exist: {path}"
    if base.is_file():
        return str(base.relative_to(ws_root.resolve()))

    root_resolved = ws_root.resolve()
    entries: list[str] = []
    max_depth = max(1, min(int(max_depth), 6))

    def _walk(cur: Path, depth: int) -> None:
        if len(entries) >= 200 or depth > max_depth:
            return
        try:
            children = sorted(cur.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
        except OSError:
            return
        for child in children:
            if child.name in IGNORE_DIRS:
                continue
            rel = child.relative_to(root_resolved).as_posix()
            if child.is_dir():
                entries.append(f"{rel}/")
                _walk(child, depth + 1)
            else:
                size = child.stat().st_size if child.exists() else 0
                entries.append(f"{rel} ({size} B)")
            if len(entries) >= 200:
                break

    _walk(base, 1)
    if not entries:
        return "(empty directory)"
    return "\n".join(entries)


def tool_read_file(ws_root: Path, path: str, start_line: int = 1, end_line: int = 200) -> str:
    target = resolve_safe_path(ws_root, path)
    if not target.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
    total = len(lines)
    s = max(1, int(start_line))
    e = min(total, max(s, int(end_line)))
    if e - s + 1 > 350:
        e = s + 349
    numbered = [f"{idx}: {lines[idx - 1]}" for idx in range(s, e + 1)]
    header = f"File: {path} (lines {s}-{e} of {total})\n"
    return _truncate(header + "\n".join(numbered), MAX_READ_CHARS)


def tool_write_file(ws_root: Path, path: str, content: str) -> str:
    target = resolve_safe_path(ws_root, path)
    os.makedirs(target.parent, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return f"Wrote {len(content)} chars to {path}"


def tool_edit_file(ws_root: Path, path: str, target: str, replacement: str) -> str:
    file_path = resolve_safe_path(ws_root, path)
    if not file_path.is_file():
        raise FileNotFoundError(f"File not found: {path}")
    text = file_path.read_text(encoding="utf-8", errors="replace")
    if target not in text:
        raise ValueError(f"Target text not found in {path}")
    updated = text.replace(target, replacement, 1)
    file_path.write_text(updated, encoding="utf-8")
    return f"Edited {path} (replaced 1 occurrence)"


def tool_search_files(ws_root: Path, query: str, path: str = ".", max_results: int = 40) -> str:
    base = resolve_safe_path(ws_root, path)
    q = (query or "").strip().lower()
    if not q:
        return "Query cannot be empty."
    root_resolved = ws_root.resolve()
    hits: list[str] = []
    limit = max(1, min(int(max_results), 100))

    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames if d not in IGNORE_DIRS]
        for fname in filenames:
            fp = Path(dirpath) / fname
            if fp.suffix.lower() not in SEARCHABLE_EXTS:
                continue
            try:
                lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            rel = fp.relative_to(root_resolved).as_posix()
            for idx, line in enumerate(lines, start=1):
                if q in line.lower():
                    hits.append(f"{rel}:{idx}: {line.strip()[:200]}")
                    if len(hits) >= limit:
                        return "\n".join(hits)
    return "\n".join(hits) if hits else f"No matches for '{query}'."


def tool_get_workspace_summary(
    db: HeronDB, module_type: str, workspace_id: str, ws_root: Path
) -> str:
    has_agents, _ = read_agents_md(ws_root)
    if module_type == "syllabus":
        syl = db.get_syllabus(workspace_id) or {}
        summary = {
            "module_type": "syllabus",
            "id": workspace_id,
            "title": syl.get("title", ""),
            "subject": syl.get("subject", ""),
            "status": syl.get("status", ""),
            "point_count": syl.get("point_count", 0),
            "workspace_root": str(ws_root),
            "has_agents_md": has_agents,
        }
    elif module_type == "quiz":
        from backend.modules.quiz.repository import count_deck_items, get_deck

        deck = get_deck(db, workspace_id) or {}
        summary = {
            "module_type": "quiz",
            "id": workspace_id,
            "slug": deck.get("slug", ""),
            "title": deck.get("title", ""),
            "question_type": deck.get("question_type", ""),
            "source_type": deck.get("source_type", ""),
            "version": deck.get("version", 1),
            "status": deck.get("status", ""),
            "item_count": count_deck_items(db, workspace_id) if deck else 0,
            "workspace_root": str(ws_root),
            "has_agents_md": has_agents,
        }
    else:
        ws = db.get_workspace(workspace_id) or {}
        summary = {
            "module_type": module_type,
            "id": workspace_id,
            "title": ws.get("title", ""),
            "subject": ws.get("subject", ""),
            "status": ws.get("status", ""),
            "workspace_root": str(ws_root),
            "has_agents_md": has_agents,
        }
    return json.dumps(summary, ensure_ascii=False, indent=2)


def tool_run_command(ws_root: Path, command: str, timeout_s: int = 30) -> str:
    proc = subprocess.run(
        command,
        shell=True,
        cwd=str(ws_root.resolve()),
        capture_output=True,
        text=True,
        timeout=max(1, min(int(timeout_s), 60)),
    )
    out = []
    if proc.stdout:
        out.append(f"STDOUT:\n{proc.stdout}")
    if proc.stderr:
        out.append(f"STDERR:\n{proc.stderr}")
    out.append(f"EXIT_CODE: {proc.returncode}")
    return _truncate("\n".join(out), 8000)


def get_openai_tools(
    include_run_command: bool = False,
    module_type: str = "",
) -> list[dict[str, Any]]:
    tools: list[dict[str, Any]] = [
        {
            "type": "function",
            "function": {
                "name": "list_files",
                "description": "List files and directories inside the current workspace.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative path within workspace (default '.')"},
                        "max_depth": {"type": "integer", "description": "Max directory depth (1-6, default 3)"},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Read a text/markdown/json file inside the workspace with line numbers.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative path to file"},
                        "start_line": {"type": "integer", "description": "1-indexed start line (default 1)"},
                        "end_line": {"type": "integer", "description": "1-indexed end line (default 200)"},
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "write_file",
                "description": "Create or overwrite a file inside the workspace.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative path to file"},
                        "content": {"type": "string", "description": "Full file content"},
                    },
                    "required": ["path", "content"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "edit_file",
                "description": "Replace an exact text block in an existing workspace file.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative path to file"},
                        "target": {"type": "string", "description": "Exact existing text to replace"},
                        "replacement": {"type": "string", "description": "Replacement text"},
                    },
                    "required": ["path", "target", "replacement"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_files",
                "description": "Search for a text query across workspace markdown/json/text files.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Case-insensitive search text"},
                        "path": {"type": "string", "description": "Relative directory to search (default '.')"},
                        "max_results": {"type": "integer", "description": "Max matches to return (default 40)"},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_workspace_summary",
                "description": "Get metadata and status summary for the current workspace.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
    ]
    if include_run_command:
        tools.append(
            {
                "type": "function",
                "function": {
                    "name": "run_command",
                    "description": "Run a shell command inside the workspace root directory.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "command": {"type": "string", "description": "Shell command to execute"},
                        },
                        "required": ["command"],
                    },
                },
            }
        )
    if module_type == "quiz":
        from backend.modules.quiz.mcp_service import (
            get_quiz_agent_dock_tools,
            get_quiz_openai_tools,
        )

        tools.extend(get_quiz_openai_tools())
        tools.extend(get_quiz_agent_dock_tools())
    return tools


def execute_tool(
    name: str,
    args: dict[str, Any],
    *,
    db: HeronDB,
    module_type: str,
    workspace_id: str,
    ws_root: Path,
    session_id: str | None = None,
) -> str:
    """Execute a sandboxed workspace tool by name."""
    if name == "list_files":
        return tool_list_files(ws_root, path=str(args.get("path", ".")), max_depth=int(args.get("max_depth", 3)))
    if name == "read_file":
        return tool_read_file(
            ws_root,
            path=str(args["path"]),
            start_line=int(args.get("start_line", 1)),
            end_line=int(args.get("end_line", 200)),
        )
    if name == "write_file":
        return tool_write_file(ws_root, path=str(args["path"]), content=str(args["content"]))
    if name == "edit_file":
        return tool_edit_file(
            ws_root,
            path=str(args["path"]),
            target=str(args["target"]),
            replacement=str(args["replacement"]),
        )
    if name == "search_files":
        return tool_search_files(
            ws_root,
            query=str(args["query"]),
            path=str(args.get("path", ".")),
            max_results=int(args.get("max_results", 40)),
        )
    if name == "get_workspace_summary":
        return tool_get_workspace_summary(db, module_type, workspace_id, ws_root)
    if name == "run_command":
        return tool_run_command(ws_root, command=str(args["command"]))
    if module_type == "quiz":
        from backend.modules.quiz.mcp_service import (
            AGENT_DOCK_QUIZ_TOOLS,
            execute_quiz_agent_dock_tool,
            execute_quiz_mcp_tool,
        )
        from backend.modules.quiz.schema import MCP_WHITELIST_TOOLS

        if name in MCP_WHITELIST_TOOLS:
            result = execute_quiz_mcp_tool(
                db,
                name,
                args,
                channel="agent_dock",
                workspace_dir=ws_root,
            )
            return _truncate(json.dumps(result, ensure_ascii=False, indent=2), MAX_TOOL_OUTPUT_CHARS)
        if name in AGENT_DOCK_QUIZ_TOOLS:
            result = execute_quiz_agent_dock_tool(
                db,
                name,
                args,
                deck_id=workspace_id,
                session_id=session_id,
            )
            encoded = json.dumps(result, ensure_ascii=False, indent=2)
            # Keep mutation/restore payloads intact so agent_harness can parse workspace_mutated JSON.
            if name in ("quiz_edit_deck", "quiz_restore_backup"):
                return encoded
            return _truncate(encoded, MAX_TOOL_OUTPUT_CHARS)
    raise ValueError(f"Unknown tool: {name}")
