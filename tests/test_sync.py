import asyncio
from datetime import datetime, timedelta, timezone

import pytest

from strava_forme import db
from strava_forme.strava_source import ActivityRow, fetch_rows, to_row
from strava_forme.sync import sync

from strava_mcp.client import StravaAPIError
from strava_mcp.models import SummaryActivity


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


def _connection(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    return conn


def _summary(activity_id: int, start: datetime) -> SummaryActivity:
    return SummaryActivity(
        id=activity_id,
        name=f"Activity {activity_id}",
        distance=1000.0,
        moving_time=300,
        elapsed_time=310,
        total_elevation_gain=10.0,
        type="Run",
        start_date=start,
        start_date_local=start,
        timezone="UTC",
    )


def _install_fake_client(monkeypatch, batches):
    calls = []

    class FakeStravaClient:
        def __init__(self, context):
            self.context = context

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return None

        async def get_activities(
            self, *, after=None, before=None, max_activities=None
        ):
            calls.append(
                {
                    "after": after,
                    "before": before,
                    "max_activities": max_activities,
                }
            )
            if not batches:
                raise AssertionError("unexpected extra get_activities call")
            return batches.pop(0)

    monkeypatch.setattr("strava_forme.strava_source.StravaClient", FakeStravaClient)
    return calls


def test_to_row_maps_summary_activity():
    activity = SummaryActivity(
        id=99,
        name="Lunch Run",
        distance=10000.5,
        moving_time=3000,
        elapsed_time=3200,
        total_elevation_gain=120.0,
        type="Run",
        start_date="2026-12-09T11:00:00Z",
        start_date_local="2026-12-09T12:00:00+01:00",
        timezone="(GMT+01:00) Paris",
        average_heartrate=150.5,
        suffer_score=88,
    )

    row = to_row(activity)

    assert row == ActivityRow(
        id=99,
        day="2026-12-09",
        start_date="2026-12-09T11:00:00+00:00",
        start_date_local="2026-12-09T12:00:00+01:00",
        name="Lunch Run",
        sport="Run",
        distance_m=10000.5,
        moving_time_s=3000,
        elapsed_time_s=3200,
        elevation_m=120.0,
        suffer_score=88,
        average_hr=150.5,
    )


def test_to_row_reads_summary_polyline():
    from strava_mcp.models import PolylineMap

    activity = _summary(1, datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc))
    activity.map = PolylineMap(id="m1", summary_polyline="_p~iF~ps|U")
    assert to_row(activity).summary_polyline == "_p~iF~ps|U"


def test_to_row_without_map_has_no_polyline():
    activity = _summary(1, datetime(2026, 12, 9, 8, 0, tzinfo=timezone.utc))
    assert to_row(activity).summary_polyline is None


def test_sync_stores_summary_polyline(tmp_path):
    conn = _connection(tmp_path)

    async def fake_fetch(after):
        return [_row(1, summary_polyline="_p~iF~ps|U")]

    asyncio.run(sync(conn, fetch=fake_fetch))
    got = conn.execute(
        "SELECT summary_polyline FROM activities WHERE id = 1"
    ).fetchone()[0]
    assert got == "_p~iF~ps|U"
    conn.close()


def test_sync_is_incremental(tmp_path):
    conn = _connection(tmp_path)
    rows = [_row(1), _row(2, day="2026-12-08")]
    calls = []

    async def fetch(after):
        calls.append(after)
        return rows

    first = asyncio.run(
        sync(conn, fetch=fetch, now=datetime(2026, 12, 9, 12, tzinfo=timezone.utc))
    )
    assert first["added"] == 2
    assert first["updated"] == 0
    assert db.get_state(conn, "last_sync") == first["last_sync"]
    assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 2

    second = asyncio.run(
        sync(conn, fetch=fetch, now=datetime(2026, 12, 10, 12, tzinfo=timezone.utc))
    )
    assert second["added"] == 0
    assert second["updated"] == 2
    assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 2

    # Full import first, then a seven-day overlap around the recorded sync.
    assert calls[0] is None
    assert calls[1] == datetime.fromisoformat(first["last_sync"]) - timedelta(days=7)
    conn.close()


def test_sync_does_not_lose_feedback(tmp_path):
    conn = _connection(tmp_path)

    async def fetch(after):
        return [_row(1)]

    asyncio.run(
        sync(conn, fetch=fetch, now=datetime(2026, 12, 9, 12, tzinfo=timezone.utc))
    )
    db.upsert_feedback(conn, 1, 5, "felt good", "2026-12-09T10:00:00Z")

    asyncio.run(
        sync(conn, fetch=fetch, now=datetime(2026, 12, 10, 12, tzinfo=timezone.utc))
    )

    feedback = conn.execute(
        "SELECT rpe, note FROM feedback WHERE activity_id = 1"
    ).fetchone()
    assert feedback is not None
    assert feedback["rpe"] == 5
    assert feedback["note"] == "felt good"
    conn.close()


def test_sync_failure_keeps_last_sync(tmp_path):
    conn = _connection(tmp_path)

    async def working_fetch(after):
        return [_row(1)]

    first = asyncio.run(
        sync(
            conn,
            fetch=working_fetch,
            now=datetime(2026, 12, 9, 12, tzinfo=timezone.utc),
        )
    )
    previous = db.get_state(conn, "last_sync")
    assert previous == first["last_sync"]

    async def failing_fetch(after):
        raise StravaAPIError("401 Unauthorized", status_code=401)

    with pytest.raises(StravaAPIError):
        asyncio.run(
            sync(
                conn,
                fetch=failing_fetch,
                now=datetime(2026, 12, 10, 12, tzinfo=timezone.utc),
            )
        )

    assert db.get_state(conn, "last_sync") == previous
    assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 1
    conn.close()


def test_sync_failure_without_previous_sync_leaves_state_empty(tmp_path):
    conn = _connection(tmp_path)

    async def failing_fetch(after):
        raise StravaAPIError("429 Too Many Requests", status_code=429)

    with pytest.raises(StravaAPIError):
        asyncio.run(
            sync(
                conn,
                fetch=failing_fetch,
                now=datetime(2026, 12, 9, 12, tzinfo=timezone.utc),
            )
        )

    assert db.get_state(conn, "last_sync") is None
    conn.close()


def test_fetch_rows_paginates_with_before_until_exhausted(monkeypatch):
    oldest_first_batch = datetime(2026, 12, 8, 8, tzinfo=timezone.utc)
    first_batch = [
        _summary(3, datetime(2026, 12, 9, 8, tzinfo=timezone.utc)),
        _summary(2, oldest_first_batch),
    ]
    second_batch = [
        _summary(1, datetime(2026, 12, 1, 8, tzinfo=timezone.utc)),
        _summary(2, oldest_first_batch),  # duplicate across batches
    ]
    calls = _install_fake_client(
        monkeypatch, [(first_batch, False), (second_batch, True)]
    )
    after = datetime(2026, 1, 1, 8, tzinfo=timezone.utc)

    rows = asyncio.run(fetch_rows(object(), after))

    assert [row.id for row in rows] == [3, 2, 1]
    assert len(calls) == 2
    assert calls[0]["after"] == after
    assert calls[0]["before"] is None
    assert calls[1]["after"] == after
    assert calls[1]["before"] == oldest_first_batch
    assert calls[1]["max_activities"] is None


def test_fetch_rows_empty_first_batch_stops(monkeypatch):
    calls = _install_fake_client(monkeypatch, [([], True)])

    rows = asyncio.run(fetch_rows(object(), None))

    assert rows == []
    assert len(calls) == 1


def test_fetch_rows_stops_when_before_does_not_move(monkeypatch):
    same_date = datetime(2026, 12, 8, 8, tzinfo=timezone.utc)
    first_batch = [_summary(2, same_date)]
    second_batch = [_summary(1, same_date)]
    calls = _install_fake_client(
        monkeypatch, [(first_batch, False), (second_batch, False)]
    )

    rows = asyncio.run(fetch_rows(object(), None))

    assert [row.id for row in rows] == [2, 1]
    assert len(calls) == 2


def test_sync_serialises_concurrent_calls(tmp_path):
    conn = _connection(tmp_path)
    active = 0
    max_active = 0

    async def fetch(after):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        try:
            await asyncio.sleep(0.01)
            return [_row(1)]
        finally:
            active -= 1

    async def run_twice():
        return await asyncio.gather(
            sync(conn, fetch=fetch, now=datetime(2026, 12, 9, 12, tzinfo=timezone.utc)),
            sync(conn, fetch=fetch, now=datetime(2026, 12, 9, 12, tzinfo=timezone.utc)),
        )

    results = asyncio.run(run_twice())

    assert max_active == 1
    assert results[0]["added"] == 1
    assert results[1]["added"] == 0
    assert results[1]["updated"] == 1
    conn.close()
