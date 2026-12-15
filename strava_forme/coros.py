"""Derived COROS helpers shared by the dashboard state.

Pure mapping from a COROS sleep score to the 1-5 Hooper sleep item, plus a
per-day recovery summary built from the ``coros_daily`` row. No network I/O
lives here; persistence stays in ``db``.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from strava_forme import db


def sleep_score_to_hooper(score: float | None) -> int | None:
    """Map a COROS sleep score (0-100) to a Hooper sleep note (1-5).

    ``<50->1``, ``<65->2``, ``<75->3``, ``<85->4``, ``>=85->5``;
    ``None`` when the score is missing.
    """
    if score is None:
        return None
    if score < 50:
        return 1
    if score < 65:
        return 2
    if score < 75:
        return 3
    if score < 85:
        return 4
    return 5


def recovery_summary(conn: sqlite3.Connection, day: str) -> dict[str, Any] | None:
    """Return the COROS daily metrics for ``day`` plus ``sleep_estimated``.

    ``sleep_estimated`` is the Hooper sleep note derived from the COROS sleep
    score (``None`` when the score is missing). Returns ``None`` when no
    COROS row exists for ``day``.
    """
    row = db.get_coros_day(conn, day)
    if row is None:
        return None
    summary = dict(row)
    summary["sleep_estimated"] = sleep_score_to_hooper(row.get("sleep_score"))
    return summary
