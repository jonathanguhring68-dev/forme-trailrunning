"""Training load engine: sRPE, CTL/ATL/TSB, ACWR, monotony/strain and projections.

The unit of reference is the sRPE (RPE x minutes). When an activity has no RPE,
Strava's relative effort replaces it through a fixed conversion factor. All
sports count: the point is to reflect real fatigue, not only running.

No I/O lives here so the maths can be tested in isolation.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from strava_mcp.training_math import LoadPoint, roll_load_series

from strava_forme import config

SCENARIOS = frozenset({"maintien", "repos", "progression"})
PROGRESSION_PER_WEEK = 1.10


@dataclass(frozen=True)
class DailyLoad:
    """One activity's contribution to a day's load."""

    day: str
    load: float
    source: str
    rated: bool


def srpe(rpe: int, moving_time_s: int) -> float:
    """Session load: RPE multiplied by duration in minutes."""
    return rpe * moving_time_s / 60.0


def daily_loads(
    activities: Iterable[Any],
    feedback: Mapping[int, Mapping[str, Any]],
    fallback_factor: float = config.FALLBACK_FACTOR,
) -> list[DailyLoad]:
    """Turn activities and their RPE ratings into a per-activity load list.

    Priority: sRPE when the activity has an RPE (0 is a valid rating and stays
    distinct from "not rated"), then Strava relative effort times
    ``fallback_factor``, then no load at all.
    """
    loads: list[DailyLoad] = []
    for activity in activities:
        activity_id = activity["id"]
        entry = feedback.get(activity_id)
        rpe = entry.get("rpe") if entry is not None else None

        if rpe is not None:
            loads.append(
                DailyLoad(
                    day=activity["day"],
                    load=srpe(rpe, activity["moving_time_s"]),
                    source="srpe",
                    rated=True,
                )
            )
            continue

        suffer_score = activity["suffer_score"]
        if suffer_score is not None:
            loads.append(
                DailyLoad(
                    day=activity["day"],
                    load=float(suffer_score) * fallback_factor,
                    source="relative_effort",
                    rated=False,
                )
            )
            continue

        loads.append(
            DailyLoad(day=activity["day"], load=0.0, source="none", rated=False)
        )
    return loads


def load_by_day(loads: Iterable[DailyLoad]) -> dict[str, float]:
    """Sum every activity's load into a chronological day -> load mapping."""
    totals: dict[str, float] = {}
    for item in loads:
        totals[item.day] = totals.get(item.day, 0.0) + item.load
    return dict(sorted(totals.items()))


def roll(by_day: Mapping[str, float], days: int, today: date) -> list[LoadPoint]:
    """Roll the day -> load mapping forward into CTL/ATL/TSB."""
    return roll_load_series(by_day, days, today=today)


def _window_mean(
    by_day: Mapping[str, float], today: date, days: int
) -> float:
    start = today - timedelta(days=days - 1)
    total = 0.0
    for offset in range(days):
        day = (start + timedelta(days=offset)).isoformat()
        total += float(by_day.get(day, 0.0))
    return total / days


def acwr(by_day: Mapping[str, float], today: date) -> float | None:
    """Acute:chronic workload ratio (7-day mean over 28-day mean).

    ``None`` when the chronic mean is zero, i.e. there is no history to
    compare against. A single week of history is not enough for a meaningful
    ratio even though it produces a number; callers decide how to present it.
    """
    chronic = _window_mean(by_day, today, 28)
    if chronic == 0.0:
        return None
    return _window_mean(by_day, today, 7) / chronic


def monotony_strain(
    by_day: Mapping[str, float], today: date
) -> tuple[float | None, float | None]:
    """Foster monotony and strain over the seven days ending on ``today``.

    Monotony is the mean divided by the population standard deviation of the
    seven daily loads; strain is the weekly total multiplied by monotony.
    Both are ``None`` when the week is perfectly flat (zero deviation), since
    monotony is then undefined.
    """
    values = [
        float(by_day.get((today - timedelta(days=offset)).isoformat(), 0.0))
        for offset in range(6, -1, -1)
    ]
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    deviation = math.sqrt(variance)
    if math.isclose(deviation, 0.0, abs_tol=1e-9):
        return (None, None)

    monotony = mean / deviation
    return (monotony, sum(values) * monotony)


def _projected_load(scenario: str, base: float, offset: int) -> float:
    """Load for the ``offset``-th projected day (1 = tomorrow)."""
    if scenario == "repos":
        return 0.0
    if scenario == "maintien":
        return base
    # progression: +10% per week, applied from the second projected week.
    return base * PROGRESSION_PER_WEEK ** ((offset - 1) // 7)


def _history_start(by_day: Mapping[str, float], today: date) -> date:
    """First day to roll from: the earliest load, never after ``today``."""
    start = min((date.fromisoformat(day) for day in by_day), default=today)
    return min(start, today)


def project(
    by_day: Mapping[str, float],
    days: int,
    scenario: str,
    today: date,
) -> list[LoadPoint]:
    """Project ``days`` future days under a load scenario.

    ``maintien`` repeats the mean load of the last seven days, ``repos`` sets
    every future day to zero and ``progression`` raises that mean by 10% per
    week. The returned points start the day after ``today``; the full history
    in ``by_day`` is used so CTL/ATL/TSB start from the current fitness.
    """
    if scenario not in SCENARIOS:
        raise ValueError(f"Unknown scenario: {scenario!r}")
    if days <= 0:
        return []

    base = _window_mean(by_day, today, 7)
    extended = {day: float(value) for day, value in by_day.items()}
    for offset in range(1, days + 1):
        day = (today + timedelta(days=offset)).isoformat()
        extended[day] = _projected_load(scenario, base, offset)

    last_day = today + timedelta(days=days)
    history_start = _history_start(by_day, today)
    window = (last_day - history_start).days + 1
    points = roll_load_series(extended, window, today=last_day)
    return points[-days:]


def project_with_plan(
    by_day: Mapping[str, float],
    planned_by_day: Mapping[str, float],
    days: int,
    today: date,
) -> list[LoadPoint]:
    """Project ``days`` future days using the planned sessions' load.

    Each future day takes its load from ``planned_by_day`` and defaults to
    zero, so a rest day in the plan is projected as a real rest day instead of
    being filled with a scenario. Realised history in ``by_day`` is kept
    untouched: the plan never rewrites what has already been done. The
    returned points start the day after ``today``.
    """
    if days <= 0:
        return []

    extended = {day: float(value) for day, value in by_day.items()}
    for offset in range(1, days + 1):
        day = (today + timedelta(days=offset)).isoformat()
        extended[day] = float(planned_by_day.get(day, 0.0))

    last_day = today + timedelta(days=days)
    history_start = _history_start(by_day, today)
    window = (last_day - history_start).days + 1
    points = roll_load_series(extended, window, today=last_day)
    return points[-days:]
