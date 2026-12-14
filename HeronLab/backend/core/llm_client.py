"""Unified OpenAI-compatible async LLM client with per-profile concurrency limits and JSON extraction."""
from __future__ import annotations

import asyncio
import base64
import json
import re
import time
from typing import Any

from openai import AsyncOpenAI

from .db import HeronDB, get_db

_semaphores: dict[str, asyncio.Semaphore] = {}


def _get_semaphore(profile_id: str, limit: int) -> asyncio.Semaphore:
    key = f"{profile_id}:{limit}"
    if key not in _semaphores:
        _semaphores[key] = asyncio.Semaphore(max(1, limit))
    return _semaphores[key]


def extract_json_payload(raw_text: str) -> Any:
    """Parse JSON from LLM output, stripping markdown code fences if present."""
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("LLM returned empty response")

    # Strip ```json ... ``` fences
    fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.IGNORECASE)
    if fenced:
        text = fenced.group(1).strip()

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
        }
        if max_tokens:
            kwargs["max_tokens"] = max_tokens
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}

        async with sem:
            try:
                resp = await client.chat.completions.create(**kwargs)
            except Exception as exc:
                # Some OpenAI-compatible proxies reject response_format; fallback gracefully
                if json_mode and "response_format" in str(exc).lower():
                    kwargs.pop("response_format", None)
                    resp = await client.chat.completions.create(**kwargs)
                else:
                    raise
        content = resp.choices[0].message.content or ""
        return content

    async def chat_json(
        self,
        profile_id: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.15,
        max_tokens: int | None = None,
    ) -> Any:
        raw = await self.chat_text(
            profile_id=profile_id,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=True,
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
