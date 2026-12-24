"""The video notes module inside the framework: API, tasks, archive. No network, tools or model."""
from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.core.db import HeronDB, reset_db_singleton
from backend.main import create_app
from backend.modules.video_notes import service
from backend.modules.video_notes.notes import TEMPLATES
from backend.modules.video_notes.settings import default_profile_id
from backend.modules.video_notes.transcribe import TranscribeError, TranscriptResult, VideoInfo

API = "/api/modules/video_notes"
URL = "https://www.bilibili.com/video/BV1xx?p=2"
PARAGRAPHS = [{"id": "p0001", "start": 0.0, "end": 9.0, "text": "他后来进了监域。"}]
ANSWER = {
    "sections": [{"title": "监狱", "blocks": [{"refs": ["p0001"], "text": "他后来进了监狱。"}]}],
    "corrections": [{"from": "监域", "to": "监狱"}],
}


class FakeTools:
    """Stands in for yt-dlp, Whisper and the model."""

    def __init__(self) -> None:
        self.error: Exception | None = None
        self.used_profiles: list[str] = []
        self.prompts: list[str] = []

    async def resolve_video(self, source, _tools) -> VideoInfo:
        if source.platform == "local":
            return VideoInfo(key="local-abc", platform="local", title="录像", local_path=str(source.path))
        return VideoInfo(key="bilibili-BV1xx-p2", platform="bilibili", title="随想", url=URL)

    async def transcribe(self, info, work_dir, _tools, options, progress) -> TranscriptResult:
        if self.error:
            raise self.error
        path = work_dir / "parsed" / "transcript.json"
        reused = path.is_file() and not options.force
        if not reused:
            progress("asr", "Transcribing", 0.5)
            for folder in ("raw", "parsed"):
                (work_dir / folder).mkdir(parents=True, exist_ok=True)
            (work_dir / "raw/meta.json").write_text(json.dumps(info.to_dict()), encoding="utf-8")
            path.write_text(json.dumps({"key": info.key, "source": "asr", "language": "zh",
                                        "paragraphs": PARAGRAPHS}), encoding="utf-8")
        return TranscriptResult("asr", "zh", PARAGRAPHS, reused=reused)

    def TextClient(self, _db):  # noqa: N802
        return self

    async def chat_json(self, profile_id, system_prompt, **_):
        self.used_profiles.append(profile_id)
        self.prompts.append(system_prompt)
        return ANSWER


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db = HeronDB(db_path=tmp_path / "heron.db")
    db.set_global_setting("data_root", str(tmp_path / "data"))
    reset_db_singleton(db)
    tools = FakeTools()
    for name in ("resolve_video", "transcribe", "TextClient"):
        monkeypatch.setattr(service, name, getattr(tools, name))
    with TestClient(create_app(), base_url="http://127.0.0.1") as client:
        yield client, db, tools
    reset_db_singleton(None)


def add_model(db: HeronDB, base_url: str) -> str:
    return db.create_llm_profile(
        {"name": base_url, "base_url": base_url, "model": "m", "api_key": "k"}
    )["id"]


def open_video(client: TestClient, source: str = URL) -> dict:
    res = client.post(f"{API}/workspaces", json={"source": source})
    assert res.status_code == 200, res.text
    return res.json()


def run(client: TestClient, ws: dict, **body) -> dict:
    res = client.post(f"{API}/workspaces/{ws['id']}/run", json=body)
    assert res.status_code == 200, res.text
    for _ in range(200):
        job = client.get(f"/api/jobs/{res.json()['id']}").json()
        if job["status"] in ("done", "failed", "cancelled"):
            return job
        time.sleep(0.01)
    raise AssertionError("the task did not end")


def test_from_link_to_notes_that_can_be_edited(env) -> None:
    client, db, tools = env
    model = add_model(db, "https://api.example.com/v1")
    ws = open_video(client)
    assert not ws["existed"] and open_video(client) == {**ws, "existed": True, "updated_at": ws["updated_at"]}
    assert run(client, ws)["result"] == {"reused": False}
    job = run(client, ws, template="musing")
    assert job["result"] == {"template": "musing", "version": 1} and tools.used_profiles == [model]

    detail = client.get(f"{API}/workspaces/{ws['id']}").json()
    assert detail["status"] == "done" and detail["transcript"]["paragraphs"] == PARAGRAPHS
    assert detail["notes"]["musing"]["versions"][0]["outdated"] is False
    notes = client.get(f"{API}/workspaces/{ws['id']}/notes/musing").json()
    doubt = notes["doubts"][0]
    assert (doubt["from"], doubt["to"], doubt["decision"], doubt["auto"]) == ("监域", "监狱", "accept", True)
    block = notes["sections"][0]["blocks"][0]
    assert block["text"] == "他后来进了监狱。" and block["marks"] == [{"id": doubt["id"], "from": 5, "to": 7}]
    url = f"{API}/workspaces/{ws['id']}/notes/musing/versions/1"
    changed = client.post(f"{url}/doubts/{doubt['id']}", json={"decision": "keep"}).json()
    assert "进了监域" in changed["markdown"] and Path(changed["markdown_path"]).is_file()
    taken_back = client.post(f"{url}/doubts/{doubt['id']}", json={"decision": ""}).json()
    assert "进了==监域==" in taken_back["markdown"]
    accepted = client.post(f"{url}/decide-doubts", json={"ids": [doubt["id"]], "decision": "accept"}).json()
    assert "进了监狱" in accepted["markdown"] and accepted["doubts"][0]["decision"] == "accept"
    undone = client.post(f"{url}/decide-doubts", json={"ids": [doubt["id"]], "decision": ""}).json()
    assert undone["doubts"][0]["decision"] == ""
    refused = client.post(f"{url}/decide-doubts", json={"ids": ["c099"], "decision": "accept"})
    assert refused.status_code == 409
    assert client.post(f"{url}/doubts/u001", json={"decision": "keep"}).status_code == 409
    assert client.get(f"{API}/workspaces/{ws['id']}/notes/lecture").status_code == 404


def test_a_local_video_is_not_sent_to_an_online_model_by_default(env, tmp_path: Path) -> None:
    client, db, tools = env
    online = add_model(db, "https://api.example.com/v1")
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    ws = open_video(client, str(clip))
    refused = client.post(f"{API}/workspaces/{ws['id']}/run", json={"template": "musing"})
    assert refused.status_code == 400 and not tools.used_profiles
    run(client, ws, template="musing", profile_id=online)  # chosen by the user
    local = add_model(db, "http://127.0.0.1:8080/v1")
    run(client, ws, template="musing")
    assert tools.used_profiles == [online, local]
    client.put(f"{API}/settings", json={"online_profile_id": local, "local_profile_id": "gone"})
    assert default_profile_id(db, "bilibili") == default_profile_id(db, "local") == local


def test_claude_code_can_write_the_notes_unless_it_is_turned_off(env) -> None:
    client, _, tools = env
    ws = open_video(client)
    run(client, ws, template="musing", profile_id="claude_code")
    assert tools.used_profiles == ["claude_code"]
    notes = client.get(f"{API}/workspaces/{ws['id']}/notes/musing").json()
    assert notes["model"] == "Claude Code"
    settings = client.put(f"{API}/settings", json={"online_profile_id": "claude_code"}).json()
    assert settings["default_profiles"] == {"online": "claude_code", "local": ""}
    engine = "/api/agent/engines/claude_code/settings"
    client.put(engine, json={"enabled": False, "model": ""})
    refused = client.post(f"{API}/workspaces/{ws['id']}/run", json={"template": "musing"})
    assert refused.status_code == 400


def test_edited_instructions_are_used_until_they_are_reset(env) -> None:
    client, db, tools = env
    add_model(db, "https://api.example.com/v1")
    ws, builtin = open_video(client), TEMPLATES["musing"].instructions
    client.put(f"{API}/settings", json={"instructions": {"musing": "只改错字", "lecture": " ", "x": "y"}})
    assert db.get_tool_settings("video_notes", {})["instructions"] == {"musing": "只改错字"}
    run(client, ws, template="musing")
    client.put(f"{API}/settings", json={"instructions": {"musing": builtin}})
    assert db.get_tool_settings("video_notes", {})["instructions"] == {}
    run(client, ws, template="musing")
    assert tools.prompts[0].startswith("只改错字") and tools.prompts[1].startswith(builtin)


def test_errors_reach_the_user(env) -> None:
    client, _, tools = env
    for bad in ("https://example.com/v", "C:/missing.mp4"):
        assert client.post(f"{API}/workspaces", json={"source": bad}).status_code == 400
    ws = open_video(client)
    tools.error = TranscribeError("asr", "Transcription failed: x", "Do this.")
    job = run(client, ws)
    assert job["status"] == "failed" and "Transcription failed: x Do this." in job["error"]
    assert client.get(f"{API}/workspaces/{ws['id']}").json()["transcript"] is None


def test_archive_and_restore(env) -> None:
    client, db, _ = env
    add_model(db, "https://api.example.com/v1")
    ws = open_video(client)
    run(client, ws, template="musing")
    assert client.put(f"{API}/workspaces/{ws['id']}", json={"title": "新名字"}).json()["title"] == "新名字"
    archived = client.delete(f"{API}/workspaces/{ws['id']}").json()["archived_to"]
    assert client.get(f"{API}/workspaces").json() == [] and Path(archived).is_dir()
    restored = client.post(
        f"/api/modules-manager/modules/video_notes/archives/{Path(archived).name}/restore",
        json={"strategy": "rename", "new_title": "第二份"},
    )
    assert restored.status_code == 200, restored.text
    again = open_video(client)  # found although its folder has another name now
    assert again["existed"] and again["title"] == "第二份"
    assert client.get(f"{API}/workspaces/{again['id']}/notes/musing").status_code == 200


def test_a_running_video_is_neither_archived_nor_started_twice(env, monkeypatch) -> None:
    client, _, _ = env
    ws = open_video(client)
    monkeypatch.setattr(service, "is_busy", lambda _id: True)
    assert client.delete(f"{API}/workspaces/{ws['id']}").status_code == 409
    assert client.post(f"{API}/workspaces/{ws['id']}/run", json={}).status_code == 409
