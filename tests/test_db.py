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
        "raw_json": "{}",
    }
    row.update(overrides)
    return row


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
