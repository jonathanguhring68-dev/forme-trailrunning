import sqlite3

from strava_forme import db


def _activity(activity_id=1, **overrides):
    row = {
        "id": activity_id,
        "day": "2026-12-09",
        "start_date": "2026-12-09T08:00:00Z",
        "start_date_local": "2026-12-09T09:00:00+01:00",
        "name": "Morning Run",
        "sport": "Run",
        "distance_m": 5000.0,
        "moving_time_s": 1500,
        "elapsed_time_s": 1600,
        "elevation_m": 50.0,
        "suffer_score": 42,
        "average_hr": 145.0,
        "summary_polyline": None,
        "raw_json": "{}",
    }
    row.update(overrides)
    return row


def test_init_db_migrates_existing_activities_table(tmp_path):
    conn = db.connect(tmp_path / "old.sqlite")
    conn.executescript(
        """
        CREATE TABLE activities (
          id INTEGER PRIMARY KEY, day TEXT NOT NULL, start_date TEXT NOT NULL,
          start_date_local TEXT NOT NULL, name TEXT, sport TEXT NOT NULL,
          distance_m REAL NOT NULL DEFAULT 0,
          moving_time_s INTEGER NOT NULL DEFAULT 0,
          elapsed_time_s INTEGER NOT NULL DEFAULT 0,
          elevation_m REAL NOT NULL DEFAULT 0,
          suffer_score INTEGER, average_hr REAL, raw_json TEXT);
        """
    )
    conn.execute(
        "INSERT INTO activities (id, day, start_date, start_date_local, sport) "
        "VALUES (1, '2026-12-09', 'a', 'b', 'Run')"
    )
    conn.commit()

    db.init_db(conn)
    db.init_db(conn)  # idempotent

    columns = {row["name"] for row in conn.execute("PRAGMA table_info(activities)")}
    assert "summary_polyline" in columns
    assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 1
    conn.close()


def test_upsert_activities_stores_summary_polyline(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    db.upsert_activities(conn, [_activity(1, summary_polyline="_p~iF~ps|U")])
    got = conn.execute(
        "SELECT summary_polyline FROM activities WHERE id = 1"
    ).fetchone()[0]
    assert got == "_p~iF~ps|U"
    conn.close()


def test_get_activity_returns_row_and_none_for_unknown(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    db.upsert_activities(conn, [_activity(1, name="Morning Run")])

    row = db.get_activity(conn, 1)
    assert row["id"] == 1
    assert row["name"] == "Morning Run"
    assert db.get_activity(conn, 999) is None
    conn.close()


def test_get_wellness_day_returns_dict_and_none_for_missing(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    db.upsert_wellness(
        conn, "2026-12-09", {"sleep": 3, "fatigue": 2, "mood": 4, "note": "ok"},
        "2026-12-09T10:00:00Z",
    )

    row = db.get_wellness_day(conn, "2026-12-09")
    assert row["sleep"] == 3
    assert row["note"] == "ok"
    assert db.get_wellness_day(conn, "2026-12-08") is None
    conn.close()


def test_init_db_creates_tables(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert {"activities", "feedback", "wellness_day", "sync_state"}.issubset(tables)
    conn.close()


def test_upsert_activities_is_idempotent(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)

    db.upsert_activities(conn, [_activity(1, name="Run 1")])
    db.upsert_activities(conn, [_activity(1, name="Run 1 updated")])

    count = conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0]
    assert count == 1
    conn.close()


def test_upsert_activities_preserves_feedback(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)

    db.upsert_activities(conn, [_activity(1)])
    db.upsert_feedback(conn, 1, 5, None, "2026-12-09T10:00:00Z")

    # resync same activity
    db.upsert_activities(conn, [_activity(1, name="Resynced")])

    row = conn.execute(
        "SELECT rpe FROM feedback WHERE activity_id = 1"
    ).fetchone()
    assert row is not None
    assert row[0] == 5

    # activity was updated
    name = conn.execute("SELECT name FROM activities WHERE id = 1").fetchone()[0]
    assert name == "Resynced"
    conn.close()


def test_planned_session_crud_roundtrip(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    now = "2026-12-14T10:00:00+00:00"
    session_id = db.insert_planned_session(
        conn,
        {
            "day": "2026-12-15",
            "start_time": "08:30",
            "sport": "Run",
            "name": "Footing",
            "duration_s": 3000,
            "distance_m": 8000.0,
            "elevation_m": 120.0,
            "target_rpe": 4,
            "note": "facile",
        },
        now,
    )

    row = db.get_planned_session(conn, session_id)
    assert row["source"] == "manual"
    assert row["target_rpe"] == 4
    assert row["edited"] == 0 and row["deleted"] == 0

    updated = db.update_planned_session(
        conn, session_id, {"day": "2026-12-16", "target_rpe": 6}, now
    )
    assert updated is True
    assert db.get_planned_session(conn, session_id)["day"] == "2026-12-16"
    assert db.get_planned_session(conn, session_id)["target_rpe"] == 6

    rows = db.get_planned_sessions(conn, "2026-12-14", "2026-12-20")
    assert [row["id"] for row in rows] == [session_id]

    assert db.delete_planned_session(conn, session_id) is True
    assert db.get_planned_session(conn, session_id) is None
    assert db.delete_planned_session(conn, session_id) is False
    conn.close()


def test_delete_coros_session_is_logical_and_hidden(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    now = "2026-12-14T10:00:00+00:00"
    conn.execute(
        "INSERT INTO planned_sessions "
        "(source, external_id, day, sport, name, created_at, updated_at) "
        "VALUES ('coros', 'c-1', '2026-12-15', 'Run', 'Séance COROS', ?, ?)",
        (now, now),
    )
    conn.commit()
    row = conn.execute("SELECT id FROM planned_sessions").fetchone()

    assert db.delete_planned_session(conn, row["id"]) is True

    stored = db.get_planned_session(conn, row["id"])
    assert stored["deleted"] == 1
    assert db.get_planned_sessions(conn, "2026-12-14", "2026-12-20") == []
    conn.close()


def test_update_coros_session_sets_edited_flag(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    now = "2026-12-14T10:00:00+00:00"
    conn.execute(
        "INSERT INTO planned_sessions "
        "(source, external_id, day, sport, name, created_at, updated_at) "
        "VALUES ('coros', 'c-2', '2026-12-15', 'Run', 'Séance COROS', ?, ?)",
        (now, now),
    )
    conn.commit()
    row = conn.execute("SELECT id FROM planned_sessions").fetchone()
    assert db.get_planned_session(conn, row["id"])["edited"] == 0

    assert db.update_planned_session(conn, row["id"], {"name": "Renommée"}, now) is True

    stored = db.get_planned_session(conn, row["id"])
    assert stored["name"] == "Renommée"
    assert stored["edited"] == 1
    conn.close()


def test_update_missing_planned_session_returns_false(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    assert db.update_planned_session(conn, 999, {"day": "2026-12-15"}, "now") is False
    conn.close()
