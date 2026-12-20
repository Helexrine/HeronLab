"""Pure-Python zero-dependency FSRS-5 spaced repetition scheduler for Memory Quiz.

Implements the standard FSRS-5 19-parameter model (Again=1, Hard=2, Good=3, Easy=4)
with per-item ``review_cards`` lifecycle including recoverable ``retired`` state.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Literal

# Standard FSRS-5 default weights (w0 .. w18)
FSRS5_DEFAULT_WEIGHTS: tuple[float, ...] = (
    0.40255,   # w0:  initial stability for Again
    1.18385,   # w1:  initial stability for Hard
    3.17300,   # w2:  initial stability for Good
    15.69105,  # w3:  initial stability for Easy
    7.19490,   # w4:  initial difficulty baseline
    0.53450,   # w5:  initial difficulty grade slope
    1.46040,   # w6:  difficulty delta per rating
    0.00460,   # w7:  difficulty mean reversion weight
    1.54575,   # w8:  recall stability exp factor
    0.11920,   # w9:  recall stability decay power
    1.01925,   # w10: recall retrievability gain
    1.93950,   # w11: lapse stability base
    0.11000,   # w12: lapse difficulty power
    0.29605,   # w13: lapse stability power
    2.26980,   # w14: lapse retrievability factor
    0.23150,   # w15: Hard penalty
    2.98980,   # w16: Easy bonus
    0.51655,   # w17: short-term stability scale
    0.66210,   # w18: short-term stability offset
)

FSRS5_DECAY: float = -0.5
FSRS5_FACTOR: float = 19.0 / 81.0
DEFAULT_DESIRED_RETENTION: float = 0.9
DEFAULT_MAXIMUM_INTERVAL: int = 36500

ReviewState = Literal["new", "learning", "review", "relearning"]
ReviewStatus = Literal["active", "retired"]

RATING_NAME_TO_INT: dict[str, int] = {
    "again": 1,
    "hard": 2,
    "good": 3,
    "easy": 4,
}
RATING_INT_TO_NAME: dict[int, str] = {
    1: "again",
    2: "hard",
    3: "good",
    4: "easy",
}


def parse_rating(rating: int | str) -> int:
    """Normalize a rating value (1..4 or 'again'|'hard'|'good'|'easy') to 1..4."""
    if isinstance(rating, bool):
        raise ValueError("Rating must be 1..4 or again/hard/good/easy")
    if isinstance(rating, int):
        if rating in (1, 2, 3, 4):
            return rating
        raise ValueError(f"Rating integer must be 1..4, got {rating}")
    raw = str(rating or "").strip().lower()
    if raw in RATING_NAME_TO_INT:
        return RATING_NAME_TO_INT[raw]
    if raw.isdigit() and int(raw) in (1, 2, 3, 4):
        return int(raw)
    raise ValueError(f"Invalid FSRS-5 rating: {rating!r}")


def parse_utc_iso(raw: str | None) -> datetime | None:
    if not raw or not str(raw).strip():
        return None
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def format_interval_label(delta_seconds: float) -> str:
    """Human-readable compact interval label for UI rating buttons."""
    secs = max(60.0, float(delta_seconds))
    mins = round(secs / 60.0)
    if mins < 60:
        return f"{mins}m"
    hours = round(secs / 3600.0)
    if hours < 24:
        return f"{hours}h"
    days = round(secs / 86400.0)
    if days < 30:
        return f"{days}d"
    months = round(days / 30.0, 1)
    if months < 12:
        label = f"{int(months)}" if months.is_integer() else f"{months}"
        return f"{label}mo"
    years = round(days / 365.0, 1)
    label = f"{int(years)}" if years.is_integer() else f"{years}"
    return f"{label}y"


def _clamp_difficulty(value: float) -> float:
    return max(1.0, min(10.0, value))


def _clamp_stability(value: float) -> float:
    return max(0.01, min(36500.0, value))


def _init_stability(rating: int, w: tuple[float, ...]) -> float:
    return _clamp_stability(w[rating - 1])


def _init_difficulty(rating: int, w: tuple[float, ...]) -> float:
    return _clamp_difficulty(w[4] - math.exp(w[5] * (rating - 1)) + 1.0)


def _retrievability(elapsed_days: float, stability: float) -> float:
    if stability <= 0:
        return 0.0
    t = max(0.0, elapsed_days)
    return (1.0 + FSRS5_FACTOR * t / stability) ** FSRS5_DECAY


def _next_interval_days(
    stability: float,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
    maximum_interval: int = DEFAULT_MAXIMUM_INTERVAL,
) -> int:
    retention = max(0.5, min(0.99, float(desired_retention)))
    raw = (stability / FSRS5_FACTOR) * (retention ** (1.0 / FSRS5_DECAY) - 1.0)
    return max(1, min(int(maximum_interval), int(round(raw))))


def _next_difficulty(difficulty: float, rating: int, w: tuple[float, ...]) -> float:
    d0_easy = _init_difficulty(4, w)
    delta_d = -w[6] * (rating - 3)
    damped = difficulty + delta_d * ((10.0 - difficulty) / 9.0)
    reverted = w[7] * d0_easy + (1.0 - w[7]) * damped
    return _clamp_difficulty(reverted)


def _short_term_stability(stability: float, rating: int, w: tuple[float, ...]) -> float:
    return _clamp_stability(stability * math.exp(w[17] * (rating - 3 + w[18])))


def _next_recall_stability(
    difficulty: float,
    stability: float,
    retrievability: float,
    rating: int,
    w: tuple[float, ...],
) -> float:
    hard_penalty = w[15] if rating == 2 else 1.0
    easy_bonus = w[16] if rating == 4 else 1.0
    gain = (
        math.exp(w[8])
        * (11.0 - difficulty)
        * (stability ** -w[9])
        * (math.exp(w[10] * (1.0 - retrievability)) - 1.0)
        * hard_penalty
        * easy_bonus
        + 1.0
    )
    return _clamp_stability(stability * gain)


def _next_forget_stability(
    difficulty: float,
    stability: float,
    retrievability: float,
    w: tuple[float, ...],
) -> float:
    s_new = (
        w[11]
        * (difficulty ** -w[12])
        * (((stability + 1.0) ** w[13]) - 1.0)
        * math.exp(w[14] * (1.0 - retrievability))
    )
    return _clamp_stability(min(stability, max(0.1, s_new)))


@dataclass(frozen=True)
class FsrsCardState:
    state: ReviewState = "new"
    stability: float = 0.0
    difficulty: float = 0.0
    reps: int = 0
    lapses: int = 0
    last_review_at: str = ""
    due_at: str = ""


@dataclass(frozen=True)
class FsrsScheduleResult:
    rating: int
    rating_name: str
    state: ReviewState
    stability: float
    difficulty: float
    reps: int
    lapses: int
    elapsed_days: float
    interval_days: float
    interval_label: str
    last_review_at: str
    due_at: str


def fsrs5_next(
    card: FsrsCardState,
    rating: int | str,
    *,
    now: datetime | None = None,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
    maximum_interval: int = DEFAULT_MAXIMUM_INTERVAL,
    weights: tuple[float, ...] = FSRS5_DEFAULT_WEIGHTS,
) -> FsrsScheduleResult:
    """Compute the next FSRS-5 scheduling state for ``card`` given ``rating``."""
    g = parse_rating(rating)
    now_dt = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    last_dt = parse_utc_iso(card.last_review_at)
    elapsed_days = (
        max(0.0, (now_dt - last_dt).total_seconds() / 86400.0)
        if last_dt is not None
        else 0.0
    )

    state: ReviewState = card.state
    reps = int(card.reps) + 1
    lapses = int(card.lapses)

    if state == "new" or card.stability <= 0.0:
        stability = _init_stability(g, weights)
        difficulty = _init_difficulty(g, weights)
        if g == 1:
            next_state: ReviewState = "learning"
            delta = timedelta(minutes=5)
        elif g == 2:
            next_state = "learning"
            delta = timedelta(minutes=10)
        elif g == 3:
            next_state = "review"
            days = _next_interval_days(stability, desired_retention, maximum_interval)
            delta = timedelta(days=days)
        else:
            next_state = "review"
            good_days = _next_interval_days(
                _init_stability(3, weights), desired_retention, maximum_interval
            )
            easy_days = max(
                good_days + 1,
                _next_interval_days(stability, desired_retention, maximum_interval),
            )
            delta = timedelta(days=easy_days)
    elif state in ("learning", "relearning") or elapsed_days < 1.0:
        stability = _short_term_stability(card.stability, g, weights)
        difficulty = _next_difficulty(card.difficulty or _init_difficulty(3, weights), g, weights)
        if g == 1:
            next_state = "relearning" if state == "review" else state
            if state == "review":
                lapses += 1
            delta = timedelta(minutes=5)
        elif g == 2:
            next_state = state if state in ("learning", "relearning") else "review"
            if next_state in ("learning", "relearning"):
                delta = timedelta(minutes=10)
            else:
                days = _next_interval_days(stability, desired_retention, maximum_interval)
                delta = timedelta(days=days)
        elif g == 3:
            next_state = "review"
            days = _next_interval_days(stability, desired_retention, maximum_interval)
            delta = timedelta(days=days)
        else:
            next_state = "review"
            good_s = _short_term_stability(card.stability, 3, weights)
            good_days = _next_interval_days(good_s, desired_retention, maximum_interval)
            easy_days = max(
                good_days + 1,
                _next_interval_days(stability, desired_retention, maximum_interval),
            )
            delta = timedelta(days=easy_days)
    else:
        # Standard review transition (elapsed_days >= 1.0)
        retrievability = _retrievability(elapsed_days, card.stability)
        difficulty = _next_difficulty(card.difficulty or _init_difficulty(3, weights), g, weights)
        if g == 1:
            lapses += 1
            next_state = "relearning"
            stability = _next_forget_stability(
                card.difficulty or _init_difficulty(3, weights),
                card.stability,
                retrievability,
                weights,
            )
            delta = timedelta(minutes=5)
        else:
            next_state = "review"
            base_d = card.difficulty or _init_difficulty(3, weights)
            stability = _next_recall_stability(base_d, card.stability, retrievability, g, weights)
            hard_s = _next_recall_stability(base_d, card.stability, retrievability, 2, weights)
            good_s = _next_recall_stability(base_d, card.stability, retrievability, 3, weights)
            hard_days = _next_interval_days(hard_s, desired_retention, maximum_interval)
            good_days = max(
                hard_days,
                _next_interval_days(good_s, desired_retention, maximum_interval),
            )
            if g == 2:
                delta = timedelta(days=hard_days)
            elif g == 3:
                delta = timedelta(days=good_days)
            else:
                easy_days = max(
                    good_days + 1,
                    _next_interval_days(stability, desired_retention, maximum_interval),
                )
                delta = timedelta(days=easy_days)

    due_dt = now_dt + delta
    delta_secs = delta.total_seconds()
    return FsrsScheduleResult(
        rating=g,
        rating_name=RATING_INT_TO_NAME[g],
        state=next_state,
        stability=round(stability, 6),
        difficulty=round(difficulty, 6),
        reps=reps,
        lapses=lapses,
        elapsed_days=round(elapsed_days, 4),
        interval_days=round(delta_secs / 86400.0, 4),
        interval_label=format_interval_label(delta_secs),
        last_review_at=format_utc_iso(now_dt),
        due_at=format_utc_iso(due_dt),
    )


def preview_fsrs5_ratings(
    card: FsrsCardState,
    *,
    now: datetime | None = None,
    desired_retention: float = DEFAULT_DESIRED_RETENTION,
) -> dict[str, dict[str, object]]:
    """Return interval previews for all 4 ratings ('again', 'hard', 'good', 'easy')."""
    out: dict[str, dict[str, object]] = {}
    for g in (1, 2, 3, 4):
        res = fsrs5_next(card, g, now=now, desired_retention=desired_retention)
        out[res.rating_name] = {
            "rating": res.rating,
            "state": res.state,
            "interval_days": res.interval_days,
            "interval_label": res.interval_label,
            "due_at": res.due_at,
        }
    return out
