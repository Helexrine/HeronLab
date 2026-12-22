"""Chat engine selection and the read-only Claude Code engine, run against a scripted stand-in."""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
import textwrap
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core.agent_run_manager import AgentRunManager, agent_run_manager
from backend.core.chat_engines import claude_code
from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app

# Stands in for the real program: records how it was started, then plays the scripted lines.
FAKE_CLAUDE = textwrap.dedent(
    """
    import json, os, sys, time
    here = os.path.dirname(os.path.abspath(__file__))
    args = sys.argv[1:]
    if args == ["--version"]:
        print(os.environ["FAKE_VERSION"] + " (Claude Code)"); sys.exit()
    if args == ["auth", "status"]:
        signed_in = os.environ["FAKE_SIGNED_IN"] == "1"
        print(json.dumps({"loggedIn": signed_in, "email": "me@example.com", "subscriptionType": "pro"}))
        sys.exit(0 if signed_in else 1)
    rules = open(args[args.index("--append-system-prompt-file") + 1], encoding="utf-8").read()
    record = {"args": args, "cwd": os.getcwd(), "rules": rules, "pid": os.getpid(),
              "prompt": sys.stdin.buffer.read().decode("utf-8")}
    with open(os.path.join(here, "record.json"), "w", encoding="utf-8") as fh:
        json.dump(record, fh)
    with open(os.path.join(here, "script.jsonl"), "rb") as fh:
        for line in fh:
            if line.strip() == b"HANG":
                time.sleep(60)
            sys.stdout.buffer.write(line); sys.stdout.buffer.flush()
    """
)


class Env:
    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.dir = tmp_path
        self.monkeypatch = monkeypatch
        (tmp_path / "fake.py").write_text(FAKE_CLAUDE, encoding="utf-8")
        data_root = tmp_path / "data"
        data_root.mkdir()
        monkeypatch.setenv("HERON_DATA_ROOT", str(data_root))
        monkeypatch.setenv("HERON_POINTER_DIR", str(tmp_path / "pointer"))
        monkeypatch.setenv("FAKE_VERSION", "9.0.0")
        monkeypatch.setenv("FAKE_SIGNED_IN", "1")
        self.db = HeronDB(db_path=data_root / "heron.db")
        reset_db_singleton(self.db)
        agent_run_manager.reset_for_tests()
        self.client = TestClient(create_app())
        self.workspace = self.client.post(
            "/api/modules/textbook/workspaces", json={"title": "Calc", "subject": "Math"}
        ).json()

        fake = tmp_path / "fake.py"
        monkeypatch.setattr(claude_code, "find_executable", lambda: fake)
        real_spawn = claude_code.process_tree.spawn
        monkeypatch.setattr(
            claude_code.process_tree,
            "spawn",
            lambda cmd, env, **kw: real_spawn([sys.executable, *cmd], env, **kw),
        )

    def session(self, engine_id: str = "claude_code") -> dict:
        res = self.client.post(
            "/api/agent/sessions",
            json={
                "module_type": "textbook",
                "workspace_id": self.workspace["id"],
                "engine_id": engine_id,
            },
        )
        assert res.status_code == 200, res.text
        return res.json()

    def script(self, *events: dict | str) -> None:
        lines = [e if isinstance(e, str) else json.dumps(e, ensure_ascii=False) for e in events]
        (self.dir / "script.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    @property
    def record(self) -> dict:
        return json.loads((self.dir / "record.json").read_text(encoding="utf-8"))

    def send(self, session: dict, message: str) -> list[dict]:
        res = self.client.post(
            f"/api/agent/sessions/{session['id']}/stream", json={"message": message}
        )
        assert res.status_code == 200, res.text
        return [json.loads(ln[6:]) for ln in res.text.splitlines() if ln.startswith("data: ")]


@pytest.fixture
def env(tmp_path, monkeypatch):
    yield Env(tmp_path, monkeypatch)
    agent_run_manager.reset_for_tests()
    reset_db_singleton(None)


INIT = {"type": "system", "subtype": "init", "session_id": "cc-1", "model": "claude-x"}
SUCCESS = {"type": "result", "subtype": "success", "is_error": False, "result": "ok"}


def stream(event: dict) -> dict:
    return {"type": "stream_event", "event": event, "parent_tool_use_id": None}


def reply(api_id: str, *deltas: dict, blocks: tuple[dict, ...] = ()) -> list[dict]:
    usage = {"input_tokens": 10, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 5}
    return [
        stream(
            {"type": "message_start", "message": {"id": api_id, "model": "claude-x", "usage": usage}}
        ),
        *(stream({"type": "content_block_delta", "delta": d}) for d in deltas),
        *(
            {"type": "assistant", "message": {"id": api_id, "model": "claude-x", "content": [b]}}
            for b in blocks
        ),
        stream({"type": "message_delta", "usage": {"output_tokens": 7}}),
        stream({"type": "message_stop"}),
    ]


def text(value: str) -> dict:
    return {"type": "text_delta", "text": value}


def tool_result(tool_id: str, content, is_error: bool = False) -> dict:
    block = {"type": "tool_result", "tool_use_id": tool_id, "content": content, "is_error": is_error}
    return {"type": "user", "message": {"role": "user", "content": [block]}}


def test_turn_with_tools_is_streamed_and_stored(env: Env) -> None:
    ses = env.session()
    uses = [
        {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "a.md"}},
        {"type": "tool_use", "id": "t2", "name": "Read", "input": {"file_path": "../b"}},
    ]
    env.script(
        INIT,
        *reply(
            "m1",
            {"type": "thinking_delta", "thinking": "想"},
            text("先读"),
            # The complete blocks repeat text that was already streamed.
            blocks=({"type": "text", "text": "先读"}, *uses),
        ),
        {"type": "system", "subtype": "permission_denied", "tool_use_id": "t2"},
        tool_result("t2", "outside", is_error=True),
        tool_result("t1", [{"type": "text", "text": "内容"}]),
        *reply("m2", text("答"), text("案")),
        SUCCESS,
    )
    events = env.send(ses, "总结\n第二行")

    assert [e["type"] for e in events] == [
        "message_start", "reasoning_delta", "content_delta", "tool_call", "tool_call", "usage",
        "tool_result", "tool_result", "message_start", "content_delta", "content_delta", "usage",
        "done",
    ]  # fmt: skip
    rows = env.client.get(f"/api/agent/sessions/{ses['id']}/messages").json()
    assert [(m["role"], m["content"]) for m in rows] == [
        ("user", "总结\n第二行"),
        ("assistant", "先读"),
        ("tool", "outside"),
        ("tool", "内容"),
        ("assistant", "答案"),
    ]
    assert rows[1]["reasoning"] == "想"
    assert [(c["id"], c["status"]) for c in rows[1]["tool_calls"]] == [("t1", "done"), ("t2", "denied")]
    assert rows[4]["status"] == "done"
    assert rows[4]["usage"] == {
        "prompt_tokens": 115,
        "completion_tokens": 7,
        "total_tokens": 122,
        "cache_hit_tokens": 100,
        "cache_miss_tokens": 15,
    }
    stored = env.db.get_chat_session(ses["id"])
    assert (stored["title"], stored["engine_session_id"], stored["engine_model"]) == (
        "总结",
        "cc-1",
        "claude-x",
    )


def test_command_is_read_only_isolated_and_resumes(env: Env) -> None:
    env.monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://elsewhere.example")
    env.monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "secret")
    child_env = claude_code.build_env()
    assert [k for k in child_env if k.startswith(("ANTHROPIC", "CLAUDE"))] == ["CLAUDE_CONFIG_DIR"]
    assert Path(child_env["CLAUDE_CONFIG_DIR"]).name == ".claude-heronlab"

    env.client.put(
        "/api/agent/agents-md",
        json={"module_type": "textbook", "workspace_id": env.workspace["id"], "content": "用中文回答"},
    )
    ses = env.session()
    env.script(INIT, *reply("m1", text("好")), SUCCESS)
    env.send(ses, "/clear")
    first = env.record
    args = first["args"]
    assert args[args.index("--tools") + 1] == "Read,Glob,Grep"
    assert args[args.index("--permission-mode") + 1] == "dontAsk"
    assert {"--restricted", "--strict-mcp-config", "--disable-slash-commands"} <= set(args)
    assert "--resume" not in args
    # Reaches the model as text instead of running a Claude Code command.
    assert first["prompt"] == "\n/clear"
    assert "用中文回答" in first["rules"]
    assert "read-only" in first["rules"]
    assert (Path(first["cwd"]) / "Agents.md").is_file()
    assert not Path(args[args.index("--append-system-prompt-file") + 1]).exists()

    env.send(ses, "继续")
    args = env.record["args"]
    assert args[args.index("--resume") + 1] == "cc-1"


def test_lost_conversation_is_reported_and_next_turn_starts_over(env: Env) -> None:
    ses = env.session()
    env.db.update_chat_session(ses["id"], engine_session_id="gone")
    env.script(
        {
            "type": "result",
            "subtype": "error_during_execution",
            "is_error": True,
            "errors": ["No conversation found with session ID: gone"],
            "startup_failure_reason": "resume_target_not_found",
        }
    )
    events = env.send(ses, "hi")
    assert [e["type"] for e in events] == ["message_start", "error", "done"]
    last = env.db.list_chat_messages(ses["id"])[-1]
    assert last["status"] == "error" and "重新开始" in last["error"]
    assert env.db.get_chat_session(ses["id"])["engine_session_id"] == ""


@pytest.mark.parametrize(
    ("events", "expected"),
    [
        (
            [
                INIT,
                {
                    "type": "assistant",
                    "error": "authentication_failed",
                    "message": {
                        "id": "s",
                        "model": "<synthetic>",
                        "content": [{"type": "text", "text": "Not logged in · Please run /login"}],
                    },
                },
                {**SUCCESS, "is_error": True},
            ],
            "尚未登录",
        ),
        (
            [
                INIT,
                {
                    "type": "rate_limit_event",
                    "rate_limit_info": {"status": "rejected", "resetsAt": 1_790_000_000},
                },
                {**SUCCESS, "is_error": True, "result": "limit"},
            ],
            "额度已用完",
        ),
        ([INIT], "意外退出"),
    ],
)
def test_failures_are_kept_on_the_message(env: Env, events: list[dict], expected: str) -> None:
    ses = env.session()
    env.script(*events)
    env.send(ses, "hi")
    last = env.db.list_chat_messages(ses["id"])[-1]
    assert (last["status"], last["content"]) == ("error", "")
    assert expected in last["error"]
    # Nothing was answered, so there is no conversation to resume.
    assert env.db.get_chat_session(ses["id"])["engine_session_id"] == ""


def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        import subprocess

        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True)
        return str(pid) in out.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def test_cancel_ends_the_process_and_keeps_partial_text(env: Env) -> None:
    ses = env.session()
    env.script(INIT, *reply("m1", text("写到一半"))[:2], "HANG")

    async def scenario() -> None:
        manager = AgentRunManager()
        manager.start_run(
            db=env.db, session_id=ses["id"], user_message="hi", model_profile_id=""
        )
        async for event in manager.subscribe(ses["id"]):
            if event["type"] == "content_delta":
                break
        assert await manager.cancel_run(ses["id"])
        assert manager.get_run(ses["id"]).status == "cancelled"

    asyncio.run(scenario())
    assert not _alive(env.record["pid"])
    last = env.db.list_chat_messages(ses["id"])[-1]
    assert (last["content"], last["status"]) == ("写到一半", "done")


def test_status_reports_why_claude_code_is_unavailable(env: Env) -> None:
    def status() -> dict:
        claude_code_engine._versions.clear()
        items = env.client.get("/api/agent/engines?refresh=true").json()
        assert [e["id"] for e in items] == ["api", "claude_code"]
        return items[1]

    from backend.core.chat_engines import get_engine

    claude_code_engine = get_engine("claude_code")
    env.monkeypatch.setattr(claude_code_engine, "_status", None)

    def known() -> dict:
        return env.client.get("/api/agent/engines?probe=false").json()[1]

    assert (known()["state"], known()["models"], known()["settings"]["enabled"]) == (
        "checking",
        list(claude_code.MODELS),
        True,
    )
    ready = status()
    assert (ready["state"], ready["version"], ready["account"]) == ("ready", "9.0.0", "pro")
    assert "me@example.com" not in json.dumps(ready)

    env.monkeypatch.setenv("FAKE_SIGNED_IN", "0")
    assert status()["state"] == "signed_out"
    env.monkeypatch.setenv("FAKE_VERSION", "2.0.1")
    assert status()["state"] == "outdated"
    env.monkeypatch.setattr(claude_code, "find_executable", lambda: None)
    assert status()["state"] == "not_installed"
    assert known()["state"] == "not_installed"


def test_settings_choose_the_model_or_turn_the_engine_off(env: Env) -> None:
    url = "/api/agent/engines/claude_code/settings"
    assert env.client.put(url, json={"enabled": True, "model": "gpt"}).status_code == 400
    api_url = "/api/agent/engines/api/settings"
    assert env.client.put(api_url, json={"enabled": False}).status_code == 400

    ses = env.session()
    env.script(INIT, *reply("m1", text("好")), SUCCESS)
    env.send(ses, "hi")
    assert not {"--model", "--effort"} & set(env.record["args"])
    assert env.client.put(url, json={"enabled": True, "effort": "none"}).status_code == 400
    chosen = {"enabled": True, "model": "opus", "effort": "low"}
    assert env.client.put(url, json=chosen).json() == chosen
    assert env.client.get("/api/agent/engines").json()[1]["settings"] == chosen
    env.send(ses, "hi")
    args = env.record["args"]
    assert args[args.index("--model") + 1] == "opus"
    assert args[args.index("--effort") + 1] == "low"

    env.client.patch(f"/api/agent/sessions/{ses['id']}", json={"reasoning_effort": "max"})
    env.send(ses, "hi")
    args = env.record["args"]
    assert args[args.index("--effort") + 1] == "max"

    env.client.put(url, json={"enabled": False, "model": "opus"})
    (env.dir / "record.json").unlink()
    events = env.send(ses, "hi")
    assert "停用" in next(e["error"] for e in events if e["type"] == "error")
    assert not (env.dir / "record.json").exists()


def test_npm_shim_resolves_to_the_real_program(tmp_path, monkeypatch) -> None:
    shim = tmp_path / "claude.cmd"
    shim.write_text("")
    exe = tmp_path / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
    monkeypatch.setattr(claude_code.sys, "platform", "win32")
    monkeypatch.setattr(claude_code.shutil, "which", lambda _name: str(shim))
    monkeypatch.setattr(claude_code.Path, "home", lambda: tmp_path / "home")
    monkeypatch.delenv("APPDATA", raising=False)
    assert claude_code.find_executable() is None
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    assert claude_code.find_executable() == exe


def test_engine_is_fixed_once_the_chat_has_messages(env: Env) -> None:
    ses = env.session("api")
    url = f"/api/agent/sessions/{ses['id']}"
    assert env.client.patch(url, json={"engine_id": "nope"}).status_code == 400
    assert env.client.patch(url, json={"engine_id": "claude_code"}).json()["engine_id"] == "claude_code"
    env.db.add_chat_message(ses["id"], role="user", content="hi")
    assert env.client.patch(url, json={"engine_id": "api"}).status_code == 409
    assert env.client.patch(url, json={"title": "新标题"}).json()["engine_id"] == "claude_code"


def test_existing_sessions_migrate_to_the_api_engine(tmp_path) -> None:
    path = tmp_path / "heron.db"
    HeronDB(db_path=path).create_chat_session("textbook", "ws")
    with sqlite3.connect(path) as conn:
        for column in ("engine_id", "engine_session_id", "engine_model"):
            conn.execute(f"ALTER TABLE chat_sessions DROP COLUMN {column}")
    [ses] = HeronDB(db_path=path).list_all_chat_sessions()
    assert (ses["engine_id"], ses["engine_session_id"], ses["engine_model"]) == ("api", "", "")
