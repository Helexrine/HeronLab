"""The PaddleOCR-VL worker stays loaded between runs and never outlives its use.

The real worker script runs as a real process; only the ``paddleocr`` package it
imports is a stand-in.
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from pathlib import Path

import pytest

from backend.core import paddle_service as service_module
from backend.core.ocr_providers import PADDLE_WORKER

FAKE = '''
import os, time
from pathlib import Path

class Block:
    label, bbox, content = "number", [0, 0, 1, 1], "7"

class Result(dict):
    def _to_markdown(self, pretty):
        return {"markdown_texts": "pid %d" % os.getpid()}

class PaddleOCRVL:
    def __init__(self, **_):
        with open(Path(__file__).with_name("loads.txt"), "a") as log:
            log.write("load\\n")

    def predict_iter(self, source):
        text = Path(source).read_text()
        if text == "crash":
            raise RuntimeError("out of graphics memory")
        if text == "hang":
            time.sleep(60)
        yield Result(width=1, height=1, page_count=1, parsing_res_list=[Block()])
'''


@pytest.fixture
def engine(tmp_path, monkeypatch):
    package = tmp_path / "fake" / "paddleocr"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text(FAKE, encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "fake"))
    service = service_module.PaddleService()
    yield service, package / "loads.txt"
    service.shutdown()


def read(service, tmp_path: Path, content: str = "page", name: str = "run") -> str:
    source = tmp_path / f"{name}-中文.pdf"
    source.write_text(content, encoding="utf-8")
    out = tmp_path / name
    out.mkdir(exist_ok=True)
    pages: list[tuple[int, int]] = []
    asyncio.run(
        service.recognize(
            Path(sys.executable), PADDLE_WORKER, str(tmp_path / "root"), source, out,
            lambda message: None, lambda current, total: pages.append((current, total)),
        )
    )
    assert pages == [(1, 1)]
    return json.loads((out / "paddle_pages.json").read_text(encoding="utf-8"))[0]["markdown"]


def test_the_model_is_loaded_once_for_several_runs(tmp_path, engine):
    service, loads = engine
    assert read(service, tmp_path, name="one") == read(service, tmp_path, name="two")
    assert loads.read_text().count("load") == 1


def test_an_idle_worker_is_ended(tmp_path, engine, monkeypatch):
    service, loads = engine
    monkeypatch.setattr(service_module, "IDLE_SECONDS", 0.3)
    read(service, tmp_path)
    worker = service.process
    worker.wait(timeout=10)
    for _ in range(100):
        if service.process is None:
            break
        time.sleep(0.05)
    assert service.process is None
    read(service, tmp_path)
    assert loads.read_text().count("load") == 2


def test_a_failed_run_ends_the_worker_and_the_next_starts_afresh(tmp_path, engine):
    service, loads = engine
    read(service, tmp_path)
    worker = service.process
    with pytest.raises(RuntimeError, match="out of graphics memory"):
        read(service, tmp_path, "crash")
    assert worker.poll() is not None and service.process is None
    read(service, tmp_path)
    assert loads.read_text().count("load") == 2


def test_cancelling_a_run_ends_the_worker(tmp_path, engine):
    service, _ = engine

    async def cancel_midway():
        source = tmp_path / "slow.pdf"
        source.write_text("hang")
        out = tmp_path / "slow"
        out.mkdir()
        task = asyncio.create_task(
            service.recognize(
                Path(sys.executable), PADDLE_WORKER, str(tmp_path), source, out,
                lambda message: None, lambda current, total: None,
            )
        )
        await asyncio.sleep(1)
        worker = service.process
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return worker

    worker = asyncio.run(cancel_midway())
    assert worker.poll() is not None and service.process is None


def test_the_worker_ends_when_its_input_closes(tmp_path, engine):
    service, _ = engine
    read(service, tmp_path)
    worker = service.process
    worker.stdin.close()
    assert worker.wait(timeout=10) == 0
