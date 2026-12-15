"""Derived COROS helpers shared by the dashboard state.

Pure mapping from a COROS sleep score to the 1-5 Hooper sleep item, plus a
per-day recovery summary built from the ``coros_daily`` row. No network I/O
lives here; persistence stays in ``db``.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from strava_forme import db

# Metric columns of coros_daily exposed in the state payload: every column
# except the raw tool envelope (raw_json), which must never leak into
# /api/state responses.
_SUMMARY_COLUMNS = (
    "day",
    "sleep_total_s",
    "sleep_score",
    "sleep_deep_s",
    "sleep_light_s",
    "sleep_rem_s",
    "sleep_awake_s",
    "sleep_awake_count",
    "sleep_naps_s",
    "sleep_window",
    "hrv",
    "hrv_baseline",
    "hrv_range_low",
    "hrv_range_high",
    "resting_hr",
    "stress",
    "recovery_pct",
    "recovery_level",
    "recovery_full_s",
    "training_load_short",
    "training_load_long",
    "load_ratio",
    "training_comment",
    "vo2max",
    "threshold_pace",
    "steps",
    "calories",
    "exercise_s",
    "fetched_at",
)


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

    Only whitelisted metric columns are returned; the stored ``raw_json``
    envelope is excluded. ``sleep_estimated`` is the Hooper sleep note derived
    from the COROS sleep score (``None`` when the score is missing). Returns
    ``None`` when no COROS row exists for ``day``.
    """
    row = db.get_coros_day(conn, day)
    if row is None:
        return None
    summary = {
        column: row[column] for column in _SUMMARY_COLUMNS if column in row
    }
    summary["sleep_estimated"] = sleep_score_to_hooper(row.get("sleep_score"))
    return summary
