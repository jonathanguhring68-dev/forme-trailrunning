"""Import COROS daily metrics and training schedule.

Each tool is called through the injected ``call`` function (see
``coros_source.call_tool``), parsed with ``coros_parse``, merged per day
and upserted. A ``CorosError`` from one tool is recorded in ``errors``
and does not stop the other calls.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone

from strava_forme import coros_parse, db
from strava_forme.coros_source import CorosError

__all__ = ["CorosError", "import_all", "import_metrics", "import_schedule"]

_RAW_LIMIT = 20000

_SLEEP_MAP = {
    "score": "sleep_score",
    "total_s": "sleep_total_s",
    "deep_s": "sleep_deep_s",
    "light_s": "sleep_light_s",
    "rem_s": "sleep_rem_s",
    "awake_s": "sleep_awake_s",
    "awake_count": "sleep_awake_count",
    "naps_s": "sleep_naps_s",
    "window": "sleep_window",
}

_HRV_MAP = {
    "hrv": "hrv",
    "baseline": "hrv_baseline",
    "range_low": "hrv_range_low",
    "range_high": "hrv_range_high",
}

_RESTING_HR_MAP = {"bpm": "resting_hr"}

_STRESS_MAP = {"stress": "stress"}

_TRAINING_LOAD_MAP = {
    "short_load": "training_load_short",
    "long_load": "training_load_long",
    "ratio": "load_ratio",
    "comment": "training_comment",
}

_HEALTH_MAP = {
    "steps": "steps",
    "calories": "calories",
    "exercise_s": "exercise_s",
}

_RECOVERY_MAP = {
    "recovery_pct": "recovery_pct",
    "level": "recovery_level",
    "full_recovery_s": "recovery_full_s",
}

_FITNESS_MAP = {
    "vo2max": "vo2max",
    "threshold_pace": "threshold_pace",
}


def import_metrics(
    conn,
    call,
    today: date,
    days: int = 7,
    now: str | None = None,
) -> dict:
    """Fetch COROS daily metrics and upsert them into ``coros_daily``.

    Returns ``{"days": n, "errors": [...]}`` where ``n`` is the number
    of distinct days upserted by this call (rows holding no data at all
    are dropped), not the total number of rows already in the table.
    """
    fetched_at = now or datetime.now(timezone.utc).isoformat()
    today_str = today.isoformat()

    errors: list[str] = []
    raw: dict[str, str] = {}
    merged: dict[str, dict] = {}

    def fetch(tool: str, arguments: dict) -> str | None:
        try:
            text = call(tool, arguments)
        except CorosError as exc:
            errors.append(f"{tool}: {exc}")
            return None
        if text is None:
            text = ""
        if not isinstance(text, str):
            text = str(text)
        raw[tool] = text[:_RAW_LIMIT]
        return text

    def merge_rows(parsed_rows, mapping: dict) -> None:
        for parsed in parsed_rows or []:
            day = parsed.get("day")
            if not day:
                continue
            target = merged.setdefault(day, {"day": day})
            for source, column in mapping.items():
                if source in parsed:
                    target[column] = parsed[source]

    def merge_snapshot(parsed, mapping: dict) -> None:
        if not parsed:
            return
        target = merged.setdefault(today_str, {"day": today_str})
        for source, column in mapping.items():
            if source in parsed:
                target[column] = parsed[source]

    text = fetch("querySleepOverview", {"days": days})
    if text is not None:
        merge_rows(coros_parse.parse_sleep_overview(text), _SLEEP_MAP)

    text = fetch("querySleepHrv", {"days": min(days, 7)})
    if text is not None:
        merge_rows(coros_parse.parse_hrv(text), _HRV_MAP)

    text = fetch("queryRestingHeartRate", {"days": days})
    if text is not None:
        merge_rows(coros_parse.parse_resting_hr(text), _RESTING_HR_MAP)

    text = fetch("queryStressLevel", {"days": days})
    if text is not None:
        merge_rows(coros_parse.parse_stress(text), _STRESS_MAP)

    text = fetch("queryTrainingLoadAssessment", {"days": days})
    if text is not None:
        merge_rows(coros_parse.parse_training_load(text), _TRAINING_LOAD_MAP)

    text = fetch("queryDailyHealthData", {"days": days})
    if text is not None:
        merge_rows(coros_parse.parse_health(text), _HEALTH_MAP)

    text = fetch("queryRecoveryStatus", {})
    if text is not None:
        merge_snapshot(coros_parse.parse_recovery(text), _RECOVERY_MAP)

    text = fetch("queryFitnessAssessmentOverview", {})
    if text is not None:
        merge_snapshot(coros_parse.parse_fitness(text), _FITNESS_MAP)

    rows = []
    for day in sorted(merged):
        row = merged[day]
        if not any(
            value is not None for key, value in row.items() if key != "day"
        ):
            continue
        if raw:
            row = dict(row)
            row["raw_json"] = json.dumps(raw, ensure_ascii=False)
        rows.append(row)

    db.upsert_coros_daily(conn, rows, fetched_at)
    return {"days": len(rows), "errors": errors}


_SCHEDULE_UPSERT_SQL = """
INSERT INTO planned_sessions (
  source, external_id, day, start_time, sport, name,
  duration_s, distance_m, elevation_m, target_rpe, planned_load, note,
  raw_json, created_at, updated_at, edited, deleted
) VALUES (
  'coros', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0
)
ON CONFLICT(source, external_id) DO UPDATE SET
  day = excluded.day,
  start_time = excluded.start_time,
  sport = excluded.sport,
  name = excluded.name,
  duration_s = excluded.duration_s,
  distance_m = excluded.distance_m,
  elevation_m = excluded.elevation_m,
  target_rpe = excluded.target_rpe,
  planned_load = excluded.planned_load,
  note = excluded.note,
  raw_json = excluded.raw_json,
  updated_at = excluded.updated_at
WHERE planned_sessions.edited = 0 AND planned_sessions.deleted = 0
"""

_SCHEDULE_FIELDS = [
    "day",
    "start_time",
    "sport",
    "name",
    "duration_s",
    "distance_m",
    "elevation_m",
    "target_rpe",
    "planned_load",
    "note",
    "raw_json",
]


def import_schedule(
    conn,
    call,
    today: date,
    past_days: int = 60,
    future_days: int = 30,
) -> dict:
    """Fetch the COROS training schedule and upsert it into planned sessions.

    The window is ``today - past_days`` … ``today + future_days`` (COROS
    dates formatted ``yyyyMMdd``); past sessions are imported too, for
    planned-vs-actual comparison. A local edit (``edited = 1``) or deletion
    (``deleted = 1``) is never overwritten. After the upserts, still-visible
    COROS rows in the window whose ``external_id`` no longer appears in the
    schedule are soft-hidden (``deleted = 1``).

    Returns ``{"seen", "created", "updated", "hidden", "errors"}`` where
    ``seen`` is the number of distinct ``external_id`` values in the
    fetched schedule, ``created``/``updated`` count the new rows inserted
    and the existing unedited rows whose values actually changed, and
    ``hidden`` counts the rows soft-hidden by this call. Rows without an
    ``idInPlan`` cannot be keyed safely and are skipped with an entry in
    ``errors``. If fetching the schedule itself fails, nothing is written
    or hidden and the failure is reported in ``errors``.
    """
    fetched_at = datetime.now(timezone.utc).isoformat()
    errors: list[str] = []

    window_start = today - timedelta(days=past_days)
    window_end = today + timedelta(days=future_days)

    try:
        text = call(
            "queryTrainingSchedule",
            {
                "startDate": window_start.strftime("%Y%m%d"),
                "endDate": window_end.strftime("%Y%m%d"),
            },
        )
    except CorosError as exc:
        errors.append(f"queryTrainingSchedule: {exc}")
        return {"seen": 0, "created": 0, "updated": 0, "hidden": 0, "errors": errors}
    if text is None:
        text = ""
    elif not isinstance(text, str):
        text = str(text)

    parsed_rows = coros_parse.parse_schedule(text)

    # Sports per plan, on today -> today+27 (window <= 28 days). A failure
    # here is non-fatal: the affected sessions fall back to a default sport.
    plan_ids: list[str] = []
    for parsed in parsed_rows:
        plan_id = parsed.get("plan_id")
        if plan_id and plan_id not in plan_ids:
            plan_ids.append(plan_id)

    sports_by_plan: dict[str, dict[str, str]] = {}
    plan_window_end = today + timedelta(days=27)
    for plan_id in plan_ids:
        try:
            plan_text = call(
                "queryTrainingPlanDetails",
                {
                    "planId": plan_id,
                    "startDay": today.strftime("%Y%m%d"),
                    "endDay": plan_window_end.strftime("%Y%m%d"),
                },
            )
        except CorosError as exc:
            errors.append(f"queryTrainingPlanDetails: {exc}")
            continue
        if plan_text is None:
            plan_text = ""
        elif not isinstance(plan_text, str):
            plan_text = str(plan_text)
        sports_by_plan[plan_id] = coros_parse.parse_plan_sports(plan_text)

    seen: set[str] = set()
    created = 0
    updated = 0

    for parsed in parsed_rows:
        day = parsed.get("day")
        if not day:
            continue
        plan_id = parsed.get("plan_id")
        if parsed.get("id_in_plan") is None:
            errors.append(
                f"queryTrainingSchedule: skipping row on {day} without idInPlan"
            )
            continue
        external_id = f"{plan_id}:{parsed.get('id_in_plan')}"
        seen.add(external_id)

        sport = sports_by_plan.get(plan_id, {}).get(day) if plan_id else None
        if sport is None:
            sport = "Run" if plan_id else "Autre"

        values = {
            "day": day,
            "start_time": None,
            "sport": sport,
            "name": parsed.get("name"),
            "duration_s": parsed.get("duration_s"),
            "distance_m": parsed.get("distance_m"),
            "elevation_m": None,
            "target_rpe": None,
            "planned_load": parsed.get("planned_load"),
            "note": None,
            "raw_json": json.dumps(parsed, ensure_ascii=False, sort_keys=True),
        }

        existing = conn.execute(
            "SELECT * FROM planned_sessions WHERE source = 'coros' AND external_id = ?",
            (external_id,),
        ).fetchone()

        if existing is not None:
            if existing["edited"] or existing["deleted"]:
                continue
            if all(existing[field] == values[field] for field in _SCHEDULE_FIELDS):
                continue
            updated += 1
        else:
            created += 1

        conn.execute(
            _SCHEDULE_UPSERT_SQL,
            (
                external_id,
                values["day"],
                values["start_time"],
                values["sport"],
                values["name"],
                values["duration_s"],
                values["distance_m"],
                values["elevation_m"],
                values["target_rpe"],
                values["planned_load"],
                values["note"],
                values["raw_json"],
                fetched_at,
                fetched_at,
            ),
        )

    # Soft-hide COROS rows in the window that disappeared from COROS.
    candidates = conn.execute(
        """
        SELECT id, external_id FROM planned_sessions
        WHERE source = 'coros' AND edited = 0 AND deleted = 0
          AND day BETWEEN ? AND ?
        """,
        (window_start.isoformat(), window_end.isoformat()),
    ).fetchall()
    hidden = 0
    for candidate in candidates:
        if candidate["external_id"] in seen:
            continue
        cur = conn.execute(
            """
            UPDATE planned_sessions SET deleted = 1, updated_at = ?
            WHERE id = ? AND edited = 0 AND deleted = 0
            """,
            (fetched_at, candidate["id"]),
        )
        hidden += cur.rowcount

    conn.commit()
    return {
        "seen": len(seen),
        "created": created,
        "updated": updated,
        "hidden": hidden,
        "errors": errors,
    }


def import_all(
    conn, call, today: date, days: int = 7, now: str | None = None
) -> dict:
    """Run the metrics and schedule imports and update the sync cursors.

    A successful tool call anywhere (metrics or schedule) counts as a
    successful sync: ``coros_last_sync`` is written and any previous
    ``coros_last_error`` is cleared. If every tool call fails,
    ``coros_last_error`` records the combined errors and ``coros_last_sync``
    is left untouched. Returns ``{"ok", "metrics", "schedule", "errors",
    "synced_at", "error"}`` for the API endpoint; ``error`` is ``None``
    whenever at least one call succeeded (per-tool errors stay in the
    ``metrics``/``schedule`` dicts).
    """
    synced_at = now or datetime.now(timezone.utc).isoformat()
    successes = 0

    def tracking_call(tool, arguments=None):
        nonlocal successes
        result = call(tool, arguments)
        successes += 1
        return result

    metrics = import_metrics(conn, tracking_call, today, days=days, now=synced_at)
    schedule = import_schedule(conn, tracking_call, today)
    errors = list(metrics.get("errors", [])) + list(schedule.get("errors", []))

    if successes > 0:
        db.set_state(conn, "coros_last_sync", synced_at)
        conn.execute("DELETE FROM sync_state WHERE key = ?", ("coros_last_error",))
        conn.commit()
        return {
            "ok": True,
            "metrics": metrics,
            "schedule": schedule,
            "errors": errors,
            "synced_at": synced_at,
            "error": None,
        }

    error = "; ".join(errors) if errors else "COROS sync failed: no tool call succeeded"
    db.set_state(conn, "coros_last_error", error)
    return {
        "ok": False,
        "metrics": metrics,
        "schedule": schedule,
        "errors": errors,
        "synced_at": None,
        "error": error,
    }
