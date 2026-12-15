from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from strava_forme import coros_source, db, notify
from strava_forme.app import app
from strava_forme.strava_source import ActivityRow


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


def _row(activity_id: int, day: str = "2026-12-09", **overrides) -> ActivityRow:
    values = {
        "id": activity_id,
        "day": day,
        "start_date": f"{day}T08:00:00+00:00",
        "start_date_local": f"{day}T09:00:00+01:00",
        "name": f"Activity {activity_id}",
        "sport": "Run",
        "distance_m": 5000.0,
        "moving_time_s": 1500,
        "elapsed_time_s": 1600,
        "elevation_m": 50.0,
        "suffer_score": 42,
        "average_hr": 145.0,
    }
    values.update(overrides)
    return ActivityRow(**values)


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db_path = tmp_path / "test.sqlite"
    monkeypatch.setattr("strava_forme.config.DB_PATH", db_path)
    conn = db.connect(db_path)
    db.init_db(conn)
    conn.close()
    # Never pop a real desktop notification from tests.
    app.state.notify = lambda *args, **kwargs: None
    with TestClient(app) as c:
        yield c, db_path
    app.state.sync_fetch = None
    app.state.coros_call = coros_source.call_tool
    app.state.notify = notify.notify


def _seed(db_path, rows):
    conn = db.connect(db_path)
    db.upsert_activities(conn, rows)
    conn.close()


def test_get_state_returns_kpis_series_alerts(env):
    client, db_path = env
    _seed(db_path, [_activity(1)])

    response = client.get("/api/state")

    assert response.status_code == 200
    body = response.json()
    assert "kpis" in body
    assert "series" in body
    assert "alerts" in body
    assert "week_km" in body["kpis"]
    assert "daily" in body["series"]
    assert "weekly" in body["series"]


def test_post_feedback_rejects_rpe_out_of_range(env):
    client, db_path = env
    _seed(db_path, [_activity(1)])

    response = client.post("/api/feedback", json={"activity_id": 1, "rpe": 11})

    assert response.status_code == 422


def test_post_feedback_rpe_zero_creates_feedback_and_clears_pending(env):
    client, db_path = env
    _seed(db_path, [_activity(1, moving_time_s=1500)])

    response = client.post("/api/feedback", json={"activity_id": 1, "rpe": 0})

    assert response.status_code == 201
    pending = client.get("/api/pending")
    assert pending.status_code == 200
    ids = [item["id"] for item in pending.json()["pending"]]
    assert 1 not in ids


def test_post_feedback_twice_same_day_creates_one_wellness_row(env):
    client, db_path = env
    _seed(
        db_path,
        [
            _activity(1, day="2026-12-09", start_date_local="2026-12-09T09:00:00+01:00"),
            _activity(2, day="2026-12-09", start_date_local="2026-12-09T12:00:00+01:00"),
        ],
    )

    r1 = client.post(
        "/api/feedback",
        json={"activity_id": 1, "rpe": 5, "sleep": 3, "fatigue": 2},
    )
    r2 = client.post(
        "/api/feedback",
        json={"activity_id": 2, "rpe": 6, "sleep": 4, "fatigue": 4},
    )

    assert r1.status_code == 201
    assert r2.status_code == 201

    conn = db.connect(db_path)
    rows = conn.execute(
        "SELECT day, sleep, fatigue FROM wellness_day WHERE day = ?",
        ("2026-12-09",),
    ).fetchall()
    conn.close()
    assert len(rows) == 1
    assert rows[0]["day"] == "2026-12-09"
    # second feedback wins (upsert by day)
    assert rows[0]["sleep"] == 4
    assert rows[0]["fatigue"] == 4


def test_post_feedback_partial_payload_preserves_wellness(env):
    client, db_path = env
    _seed(
        db_path,
        [
            _activity(1, day="2026-12-09", start_date_local="2026-12-09T09:00:00+01:00"),
            _activity(2, day="2026-12-09", start_date_local="2026-12-09T12:00:00+01:00"),
        ],
    )

    r1 = client.post(
        "/api/feedback",
        json={
            "activity_id": 1,
            "rpe": 5,
            "sleep": 4,
            "fatigue": 3,
            "soreness": 2,
            "stress": 1,
            "mood": 5,
            "note": "ok",
        },
    )
    r2 = client.post("/api/feedback", json={"activity_id": 2, "rpe": 7})

    assert r1.status_code == 201
    assert r2.status_code == 201

    conn = db.connect(db_path)
    rows = conn.execute(
        "SELECT day, sleep, fatigue, soreness, stress, mood, note "
        "FROM wellness_day WHERE day = ?",
        ("2026-12-09",),
    ).fetchall()
    conn.close()
    assert len(rows) == 1
    row = rows[0]
    assert (row["sleep"], row["fatigue"], row["soreness"]) == (4, 3, 2)
    assert (row["stress"], row["mood"], row["note"]) == (1, 5, "ok")


def test_post_feedback_partial_repost_preserves_note(env):
    client, db_path = env
    _seed(db_path, [_activity(1)])

    r1 = client.post(
        "/api/feedback",
        json={"activity_id": 1, "rpe": 5, "note": "well rested"},
    )
    r2 = client.post("/api/feedback", json={"activity_id": 1, "rpe": 8})

    assert r1.status_code == 201
    assert r2.status_code == 201

    conn = db.connect(db_path)
    row = conn.execute(
        "SELECT rpe, note FROM feedback WHERE activity_id = ?", (1,)
    ).fetchone()
    conn.close()
    assert row["rpe"] == 8
    assert row["note"] == "well rested"


def test_get_state_rejects_out_of_range_days(env):
    client, _db_path = env

    for days in (1, 0, 365, 4000):
        response = client.get(f"/api/state?days={days}")
        assert response.status_code == 422, days

    assert client.get("/api/state?days=400").status_code == 200


def test_post_sync_with_fake_source_updates_last_sync(env):
    client, db_path = env

    async def fake_fetch(after):
        return [_row(1), _row(2, day="2026-12-08")]

    app.state.sync_fetch = fake_fetch

    response = client.post("/api/sync")

    assert response.status_code == 200
    body = response.json()
    assert body["added"] == 2
    assert "last_sync" in body

    conn = db.connect(db_path)
    last_sync = db.get_state(conn, "last_sync")
    conn.close()
    assert last_sync == body["last_sync"]


def test_post_sync_returns_409_when_sync_in_progress(env, monkeypatch):
    client, _db_path = env
    monkeypatch.setattr("strava_forme.sync.is_syncing", lambda: True)

    response = client.post("/api/sync")

    assert response.status_code == 409


def test_post_sync_returns_502_on_strava_error(env):
    client, _db_path = env

    async def failing_fetch(after):
        from strava_mcp.client import StravaAPIError

        raise StravaAPIError("boom", status_code=500)

    app.state.sync_fetch = failing_fetch

    response = client.post("/api/sync")

    assert response.status_code == 502


def test_post_feedback_returns_404_for_unknown_activity(env):
    client, _db_path = env

    response = client.post("/api/feedback", json={"activity_id": 999, "rpe": 5})

    assert response.status_code == 404


def test_post_feedback_rejects_wellness_out_of_range(env):
    client, db_path = env
    _seed(db_path, [_activity(1)])

    response = client.post(
        "/api/feedback",
        json={"activity_id": 1, "rpe": 5, "sleep": 6},
    )

    assert response.status_code == 422


def test_static_dashboard_is_served():
    client = TestClient(app)

    index = client.get("/")

    assert index.status_code == 200
    assert 'id="chart-week-km"' in index.text

    script = client.get("/static/app.js")
    assert script.status_code == 200


def test_index_with_rpe_query_returns_200_and_contains_dialog(env):
    client, _db_path = env

    response = client.get("/?rpe=1")

    assert response.status_code == 200
    assert 'id="rpe-dialog"' in response.text


def test_index_exposes_rich_rpe_dialog_markup():
    client = TestClient(app)
    html = client.get("/").text
    assert 'id="rpe-stats"' in html
    assert 'id="rpe-map"' in html


def test_index_exposes_volume_period_selector():
    client = TestClient(app)
    assert 'id="volume-period"' in client.get("/").text


def test_startup_initialises_schema_in_empty_data_dir(tmp_path, monkeypatch):
    db_path = tmp_path / "fresh" / "strava_forme.sqlite"
    monkeypatch.setattr("strava_forme.config.DB_PATH", db_path)

    with TestClient(app):
        pass

    assert db_path.exists()
    conn = db.connect(db_path)
    names = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    conn.close()
    assert {"activities", "feedback", "wellness_day", "sync_state"} <= names


def test_startup_does_not_start_auto_sync_when_disabled(env):
    assert app.state.auto_sync_task is None


def test_post_sync_notifies_about_newest_activity(env):
    client, _db_path = env
    calls = []

    def recorder(title, body, url=None):
        calls.append((title, body, url))

    app.state.notify = recorder

    async def fake_fetch(after):
        return [_row(1), _row(2, day="2026-12-08")]

    app.state.sync_fetch = fake_fetch

    response = client.post("/api/sync")

    assert response.status_code == 200
    assert response.json()["added"] == 2
    assert len(calls) == 1
    title, body, url = calls[0]
    assert title == "Nouvelle sortie"
    assert "Activity 1" in body
    assert "note ton RPE" in body
    # newest activity by start_date_local is id 1
    assert url == "http://localhost:8765/?rpe=1"


def test_get_activity_detail_returns_route_and_feedback(env):
    client, db_path = env
    _seed(db_path, [_activity(1, summary_polyline="_p~iF~ps|U_ulLnnqC_mqNvxq`@")])

    body = client.get("/api/activities/1").json()
    assert body["activity"]["distance_km"] == 5.0
    assert body["activity"]["rpe"] is None
    assert body["wellness"] is None
    assert body["route"] == [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]]

    client.post(
        "/api/feedback",
        json={"activity_id": 1, "rpe": 6, "sleep": 3, "note": "ok"},
    )
    body = client.get("/api/activities/1").json()
    assert body["activity"]["rpe"] == 6
    assert body["activity"]["note"] == "ok"
    assert body["wellness"]["sleep"] == 3


def test_get_activity_detail_without_polyline_has_null_route(env):
    client, db_path = env
    _seed(db_path, [_activity(2)])

    body = client.get("/api/activities/2").json()
    assert body["route"] is None


def test_get_activity_detail_returns_404_for_unknown(env):
    client, _db_path = env
    assert client.get("/api/activities/999").status_code == 404


def test_index_exposes_volume_period_selector():
    client = TestClient(app)
    assert 'id="volume-period"' in client.get("/").text


def test_post_sync_notifier_failure_does_not_break_sync(env):
    client, _db_path = env

    def failing_notifier(*args, **kwargs):
        raise RuntimeError("notification backend exploded")

    app.state.notify = failing_notifier

    async def fake_fetch(after):
        return [_row(1)]

    app.state.sync_fetch = fake_fetch

    response = client.post("/api/sync")

    assert response.status_code == 200
    assert response.json()["added"] == 1


def test_planning_crud_endpoints(env):
    client, _db_path = env
    payload = {
        "day": "2026-12-15",
        "sport": "Run",
        "name": "Footing",
        "duration_s": 3600,
        "target_rpe": 5,
    }

    created = client.post("/api/planning", json=payload)
    assert created.status_code == 201
    session = created.json()["session"]
    assert session["source"] == "manual"
    assert session["target_rpe"] == 5

    listing = client.get("/api/planning").json()
    assert [item["id"] for item in listing["sessions"]] == [session["id"]]

    updated = client.put(
        f"/api/planning/{session['id']}", json={"target_rpe": 7}
    )
    assert updated.status_code == 200
    assert updated.json()["session"]["target_rpe"] == 7

    deleted = client.delete(f"/api/planning/{session['id']}")
    assert deleted.status_code == 200
    assert client.get("/api/planning").json()["sessions"] == []


def test_planning_rejects_bad_rpe_and_unknown_id(env):
    client, _db_path = env
    assert client.post(
        "/api/planning",
        json={"day": "2026-12-15", "sport": "Run", "target_rpe": 11},
    ).status_code == 422
    assert client.put("/api/planning/999", json={"target_rpe": 5}).status_code == 404
    assert client.delete("/api/planning/999").status_code == 404


def test_index_exposes_week_navigation():
    html = TestClient(app).get("/").text
    assert 'data-week-offset="-1"' in html
    assert 'data-week-offset="1"' in html
    assert 'data-planning-view="week"' in html


def test_index_exposes_planning_summary_card():
    html = TestClient(app).get("/").text
    assert 'id="planning-summary"' in html
    assert "TSB à J+7" in html


def test_index_exposes_planning_section():
    client = TestClient(app)
    html = client.get("/").text
    for element_id in (
        'id="planning"',
        'id="planning-summary"',
        'id="planning-tabs"',
        'id="planning-list"',
        'id="planning-week"',
        'id="planning-add"',
        'id="planning-dialog"',
        'id="planning-form"',
    ):
        assert element_id in html


def test_coros_sync_endpoint(env):
    client, _db_path = env

    def fake_call(tool, arguments=None):
        if tool == "queryRecoveryStatus":
            return "Recovery Status\n========================\n\nRecovery: 90%\nLevel: Good\nEstimated Full Recovery: 4h"
        raise coros_source.CorosError("not in test")

    app.state.coros_call = fake_call

    response = client.post("/api/coros/sync")

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["synced_at"] is not None
    assert body["error"] is None
    assert app.state.coros_sync_task is None  # desactive dans les tests


def test_coros_sync_endpoint_reports_failure(env):
    client, _db_path = env

    def failing(tool, arguments=None):
        raise coros_source.CorosError("session expired")

    app.state.coros_call = failing

    response = client.post("/api/coros/sync")

    assert response.status_code == 200
    assert response.json()["ok"] is False
    assert response.json()["synced_at"] is None
    assert "session expired" in response.json()["error"]


def test_coros_sync_endpoint_returns_502_on_unexpected_error(env):
    client, _db_path = env

    def broken(tool, arguments=None):
        raise RuntimeError("boom unexpected")

    app.state.coros_call = broken

    response = client.post("/api/coros/sync")

    assert response.status_code == 502


def test_index_exposes_coros_recovery_card():
    html = TestClient(app).get("/").text
    for element_id in ('id="coros-recovery"', 'id="coros-sync"', 'id="coros-status"', 'id="coros-banner"'):
        assert element_id in html
    assert "Récupération COROS" in html
