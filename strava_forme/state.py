"""Build the dashboard state dict from the SQLite DB.

Aggregates are computed in memory from one activity list (no SQL per period).
The returned dict is JSON-serializable and is the single payload consumed by
the API and the UI.
"""

from __future__ import annotations

import sqlite3
from datetime import date, datetime, timedelta
from typing import Any

from strava_forme import alerts, config, coros, db, geo, load, planning, wellness

WEEKLY_AVERAGE_DAYS = 28
PLANNING_PAST_DAYS = 60
PLANNING_FUTURE_DAYS = 90


def _iso_week(day: str) -> str:
    iso = date.fromisoformat(day).isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _point_dict(point: load.LoadPoint) -> dict[str, Any]:
    return {
        "day": point.date,
        "load": point.trimp,
        "ctl": point.ctl,
        "atl": point.atl,
        "tsb": point.tsb,
    }


def _weekly_average(by_day: dict[str, float], today: date) -> float:
    """Average weekly load over the 28 days preceding ``today``.

    28 derniers jours / 4 semaines: the total of the 28 days divided by 4,
    so the value is a weekly total directly comparable to ``week_planned_load``
    (also a 7-day total) in the planning alert.

    Today is excluded so the baseline is a stable past reference: including a
    hard session done this morning would move the goalposts the alert compares
    the plan against.
    """
    total = 0.0
    for offset in range(1, WEEKLY_AVERAGE_DAYS + 1):
        total += float(by_day.get((today - timedelta(days=offset)).isoformat(), 0.0))
    return round(total / 4, 1)


def build_state(
    conn: sqlite3.Connection, days: int = 730, today: date | None = None
) -> dict[str, Any]:
    today_date = today.date() if isinstance(today, datetime) else (today or date.today())
    today_str = today_date.isoformat()
    since_day = (today_date - timedelta(days=days - 1)).isoformat()

    activities = db.get_activities(conn, since_day=since_day)
    feedback = db.get_feedback(conn)

    loads = load.daily_loads(activities, feedback, fallback_factor=config.FALLBACK_FACTOR)
    by_day = load.load_by_day(loads)

    # Per-activity load/source/rpe (same order as activities).
    per_activity: dict[int, dict[str, Any]] = {}
    for activity, item in zip(activities, loads):
        entry = feedback.get(activity["id"])
        per_activity[activity["id"]] = {
            "load": item.load,
            "source": item.source,
            "rated": item.rated,
            "rpe": entry["rpe"] if entry is not None else None,
            "note": entry["note"] if entry is not None else None,
        }

    # KPI: today / current ISO week / current month (local day field).
    today_iso = _iso_week(today_str)
    month_prefix = today_str[:7]
    today_km = 0.0
    today_time_s = 0
    week_km = 0.0
    week_time_s = 0
    week_load = 0.0
    month_km = 0.0
    month_time_s = 0
    for activity, item in zip(activities, loads):
        day = activity["day"]
        distance_km = float(activity["distance_m"]) / 1000.0
        moving_time_s = int(activity["moving_time_s"])
        if day == today_str:
            today_km += distance_km
            today_time_s += moving_time_s
        if _iso_week(day) == today_iso:
            week_km += distance_km
            week_time_s += moving_time_s
            week_load += item.load
        if day[:7] == month_prefix:
            month_km += distance_km
            month_time_s += moving_time_s

    acwr_value = load.acwr(by_day, today_date)
    monotony, strain = load.monotony_strain(by_day, today_date)

    # Pending: last PENDING_WINDOW_DAYS calendar days, long enough, not rated.
    pending_cutoff = (today_date - timedelta(days=config.PENDING_WINDOW_DAYS - 1)).isoformat()
    pending = []
    for activity in activities:
        day = activity["day"]
        if day < pending_cutoff or day > today_str:
            continue
        if int(activity["moving_time_s"]) < config.MIN_RPE_DURATION_S:
            continue
        if activity["id"] in feedback:
            continue
        pending.append(_activity_dict(activity, per_activity[activity["id"]]))
    # newest first
    pending.sort(key=lambda a: (a["day"], a["start_date_local"], a["id"]), reverse=True)
    pending = pending[: config.PENDING_MAX]

    # Activities list: recent, newest first.
    activity_list = [_activity_dict(a, per_activity[a["id"]]) for a in activities]
    activity_list.sort(
        key=lambda a: (a["day"], a["start_date_local"], a["id"]), reverse=True
    )

    # Daily series: continuous over `days` days ending today.
    rolled = load.roll(by_day, days, today_date)
    daily_series = [_point_dict(p) for p in rolled]

    # Weekly series: sum km, time, load per ISO week (local day field).
    weekly: dict[str, dict[str, Any]] = {}
    for activity, item in zip(activities, loads):
        week = _iso_week(activity["day"])
        if week not in weekly:
            # keep sortable key parts from the day for stable ordering
            iso = date.fromisoformat(activity["day"]).isocalendar()
            weekly[week] = {
                "week": week,
                "year": iso.year,
                "week_num": iso.week,
                "km": 0.0,
                "time_s": 0,
                "load": 0.0,
            }
        bucket = weekly[week]
        bucket["km"] += float(activity["distance_m"]) / 1000.0
        bucket["time_s"] += int(activity["moving_time_s"])
        bucket["load"] += item.load
    weekly_series = [
        {"week": w["week"], "km": w["km"], "time_s": w["time_s"], "load": w["load"]}
        for w in sorted(weekly.values(), key=lambda w: (w["year"], w["week_num"]))
    ]

    # Projection: 14 days for the 3 default scenarios.
    projection = {}
    for scenario in ("maintien", "repos", "progression"):
        points = load.project(by_day, 14, scenario, today_date)
        projection[scenario] = [_point_dict(p) for p in points]

    # Wellness series over the same window. COROS sleep completes the Hooper
    # questionnaire in memory only (a manual sleep always wins); the DB is
    # never rewritten by this fusion view.
    wellness_rows = db.get_wellness(conn, since_day)
    coros_rows = db.get_coros_days(conn, since_day)
    merged_wellness: dict[str, dict[str, Any]] = {}
    sleep_sources: dict[str, str | None] = {}
    for day, row in wellness_rows.items():
        merged = dict(row)
        if row.get("sleep") is not None:
            sleep_sources[day] = "hooper"
        else:
            coros_row = coros_rows.get(day)
            estimated = coros.sleep_score_to_hooper(
                coros_row.get("sleep_score") if coros_row is not None else None
            )
            if estimated is not None:
                merged["sleep"] = estimated
                sleep_sources[day] = "coros"
            else:
                sleep_sources[day] = None
        merged_wellness[day] = merged
    wellness_series = wellness.wellness_series(
        merged_wellness, date.fromisoformat(since_day), today_date
    )
    for entry in wellness_series:
        merged_row = merged_wellness.get(entry["day"])
        sleep_value = merged_row.get("sleep") if merged_row is not None else None
        entry["sleep"] = int(sleep_value) if sleep_value is not None else None
        entry["sleep_source"] = sleep_sources.get(entry["day"])

    # Planning: planned load per day around today, weekly summary and forecast.
    planned_rows = db.get_planned_sessions(
        conn,
        (today_date - timedelta(days=PLANNING_PAST_DAYS)).isoformat(),
        (today_date + timedelta(days=PLANNING_FUTURE_DAYS)).isoformat(),
    )
    planned_by_day = planning.load_by_day([dict(row) for row in planned_rows])
    summary = planning.summarize(by_day, planned_by_day, today_date)
    summary["weekly_average"] = _weekly_average(by_day, today_date)
    has_future_load = any(
        day > today_str and planned_load > 0.0
        for day, planned_load in planned_by_day.items()
    )
    forecast = (
        load.project_with_plan(
            by_day, planned_by_day, summary["horizon_days"], today_date
        )
        if has_future_load
        else []
    )

    result: dict[str, Any] = {
        "athlete": {"name": "Athlète"},
        "last_sync": db.get_state(conn, "last_sync"),
        "today": today_str,
        "kpis": {
            "today_km": today_km,
            "today_time_s": today_time_s,
            "week_km": week_km,
            "week_time_s": week_time_s,
            "week_load": week_load,
            "month_km": month_km,
            "month_time_s": month_time_s,
            "acwr": acwr_value,
            "monotony": monotony,
            "strain": strain,
        },
        "pending": pending,
        "activities": activity_list,
        "series": {
            "daily": daily_series,
            "weekly": weekly_series,
        },
        "projection": projection,
        "wellness": wellness_series,
        "planning": summary,
        "forecast": [_point_dict(p) for p in forecast],
    }
    result["coros"] = {
        "today": coros.recovery_summary(conn, today_str),
        "synced_at": db.get_state(conn, "coros_last_sync"),
        "error": db.get_state(conn, "coros_last_error"),
    }
    result["alerts"] = alerts.evaluate(result)
    return result


def _activity_dict(activity: Any, meta: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": int(activity["id"]),
        "day": activity["day"],
        "start_date_local": activity["start_date_local"],
        "name": activity["name"],
        "sport": activity["sport"],
        "distance_km": float(activity["distance_m"]) / 1000.0,
        "moving_time_s": int(activity["moving_time_s"]),
        "elevation_m": float(activity["elevation_m"]),
        "load": meta["load"],
        "rpe": meta["rpe"],
        "note": meta["note"],
        "source": meta["source"],
        "rated": meta["rated"],
    }


_WELLNESS_DETAIL_KEYS = ("sleep", "fatigue", "soreness", "stress", "mood", "note")


def build_activity_detail(
    conn: sqlite3.Connection, activity_id: int
) -> dict[str, Any] | None:
    """Build the per-activity detail payload: activity, wellness and route.

    ``None`` when the activity does not exist so the API can answer 404.
    ``wellness`` is ``None`` when the day has no report; ``route`` is ``None``
    when the stored polyline is missing or degenerate.
    """
    activity = db.get_activity(conn, activity_id)
    if activity is None:
        return None

    feedback = db.get_feedback(conn)
    entry = feedback.get(activity_id)
    item = load.daily_loads(
        [activity], feedback, fallback_factor=config.FALLBACK_FACTOR
    )[0]
    meta = {
        "load": item.load,
        "source": item.source,
        "rated": item.rated,
        "rpe": entry["rpe"] if entry is not None else None,
        "note": entry["note"] if entry is not None else None,
    }

    wellness_row = db.get_wellness_day(conn, activity["day"])
    wellness_detail = (
        {key: wellness_row.get(key) for key in _WELLNESS_DETAIL_KEYS}
        if wellness_row is not None
        else None
    )
    # Rating a ride without filling any wellness field creates an all-null
    # row; expose it as "no report" rather than a dict full of nulls.
    if wellness_detail is not None and all(
        value is None for value in wellness_detail.values()
    ):
        wellness_detail = None

    return {
        "activity": _activity_dict(activity, meta),
        "wellness": wellness_detail,
        "route": geo.route_points(activity["summary_polyline"]),
    }
