"""Polite reading of an exam board's website. Rules for every request:

- identifies itself honestly, sends no cookies and never signs in;
- one request at a time with a pause in between, honoring ``robots.txt``;
- only files the importer calls public;
- stops at the first refusal and stays quiet for a cooldown period.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlparse

import httpx

from backend.core.robots import RobotsRules, parse_retry_after

from .base import SourceError, SourceUnavailable

USER_AGENT = "PastPaperFetcher/1.0 (personal study use)"
ROBOTS_AGENT_TOKEN = "pastpaperfetcher"
MIN_INTERVAL_SECONDS = 3.0
COOLDOWN_SECONDS = 30 * 60.0
MAX_PDF_BYTES = 40 * 1024 * 1024
_REFUSALS = {401, 403, 429, 503}


class WebClient:
    """``send`` and ``site_get`` are called with ``lock`` held."""

    def __init__(
        self, site: str, is_public_pdf: Callable[[str], bool], *, clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.lock = threading.Lock()
        self._site = site
        self._is_public_pdf = is_public_pdf
        self._clock = clock
        self._sleep = sleep
        self._last: float | None = None
        self._blocked_until = 0.0
        self._robots: RobotsRules | None = None

    def send(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        if self._clock() < self._blocked_until:
            minutes = int((self._blocked_until - self._clock()) // 60) + 1
            raise SourceUnavailable(f"官网刚才拒绝了请求，约 {minutes} 分钟后再试")
        if self._last is not None:
            wait = self._last + MIN_INTERVAL_SECONDS - self._clock()
            if wait > 0:
                self._sleep(wait)
        headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
        try:
            response = httpx.request(method, url, headers=headers, timeout=60.0, follow_redirects=False, **kwargs)
        except httpx.HTTPError as exc:
            raise SourceUnavailable(f"连不上 {urlparse(url).hostname}（{type(exc).__name__}）") from exc
        finally:
            self._last = self._clock()
        if response.status_code in _REFUSALS or response.headers.get("cf-mitigated") == "challenge":
            asked = parse_retry_after(response.headers.get("retry-after")) or 0.0
            self._blocked_until = self._clock() + max(asked, COOLDOWN_SECONDS)
            raise SourceUnavailable(f"官网拒绝了请求（HTTP {response.status_code}），已停止")
        return response

    def site_get(self, url: str) -> httpx.Response:
        if self._robots is None:
            robots = self.send("GET", f"{self._site}/robots.txt")
            if robots.status_code != 200:
                raise SourceUnavailable(f"读不到官网的抓取规则（HTTP {robots.status_code}），没有继续")
            self._robots = RobotsRules(robots.text, ROBOTS_AGENT_TOKEN)
        if not self._robots.allows(url):
            raise SourceError("官网的抓取规则不允许访问这个地址")
        response = self.send("GET", url)
        if response.status_code != 200:
            raise SourceError(f"官网返回 HTTP {response.status_code}")
        return response

    def page(self, url: str) -> str:
        with self.lock:
            return self.site_get(url).text

    def download_pdf(self, url: str) -> bytes:
        if not self._is_public_pdf(url):
            raise SourceError("这个文件不在官网的公开下载范围内")
        with self.lock:
            content = self.site_get(url).content
        if not content.startswith(b"%PDF") or len(content) > MAX_PDF_BYTES:
            raise SourceError("下载到的不是正常的 PDF 文件")
        return content

    def fetch(self, url: str, dest: Path) -> None:
        """Download once; a file already on disk is never requested again."""
        if dest.is_file():
            return
        content = self.download_pdf(url)
        part = dest.with_suffix(".part")
        part.write_bytes(content)
        part.replace(dest)
