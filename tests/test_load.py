from datetime import date, timedelta

import pytest

from strava_forme import load

TODAY = date(2026, 12, 10)


def _activity(
    activity_id: int,
    day: str = "2026-12-10",
    moving_time_s: int = 3600,
    suffer_score: int | None = None,
    sport: str = "Run",
) -> dict:
    return {
        "id": activity_id,
        "day": day,
        "moving_time_s": moving_time_s,
        "suffer_score": suffer_score,
        "sport": sport,
    }


def _last_days(values: list[float], end: date = TODAY) -> dict[str, float]:
    """Map ``values`` to the last ``len(values)`` days ending on ``end``."""
    start = end - timedelta(days=len(values) - 1)
    return {
        (start + timedelta(days=offset)).isoformat(): float(value)
        for offset, value in enumerate(values)
    }


def test_srpe_is_rpe_times_minutes():
    assert load.srpe(5, 3600) == 300.0


def test_srpe_zero_rpe_is_zero():
    assert load.srpe(0, 3600) == 0.0


def test_daily_loads_uses_srpe_and_keeps_rpe_zero_rated():
    loads = load.daily_loads([_activity(1)], {1: {"rpe": 0}})

    assert loads == [
        load.DailyLoad(day="2026-12-10", load=0.0, source="srpe", rated=True)
    ]


def test_daily_loads_marks_srpe_as_rated():
    loads = load.daily_loads([_activity(1, moving_time_s=1800)], {1: {"rpe": 4}})

    assert loads[0].load == 120.0
    assert loads[0].source == "srpe"
    assert loads[0].rated is True


def test_daily_loads_falls_back_to_relative_effort():
    loads = load.daily_loads(
        [_activity(1, moving_time_s=45 * 60, suffer_score=50)], {}
    )

    assert loads[0].load == 300.0
    assert loads[0].source == "relative_effort"
    assert loads[0].rated is False


def test_daily_loads_without_feedback_or_suffer_score_has_no_load():
    loads = load.daily_loads([_activity(1)], {})

    assert loads[0].load == 0.0
    assert loads[0].source == "none"
    assert loads[0].rated is False


def test_daily_loads_ignores_feedback_for_other_activities():
    loads = load.daily_loads(
        [_activity(1, moving_time_s=1800, suffer_score=10)],
        {2: {"rpe": 9}},
    )

    assert loads[0].load == 60.0
    assert loads[0].source == "relative_effort"


def test_daily_loads_counts_every_sport():
    loads = load.daily_loads(
        [
            _activity(1, moving_time_s=3600, sport="Ride"),
            _activity(2, moving_time_s=3600, sport="WeightTraining"),
        ],
        {1: {"rpe": 5}, 2: {"rpe": 5}},
    )

    assert [item.load for item in loads] == [300.0, 300.0]
    assert load.load_by_day(loads) == {"2026-12-10": 600.0}


def test_load_by_day_sums_same_day_activities():
    loads = load.daily_loads(
        [
            _activity(1, moving_time_s=3600),
            _activity(2, moving_time_s=1800),
        ],
        {1: {"rpe": 5}, 2: {"rpe": 4}},
    )

    assert load.load_by_day(loads) == {"2026-12-10": 420.0}


def test_load_by_day_returns_days_sorted():
    loads = [
        load.DailyLoad(day="2026-12-10", load=10.0, source="srpe", rated=True),
        load.DailyLoad(day="2026-12-08", load=20.0, source="srpe", rated=True),
        load.DailyLoad(day="2026-12-10", load=5.0, source="none", rated=False),
    ]

    assert load.load_by_day(loads) == {
        "2026-12-08": 20.0,
        "2026-12-10": 15.0,
    }


def test_roll_smooths_a_constant_load():
    by_day = _last_days([100.0] * 60)

    points = load.roll(by_day, 60, TODAY)

    assert len(points) == 60
    assert points[-1].date == TODAY.isoformat()
    assert points[-1].trimp == 100.0
    # 60 days of constant load is not enough to fully fill a 42-day EWMA.
    assert points[-1].ctl == pytest.approx(94.4, abs=1.0)
    assert points[-1].ctl < 100.0


def test_acwr_is_none_without_history():
    assert load.acwr({}, TODAY) is None
    assert load.acwr(_last_days([0.0] * 28), TODAY) is None


def test_acwr_compares_acute_and_chronic_averages():
    by_day = _last_days([100.0] * 21 + [200.0] * 7)

    # Acute 200, chronic (21*100 + 7*200) / 28 = 125.
    assert load.acwr(by_day, TODAY) == pytest.approx(1.6)


def test_acwr_is_one_for_a_constant_week_and_month():
    assert load.acwr(_last_days([100.0] * 28), TODAY) == pytest.approx(1.0)


def test_monotony_strain_is_none_when_standard_deviation_is_zero():
    assert load.monotony_strain({}, TODAY) == (None, None)
    assert load.monotony_strain(_last_days([100.0] * 7), TODAY) == (None, None)
    assert load.monotony_strain(_last_days([0.0] * 7), TODAY) == (None, None)


def test_monotony_strain_uses_population_standard_deviation():
    monotony, strain = load.monotony_strain(_last_days([100.0] * 6 + [0.0]), TODAY)

    # mean 600/7, population std sqrt(8571.4286/7) = 34.9927
    assert monotony == pytest.approx(2.44949, abs=1e-4)
    assert strain == pytest.approx(600.0 * 2.44949, rel=1e-4)


def test_project_starts_the_day_after_today():
    points = load.project(_last_days([100.0] * 60), 14, "maintien", TODAY)

    assert len(points) == 14
    assert points[0].date == (TODAY + timedelta(days=1)).isoformat()
    assert points[-1].date == (TODAY + timedelta(days=14)).isoformat()


def test_project_rest_lowers_ctl_and_raises_tsb():
    by_day = _last_days([100.0] * 60)

    maintien = load.project(by_day, 14, "maintien", TODAY)
    repos = load.project(by_day, 14, "repos", TODAY)

    assert repos[-1].ctl < repos[0].ctl
    assert repos[-1].tsb > maintien[-1].tsb
    assert all(point.trimp == 0.0 for point in repos)


def test_project_maintains_ctl():
    by_day = _last_days([100.0] * 60)

    maintien = load.project(by_day, 14, "maintien", TODAY)

    assert all(point.trimp == pytest.approx(100.0) for point in maintien)
    # CTL is still converging towards 100 (42-day time constant), so it drifts
    # slightly up instead of being perfectly flat.
    assert maintien[-1].ctl == pytest.approx(maintien[0].ctl, abs=3.0)


def test_project_progression_increases_load_after_the_first_week():
    by_day = _last_days([100.0] * 60)

    maintien = load.project(by_day, 14, "maintien", TODAY)
    progression = load.project(by_day, 14, "progression", TODAY)

    assert progression[0].trimp == pytest.approx(100.0)
    assert progression[6].trimp == pytest.approx(100.0)
    assert progression[7].trimp == pytest.approx(110.0)
    assert progression[-1].ctl > maintien[-1].ctl


def test_project_rejects_an_unknown_scenario():
    with pytest.raises(ValueError):
        load.project({}, 7, "sprint", TODAY)


def test_project_zero_days_is_empty():
    assert load.project({}, 0, "maintien", TODAY) == []
