"""Import COROS daily metrics into ``coros_daily``.

Each tool is called through the injected ``call`` function (see
``coros_source.call_tool``), parsed with ``coros_parse``, merged per day
and upserted. A ``CorosError`` from one tool is recorded in ``errors``
and does not stop the other calls.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timezone

from strava_forme import coros_parse, db
from strava_forme.coros_source import CorosError

__all__ = ["CorosError", "import_metrics"]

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
