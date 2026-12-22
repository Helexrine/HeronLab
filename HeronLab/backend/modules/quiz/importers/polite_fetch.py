"""Low-impact, read-only HTTP GET client for user-initiated JetPunk imports.

Rules enforced here for every request:
- Identifies itself honestly; never imitates a browser or carries cookies.
- Only talks to ``jetpunk.com`` over HTTPS, one request at a time with a pause in between.
- Honors ``robots.txt`` (including ``Crawl-delay``) and ``Retry-After``.
- Reuses recently fetched responses instead of asking again.
- Stops at the first refusal or challenge and stays silent for a cooldown period.
"""
from __future__ import annotations

import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urljoin, urlparse, urlunparse

import httpx

USER_AGENT = "QuizImporter/1.0 (user-initiated single-page import)"
ROBOTS_AGENT_TOKEN = "quizimporter"
ALLOWED_DOMAIN = "jetpunk.com"

MIN_INTERVAL_SECONDS = 2.0
MAX_CRAWL_DELAY_SECONDS = 30.0
ROBOTS_TTL_SECONDS = 24 * 3600.0
CACHE_TTL_SECONDS = 3600.0
CACHE_MAX_BYTES = 64 * 1024 * 1024
DEFAULT_COOLDOWN_SECONDS = 30 * 60.0
MAX_COOLDOWN_SECONDS = 24 * 3600.0
MAX_REDIRECTS = 3

REFUSAL_STATUS_CODES: frozenset[int] = frozenset({401, 403, 429, 503})
_REDIRECT_STATUS_CODES: frozenset[int] = frozenset({301, 302, 303, 307, 308})


class FetchRefusedError(Exception):
    """The site refused or challenged a request, or an earlier refusal is still cooling down."""

    def __init__(
        self, url: str, *, status_code: int | None = None, marker: str = "", retry_after: float = 0.0
    ) -> None:
        super().__init__(f"Request refused by site: {url}")
        self.url = url
        self.status_code = status_code
        self.marker = marker
        self.retry_after = retry_after


class FetchNotAllowedError(Exception):
    """The URL is outside the allowed site or disallowed by ``robots.txt``."""


@dataclass(frozen=True)
class FetchResult:
    url: str
    status_code: int
    content_type: str
    content: bytes
    text: str


def is_allowed_url(url: str) -> bool:
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError:
        return False
    host = (parsed.hostname or "").lower()
    return (
        parsed.scheme.lower() in ("http", "https")
        and port in (None, 80, 443)
        and not parsed.username
        and not parsed.password
        and (host == ALLOWED_DOMAIN or host.endswith(f".{ALLOWED_DOMAIN}"))
    )


def _normalize_url(url: str) -> str:
    parsed = urlparse(url)
    return urlunparse(("https", (parsed.hostname or "").lower(), parsed.path or "/", parsed.params, parsed.query, ""))


def parse_retry_after(raw: Any) -> float | None:
    """Parse ``Retry-After`` as delta-seconds or an HTTP date."""
    if not isinstance(raw, str) or not raw.strip():
        return None
    value = raw.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())


class RobotsRules:
    """``robots.txt`` matcher with ``*`` / ``$`` support (longest rule wins, ties allow)."""

    def __init__(self, text: str) -> None:
        groups: dict[str, list[tuple[bool, str]]] = {}
        delays: dict[str, float] = {}
        agents: list[str] = []
        reading_agents = False
        for line in text.splitlines():
            key, sep, value = line.split("#", 1)[0].partition(":")
            if not sep:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if not reading_agents:
                    agents = []
                agents.append(value.lower())
                groups.setdefault(value.lower(), [])
                reading_agents = True
                continue
            reading_agents = False
            if key in ("allow", "disallow") and value:
                for agent in agents:
                    groups[agent].append((key == "allow", value))
            elif key == "crawl-delay":
                try:
                    delay = float(value)
                except ValueError:
                    continue
                for agent in agents:
                    delays[agent] = delay
        agent = ROBOTS_AGENT_TOKEN if ROBOTS_AGENT_TOKEN in groups else "*"
        self._rules = groups.get(agent, [])
        self.crawl_delay = min(max(delays.get(agent, 0.0), 0.0), MAX_CRAWL_DELAY_SECONDS)

    def allows(self, url: str) -> bool:
        parsed = urlparse(url)
        target = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
        best_length, allowed = -1, True
        for is_allow, pattern in self._rules:
            anchored = pattern.endswith("$")
            body = pattern[:-1] if anchored else pattern
            regex = ".*".join(re.escape(part) for part in body.split("*")) + ("$" if anchored else "")
            if not re.match(regex, target):
                continue
            if len(pattern) > best_length or (len(pattern) == best_length and is_allow):
                best_length, allowed = len(pattern), is_allow
        return allowed


class PoliteFetcher:
    def __init__(
        self,
        *,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        self._last_request_at: float | None = None
        self._blocked_until = 0.0
        self._robots: dict[str, tuple[float, RobotsRules]] = {}
        self._cache: OrderedDict[str, tuple[float, FetchResult]] = OrderedDict()

    def get(
        self,
        url: str,
        *,
        accept: str,
        timeout: float,
        detect_challenge: Callable[[str, str], str],
    ) -> FetchResult:
        """GET ``url``; ``detect_challenge(content_type, text)`` returns a marker or ``""``."""
        if not is_allowed_url(url):
            raise FetchNotAllowedError(f"Only {ALLOWED_DOMAIN} URLs can be fetched: {url!r}")
        with self._lock:
            target = _normalize_url(url)
            cached = self._cache.get(target)
            if cached is not None and self._clock() - cached[0] < CACHE_TTL_SECONDS:
                self._cache.move_to_end(target)
                return cached[1]

            current = target
            for _ in range(MAX_REDIRECTS + 1):
                rules = self._robots_for(current, timeout, detect_challenge)
                if not rules.allows(current):
                    raise FetchNotAllowedError(f"robots.txt disallows fetching {current!r}")
                response = self._request(current, accept, timeout, detect_challenge, rules.crawl_delay)
                if response.status_code not in _REDIRECT_STATUS_CODES:
                    break
                next_url = urljoin(current, str(response.headers.get("location") or ""))
                if not is_allowed_url(next_url):
                    raise FetchNotAllowedError(f"Redirect leaves {ALLOWED_DOMAIN}: {next_url!r}")
                current = _normalize_url(next_url)
            else:
                raise FetchNotAllowedError(f"Too many redirects for {url!r}")

            result = FetchResult(
                url=current,
                status_code=response.status_code,
                content_type=str(response.headers.get("content-type") or "").strip(),
                content=bytes(response.content or b""),
                text=response.text or "",
            )
            if result.status_code < 400:
                self._store(target, result)
            return result

    def _request(
        self,
        url: str,
        accept: str,
        timeout: float,
        detect_challenge: Callable[[str, str], str],
        crawl_delay: float = 0.0,
    ) -> httpx.Response:
        remaining = self._blocked_until - self._clock()
        if remaining > 0:
            raise FetchRefusedError(url, marker="cooldown", retry_after=remaining)
        if self._last_request_at is not None:
            wait = self._last_request_at + max(MIN_INTERVAL_SECONDS, crawl_delay) - self._clock()
            if wait > 0:
                self._sleep(wait)
        try:
            response = httpx.get(
                url,
                timeout=timeout,
                follow_redirects=False,
                headers={"User-Agent": USER_AGENT, "Accept": accept},
            )
        finally:
            self._last_request_at = self._clock()

        marker = ""
        if response.headers.get("cf-mitigated") == "challenge":
            marker = "cf-mitigated"
        elif response.status_code not in REFUSAL_STATUS_CODES:
            content_type = str(response.headers.get("content-type") or "").lower()
            if not content_type.startswith("image/") or "svg" in content_type:
                marker = detect_challenge(content_type, response.text or "")
        if marker or response.status_code in REFUSAL_STATUS_CODES:
            requested = parse_retry_after(response.headers.get("retry-after"))
            cooldown = min(max(requested or 0.0, DEFAULT_COOLDOWN_SECONDS), MAX_COOLDOWN_SECONDS)
            self._blocked_until = self._clock() + cooldown
            raise FetchRefusedError(
                url, status_code=response.status_code, marker=marker, retry_after=cooldown
            )
        return response

    def _robots_for(
        self, url: str, timeout: float, detect_challenge: Callable[[str, str], str]
    ) -> RobotsRules:
        host = urlparse(url).netloc
        cached = self._robots.get(host)
        if cached is not None and self._clock() - cached[0] < ROBOTS_TTL_SECONDS:
            return cached[1]
        response = self._request(
            f"https://{host}/robots.txt", "text/plain,*/*;q=0.1", timeout, detect_challenge
        )
        if response.status_code >= 500 or response.status_code in _REDIRECT_STATUS_CODES:
            raise FetchNotAllowedError(f"robots.txt is unavailable (HTTP {response.status_code})")
        rules = RobotsRules(response.text if response.status_code < 400 else "")
        self._robots[host] = (self._clock(), rules)
        return rules

    def _store(self, key: str, result: FetchResult) -> None:
        self._cache.pop(key, None)
        self._cache[key] = (self._clock(), result)
        while sum(len(r.content) for _, r in self._cache.values()) > CACHE_MAX_BYTES:
            self._cache.popitem(last=False)


shared_fetcher = PoliteFetcher()
