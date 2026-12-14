import json
from datetime import date

from strava_forme import alerts, db, state


def _daily(loads, tsb=-10.0):
    """Continuous daily series ending on the last load; tsb set on the last point."""
    points = []
    for index, load in enumerate(loads):
        points.append(
            {
                "day": f"2026-01-{index + 1:02d}",
                "load": float(load),
                "ctl": 0.0,
                "atl": 0.0,
                "tsb": -10.0,
            }
        )
    if points:
        points[-1]["tsb"] = float(tsb)
    return points


def _wellness(hoopers):
    return [
        {"day": f"2026-01-{index + 1:02d}", "hooper": hooper, "mood": 3}
        for index, hooper in enumerate(hoopers)
    ]


def _state(**overrides):
    """A calm state that triggers no rule unless overridden."""
    base = {
        "today": "2026-01-14",
        "kpis": {"acwr": 1.0, "monotony": 1.0, "strain": 10.0},
        "series": {"daily": _daily([50.0] * 14)},
        "wellness": _wellness([8] * 14),
    }
    base.update(overrides)
    return base


def _ids(result):
    return [alert["id"] for alert in result]


def test_tsb_below_minus_30_is_danger():
    result = alerts.evaluate(_state(series={"daily": _daily([50.0] * 14, tsb=-31.0)}))

    assert _ids(result) == ["tsb"]
    assert result[0]["level"] == "danger"


def test_tsb_exactly_minus_30_does_not_alert():
    result = alerts.evaluate(_state(series={"daily": _daily([50.0] * 14, tsb=-30.0)}))

    assert result == []


def test_monotony_above_2_is_warn():
    result = alerts.evaluate(_state(kpis={"acwr": 1.0, "monotony": 2.5, "strain": 10.0}))

    assert _ids(result) == ["monotony"]
    assert result[0]["level"] == "warn"


def test_acwr_above_1_5_is_warn_and_speaks_of_vigilance_not_injury():
    for ratio in (1.51, 0.79):
        result = alerts.evaluate(
            _state(kpis={"acwr": ratio, "monotony": 1.0, "strain": 10.0})
        )

        assert _ids(result) == ["acwr"]
        assert result[0]["level"] == "warn"
        body = result[0]["body"].lower()
        assert "vigilance" in body
        assert "blessure" not in body


def test_acwr_inside_range_does_not_alert():
    for ratio in (1.5, 0.8, 1.0):
        result = alerts.evaluate(
            _state(kpis={"acwr": ratio, "monotony": 1.0, "strain": 10.0})
        )
        assert result == []


def test_hooper_degraded_two_days_in_a_row_alerts():
    result = alerts.evaluate(_state(wellness=_wellness([8] * 12 + [14, 15])))

    assert _ids(result) == ["wellness"]


def test_single_high_hooper_day_does_not_alert():
    result = alerts.evaluate(_state(wellness=_wellness([8] * 13 + [15])))

    assert result == []


def test_restart_over_30_percent_after_7_day_gap_alerts():
    # 7 days at 100, a 7-day zero gap, then a restart day at 140 (> 100 * 1.30).
    daily = _daily([100.0] * 7 + [0.0] * 7 + [140.0])

    result = alerts.evaluate(_state(series={"daily": daily}, wellness=_wellness([8] * 15)))

    assert _ids(result) == ["restart"]
    assert result[0]["level"] == "warn"


def test_restart_at_exactly_30_percent_does_not_alert():
    daily = _daily([100.0] * 7 + [0.0] * 7 + [130.0])

    result = alerts.evaluate(_state(series={"daily": daily}, wellness=_wellness([8] * 15)))

    assert result == []


def test_normal_state_produces_no_alert():
    assert alerts.evaluate(_state()) == []


def test_missing_metrics_never_raise_and_never_alert():
    st = _state(
        kpis={"acwr": None, "monotony": None, "strain": None},
        wellness=_wellness([None] * 14),
    )

    assert alerts.evaluate(st) == []


def test_evaluate_tolerates_empty_series():
    result = alerts.evaluate(
        _state(series={"daily": []}, wellness=[], kpis={"acwr": None, "monotony": None})
    )

    assert result == []


def test_build_state_includes_alerts(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)

    st = state.build_state(conn, days=30, today=date(2026, 12, 10))

    assert "alerts" in st
    assert st["alerts"] == alerts.evaluate(st)
    json.dumps(st)  # stays JSON-serializable
    conn.close()


def test_old_restart_gap_is_ignored():
    # Old qualifying gap (>30%) followed by a long calm period: must not stick.
    daily = _daily([100.0] * 7 + [0.0] * 7 + [140.0] + [50.0] * 200)

    result = alerts.evaluate(_state(series={"daily": daily}, wellness=_wellness([8] * 215)))

    assert "restart" not in _ids(result)


def test_recent_restart_gap_triggers():
    # Gap ends within the last 7 days of the series and resumption is > 130%.
    daily = _daily([50.0] * 200 + [100.0] * 7 + [0.0] * 7 + [140.0] + [50.0] * 3)

    result = alerts.evaluate(_state(series={"daily": daily}, wellness=_wellness([8] * 218)))

    assert _ids(result) == ["restart"]


def test_old_wellness_pair_is_ignored():
    result = alerts.evaluate(_state(wellness=_wellness([8] * 300 + [14, 15] + [8] * 300)))

    assert "wellness" not in _ids(result)


def test_recent_wellness_pair_triggers():
    result = alerts.evaluate(_state(wellness=_wellness([8] * 300 + [14, 15])))

    assert _ids(result) == ["wellness"]


def test_wellness_recovers_after_old_pair():
    # Old bad pair, then recovered today -> no alert.
    result = alerts.evaluate(_state(wellness=_wellness([14, 15] + [8] * 20)))

    assert "wellness" not in _ids(result)


def test_planning_overload_alert_fires_above_thirty_percent():
    st = {"planning": {"week_planned_load": 400.0, "weekly_average": 200.0}}
    ids = [alert["id"] for alert in alerts.evaluate(st)]
    assert "planning_overload" in ids


def test_planning_alert_is_silent_without_plan_or_baseline():
    assert alerts.evaluate({"planning": {"week_planned_load": 0.0, "weekly_average": 200.0}}) == []
    assert alerts.evaluate({"planning": {"week_planned_load": 400.0, "weekly_average": 0.0}}) == []
