from pathlib import Path

from strava_forme import coros_parse

FIXTURES = Path(__file__).parent / "fixtures" / "coros"


def _read(name):
    return (FIXTURES / name).read_text()


def test_parse_duration_formats():
    assert coros_parse.parse_duration("9h 18min") == 9 * 3600 + 18 * 60
    assert coros_parse.parse_duration("1h 21min") == 81 * 60
    assert coros_parse.parse_duration("30 min") == 1800
    assert coros_parse.parse_duration("0h") == 0
    assert coros_parse.parse_duration("57:00") == 57 * 60
    assert coros_parse.parse_duration("1:22:00") == 4920
    assert coros_parse.parse_duration("No data") is None
    assert coros_parse.parse_duration("") is None


def test_parse_sleep_overview():
    rows = coros_parse.parse_sleep_overview(_read("sleep_overview.txt"))
    assert rows[0]["day"] == "2026-12-12"
    assert rows[0]["score"] == 80
    assert rows[0]["total_s"] == 8 * 3600
    assert rows[0]["deep_s"] == round(0.20 * (8 * 3600 + 30 * 60))
    assert rows[0]["awake_s"] == 30 * 60
    assert rows[0]["naps_s"] == 0
    assert rows[0]["awake_count"] == 2
    assert rows[0]["window"] == "2026-12-12 00:00 - 2026-12-12 08:30"


def test_parse_hrv_ignores_time_series():
    rows = coros_parse.parse_hrv(_read("hrv.txt"))
    assert rows[0] == {
        "day": "2026-12-12",
        "hrv": 70.0,
        "range_low": 60.0,
        "range_high": 80.0,
        "baseline": 68.0,
    }
    assert len(rows) == 2


def test_parse_simple_daily_series():
    assert coros_parse.parse_resting_hr(_read("resting_hr.txt"))[0] == {"day": "2026-12-12", "bpm": 50.0}
    assert coros_parse.parse_stress(_read("stress.txt"))[0]["stress"] == 20.0
    load_row = coros_parse.parse_training_load(_read("training_load.txt"))[0]
    assert load_row["short_load"] == 60.0
    assert load_row["ratio"] == 0.6


def test_parse_snapshots():
    recovery = coros_parse.parse_recovery(_read("recovery.txt"))
    assert recovery == {"recovery_pct": 100.0, "level": "Fresh", "full_recovery_s": 0}
    fitness = coros_parse.parse_fitness(_read("fitness.txt"))
    assert fitness["vo2max"] == 55.0
    assert fitness["threshold_pace"] == "4:20 /km"
    assert fitness["predictions"]["5 km"] == "21:30"


def test_parse_health():
    rows = coros_parse.parse_health(_read("health.txt"))
    assert rows[0] == {"day": "2026-12-12", "steps": 8234, "calories": 2100, "exercise_s": 45 * 60}
    assert len(rows) == 2


def test_parse_schedule_and_plan_sports():
    rows = coros_parse.parse_schedule(_read("schedule.txt"))
    assert rows[0] == {
        "day": "2026-12-15",
        "name": "3 x 6' @SV1",
        "plan_id": "463693016610291715",
        "id_in_plan": "307",
        "distance_m": 11680.0,
        "duration_s": 3420,
        "planned_load": 160.0,
    }
    sports = coros_parse.parse_plan_sports(_read("plan_details.txt"))
    assert sports["2026-12-15"] == "Run"
    assert sports["2026-12-17"] == "Ride"
    assert "2026-12-16" not in sports
