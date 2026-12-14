import asyncio

from strava_forme import db
from strava_forme.backfill import backfill
from strava_forme.strava_source import ActivityRow


def _row(activity_id=1):
    return ActivityRow(
        id=activity_id,
        day="2026-12-13",
        start_date="2026-12-13T08:00:00+00:00",
        start_date_local="2026-12-13T09:00:00+01:00",
        name="Run",
        sport="Run",
        distance_m=5000.0,
        moving_time_s=1500,
        elapsed_time_s=1600,
        elevation_m=50.0,
        suffer_score=42,
        average_hr=145.0,
        summary_polyline="_p~iF~ps|U",
    )


def test_backfill_clears_cursor_and_imports_everything(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    db.set_state(conn, "last_sync", "2026-12-01T00:00:00+00:00")
    db.set_state(conn, "other", "keep")

    seen = []

    async def fetch(after):
        seen.append(after)
        return [_row(1)]

    result = asyncio.run(backfill(conn, fetch=fetch))

    assert seen == [None]
    assert result["added"] == 1
    assert db.get_state(conn, "other") == "keep"
    assert db.get_state(conn, "last_sync") is not None
    polyline = conn.execute(
        "SELECT summary_polyline FROM activities WHERE id = 1"
    ).fetchone()[0]
    assert polyline == "_p~iF~ps|U"
    conn.close()
