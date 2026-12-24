"""Waiting for a busy recognizer is queueing, and approvals wait for the user."""
from __future__ import annotations

import asyncio

from backend.core import agent_harness, jobs
from backend.core.jobs import JobManager


def test_two_jobs_share_one_recognizer_and_waiting_is_not_run_time() -> None:
    async def _scenario() -> None:
        manager = JobManager()
        lock = asyncio.Lock()
        release = asyncio.Event()

        async def work(_rec):
            with jobs.waiting("ocr"):
                await lock.acquire()
            try:
                await release.wait()
            finally:
                lock.release()

        first = manager.submit("k", "ws", "first", work)
        second = manager.submit("k", "ws", "second", work)
        await asyncio.sleep(0.3)
        assert first.status == "running"
        assert (second.status, second.wait_reason) == ("queued", "ocr")
        assert second.to_dict()["wait_seconds"] >= 0.2
        assert second.to_dict()["run_seconds"] < 0.2
        release.set()
        await asyncio.sleep(0.05)
        assert second.status == "done" and second.wait_reason == ""
        assert second.run_seconds < 0.2 <= second.wait_seconds

    asyncio.run(_scenario())


def test_cancel_while_waiting_stays_cancelled() -> None:
    async def _scenario() -> None:
        manager = JobManager()
        seen: list[str] = []

        async def work(rec):
            try:
                with jobs.waiting("ocr"):
                    await asyncio.sleep(10)
            finally:
                seen.append(rec.status)

        rec = manager.submit("k", "ws", "t", work)
        await asyncio.sleep(0.05)
        manager.cancel(rec.id)
        await asyncio.sleep(0.05)
        assert seen == ["cancelling"]
        assert rec.status == "cancelled"

    asyncio.run(_scenario())


def test_waiting_again_midway_adds_up() -> None:
    async def _scenario() -> None:
        manager = JobManager()

        async def work(_rec):
            for _ in range(2):
                await asyncio.sleep(0.1)
                with jobs.waiting("ocr"):
                    await asyncio.sleep(0.2)

        rec = manager.submit("k", "ws", "t", work)
        await asyncio.sleep(0.75)
        assert rec.status == "done"
        assert 0.15 <= rec.run_seconds < 0.35
        assert 0.35 <= rec.wait_seconds < 0.55

    asyncio.run(_scenario())


def test_approval_waits_until_the_chat_is_stopped() -> None:
    async def _scenario() -> None:
        task = asyncio.create_task(
            agent_harness.request_tool_approval(
                "ses-wait", "apr-wait", "run_command", "t", "s", emit_event=False
            )
        )
        await asyncio.sleep(0.05)
        assert not task.done()
        assert agent_harness.cancel_pending_approvals("ses-wait") == 1
        await asyncio.wait([task], timeout=1)
        assert task.cancelled()

    asyncio.run(_scenario())


def test_a_card_nobody_can_see_is_refused_at_once() -> None:
    approved = asyncio.run(
        asyncio.wait_for(
            agent_harness.request_tool_approval("ses-gone", "apr-gone", "quiz_edit_deck", "t", "s"), 1
        )
    )
    assert approved is False
