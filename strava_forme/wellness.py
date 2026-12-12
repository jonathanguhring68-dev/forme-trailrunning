"""Hooper wellness index: compute daily subjective load and detect degradation.

Hooper = sleep + fatigue + soreness + stress (4 items, 1-5, higher = worse).
Mood (1-5, higher = better) is tracked separately and is not part of the sum.
No I/O lives here so the logic can be tested in isolation.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Mapping

HOOPER_KEYS = ("sleep", "fatigue", "soreness", "stress")


def hooper(values: Mapping[str, Any]) -> int | None:
    """Sum the four Hooper items. Return None when any item is missing."""
    total = 0
    for key in HOOPER_KEYS:
        value = values.get(key)
        if value is None:
            return None
        total += int(value)
    return total


def wellness_series(
    rows: Mapping[str, Mapping[str, Any]], start: date, today: date
) -> list[dict[str, Any]]:
    """Build a per-day wellness series with carry-forward of the last known value.

    Returns one entry per day from ``start`` to ``today`` inclusive, each shaped
    as ``{"day": str, "hooper": int | None, "mood": int | None}``. Days without a
    report carry forward the last known hooper/mood; before the first known
    report the values are None.
    """
    series: list[dict[str, Any]] = []
    last_hooper: int | None = None
    last_mood: int | None = None
    current = start
    while current <= today:
        day = current.isoformat()
        row = rows.get(day)
        if row is not None:
            today_hooper = hooper(row)
            if today_hooper is not None:
                last_hooper = today_hooper
            mood = row.get("mood")
            if mood is not None:
                last_mood = int(mood)
            series.append(
                {
                    "day": day,
                    "hooper": today_hooper,
                    "mood": int(mood) if mood is not None else None,
                }
            )
        else:
            series.append({"day": day, "hooper": last_hooper, "mood": last_mood})
        current += timedelta(days=1)
    return series


def degraded(series: list[dict[str, Any]], days: int = 2, threshold: int = 14) -> bool:
    """Return True when at least ``days`` consecutive entries have hooper >= threshold."""
    if days <= 0:
        return True
    consecutive = 0
    for entry in series:
        value = entry.get("hooper")
        if value is not None and value >= threshold:
            consecutive += 1
            if consecutive >= days:
                return True
        else:
            consecutive = 0
    return False
