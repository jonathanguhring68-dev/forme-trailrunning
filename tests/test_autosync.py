import asyncio
from contextlib import suppress
from datetime import datetime, timedelta, timezone

import pytest

from strava_forme import autosync, db
from strava_forme.strava_source import ActivityRow

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=timezone.utc)


class _FakeConn:
    def close(self):
        pass


class _Stop(Exception):
    pass


async def _run_once(coro_fn, interval_s, import_fn, sleep):
    """Run one loop iteration (until the second wait), then stop the task."""
    waits = 0

    async def limited_sleep(seconds):
        nonlocal waits
        await sleep(seconds)
        waits += 1
        if waits >= 2:
            raise _Stop

    task = asyncio.create_task(coro_fn(interval_s, import_fn, sleep=limited_sleep))
    try:
        with suppress(_Stop):
            await task
    finally:
        if not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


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
        summary_polyline=None,
    )


def test_next_delay_without_last_sync_is_immediate():
    assert autosync.next_delay(NOW, None, 86400) == 0.0


def test_next_delay_waits_the_remaining_interval():
    last = (NOW - timedelta(hours=1)).isoformat()
    assert autosync.next_delay(NOW, last, 86400) == pytest.approx(82800)


def test_next_delay_is_zero_when_overdue_or_unreadable():
    old = (NOW - timedelta(days=2)).isoformat()
    assert autosync.next_delay(NOW, old, 86400) == 0.0
    assert autosync.next_delay(NOW, "not-a-date", 86400) == 0.0


def test_next_delay_accepts_naive_iso():
    last = (NOW.replace(tzinfo=None) - timedelta(hours=2)).isoformat()
    assert autosync.next_delay(NOW, last, 86400) == pytest.approx(79200)


def test_run_syncs_immediately_then_waits_interval(tmp_path, monkeypatch):
    monkeypatch.setattr("strava_forme.config.DB_PATH", tmp_path / "auto.sqlite")
    conn = db.connect()
    db.init_db(conn)
    conn.close()

    calls = []

    async def fetch(after):
        calls.append(after)
        return [_row(1)]

    delays = []

    class Stop(Exception):
        pass

    async def fake_sleep(seconds):
        delays.append(seconds)
        if len(delays) == 2:
            raise Stop

    with pytest.raises(Stop):
        asyncio.run(autosync.run(86400, fetch=fetch, sleep=fake_sleep))

    assert calls == [None]
    assert delays[0] == 0
    assert 86000 < delays[1] <= 86400
    conn = db.connect()
    assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 1
    conn.close()


def test_run_survives_fetch_errors_and_backs_off(tmp_path, monkeypatch):
    monkeypatch.setattr("strava_forme.config.DB_PATH", tmp_path / "auto.sqlite")
    conn = db.connect()
    db.init_db(conn)
    conn.close()

    async def fetch(after):
        raise RuntimeError("strava down")

    delays = []

    class Stop(Exception):
        pass

    async def fake_sleep(seconds):
        delays.append(seconds)
        if len(delays) == 2:
            raise Stop

    with pytest.raises(Stop):
        asyncio.run(autosync.run(3600, fetch=fetch, sleep=fake_sleep))

    assert delays == [0, 3600]


def test_run_coros_waits_then_imports(monkeypatch):
    events = []
    delays = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    def fake_import():
        events.append("import")
        return {"ok": True}

    last_sync = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(
        autosync.db, "get_state", lambda conn, key: last_sync
    )
    monkeypatch.setattr(autosync.db, "connect", lambda: _FakeConn())

    asyncio.run(_run_once(autosync.run_coros, 3600, fake_import, fake_sleep))
    assert events == ["import"]
    assert delays[0] > 0


def test_run_coros_survives_import_errors_and_backs_off(monkeypatch):
    events = []
    delays = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    def fake_import():
        events.append("import")
        raise RuntimeError("coros down")

    last_sync = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(
        autosync.db, "get_state", lambda conn, key: last_sync
    )
    monkeypatch.setattr(autosync.db, "connect", lambda: _FakeConn())

    asyncio.run(_run_once(autosync.run_coros, 3600, fake_import, fake_sleep))
    assert events == ["import"]
    assert delays[0] > 0
    assert delays[1] == 3600


def test_run_coros_backs_off_when_import_reports_failure(monkeypatch, caplog):
    events = []
    delays = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    def fake_import():
        events.append("import")
        return {"ok": False, "error": "session expired"}

    last_sync = datetime.now(timezone.utc).isoformat()
    monkeypatch.setattr(
        autosync.db, "get_state", lambda conn, key: last_sync
    )
    monkeypatch.setattr(autosync.db, "connect", lambda: _FakeConn())

    asyncio.run(_run_once(autosync.run_coros, 3600, fake_import, fake_sleep))
    assert events == ["import"]
    assert delays[0] > 0
    assert delays[1] == 3600
    assert "session expired" in caplog.text
