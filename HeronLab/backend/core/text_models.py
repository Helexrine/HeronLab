"""One way to ask for text, whether an API model or the user's Claude Code writes it."""
from __future__ import annotations

import asyncio
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

from . import process_tree
from .chat_engines import EngineSettings, get_engine
from .chat_engines.claude_code import ClaudeCodeEngine, ClaudeCodeError, build_env
from .db import HeronDB
from .llm_client import LLMClient, extract_json_payload

CLAUDE_CODE_ID = ClaudeCodeEngine.id
_MAX_RUNNING = 2  # each one is a program of its own and uses the same subscription
_TIMEOUT_SEC = 1800


def text_model_name(db: HeronDB, model_id: str) -> str:
    """The model's name, or "" when it does not exist or is turned off."""
    if model_id == CLAUDE_CODE_ID:
        settings = EngineSettings.load(db, CLAUDE_CODE_ID)
        if not settings.enabled:
            return ""
        return f"Claude Code ({settings.model})" if settings.model else "Claude Code"
    return str((db.get_llm_profile(model_id) or {}).get("model") or "")


class TextClient:
    """Takes the id of an API profile or ``CLAUDE_CODE_ID`` where ``LLMClient`` takes a profile."""

    def __init__(self, db: HeronDB) -> None:
        self.db = db
        self._api = LLMClient(db)
        self._claude_slots = asyncio.Semaphore(_MAX_RUNNING)

    async def chat_json(
        self, profile_id: str, system_prompt: str, user_prompt: str, **options: Any
    ) -> Any:
        if profile_id != CLAUDE_CODE_ID:
            return await self._api.chat_json(
                profile_id=profile_id, system_prompt=system_prompt, user_prompt=user_prompt, **options
            )
        async with self._claude_slots:
            return extract_json_payload(await _ask_claude(self.db, system_prompt, user_prompt))


async def _ask_claude(db: HeronDB, system_prompt: str, user_prompt: str) -> str:
    """One answer from Claude Code without tools, files, memory or a saved conversation."""
    settings = EngineSettings.load(db, CLAUDE_CODE_ID)
    if not settings.enabled:
        raise ClaudeCodeError("Claude Code 已在“设置 → 模型”中停用。")
    executable = await asyncio.to_thread(get_engine(CLAUDE_CODE_ID).require_executable)
    with tempfile.TemporaryDirectory(prefix="heron-claude-", ignore_cleanup_errors=True) as tmp:
        rules = Path(tmp) / "system.md"
        rules.write_text(system_prompt, encoding="utf-8")
        cmd: list[str | Path] = [
            executable, "-p", "--restricted", "--strict-mcp-config", "--disable-slash-commands",
            "--tools", "", "--setting-sources", "", "--system-prompt-file", rules,
            "--no-session-persistence", "--output-format", "json",
        ]
        if settings.model:
            cmd += ["--model", settings.model]
        if settings.effort:
            cmd += ["--effort", settings.effort]
        # An empty directory, so that no project instructions are picked up.
        proc = process_tree.spawn(cmd, build_env(), cwd=tmp, stdin=subprocess.PIPE)
        try:
            out, err = await asyncio.to_thread(
                proc.communicate, user_prompt.encode("utf-8"), _TIMEOUT_SEC
            )
        except subprocess.TimeoutExpired as exc:
            raise ClaudeCodeError("Claude Code 太久没有完成，已停止。") from exc
        finally:
            await asyncio.shield(asyncio.to_thread(_end, proc))
    return _read_answer(out, err)


def _end(proc: subprocess.Popen[bytes]) -> None:
    process_tree.kill_tree(proc)
    process_tree.release(proc)


def _read_answer(out: bytes, err: bytes) -> str:
    try:
        result = json.loads(out.decode("utf-8", "replace"))
    except ValueError:
        result = None
    if not isinstance(result, dict):
        detail = (err or out).decode("utf-8", "replace").strip()[-400:]
        raise ClaudeCodeError(f"Claude Code 意外退出：{detail or '没有返回结果'}")
    text = str(result.get("result") or "").strip()
    if result.get("is_error") or result.get("subtype") != "success":
        if "Not logged in" in text or result.get("api_error") == "no_credential":
            raise ClaudeCodeError("Claude Code 尚未登录。登录方法见“设置 → 模型 → Claude Code”。")
        detail = text or "\n".join(str(e) for e in result.get("errors") or [])
        raise ClaudeCodeError(f"Claude Code 出错：{detail or '没有返回结果'}")
    return text
