"""Settings → Models → speech recognition: choices, what is missing, and who wins over config.json."""
from __future__ import annotations

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from backend.core import speech
from backend.core.db import HeronDB, reset_db_singleton
from backend.core.speech import SpeechRuntime
from backend.main import create_app
from backend.modules.video_notes.settings import get_toolchain

API = "/api/global/speech"


@pytest.fixture
def db(tmp_path: Path):
    db = HeronDB(db_path=tmp_path / "heron.db")
    db.set_global_setting("data_root", str(tmp_path / "data"))
    reset_db_singleton(db)
    yield db
    reset_db_singleton(None)


@pytest.fixture
def client(db: HeronDB) -> TestClient:
    return TestClient(create_app(), base_url="http://127.0.0.1")


@pytest.fixture
def root(tmp_path: Path) -> Path:
    """A complete runtime whose own config.json picks "small" on the CPU."""
    root, models = tmp_path / "runtime", tmp_path / "models"
    runtime = SpeechRuntime(root)
    for path in (runtime.ffmpeg, runtime.python, models / "small.pt", models / "my-model.pt"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    config = {"whisper_dir": str(models), "model": "small", "device": "cpu"}
    (root / "config.json").write_text(json.dumps(config), encoding="utf-8")
    return root


def test_missing_runtime_is_reported(client: TestClient, tmp_path: Path) -> None:
    none = str(tmp_path / "none")  # both, since the default model folder may exist on this PC
    status = client.put(API, json={"root": none, "model_dir": none}).json()
    assert status["ready"] is False and not any(status["parts"].values())
    assert (status["model"], status["device"]) == ("large-v3", "cuda")
    check = client.post(f"{API}/check").json()
    assert check["ok"] is False and "File not found" in check["error"]


def test_choices_win_over_the_config_file_and_reach_the_video_module(
    client: TestClient, db: HeronDB, root: Path
) -> None:
    before = (root / "config.json").read_text(encoding="utf-8")
    status = client.put(API, json={"root": f" {root} "}).json()
    assert status["ready"] and status["models"] == ["my-model", "small"]
    assert (status["model"], status["device"]) == ("small", "cpu")

    client.put(API, json={"model": "my-model", "device": "cuda", "language": "zh"})
    status = client.get(API).json()
    assert (status["root"], status["model"], status["device"]) == (str(root), "my-model", "cuda")
    config = get_toolchain(db).config()
    assert (config["model"], config["device"], config["pause_break_sec"]) == ("my-model", "cuda", 0.8)
    video = client.get("/api/modules/video_notes/settings").json()
    assert video["speech"]["settings"]["language"] == "zh" and video["tools"]["yt-dlp"] is False

    assert client.put(API, json={"model": "gone"}).json()["parts"]["whisper-model"] is False
    # An empty choice goes back to the file, which HeronLab never changes.
    assert client.put(API, json={"model": ""}).json()["model"] == "small"
    assert (root / "config.json").read_text(encoding="utf-8") == before


@pytest.mark.parametrize("bad", [{"device": "tpu"}, {"model": "../x"}, {"language": "--help"},
                                 {"engine": "x"}, {"api_base_url": "ftp://x"}])
def test_bad_choices_are_refused(client: TestClient, bad: dict[str, str]) -> None:
    before = client.get(API).json()
    assert client.put(API, json=bad).status_code == 422
    assert client.get(API).json() == before


def test_another_service_can_be_used_and_its_key_stays_here(client: TestClient, root: Path) -> None:
    status = client.put(API, json={"root": str(root), "engine": "api"}).json()
    assert status["parts"] == {"ffmpeg": True, "speech-api": False} and not status["ready"]
    choice = {"api_base_url": "https://asr.example.com/v1", "api_model": "m", "api_key": "sk-secret"}
    status = client.put(API, json=choice).json()
    assert status["ready"] and status["has_api_key"] and status["upload_host"] == "asr.example.com"
    assert (status["model"], status["device"]) == ("m", "asr.example.com")
    assert "sk-secret" not in json.dumps(status)
    status = client.put(API, json={"api_base_url": "http://127.0.0.1:8000/v1"}).json()
    assert status["ready"] and not status["has_api_key"] and status["upload_host"] == ""
    assert client.put(API, json={"engine": "whisper"}).json()["model"] == "small"


def test_check_reports_the_gpu_or_the_error(
    client: TestClient, root: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.put(API, json={"root": str(root)})
    result = SimpleNamespace(returncode=0, stdout='noise\n{"gpu": "RTX"}\n', stderr="")

    def run(cmd, **_):
        assert Path(cmd[0]).parent.parent.parent == root
        return result

    monkeypatch.setattr(speech.subprocess, "run", run)
    assert client.post(f"{API}/check").json() == {"ok": True, "gpu": "RTX", "error": ""}
    result.returncode, result.stderr = 1, "No module named 'whisper'"
    assert "whisper" in client.post(f"{API}/check").json()["error"]

    def slow(*_, **__):
        raise subprocess.TimeoutExpired("python", 120)

    monkeypatch.setattr(speech.subprocess, "run", slow)
    assert client.post(f"{API}/check").json()["ok"] is False


def test_settings_saved_at_the_same_time_are_all_kept(db):
    with ThreadPoolExecutor(2) as pool:
        for _ in range(10):
            speech.save_speech_settings(db, {"model": "large-v3", "device": "cuda"})
            list(pool.map(
                lambda patch: speech.save_speech_settings(db, patch),
                [{"model": "small"}, {"device": "cpu"}],
            ))
            saved = speech.get_speech_settings(db)
            assert (saved["model"], saved["device"]) == ("small", "cpu")
