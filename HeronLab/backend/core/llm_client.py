"""Unified OpenAI-compatible async LLM client with per-profile concurrency limits and JSON extraction."""
from __future__ import annotations

import asyncio
import base64
from collections import deque
from datetime import datetime, timezone
import json
import re
import threading
import time
from typing import Any
import uuid

from openai import AsyncOpenAI

from .db import HeronDB, get_db
from .reasoning_effort import effort_kwargs, resolve_effort

_semaphores: dict[str, asyncio.Semaphore] = {}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ReasoningTracker:
    """Thread-safe in-memory ring buffer of recent LLM reasoning / CoT traces."""

    def __init__(self, max_items: int = 30) -> None:
        self._max_items = max_items
        self._lock = threading.Lock()
        self._traces: deque[dict[str, Any]] = deque(maxlen=max_items)
        self._by_id: dict[str, dict[str, Any]] = {}

    def start(
        self,
        model: str,
        profile_name: str = "",
        label: str = "",
        module_type: str = "",
        workspace_id: str = "",
    ) -> str:
        trace_id = f"rt-{uuid.uuid4().hex[:8]}"
        now = _utc_now()
        entry: dict[str, Any] = {
            "id": trace_id,
            "model": model,
            "profile_name": profile_name or model,
            "label": (label or "").strip()[:80],
            "module_type": (module_type or "").strip(),
            "workspace_id": (workspace_id or "").strip(),
            "status": "thinking",
            "reasoning": "",
            "content_preview": "",
            "started_at": now,
            "updated_at": now,
            "finished_at": None,
            "error": "",
        }
        with self._lock:
            if len(self._traces) == self._max_items:
                evicted = self._traces.popleft()
                self._by_id.pop(evicted["id"], None)
            self._traces.append(entry)
            self._by_id[trace_id] = entry
        return trace_id

    def append_reasoning(self, trace_id: str, delta: str) -> None:
        if not delta:
            return
        with self._lock:
            entry = self._by_id.get(trace_id)
            if not entry:
                return
            entry["reasoning"] += delta
            if entry["status"] not in ("done", "failed"):
                entry["status"] = "thinking"
            entry["updated_at"] = _utc_now()

    def append_content(self, trace_id: str, delta: str) -> None:
        if not delta:
            return
        with self._lock:
            entry = self._by_id.get(trace_id)
            if not entry:
                return
            if len(entry["content_preview"]) < 400:
                entry["content_preview"] = (entry["content_preview"] + delta)[:400]
            if entry["status"] == "thinking":
                entry["status"] = "answering"
            entry["updated_at"] = _utc_now()

    def finish(self, trace_id: str, error: str = "", db: HeronDB | None = None) -> None:
        snapshot: dict[str, Any] | None = None
        with self._lock:
            entry = self._by_id.get(trace_id)
            if not entry:
                return
            now = _utc_now()
            entry["status"] = "failed" if error else "done"
            entry["error"] = error[:400] if error else ""
            entry["updated_at"] = now
            entry["finished_at"] = now
            if entry.get("workspace_id"):
                snapshot = dict(entry)
        if snapshot:
            try:
                database = db or get_db()
                title = snapshot.get("label") or f"Pipeline Trace ({snapshot.get('model', '')})"
                sess = database.create_chat_session(
                    module_type=snapshot.get("module_type") or "textbook",
                    workspace_id=snapshot["workspace_id"],
                    title=title,
                    kind="pipeline_trace",
                )
                if sess.get("id"):
                    database.add_chat_message(
                        sess["id"],
                        role="assistant",
                        content=snapshot.get("content_preview") or "",
                        reasoning=snapshot.get("reasoning") or "",
                        status="error" if error else "done",
                        error=snapshot.get("error") or "",
                    )
            except Exception:
                pass

    def list_traces(self, limit: int = 30) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._traces)
        items.reverse()
        return [dict(item) for item in items[: max(1, limit)]]

    def clear(self) -> None:
        with self._lock:
            self._traces.clear()
            self._by_id.clear()


reasoning_tracker = ReasoningTracker(max_items=30)


def _get_semaphore(profile_id: str, limit: int) -> asyncio.Semaphore:
    key = f"{profile_id}:{limit}"
    if key not in _semaphores:
        _semaphores[key] = asyncio.Semaphore(max(1, limit))
    return _semaphores[key]


def _tail_tag_prefix_len(text: str, tag: str) -> int:
    """Return length of the longest non-empty suffix of ``text`` that is a strict prefix of ``tag``."""
    max_len = min(len(text), len(tag) - 1)
    for k in range(max_len, 0, -1):
        if text.endswith(tag[:k]):
            return k
    return 0


class ThinkTagStreamParser:
    """Streaming parser for inline ``<think>...</think>`` tags with cross-chunk boundary safety.

    Rules:
    - Handles ``<think>`` and ``</think>`` split across arbitrary chunk boundaries via tail carry.
    - When ``<think>`` opens at the start of the stream (before any non-whitespace content),
      inner text streams immediately as ``reasoning``.
    - When ``<think>`` appears after non-whitespace content has already been emitted, inner text
      is buffered speculatively and only classified as ``reasoning`` if a matching ``</think>``
      closes it; if the stream ends without a closing tag, ``flush()`` emits the literal
      ``<think>...`` back as ``content`` so subsequent prose is never swallowed.
    """

    _OPEN_TAG = "<think>"
    _CLOSE_TAG = "</think>"

    def __init__(self) -> None:
        self._in_think = False
        self._speculative_think = False
        self._speculative_buf = ""
        self._seen_content = False
        self._pending = ""

    def _emit_content(self, out: list[tuple[str, str]], text: str) -> None:
        if not text:
            return
        if text.strip():
            self._seen_content = True
        out.append(("content", text))

    def _emit_reasoning(self, out: list[tuple[str, str]], text: str) -> None:
        if not text:
            return
        out.append(("reasoning", text))

    def feed(self, delta: str) -> list[tuple[str, str]]:
        if not delta:
            return []
        out: list[tuple[str, str]] = []
        buf = self._pending + delta
        self._pending = ""

        while buf:
            if self._in_think or self._speculative_think:
                end_idx = buf.find(self._CLOSE_TAG)
                if end_idx != -1:
                    part = buf[:end_idx]
                    if self._speculative_think:
                        self._speculative_buf += part
                        self._emit_reasoning(out, self._speculative_buf)
                        self._speculative_buf = ""
                        self._speculative_think = False
                    else:
                        self._emit_reasoning(out, part)
                        self._in_think = False
                    buf = buf[end_idx + len(self._CLOSE_TAG) :]
                    continue

                carry = _tail_tag_prefix_len(buf, self._CLOSE_TAG)
                safe = buf[: len(buf) - carry] if carry else buf
                self._pending = buf[len(buf) - carry :] if carry else ""
                if self._speculative_think:
                    self._speculative_buf += safe
                else:
                    self._emit_reasoning(out, safe)
                break
            else:
                start_idx = buf.find(self._OPEN_TAG)
                if start_idx != -1:
                    before = buf[:start_idx]
                    self._emit_content(out, before)
                    if not self._seen_content:
                        self._in_think = True
                    else:
                        self._speculative_think = True
                        self._speculative_buf = ""
                    buf = buf[start_idx + len(self._OPEN_TAG) :]
                    continue

                carry = _tail_tag_prefix_len(buf, self._OPEN_TAG)
                safe = buf[: len(buf) - carry] if carry else buf
                self._pending = buf[len(buf) - carry :] if carry else ""
                self._emit_content(out, safe)
                break

        return out

    def flush(self) -> list[tuple[str, str]]:
        out: list[tuple[str, str]] = []
        if self._speculative_think:
            # Unclosed <think> after content: restore literal tag + buffered text as content.
            restored = self._OPEN_TAG + self._speculative_buf + self._pending
            self._speculative_buf = ""
            self._speculative_think = False
            self._pending = ""
            self._emit_content(out, restored)
            return out

        if self._pending:
            tail = self._pending
            self._pending = ""
            if self._in_think:
                self._emit_reasoning(out, tail)
            else:
                self._emit_content(out, tail)
        return out


# Models often write LaTeX into JSON strings with a single backslash. Some of it is rejected
# ("\ce", "\,"); the rest is read as an escape and silently lost ("\text", "\frac", "\nu").
_BACKSLASH = re.compile(
    r"""\\(?:
        (?P<valid>[\\"/]|u[0-9a-fA-F]{4}
            |n(?!(?:u|e|eq|i|abla|ot|otin|eg)(?![A-Za-z.]))
            |[bfrt](?![A-Za-z]))
        |(?P<latex>)
    )""",
    re.VERBOSE,
)


def _keep_latex(text: str) -> str:
    """Double the backslashes of a JSON text that do not stand for a JSON escape."""
    return _BACKSLASH.sub(lambda m: m.group(0) if m.group("latex") is None else "\\\\", text)


def extract_json_payload(raw_text: str) -> Any:
    """Parse JSON from LLM output, stripping markdown code fences if present."""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("LLM returned empty response")

    # Strip ```json ... ``` fences
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()
    text = _keep_latex(text)

    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # Try finding outermost {...} or [...]
        start_obj = text.find("{")
        start_arr = text.find("[")
        starts = [i for i in (start_obj, start_arr) if i >= 0]
        if not starts:
            raise ValueError(f"Could not locate JSON in response: {text[:240]}")
        start = min(starts)
        end = text.rfind("}") if text[start] == "{" else text.rfind("]")
        if end <= start:
            raise ValueError(f"Truncated JSON response: {text[:240]}")
        return json.loads(text[start : end + 1])


class LLMClient:
    def __init__(self, db: HeronDB | None = None) -> None:
        self.db = db or get_db()

    def _require_profile(self, profile_id: str) -> dict[str, Any]:
        profile = self.db.get_llm_profile(profile_id)
        if not profile:
            raise ValueError(
                f"LLM profile '{profile_id}' not found. Configure an API profile in Global Settings first."
            )
        return profile

    async def chat_text(
        self,
        profile_id: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        json_mode: bool = False,
        timeout_s: float = 240.0,
        label: str = "",
        stream: bool = True,
        module_type: str = "",
        workspace_id: str = "",
    ) -> str:
        profile = self._require_profile(profile_id)
        sem = _get_semaphore(profile["id"], int(profile.get("max_concurrency") or 4))

        client = AsyncOpenAI(
            api_key=profile["api_key"],
            base_url=profile["base_url"],
            timeout=timeout_s,
        )

        kwargs: dict[str, Any] = {
            "model": profile["model"],
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            **effort_kwargs(resolve_effort(profile)),
        }
        if max_tokens:
            kwargs["max_tokens"] = max_tokens
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        first_line = (user_prompt or "").strip().splitlines()[0][:60] if (user_prompt or "").strip() else ""
        trace_id = reasoning_tracker.start(
            model=profile["model"],
            profile_name=str(profile.get("name") or profile["model"]),
            label=label or first_line,
            module_type=module_type,
            workspace_id=workspace_id,
        )

        def _extract_reasoning(obj: Any) -> str:
            r = getattr(obj, "reasoning_content", None)
            if isinstance(r, str) and r:
                return r
            extra = getattr(obj, "model_extra", None)
            if isinstance(extra, dict):
                er = extra.get("reasoning_content")
                if isinstance(er, str) and er:
                    return er
            return ""

        async def _invoke(use_stream: bool) -> Any:
            call_kwargs = dict(kwargs)
            if use_stream:
                call_kwargs["stream"] = True
            for _ in range(3):
                try:
                    return await client.chat.completions.create(**call_kwargs)
                except Exception as exc:
                    msg = str(exc).lower()
                    if "response_format" in msg and "response_format" in call_kwargs:
                        call_kwargs.pop("response_format", None)
                        continue
                    if "temperature" in msg and "temperature" in call_kwargs:
                        call_kwargs.pop("temperature", None)
                        continue
                    raise
            return await client.chat.completions.create(**call_kwargs)

        try:
            async with sem:
                resp = None
                if stream:
                    try:
                        resp = await _invoke(True)
                    except Exception as exc:
                        if "stream" in str(exc).lower():
                            resp = await _invoke(False)
                        else:
                            raise
                else:
                    resp = await _invoke(False)

                if hasattr(resp, "__aiter__"):
                    content_parts: list[str] = []
                    think_parser = ThinkTagStreamParser()
                    async for chunk in resp:
                        choices = getattr(chunk, "choices", None) or []
                        if not choices:
                            continue
                        delta = getattr(choices[0], "delta", None)
                        if delta is None:
                            continue
                        r_delta = _extract_reasoning(delta)
                        if r_delta:
                            reasoning_tracker.append_reasoning(trace_id, r_delta)
                        c_delta = getattr(delta, "content", None) or ""
                        if not c_delta:
                            continue
                        for kind, text in think_parser.feed(c_delta):
                            if kind == "reasoning":
                                reasoning_tracker.append_reasoning(trace_id, text)
                            else:
                                content_parts.append(text)
                                reasoning_tracker.append_content(trace_id, text)
                    for kind, text in think_parser.flush():
                        if kind == "reasoning":
                            reasoning_tracker.append_reasoning(trace_id, text)
                        else:
                            content_parts.append(text)
                            reasoning_tracker.append_content(trace_id, text)
                    content = "".join(content_parts)
                else:
                    msg = resp.choices[0].message
                    r_text = _extract_reasoning(msg)
                    content = msg.content or ""
                    if not r_text and "<think>" in content and "</think>" in content:
                        think_match = re.search(r"<think>([\s\S]*?)</think>", content)
                        if think_match:
                            r_text = think_match.group(1).strip()
                            content = (content[: think_match.start()] + content[think_match.end() :]).strip()
                    if r_text:
                        reasoning_tracker.append_reasoning(trace_id, r_text)
                    if content:
                        reasoning_tracker.append_content(trace_id, content)

            reasoning_tracker.finish(trace_id, db=self.db)
            return content
        except Exception as exc:
            reasoning_tracker.finish(trace_id, error=str(exc), db=self.db)
            raise

    async def chat_json(
        self,
        profile_id: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.15,
        max_tokens: int | None = None,
        label: str = "",
        module_type: str = "",
        workspace_id: str = "",
    ) -> Any:
        raw = await self.chat_text(
            profile_id=profile_id,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=True,
            label=label,
            module_type=module_type,
            workspace_id=workspace_id,
        )
        return extract_json_payload(raw)

    async def vision_ocr_page(
        self,
        profile_id: str,
        image_bytes: bytes,
        prompt: str,
        mime_type: str = "image/png",
        timeout_s: float = 180.0,
    ) -> str:
        profile = self._require_profile(profile_id)
        sem = _get_semaphore(profile["id"], int(profile.get("max_concurrency") or 4))
        b64 = base64.b64encode(image_bytes).decode("ascii")

        client = AsyncOpenAI(
            api_key=profile["api_key"],
            base_url=profile["base_url"],
            timeout=timeout_s,
        )
        async with sem:
            resp = await client.chat.completions.create(
                model=profile["model"],
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt},
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:{mime_type};base64,{b64}"},
                            },
                        ],
                    }
                ],
                temperature=0.0,
                **effort_kwargs(resolve_effort(profile)),
            )
        return resp.choices[0].message.content or ""

    async def test_profile(self, profile_id: str) -> dict[str, Any]:
        t0 = time.perf_counter()
        text = await self.chat_text(
            profile_id=profile_id,
            system_prompt="Reply with exactly OK.",
            user_prompt="Ping",
            temperature=0.0,
            max_tokens=16,
            timeout_s=30.0,
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000)
        return {"ok": True, "reply": text.strip()[:60], "latency_ms": elapsed_ms}
