"""Text from the user's Claude Code, with a fake program in its place."""
from __future__ import annotations

import asyncio
import sys
import textwrap
import time
from pathlib import Path

import pytest

from backend.core import text_models
from backend.core.chat_engines import EngineSettings, claude_code, get_engine
from backend.core.chat_engines.claude_code import ClaudeCodeError
from backend.core.db import HeronDB
from backend.core.text_models import CLAUDE_CODE_ID, TextClient, text_model_name

FAKE = textwrap.dedent(
    """
    import json, os, sys, time
    args, here = sys.argv[1:], os.path.dirname(os.path.abspath(__file__))
    prompt = sys.stdin.buffer.read().decode("utf-8")
    if prompt == "wait":
        open(os.path.join(here, "started"), "w").close()
        time.sleep(60)
    if prompt == "crash":
        sys.exit("it broke")
    if prompt == "signed out":
        print(json.dumps({"type": "result", "subtype": "success", "is_error": True,
                          "result": "Not logged in \\u00b7 Please run /login"}))
        sys.exit(1)
    rules = open(args[args.index("--system-prompt-file") + 1], encoding="utf-8").read()
    answer = {"rules": rules, "prompt": prompt, "tools": args[args.index("--tools") + 1],
              "model": args[args.index("--model") + 1] if "--model" in args else "",
              "files": os.listdir(".")}
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                      "result": "```json\\n" + json.dumps(answer) + "\\n```"}))
    """
)


@pytest.fixture
def db(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> HeronDB:
    (tmp_path / "fake.py").write_text(FAKE, encoding="utf-8")
    monkeypatch.setattr(get_engine(CLAUDE_CODE_ID), "require_executable", lambda: tmp_path / "fake.py")
    spawn = text_models.process_tree.spawn
    monkeypatch.setattr(
        text_models.process_tree, "spawn", lambda cmd, *a, **k: spawn([sys.executable, *cmd], *a, **k)
    )
    return HeronDB(db_path=tmp_path / "heron.db")


def ask(db: HeronDB, prompt: str):
    return asyncio.run(TextClient(db).chat_json(CLAUDE_CODE_ID, "规则", prompt, label="x"))


def test_claude_code_answers_without_tools_or_project_files(db: HeronDB) -> None:
    EngineSettings(model="sonnet").save(db, CLAUDE_CODE_ID)
    answer = ask(db, "转写稿")
    assert answer == {"rules": "规则", "prompt": "转写稿", "tools": "", "model": "sonnet",
                      "files": ["system.md"]}
    assert text_model_name(db, CLAUDE_CODE_ID) == "Claude Code (sonnet)"


def test_problems_are_explained(db: HeronDB) -> None:
    with pytest.raises(ClaudeCodeError, match="尚未登录"):
        ask(db, "signed out")
    with pytest.raises(ClaudeCodeError, match="it broke"):
        ask(db, "crash")
    EngineSettings(enabled=False).save(db, CLAUDE_CODE_ID)
    with pytest.raises(ClaudeCodeError, match="停用"):
        ask(db, "转写稿")
    assert text_model_name(db, CLAUDE_CODE_ID) == ""


def test_cancelling_ends_the_program(db: HeronDB, tmp_path: Path) -> None:
    async def go() -> None:
        task = asyncio.create_task(TextClient(db).chat_json(CLAUDE_CODE_ID, "", "wait"))
        while not (tmp_path / "started").exists():
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    started = time.monotonic()
    asyncio.run(go())
    assert time.monotonic() - started < 30 and not claude_code.process_tree._live
