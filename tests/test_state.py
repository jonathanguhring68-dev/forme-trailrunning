from datetime import date, datetime

from strava_forme import db, state

TODAY = date(2026, 12, 10)  # Wednesday, ISO week 2026-W50


def _activity(activity_id, **overrides):
    row = {
        "id": activity_id,
        "day": "2026-12-10",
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
            # A1: today, long, same ISO week
            _activity(
                1,
                day="2026-12-10",
                start_date_local="2026-12-10T08:00:00+01:00",
                distance_m=5000.0,
                moving_time_s=1800,
                name="Morning Run",
            ),
            # A2: same day as A1, exactly 20 min (boundary)
            _activity(
                2,
                day="2026-12-10",
                start_date_local="2026-12-10T12:00:00+01:00",
                distance_m=3000.0,
                moving_time_s=1200,
                name="Lunch Run",
            ),
            # A3: old (> 7 days ago), different ISO week
            _activity(
                3,
                day="2026-11-01",
                start_date="2026-11-01T07:00:00Z",
                start_date_local="2026-11-01T08:00:00+01:00",
                distance_m=10000.0,
                moving_time_s=3600,
                name="Old Run",
            ),
            # A4: recent (yesterday, within 7 days) but short (10 min)
            _activity(
                4,
                day="2026-12-09",
                start_date="2026-12-09T07:00:00Z",
                start_date_local="2026-12-09T08:00:00+01:00",
                distance_m=2000.0,
                moving_time_s=600,
                name="Short Run",
            ),
        ],
    )


def test_build_state_aggregates_kpis_pending_activities_and_series(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)
    # A1 rated with rpe=0 (valid rating) -> must NOT appear in pending
    db.upsert_feedback(conn, 1, 0, None, "2026-12-10T10:00:00Z")

    st = state.build_state(conn, days=45, today=TODAY)

    # kpis: week km sums activities of the ISO week (A1+A2+A4 = 10.0 km), A3 is old
    assert st["kpis"]["week_km"] == 10.0
    assert st["kpis"]["week_time_s"] == 3600
    assert st["kpis"]["week_load"] > 0

    # pending: excludes short A4 (<20min) and old A3 (>7 days). A1 is rated (rpe=0) so excluded.
    pending_ids = [a["id"] for a in st["pending"]]
    assert pending_ids == [2]

    # activities: newest first
    assert [a["id"] for a in st["activities"]] == [2, 1, 4, 3]

    # rated activity keeps its rpe (0) and is marked rated
    a1 = next(a for a in st["activities"] if a["id"] == 1)
    assert a1["rpe"] == 0
    assert a1["source"] == "srpe"

    # series.daily is continuous over `days` days ending today (no gaps)
    daily = st["series"]["daily"]
    assert len(daily) == 45
    assert daily[0]["day"] == "2026-10-27"
    assert daily[-1]["day"] == "2026-12-10"
    days_seen = [p["day"] for p in daily]
    assert days_seen == sorted(days_seen)
    assert len(set(days_seen)) == 45
    # a zero-load day is present (e.g. 2026-12-08 has no activity)
    day_08 = next(p for p in daily if p["day"] == "2026-12-08")
    assert day_08["load"] == 0.0
    assert "ctl" in day_08 and "atl" in day_08 and "tsb" in day_08

    # series.weekly sums km/time/load per ISO week (local day field)
    weekly = {w["week"]: w for w in st["series"]["weekly"]}
    # 2026-12-09 and 2026-12-10 are ISO week 2026-W50
    assert "2026-W50" in weekly
    assert weekly["2026-W50"]["km"] == 10.0
    assert weekly["2026-W50"]["time_s"] == 3600
    assert weekly["2026-W50"]["load"] > 0
    # 2026-11-01 is ISO week 2026-W44
    assert weekly["2026-W44"]["km"] == 10.0
    assert weekly["2026-W44"]["time_s"] == 3600

    # projection has the 3 scenarios, 14 points each, starting tomorrow
    assert set(st["projection"].keys()) == {"maintien", "repos", "progression"}
    for name, points in st["projection"].items():
        assert len(points) == 14
        assert points[0]["day"] == "2026-12-11"
        assert points[-1]["day"] == "2026-12-24"

    # wellness is a list (may be empty of reports but shaped)
    assert isinstance(st["wellness"], list)
    assert st["today"] == "2026-12-10"
    assert st["last_sync"] is None
    assert "athlete" in st
    assert "name" in st["athlete"]
    conn.close()


def test_build_state_pending_excludes_rated_and_respects_window(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    db.upsert_activities(
        conn,
        [
            _activity(10, day="2026-12-10", start_date_local="2026-12-10T08:00:00+01:00", moving_time_s=1800),
            # 6 days ago: inside 7-day window (2026-12-04..2026-12-10 inclusive)
            _activity(11, day="2026-12-04", start_date="2026-12-04T07:00:00Z",
                      start_date_local="2026-12-04T08:00:00+01:00", moving_time_s=1800,
                      name="6 days ago"),
            # 7 days ago: outside the 7-day window
            _activity(12, day="2026-12-03", start_date="2026-12-03T07:00:00Z",
                      start_date_local="2026-12-03T08:00:00+01:00", moving_time_s=1800,
                      name="7 days ago"),
        ],
    )
    # rate activity 10 with rpe=0 -> must not be pending
    db.upsert_feedback(conn, 10, 0, None, "2026-12-10T10:00:00Z")

    st = state.build_state(conn, days=30, today=TODAY)
    pending_ids = [a["id"] for a in st["pending"]]
    assert 10 not in pending_ids  # rated rpe=0
    assert 11 in pending_ids      # inside window
    assert 12 not in pending_ids  # outside window
    conn.close()


def test_build_state_today_and_month_kpis(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)
    db.upsert_feedback(conn, 1, 0, None, "2026-12-10T10:00:00Z")

    st = state.build_state(conn, days=45, today=TODAY)

    # today: A1 + A2 (both 2026-12-10)
    assert st["kpis"]["today_km"] == 8.0
    assert st["kpis"]["today_time_s"] == 3000
    # month: 2026-12 includes A1, A2, A4 (A3 is 2026-11)
    assert st["kpis"]["month_km"] == 10.0
    assert st["kpis"]["month_time_s"] == 3600
    conn.close()


def test_build_state_acwr_monotony_strain_with_history(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    db.upsert_activities(
        conn,
        [
            # last 7 days: varying loads -> non-flat week
            _activity(1, day="2026-12-10", start_date_local="2026-12-10T08:00:00+01:00", moving_time_s=3600),
            _activity(2, day="2026-12-09", start_date="2026-12-09T07:00:00Z",
                      start_date_local="2026-12-09T08:00:00+01:00", moving_time_s=3600),
            _activity(3, day="2026-12-08", start_date="2026-12-08T07:00:00Z",
                      start_date_local="2026-12-08T08:00:00+01:00", moving_time_s=3600),
            _activity(4, day="2026-12-07", start_date="2026-12-07T07:00:00Z",
                      start_date_local="2026-12-07T08:00:00+01:00", moving_time_s=3600),
            _activity(5, day="2026-12-06", start_date="2026-12-06T07:00:00Z",
                      start_date_local="2026-12-06T08:00:00+01:00", moving_time_s=3600),
            _activity(6, day="2026-12-05", start_date="2026-12-05T07:00:00Z",
                      start_date_local="2026-12-05T08:00:00+01:00", moving_time_s=3600),
            _activity(7, day="2026-12-04", start_date="2026-12-04T07:00:00Z",
                      start_date_local="2026-12-04T08:00:00+01:00", moving_time_s=3600),
            # older history (within 28 days) so chronic mean is non-zero
            _activity(8, day="2026-11-25", start_date="2026-11-25T07:00:00Z",
                      start_date_local="2026-11-25T08:00:00+01:00", moving_time_s=3600),
            _activity(9, day="2026-11-20", start_date="2026-11-20T07:00:00Z",
                      start_date_local="2026-11-20T08:00:00+01:00", moving_time_s=3600),
        ],
    )
    # varying RPEs -> varying daily loads -> monotony defined
    for aid, rpe in [(1, 5), (2, 3), (3, 6), (4, 4), (5, 2), (6, 5), (7, 4), (8, 4), (9, 3)]:
        db.upsert_feedback(conn, aid, rpe, None, f"2026-12-10T{aid:02d}:00:00Z")

    st = state.build_state(conn, days=60, today=TODAY)
    kpis = st["kpis"]

    assert kpis["acwr"] is not None
    assert kpis["acwr"] > 0
    assert kpis["monotony"] is not None
    assert kpis["monotony"] > 0
    assert kpis["strain"] is not None
    assert kpis["strain"] > 0
    conn.close()


def test_build_state_acwr_none_without_history_and_flat_week_monotony_none(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    # No activities at all: no 28-day history -> acwr None; last 7 days all zero -> flat.
    st = state.build_state(conn, days=30, today=TODAY)
    kpis = st["kpis"]

    assert kpis["acwr"] is None
    assert kpis["monotony"] is None
    assert kpis["strain"] is None
    conn.close()


def test_build_state_accepts_datetime_today(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)

    st = state.build_state(conn, days=7, today=datetime(2026, 12, 10, 15, 30, 45))

    assert st["today"] == "2026-12-10"
    assert len(st["series"]["daily"]) == 7
    assert st["series"]["daily"][-1]["day"] == "2026-12-10"
    conn.close()


def test_pending_is_capped_to_seven_newest(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    rows = [
        _activity(
            i,
            day="2026-12-10",
            start_date_local=f"2026-12-10T{7 + i:02d}:00:00+01:00",
            moving_time_s=1800,
        )
        for i in range(1, 10)
    ]
    db.upsert_activities(conn, rows)

    st = state.build_state(conn, days=30, today=TODAY)

    assert [a["id"] for a in st["pending"]] == [9, 8, 7, 6, 5, 4, 3]
    conn.close()


def test_activity_dict_exposes_feedback_note(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)
    db.upsert_feedback(conn, 1, 5, "jambes lourdes", "2026-12-10T10:00:00Z")

    st = state.build_state(conn, days=45, today=TODAY)

    activity = next(a for a in st["activities"] if a["id"] == 1)
    assert activity["rpe"] == 5
    assert activity["note"] == "jambes lourdes"
    conn.close()


def test_build_activity_detail_returns_activity_wellness_and_route(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    db.upsert_activities(
        conn,
        [_activity(1, summary_polyline="_p~iF~ps|U_ulLnnqC_mqNvxq`@")],
    )
    db.upsert_feedback(conn, 1, 6, "ok", "2026-12-10T10:00:00Z")
    db.upsert_wellness(
        conn,
        "2026-12-10",
        {"sleep": 3, "fatigue": 2, "soreness": 1, "stress": 2, "mood": 4, "note": "fin"},
        "2026-12-10T10:00:00Z",
    )

    detail = state.build_activity_detail(conn, 1)

    assert detail["activity"]["id"] == 1
    assert detail["activity"]["rpe"] == 6
    assert detail["activity"]["note"] == "ok"
    assert detail["wellness"]["sleep"] == 3
    assert detail["wellness"]["note"] == "fin"
    assert detail["route"][0] == [38.5, -120.2]
    assert state.build_activity_detail(conn, 999) is None
    conn.close()


def test_build_state_projection_14_points_and_repos_fresher_than_maintien(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)
    db.upsert_feedback(conn, 1, 0, None, "2026-12-10T10:00:00Z")

    st = state.build_state(conn, days=45, today=TODAY)

    projection = st["projection"]
    assert set(projection.keys()) == {"maintien", "repos", "progression"}
    for scenario, points in projection.items():
        assert len(points) == 14, scenario
        assert points[0]["day"] == "2026-12-11"
        assert points[-1]["day"] == "2026-12-24"
        for point in points:
            assert {"day", "load", "ctl", "atl", "tsb"} <= set(point.keys())

    repos_final_tsb = projection["repos"][-1]["tsb"]
    maintien_final_tsb = projection["maintien"][-1]["tsb"]
    assert repos_final_tsb > maintien_final_tsb
    conn.close()


def test_build_state_exposes_planning_summary_and_forecast(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)
    now = "2026-12-10T10:00:00Z"
    db.insert_planned_session(
        conn,
        {
            "day": "2026-12-11",
            "sport": "Run",
            "name": "Footing",
            "duration_s": 3600,
            "target_rpe": 5,
        },
        now,
    )

    st = state.build_state(conn, today=TODAY)

    assert st["planning"]["week_planned_load"] == 300.0
    # 28 days preceding today: 2026-12-09 contributes load 180 (RPE 2 x 90 min), rest 0 => 45.0/week.
    assert st["planning"]["weekly_average"] == 45.0
    assert st["planning"]["horizon_days"] == 28
    assert st["forecast"], "une séance future doit produire une projection"
    assert st["forecast"][0]["day"] == "2026-12-11"
    conn.close()


def test_build_state_without_planning_has_empty_forecast(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)

    st = state.build_state(conn, today=TODAY)

    assert st["planning"]["week_planned_load"] == 0.0
    assert st["forecast"] == []
    conn.close()


def test_build_activity_detail_treats_all_null_wellness_as_none(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    _seed(conn)
    db.upsert_wellness(
        conn,
        "2026-12-10",
        {
            "sleep": None,
            "fatigue": None,
            "soreness": None,
            "stress": None,
            "mood": None,
            "note": None,
        },
        "2026-12-10T10:00:00Z",
    )

    detail = state.build_activity_detail(conn, 1)

    assert detail["wellness"] is None
    conn.close()
