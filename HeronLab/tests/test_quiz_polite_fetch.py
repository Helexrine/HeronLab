"""Tests for the low-impact JetPunk HTTP client (no real network access)."""
from __future__ import annotations

import httpx
import pytest

from backend.modules.quiz.importers.polite_fetch import (
    CACHE_TTL_SECONDS,
    DEFAULT_COOLDOWN_SECONDS,
    MAX_COOLDOWN_SECONDS,
    MIN_INTERVAL_SECONDS,
    USER_AGENT,
    FetchNotAllowedError,
    FetchRefusedError,
    PoliteFetcher,
    RobotsRules,
)

BASE = "https://www.jetpunk.com"


class FakeSite:
    def __init__(self) -> None:
        self.now = 1000.0
        self.calls: list[tuple[str, float, dict[str, str]]] = []
        self.routes: dict[str, tuple[int, dict[str, str], bytes]] = {
            "/robots.txt": (200, {"content-type": "text/plain"}, b"User-agent: *\nDisallow: /search\n"),
        }

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def get(self, url: str, *, timeout: float, follow_redirects: bool, headers: dict[str, str]):
        assert follow_redirects is False
        self.calls.append((url, self.now, headers))
        path = url.removeprefix(BASE)
        status, response_headers, body = self.routes.get(path, (200, {"content-type": "text/html"}, b"ok"))
        return httpx.Response(status, headers=response_headers, content=body)

    @property
    def paths(self) -> list[str]:
        return [url.removeprefix(BASE) for url, _, _ in self.calls]


@pytest.fixture()
def site(monkeypatch: pytest.MonkeyPatch) -> FakeSite:
    fake = FakeSite()
    monkeypatch.setattr(httpx, "get", fake.get)
    return fake


@pytest.fixture()
def fetch(site: FakeSite):
    fetcher = PoliteFetcher(clock=lambda: site.now, sleep=site.sleep)

    def _fetch(path: str):
        return fetcher.get(
            path if "://" in path else BASE + path,
            accept="*/*",
            timeout=5,
            detect_challenge=lambda _type, text: "captcha" if "captcha" in text else "",
        )

    return _fetch


def test_requests_are_spaced_honest_and_cached(site: FakeSite, fetch):
    fetch("/quizzes/a")
    fetch("/quizzes/b")
    fetch("/quizzes/a#fragment")
    assert site.paths == ["/robots.txt", "/quizzes/a", "/quizzes/b"]
    times = [at for _, at, _ in site.calls]
    assert all(b - a >= MIN_INTERVAL_SECONDS for a, b in zip(times, times[1:]))
    assert all(h["User-Agent"] == USER_AGENT and "Mozilla" not in USER_AGENT for _, _, h in site.calls)

    site.now += CACHE_TTL_SECONDS + 1
    fetch("/quizzes/a")
    assert site.paths[-1] == "/quizzes/a" and len(site.calls) == 4


def test_robots_disallow_and_crawl_delay(site: FakeSite, fetch):
    site.routes["/robots.txt"] = (200, {}, b"User-agent: *\nCrawl-delay: 10\nDisallow: /search\n")
    with pytest.raises(FetchNotAllowedError):
        fetch("/search?q=x")
    assert site.paths == ["/robots.txt"]
    fetch("/quizzes/a")
    assert site.calls[1][1] - site.calls[0][1] >= 10


@pytest.mark.parametrize(
    ("status", "headers", "body", "cooldown"),
    [
        (403, {}, b"", DEFAULT_COOLDOWN_SECONDS),
        (429, {"retry-after": "7200"}, b"", 7200),
        (503, {"retry-after": "99999999"}, b"", MAX_COOLDOWN_SECONDS),
        (200, {"cf-mitigated": "challenge"}, b"plain", DEFAULT_COOLDOWN_SECONDS),
        (200, {"content-type": "text/html"}, b"captcha", DEFAULT_COOLDOWN_SECONDS),
    ],
)
def test_refusal_starts_cooldown_without_retry(site: FakeSite, fetch, status, headers, body, cooldown):
    site.routes["/quizzes/a"] = (status, headers, body)
    with pytest.raises(FetchRefusedError) as first:
        fetch("/quizzes/a")
    assert first.value.retry_after == cooldown
    calls = len(site.calls)
    with pytest.raises(FetchRefusedError):
        fetch("/quizzes/b")
    assert len(site.calls) == calls

    site.now += cooldown + 1
    assert fetch("/quizzes/b").status_code == 200


def test_challenged_robots_blocks_the_page_request(site: FakeSite, fetch):
    site.routes["/robots.txt"] = (200, {"cf-mitigated": "challenge"}, b"User-agent: *\nAllow: /\n")
    with pytest.raises(FetchRefusedError):
        fetch("/quizzes/a")
    assert site.paths == ["/robots.txt"]


def test_redirect_must_stay_on_site(site: FakeSite, fetch):
    site.routes["/old"] = (301, {"location": "/quizzes/new"}, b"")
    assert fetch("/old").url == f"{BASE}/quizzes/new"
    site.routes["/away"] = (302, {"location": "http://127.0.0.1/secret"}, b"")
    with pytest.raises(FetchNotAllowedError):
        fetch("/away")
    with pytest.raises(FetchNotAllowedError):
        fetch("https://example.com/")
    assert all(url.startswith(BASE) for url, _, _ in site.calls)


def test_robots_rules_wildcards_and_precedence():
    rules = RobotsRules(
        "User-agent: ClaudeBot\nUser-agent: GPTBot\nDisallow: /\n\n"
        "User-agent: *\nAllow: /\nDisallow: /*?device=\nDisallow: /*/suggestions\nDisallow: /x$\n"
    )
    assert rules.allows(f"{BASE}/quizzes/a")
    assert not rules.allows(f"{BASE}/quizzes/a?device=m")
    assert not rules.allows(f"{BASE}/quizzes/suggestions")
    assert not rules.allows(f"{BASE}/x")
    assert rules.allows(f"{BASE}/xy")
    assert not RobotsRules("User-agent: QuizImporter\nDisallow: /\n").allows(f"{BASE}/quizzes/a")
