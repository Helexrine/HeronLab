"""How hard an API model should think, for the models whose levels are documented.

Levels are only offered where the provider documents them for the way HeronLab calls it
(Chat Completions with tools). Everything else keeps the provider's default.
"""
from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

# https://api-docs.deepseek.com/guides/thinking_mode/
_DEEPSEEK_HOST = "api.deepseek.com"
_DEEPSEEK_MODELS = {"deepseek-flash", "deepseek-v4-flash", "deepseek-v4-pro"}
# From weakest to strongest; "none" turns thinking off.
_DEEPSEEK_LEVELS = ("none", "low", "high", "max")


def _is_deepseek(profile: dict[str, Any]) -> bool:
    host = urlsplit(str(profile.get("base_url") or "")).hostname
    return host == _DEEPSEEK_HOST and profile.get("model") in _DEEPSEEK_MODELS


def supported_efforts(profile: dict[str, Any]) -> tuple[str, ...]:
    """Levels the profile's model accepts; empty when they are unknown."""
    return _DEEPSEEK_LEVELS if _is_deepseek(profile) else ()


def resolve_effort(profile: dict[str, Any], override: str = "") -> str:
    """The level to request: the chat's own, else the profile's, else "" for the model's default."""
    levels = supported_efforts(profile)
    return next((e for e in (override, profile.get("reasoning_effort")) if e in levels), "")


def effort_kwargs(effort: str) -> dict[str, str]:
    return {"reasoning_effort": effort} if effort else {}


def needs_reasoning_history(profile: dict[str, Any], effort: str) -> bool:
    """DeepSeek answers 400 when a thinking request with tools lacks the earlier reasoning."""
    return _is_deepseek(profile) and effort != "none"
