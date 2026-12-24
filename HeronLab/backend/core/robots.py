"""``robots.txt`` and ``Retry-After`` parsing shared by the modules that read public sites."""
from __future__ import annotations

import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlparse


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

    def __init__(self, text: str, agent_token: str = "*", max_crawl_delay: float = 30.0) -> None:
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
        agent = agent_token if agent_token in groups else "*"
        self._rules = groups.get(agent, [])
        self.crawl_delay = min(max(delays.get(agent, 0.0), 0.0), max_crawl_delay)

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
