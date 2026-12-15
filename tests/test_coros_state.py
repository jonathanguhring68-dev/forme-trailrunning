from datetime import date

from strava_forme import coros, db, state

TODAY = date(2026, 12, 10)
TODAY_STR = TODAY.isoformat()


def _activity(activity_id, **overrides):
    row = {
        "id": activity_id,
        "day": TODAY_STR,
        "start_date": "2026-12-10T07:00:00Z",
        "start_date_local": "2026-12-10T08:00:00+01:00",
        "name": f"Activity {activity_id}",
        "sport": "Run",
        "distance_m": 5000.0,
        "moving_time_s": 1800,
        "elapsed_time_s": 1900,
        "elevation_m": 50.0,
        "suffer_score": 30,
        "average_hr": 140.0,
        "summary_polyline": None,
        "raw_json": "{}",
    }
    row.update(overrides)
    return row


def _seed(conn):
    db.init_db(conn)
    db.upsert_activities(
        conn,
        [
            _activity(
                1,
                day=TODAY_STR,
                start_date_local="2026-12-10T08:00:00+01:00",
                distance_m=5000.0,
                moving_time_s=1800,
                name="Morning Run",
            ),
            _activity(
                2,
                day="2026-12-09",
                start_date="2026-12-09T07:00:00Z",
                start_date_local="2026-12-09T08:00:00+01:00",
                distance_m=3000.0,
                moving_time_s=1200,
                name="Yesterday Run",
            ),
        ],
    )
    db.upsert_wellness(conn, TODAY_STR, {"mood": 3}, "2026-12-10T09:00:00Z")


def test_sleep_score_mapping():
    assert coros.sleep_score_to_hooper(None) is None
    assert coros.sleep_score_to_hooper(49) == 1
    assert coros.sleep_score_to_hooper(64) == 2
    assert coros.sleep_score_to_hooper(74) == 3
    assert coros.sleep_score_to_hooper(84) == 4
    assert coros.sleep_score_to_hooper(85) == 5


def test_state_coros_fills_missing_sleep_only(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)
    db.upsert_coros_daily(
        conn,
        [{"day": TODAY_STR, "sleep_score": 80, "hrv": 70.0, "resting_hr": 50.0}],
        "2026-12-10T10:00:00Z",
    )
    db.upsert_wellness(conn, TODAY_STR, {"fatigue": 3}, "2026-12-10T10:00:00Z")

    st = state.build_state(conn, today=TODAY)

    today_row = next(row for row in st["wellness"] if row["day"] == TODAY_STR)
    assert today_row["sleep"] == 4
    assert today_row["sleep_source"] == "coros"
    assert st["coros"]["today"]["hrv"] == 70.0
    conn.close()


def test_state_coros_never_overrides_hooper_sleep(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)
    db.upsert_coros_daily(conn, [{"day": TODAY_STR, "sleep_score": 90}], "now")
    db.upsert_wellness(conn, TODAY_STR, {"sleep": 2}, "now")

    st = state.build_state(conn, today=TODAY)

    today_row = next(row for row in st["wellness"] if row["day"] == TODAY_STR)
    assert today_row["sleep"] == 2
    assert today_row["sleep_source"] == "hooper"
    conn.close()
