"""Planned-session load and weekly planning summary.

Planned sessions are the future; the realised load series is the past. This
module turns planned rows into a day -> load mapping and compares the current
week's planned load with what has actually been done so far. It mirrors the
sRPE unit of :mod:`strava_forme.load` so both series can be added together.

No I/O lives here so the arithmetic can be tested in isolation.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import date, timedelta
from typing import Any

from strava_forme import load

# Planned load when only an RPE is known: a guess of how hard each sport
# usually feels, so a planned session still contributes something.
DEFAULT_RPE: dict[str, float] = {
    "Run": 5,
    "TrailRun": 5,
    "Ride": 5,
    "VirtualRide": 5,
    "Swim": 6,
    "WeightTraining": 6,
    "Workout": 6,
}
FALLBACK_RPE = 4.0
DEFAULT_HORIZON = 28
MAX_HORIZON = 90
HORIZON_PADDING = 14


def session_load(session: Mapping[str, Any]) -> float:
    """Planned load of one session, in sRPE.

    Priority: a stored ``planned_load`` when it is strictly positive, then the
    target RPE (0 is a valid rating) times the duration in minutes, then the
    sport's default RPE times that duration. A session without a duration
    (distance only) counts as zero.
    """
    planned = session.get("planned_load")
    if isinstance(planned, (int, float)) and planned > 0:
        return float(planned)

    minutes = (session.get("duration_s") or 0) / 60.0
    if minutes <= 0:
        return 0.0

    rpe = session.get("target_rpe")
    if rpe is None:
        rpe = DEFAULT_RPE.get(session.get("sport"), FALLBACK_RPE)
    return float(rpe) * minutes


def load_by_day(sessions: Iterable[Mapping[str, Any]]) -> dict[str, float]:
    """Sum every planned session's load into a chronological day -> load map."""
    totals: dict[str, float] = {}
    for session in sessions:
        day = session.get("day")
        if not day:
            continue
        totals[day] = totals.get(day, 0.0) + session_load(session)
    return dict(sorted(totals.items()))


def horizon_days(
    planned_by_day: Mapping[str, float],
    today: date,
    minimum: int = DEFAULT_HORIZON,
    maximum: int = MAX_HORIZON,
) -> int:
    """Projection length: the last planned day plus two weeks of padding.

    Clamped to ``minimum``..``maximum`` so the chart always shows a month and
    never runs away when a session sits far in the future.
    """
    if not planned_by_day:
        return minimum
    last = max(date.fromisoformat(day) for day in planned_by_day)
    return min(maximum, max(minimum, (last - today).days + HORIZON_PADDING))


def _week_bounds(today: date) -> tuple[date, date]:
    start = today - timedelta(days=today.weekday())
    return start, start + timedelta(days=6)


def _week_total(by_day: Mapping[str, float], start: date, end: date) -> float:
    total = 0.0
    day = start
    while day <= end:
        total += float(by_day.get(day.isoformat(), 0.0))
        day += timedelta(days=1)
    return total


def summarize(
    actual_by_day: Mapping[str, float],
    planned_by_day: Mapping[str, float],
    today: date,
) -> dict[str, Any]:
    """Compare the current ISO week's planned load with the realised one.

    ``delta_pct`` is ``None`` when nothing has been done yet, since a ratio to
    zero is meaningless. ``tsb_j7`` is the form left after one week under the
    plan, which is what the dashboard shows next to the weekly bars.
    """
    week_start, week_end = _week_bounds(today)
    planned_total = _week_total(planned_by_day, week_start, week_end)
    actual_total = _week_total(actual_by_day, week_start, week_end)

    delta_pct = (
        None
        if actual_total == 0.0
        else round((planned_total - actual_total) / actual_total * 100.0, 1)
    )
    tsb_j7 = load.project_with_plan(actual_by_day, planned_by_day, 7, today)[-1].tsb

    return {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "week_planned_load": round(planned_total, 1),
        "week_actual_load": round(actual_total, 1),
        "delta_pct": delta_pct,
        "tsb_j7": tsb_j7,
        "horizon_days": horizon_days(planned_by_day, today),
    }
