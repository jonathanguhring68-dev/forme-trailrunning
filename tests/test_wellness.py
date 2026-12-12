from datetime import date

from strava_forme import wellness


def test_hooper_sums_four_items():
    assert wellness.hooper({"sleep": 2, "fatigue": 4, "soreness": 3, "stress": 2}) == 11


def test_hooper_is_none_when_missing():
    assert wellness.hooper({}) is None


def test_hooper_is_none_when_any_item_missing():
    # mood present but one hooper item missing => None
    assert wellness.hooper({"sleep": 2, "fatigue": 4, "soreness": 3}) is None
    assert wellness.hooper({"sleep": 2, "fatigue": 4, "soreness": 3, "stress": None}) is None


def test_hooper_ignores_mood():
    values = {"sleep": 1, "fatigue": 1, "soreness": 1, "stress": 1, "mood": 5}
    assert wellness.hooper(values) == 4


def test_wellness_series_carries_forward_last_known_value():
    rows = {
        "2026-12-08": {
            "sleep": 2,
            "fatigue": 4,
            "soreness": 3,
            "stress": 2,
            "mood": 4,
        }
    }
    series = wellness.wellness_series(rows, date(2026, 12, 8), date(2026, 12, 10))

    assert series == [
        {"day": "2026-12-08", "hooper": 11, "mood": 4},
        {"day": "2026-12-09", "hooper": 11, "mood": 4},
        {"day": "2026-12-10", "hooper": 11, "mood": 4},
    ]


def test_wellness_series_carries_forward_over_gaps_and_updates():
    rows = {
        "2026-12-08": {"sleep": 1, "fatigue": 1, "soreness": 1, "stress": 1, "mood": 5},
        "2026-12-10": {"sleep": 5, "fatigue": 5, "soreness": 4, "stress": 4, "mood": 1},
    }
    series = wellness.wellness_series(rows, date(2026, 12, 8), date(2026, 12, 11))

    assert series == [
        {"day": "2026-12-08", "hooper": 4, "mood": 5},
        {"day": "2026-12-09", "hooper": 4, "mood": 5},   # carry-forward
        {"day": "2026-12-10", "hooper": 18, "mood": 1},  # new report
        {"day": "2026-12-11", "hooper": 18, "mood": 1},  # carry-forward
    ]


def test_wellness_series_none_before_first_report():
    rows = {
        "2026-12-10": {"sleep": 2, "fatigue": 2, "soreness": 2, "stress": 2, "mood": 3},
    }
    series = wellness.wellness_series(rows, date(2026, 12, 8), date(2026, 12, 10))

    assert series[0] == {"day": "2026-12-08", "hooper": None, "mood": None}
    assert series[1] == {"day": "2026-12-09", "hooper": None, "mood": None}
    assert series[2] == {"day": "2026-12-10", "hooper": 8, "mood": 3}


def test_wellness_series_missing_hooper_item_yields_none_but_keeps_mood():
    rows = {
        "2026-12-08": {"sleep": 2, "fatigue": 2, "soreness": 2, "mood": 4},  # stress missing
    }
    series = wellness.wellness_series(rows, date(2026, 12, 8), date(2026, 12, 9))

    assert series[0] == {"day": "2026-12-08", "hooper": None, "mood": 4}
    # carry-forward propagates the last known (hooper None, mood 4)
    assert series[1] == {"day": "2026-12-09", "hooper": None, "mood": 4}


def test_degraded_true_for_two_consecutive_days_at_or_above_threshold():
    series = [
        {"day": "2026-12-08", "hooper": 13, "mood": 3},
        {"day": "2026-12-09", "hooper": 14, "mood": 2},
        {"day": "2026-12-10", "hooper": 15, "mood": 2},
    ]
    assert wellness.degraded(series, days=2, threshold=14) is True


def test_degraded_false_when_high_days_not_consecutive():
    series = [
        {"day": "2026-12-08", "hooper": 15, "mood": 2},
        {"day": "2026-12-09", "hooper": 10, "mood": 4},
        {"day": "2026-12-10", "hooper": 16, "mood": 2},
    ]
    assert wellness.degraded(series, days=2, threshold=14) is False


def test_degraded_false_when_none_breaks_streak():
    series = [
        {"day": "2026-12-08", "hooper": 15, "mood": 2},
        {"day": "2026-12-09", "hooper": None, "mood": None},
        {"day": "2026-12-10", "hooper": 15, "mood": 2},
    ]
    assert wellness.degraded(series, days=2, threshold=14) is False


def test_degraded_respects_days_and_threshold_params():
    series = [
        {"day": "2026-12-08", "hooper": 12, "mood": 3},
        {"day": "2026-12-09", "hooper": 12, "mood": 3},
        {"day": "2026-12-10", "hooper": 12, "mood": 3},
    ]
    assert wellness.degraded(series, days=3, threshold=12) is True
    assert wellness.degraded(series, days=3, threshold=13) is False


def test_wellness_series_incomplete_day_does_not_overwrite_carry_forward():
    # 07 complete (hooper 16), 08 incomplete (stress missing) => entry None,
    # 09 no report => carries last known hooper 16 (not None).
    rows = {
        "2026-12-07": {"sleep": 4, "fatigue": 4, "soreness": 4, "stress": 4, "mood": 3},
        "2026-12-08": {"sleep": 5, "fatigue": 5, "soreness": 5, "mood": 2},  # stress missing
    }
    series = wellness.wellness_series(rows, date(2026, 12, 7), date(2026, 12, 9))

    assert series[0] == {"day": "2026-12-07", "hooper": 16, "mood": 3}
    assert series[1] == {"day": "2026-12-08", "hooper": None, "mood": 2}
    assert series[2] == {"day": "2026-12-09", "hooper": 16, "mood": 2}


def test_wellness_series_missing_mood_does_not_overwrite_carry_forward():
    # 07 complete with mood, 08 complete but mood missing, 09 no report => mood carries.
    rows = {
        "2026-12-07": {"sleep": 1, "fatigue": 1, "soreness": 1, "stress": 1, "mood": 2},
        "2026-12-08": {"sleep": 2, "fatigue": 2, "soreness": 2, "stress": 2},  # mood missing
    }
    series = wellness.wellness_series(rows, date(2026, 12, 7), date(2026, 12, 9))

    assert series[0] == {"day": "2026-12-07", "hooper": 4, "mood": 2}
    assert series[1] == {"day": "2026-12-08", "hooper": 8, "mood": None}
    assert series[2] == {"day": "2026-12-09", "hooper": 8, "mood": 2}
