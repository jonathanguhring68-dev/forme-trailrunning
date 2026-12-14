import math
from datetime import date

from strava_forme import load, planning


def test_session_load_prefers_stored_load_then_rpe_then_default():
    assert planning.session_load({"planned_load": 90, "target_rpe": 5, "duration_s": 3600}) == 90
    assert planning.session_load({"target_rpe": 6, "duration_s": 3600}) == 360
    assert planning.session_load({"sport": "Swim", "duration_s": 1800}) == 180
    assert planning.session_load({"sport": "Inconnu", "duration_s": 600}) == 40
    assert planning.session_load({"distance_m": 8000}) == 0


def test_load_by_day_sums_sessions_and_uses_local_day():
    sessions = [
        {"day": "2026-12-15", "target_rpe": 5, "duration_s": 3600},
        {"day": "2026-12-15", "target_rpe": 3, "duration_s": 1800},
        {"day": "2026-12-17", "planned_load": 42},
    ]
    assert planning.load_by_day(sessions) == {
        "2026-12-15": 390.0,
        "2026-12-17": 42.0,
    }


def test_horizon_is_at_least_28_days_and_capped_at_90():
    today = date(2026, 12, 14)
    assert planning.horizon_days({}, today) == 28
    assert planning.horizon_days({"2027-01-11": 10}, today) == 42
    assert planning.horizon_days({"2027-03-30": 10}, today) == 90


def test_summarize_reports_week_loads_and_tsb():
    today = date(2026, 12, 14)  # lundi
    actual = {"2026-12-08": 100.0, "2026-12-14": 50.0}
    planned = {"2026-12-15": 100.0, "2026-12-17": 100.0}

    summary = planning.summarize(actual, planned, today)

    assert summary["week_start"] == "2026-12-14"
    assert summary["week_end"] == "2026-12-20"
    assert summary["week_planned_load"] == 200.0
    assert summary["week_actual_load"] == 50.0
    assert summary["delta_pct"] == 300.0
    assert summary["horizon_days"] == 28
    assert math.isfinite(summary["tsb_j7"])


def test_summarize_handles_zero_actual_load_without_dividing_by_zero():
    summary = planning.summarize({}, {"2026-12-15": 100.0}, date(2026, 12, 14))
    assert summary["delta_pct"] is None
    assert summary["week_actual_load"] == 0.0


def test_project_with_plan_replaces_future_days_and_keeps_history():
    today = date(2026, 12, 14)
    actual = {"2026-12-10": 100.0, "2026-12-12": 100.0, "2026-12-14": 100.0}

    without_plan = load.project_with_plan(actual, {}, 28, today)
    with_plan = load.project_with_plan(actual, {"2026-12-15": 500.0}, 28, today)

    assert len(without_plan) == 28
    # LoadPoint exposes the sRPE as ``trimp`` and its ISO day as ``date``.
    assert without_plan[0].date == "2026-12-15"
    assert with_plan[1].ctl > without_plan[1].ctl
    assert with_plan[0].trimp == 500.0
    assert without_plan[0].trimp == 0.0
