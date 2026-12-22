"""Transcription engine of the video notes module. No network, GPU or external tools needed."""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import types
from pathlib import Path

import pytest

from backend.modules.video_notes.transcribe import asr_worker, fetch, pipeline, segment
from backend.modules.video_notes.transcribe import (
    Toolchain,
    TranscribeError,
    TranscribeOptions,
    VideoInfo,
    resolve_video,
    transcribe,
)
from backend.modules.video_notes.transcribe.process import ProcessResult, run_process
from backend.modules.video_notes.transcribe.source import (
    file_fingerprint,
    parse_source,
    video_key,
)

SRT = "1\n00:00:00,000 --> 00:00:02,000\n第一句话说完了。\n\n2\n00:00:02,000 --> 00:00:04,000\n第二句话。\n"


@pytest.fixture
def tools(tmp_path: Path) -> Toolchain:
    root = tmp_path / "runtime"
    tc = Toolchain(root)
    models = tmp_path / "models"
    for path in (tc.ytdlp, tc.ffmpeg, tc.python, models / "large-v3.pt"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x")
    (root / "config.json").write_text(
        json.dumps({"whisper_dir": str(models)}), encoding="utf-8-sig"
    )
    return tc


class FakeTools:
    """Stands in for yt-dlp, ffmpeg and the Whisper worker."""

    def __init__(self, tools: Toolchain) -> None:
        self.tools = tools
        self.calls: list[list[str]] = []
        self.probe: dict[str, dict] = {}
        self.subtitle = ""
        self.speech = "语音内容。"
        self.running = 0
        self.max_running = 0
        self.fail_whisper = False

    def names(self) -> list[str]:
        return [Path(c[0]).stem for c in self.calls]

    async def __call__(self, cmd, env, on_line=None) -> ProcessResult:
        argv = [str(c) for c in cmd]
        self.calls.append(argv)
        ok = ProcessResult(0, "", "")
        if argv[0] == str(self.tools.ytdlp):
            url = argv[-1]
            assert argv[-2] == "--"
            if "-J" in argv:
                if url not in self.probe:
                    return ProcessResult(1, "", "ERROR: HTTP Error 412")
                return ProcessResult(0, json.dumps(self.probe[url]), "")
            out = Path(argv[argv.index("-o") + 1])
            if "--skip-download" in argv:
                if self.subtitle:
                    out.with_name("sub.zh.srt").write_text(self.subtitle, encoding="utf-8")
                return ok
            on_line("[download]  42.0% of 3.00MiB")
            out.with_name("media.m4a").write_text(url, encoding="utf-8")
            return ok
        if argv[0] == str(self.tools.ffmpeg):
            Path(argv[-1]).write_bytes(Path(argv[argv.index("-i") + 1]).read_bytes())
            return ok
        self.running += 1
        self.max_running = max(self.max_running, self.running)
        await asyncio.sleep(0.02)
        self.running -= 1
        if self.fail_whisper:
            return ProcessResult(1, "", "boom")
        on_line(" 50%|#####     | 100/200")
        audio, out = Path(argv[3]), Path(argv[4])
        text = f"{self.speech}{audio.read_text(encoding='utf-8', errors='ignore')}"
        out.write_text(
            json.dumps({"segments": [{"start": 0, "end": 3, "text": text}], "language": "zh",
                        "model": "large-v3", "device": "cuda"}),
            encoding="utf-8",
        )
        return ok


@pytest.fixture
def fake(tools: Toolchain, monkeypatch: pytest.MonkeyPatch) -> FakeTools:
    f = FakeTools(tools)
    monkeypatch.setattr(fetch, "run_process", f)
    monkeypatch.setattr(pipeline, "run_process", f)
    return f


# ---- identity ----
def test_parse_source_accepts_only_supported_sites_and_files(tmp_path: Path) -> None:
    assert parse_source("https://www.bilibili.com/video/BV1bU4y1s7Cr?p=2").part == 2
    assert parse_source("https://youtu.be/jNQXAC9IVRw").platform == "youtube"
    for bad in ("", "https://bilibili.com.evil.test/x", "https://example.com/v", "file:///etc/passwd",
                "--exec=calc", str(tmp_path)):
        with pytest.raises(TranscribeError):
            parse_source(bad)


def test_every_bilibili_part_has_its_own_key() -> None:
    keys = {
        video_key("bilibili", "BV1bU4y1s7Cr_p1"),
        video_key("bilibili", "BV1bU4y1s7Cr_p2"),
        video_key("bilibili", "BV1bU4y1s7Cr", 3),
    }
    assert keys == {f"bilibili-BV1bU4y1s7Cr-p{n}" for n in (1, 2, 3)}
    assert video_key("bilibili", "BV1bU4y1s7Cr") == "bilibili-BV1bU4y1s7Cr-p1"
    assert video_key("youtube", "a_p2-xxxxxxx") == "youtube-a_p2-xxxxxxx"


def test_fingerprint_follows_content_not_name(tmp_path: Path) -> None:
    a, b, c = (tmp_path / n for n in ("a.mp4", "b.mp4", "c.mp4"))
    a.write_bytes(b"1" * 3_000_000)
    b.write_bytes(b"1" * 3_000_000)
    c.write_bytes(b"1" * 2_999_999 + b"2")
    assert file_fingerprint(a) == file_fingerprint(b) != file_fingerprint(c)


# ---- subtitles ----
def test_pick_subtitle_skips_comments_and_machine_translation() -> None:
    assert fetch.pick_subtitle({"subtitles": {"danmaku": []}}) == ("", "")
    assert fetch.pick_subtitle(
        {"automatic_captions": {"zh-Hans": [], "en": [], "en-orig": []}}
    ) == ("en-orig", "auto")
    assert fetch.pick_subtitle(
        {"language": "en", "subtitles": {"zh-CN": [], "en": []}}
    ) == ("en", "manual")


# ---- paragraphs ----
def test_rolling_captions_are_deduplicated() -> None:
    cues = [
        segment.Cue(0, 2, "今天我们来讲一个"),
        segment.Cue(2, 4, "今天我们来讲一个很有意思的话题"),
        segment.Cue(4, 6, "很有意思的话题就是"),
        segment.Cue(6, 8, "很有意思的话题就是分段"),
    ]
    assert "".join(c.text for c in segment.dedupe(cues)) == "今天我们来讲一个很有意思的话题就是分段"


def test_paragraphs_split_on_pause_and_length() -> None:
    pause = [segment.Cue(0, 3, "开头这段话说完了一个意思。"),
             segment.Cue(30, 33, "过了很久才开始讲另一个意思。")]
    assert len(segment.segment_paragraphs(segment.cue_sentences(pause), 5)) == 2

    text = "".join(f"这是第{i}句话，用来测试分段逻辑是否按长度收敛。" for i in range(40))
    cues = [segment.Cue(i, i + 1, text[i * 10:(i + 1) * 10]) for i in range(len(text) // 10)]
    paras = segment.segment_paragraphs(segment.cue_sentences(cues))
    assert len(paras) >= 4 and all(len(p.text) <= 420 for p in paras)
    records = segment.paragraph_records(paras)
    assert records[0]["id"] == "p0001"
    assert [r["start"] for r in records] == sorted(r["start"] for r in records)
    assert segment.format_timestamp(3725) == "1:02:05"


# ---- pipeline ----
def test_parts_of_one_video_never_share_a_transcript(
    fake: FakeTools, tools: Toolchain, tmp_path: Path
) -> None:
    base = "https://www.bilibili.com/video/BV1bU4y1s7Cr"

    async def run(n: int):
        url = f"{base}?p={n}"
        # yt-dlp reports the same webpage_url for every part
        fake.probe[url] = {"id": f"BV1bU4y1s7Cr_p{n}", "title": "同名合集", "webpage_url": base}
        info = await resolve_video(parse_source(url), tools)
        return info, await transcribe(info, tmp_path / info.key, tools)

    async def both():
        return await run(1), await run(2)

    (i1, r1), (i2, r2) = asyncio.run(both())
    assert i1.key != i2.key
    assert r1.paragraphs[0]["text"].endswith("p=1")
    assert r2.paragraphs[0]["text"].endswith("p=2")


def test_subtitle_path_needs_no_whisper(fake: FakeTools, tools: Toolchain, tmp_path: Path) -> None:
    fake.subtitle = SRT
    info = VideoInfo(key="youtube-x", platform="youtube", title="T", url="u",
                     subtitle_lang="zh", subtitle_kind="manual")
    res = asyncio.run(transcribe(info, tmp_path / "w", tools))
    assert res.source == "manual" and "第二句话" in res.paragraphs[-1]["text"]
    assert fake.names() == [tools.ytdlp.stem]
    assert "**[0:00–" in (tmp_path / "w/parsed/transcript.md").read_text(encoding="utf-8")

    options = TranscribeOptions(use_subtitles=False, force=True)
    assert asyncio.run(transcribe(info, tmp_path / "w", tools, options)).source == "asr"
    raw = {p.name for p in (tmp_path / "w/raw").iterdir()}
    assert raw == {"whisper.json", "meta.json"}  # the replaced subtitle is gone


def test_missing_subtitle_falls_back_to_audio(
    fake: FakeTools, tools: Toolchain, tmp_path: Path
) -> None:
    info = VideoInfo(key="youtube-x", platform="youtube", title="T", url="u",
                     subtitle_lang="zh", subtitle_kind="auto")
    seen = []
    res = asyncio.run(
        transcribe(info, tmp_path / "w", tools, progress=lambda *event: seen.append(event))
    )
    assert res.source == "asr" and res.warnings
    assert ("audio", "Downloading audio", 0.42) in seen
    assert ("asr", "Transcribing", 0.5) in seen


def test_local_file_is_read_in_place(fake: FakeTools, tools: Toolchain, tmp_path: Path) -> None:
    video = tmp_path / "我的 录像.mp4"
    video.write_bytes("随想".encode())
    work = tmp_path / "w"

    async def go():
        info = await resolve_video(parse_source(str(video)), tools)
        first = await transcribe(info, work, tools)
        return info, first, await transcribe(info, work, tools)

    info, first, second = asyncio.run(go())
    assert info.title == "我的 录像" and info.key.startswith("local-")
    assert not first.reused and second.reused and second.paragraphs == first.paragraphs
    assert video.read_bytes() == "随想".encode()
    assert not [p for p in work.rglob("*") if p.suffix in (".wav", ".mp4")]


def test_failed_rerun_keeps_previous_transcript(
    fake: FakeTools, tools: Toolchain, tmp_path: Path
) -> None:
    video = tmp_path / "a.mp4"
    video.write_bytes(b"a")
    work = tmp_path / "w"

    async def go():
        info = await resolve_video(parse_source(str(video)), tools)
        await transcribe(info, work, tools)
        before = (work / "parsed/transcript.json").read_bytes()
        fake.fail_whisper = True
        with pytest.raises(TranscribeError, match="boom"):
            await transcribe(info, work, tools, TranscribeOptions(force=True))
        return before

    before = asyncio.run(go())
    assert (work / "parsed/transcript.json").read_bytes() == before
    assert not (work / ".transcribe_tmp").exists()


class FakeApi:
    model, host, is_local = "asr-1", "asr.example.com", False

    async def transcribe(self, path: Path, language: str, progress) -> dict:
        assert path.is_file()
        progress(1.0)
        return {"segments": [{"start": 0, "end": 3, "text": "在线结果。"}], "language": language,
                "model": self.model, "device": self.host, "warnings": []}


def test_a_local_video_is_uploaded_only_when_allowed(
    fake: FakeTools, tools: Toolchain, tmp_path: Path
) -> None:
    online = Toolchain(tools.root, api=FakeApi())
    clip = tmp_path / "clip.mp4"
    clip.write_bytes(b"x")
    info = asyncio.run(resolve_video(parse_source(str(clip)), online))
    with pytest.raises(TranscribeError, match="asr.example.com unasked"):
        asyncio.run(transcribe(info, tmp_path / "ws", online))
    options = TranscribeOptions(language="zh", allow_upload=True)
    result = asyncio.run(transcribe(info, tmp_path / "ws", online, options))
    assert (result.model, result.device) == ("asr-1", "asr.example.com")
    assert result.paragraphs[0]["text"] == "在线结果。"
    assert (tmp_path / "ws/raw/asr.json").is_file() and "python" not in fake.names()


def test_whisper_runs_one_at_a_time(fake: FakeTools, tools: Toolchain, tmp_path: Path) -> None:
    async def go():
        jobs = []
        for i in range(3):
            video = tmp_path / f"{i}.mp4"
            video.write_bytes(str(i).encode())
            info = await resolve_video(parse_source(str(video)), tools)
            jobs.append(transcribe(info, tmp_path / info.key, tools))
        await asyncio.gather(*jobs)

    asyncio.run(go())
    assert fake.max_running == 1


def test_missing_runtime_is_explained(tmp_path: Path) -> None:
    tools = Toolchain(tmp_path / "nothing", {"whisper_dir": str(tmp_path / "nothing")})
    assert not any(tools.parts().values())
    with pytest.raises(TranscribeError, match="yt-dlp"):
        asyncio.run(resolve_video(parse_source("https://youtu.be/jNQXAC9IVRw"), tools))


def test_probe_retries_with_cookies_and_gives_hint(fake: FakeTools, tools: Toolchain) -> None:
    cookies = tools.root / "cookies" / "bilibili.txt"
    cookies.parent.mkdir()
    cookies.write_text("secret-value", encoding="utf-8")
    with pytest.raises(TranscribeError) as err:
        asyncio.run(resolve_video(parse_source("https://b23.tv/abc"), tools))
    assert ["--cookies" in c for c in fake.calls] == [False, True]
    assert "cookies.txt" in err.value.hint
    assert "secret-value" not in str(err.value) + repr(tools.parts())


# ---- process handling ----
def _alive(pid: int) -> bool:
    if sys.platform == "win32":
        import subprocess

        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}"], capture_output=True, text=True)
        return str(pid) in out.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    stat = Path(f"/proc/{pid}/stat")
    return not (stat.exists() and stat.read_text().rsplit(")", 1)[1].split()[0] == "Z")


def test_run_process_reports_carriage_return_progress() -> None:
    code = "import sys; sys.stderr.write(' 10%|\\r 90%|\\r'); print('完成'); sys.exit(3)"
    lines: list[str] = []

    async def go():
        env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
        res = await run_process([sys.executable, "-c", code], env, lines.append)
        await asyncio.sleep(0)
        return res

    res = asyncio.run(go())
    assert res.returncode == 3 and res.stdout.strip() == "完成"
    assert {"10%|", "90%|", "完成"} <= set(lines)


def test_cancel_ends_child_and_grandchild(tmp_path: Path) -> None:
    pids = tmp_path / "pids"
    code = (
        "import subprocess,sys,os,time;"
        "c=subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)']);"
        f"open({str(pids)!r},'w').write(f'{{os.getpid()}} {{c.pid}}\\n');"
        "time.sleep(60)"
    )

    async def go():
        task = asyncio.create_task(run_process([sys.executable, "-c", code], dict(os.environ)))
        for _ in range(200):
            if pids.exists() and pids.read_text().endswith("\n"):
                break
            await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(go())
    found = [int(p) for p in pids.read_text().split()]
    deadline = time.time() + 5
    while any(_alive(p) for p in found) and time.time() < deadline:
        time.sleep(0.05)
    assert len(found) == 2 and not any(_alive(p) for p in found)


# ---- Whisper worker ----
def test_worker_falls_back_to_cpu_and_filters_noise(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    devices = []

    class Model:
        def __init__(self, device: str) -> None:
            self.device = device

        def transcribe(self, _audio: str, **kwargs):
            assert kwargs["fp16"] is (self.device == "cuda")
            if self.device == "cuda":
                raise RuntimeError("CUDA out of memory")
            return {"language": "zh", "segments": [
                {"start": 0, "end": 1, "text": asr_worker.ZH_PROMPT},
                {"start": 1, "end": 2, "text": "请不吝点赞 订阅转发"},
                {"start": 2, "end": 4, "text": " 真正的内容 "},
            ]}

    def load_model(name, device, download_root):
        assert Path(name) == Path("d/m.pt")  # not one of Whisper's own models
        devices.append(device)
        return Model(device)

    cuda = types.SimpleNamespace(is_available=lambda: True, empty_cache=lambda: None)
    monkeypatch.setitem(sys.modules, "torch", types.SimpleNamespace(cuda=cuda))
    monkeypatch.setitem(sys.modules, "whisper", types.SimpleNamespace(
        load_model=load_model, available_models=lambda: ["large-v3"]))
    out = tmp_path / "o.json"
    monkeypatch.setattr(sys, "argv", ["w", "a.wav", str(out), "--model", "m", "--model-dir", "d"])
    assert asr_worker.main() == 0
    data = json.loads(out.read_text(encoding="utf-8"))
    assert devices == ["cuda", "cpu"]
    assert [s["text"] for s in data["segments"]] == ["真正的内容"]
    assert data["device"] == "cpu" and "int8" not in data["warnings"][0]


def test_whisper_chinese_gets_full_width_punctuation_without_gaps() -> None:
    payload = {
        "segments": [
            {"start": 0, "end": 4, "text": "大家好,今天测试转写工具。"},
            {"start": 4, "end": 8, "text": "准备好了吗? 共有1,000个词,用 Python 写成。"},
        ]
    }
    paragraphs = segment.segment_paragraphs(segment.transcript_sentences(payload))
    assert "".join(p.text for p in paragraphs) == (
        "大家好，今天测试转写工具。准备好了吗？共有1,000个词，用 Python 写成。"
    )
    english = {"segments": [{"start": 0, "end": 2, "text": "Hello, world. Is it on? Yes."}]}
    text = segment.join_text([s.text for s in segment.transcript_sentences(english)])
    assert text == "Hello, world. Is it on? Yes."
