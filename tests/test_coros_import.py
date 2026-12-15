from datetime import date
from pathlib import Path

from strava_forme import coros_import, db

NOW = "2026-12-14T10:00:00+00:00"


def _fake_call(name, text):
    def call(tool, arguments=None):
        if tool == name:
            return text
        raise AssertionError(f"unexpected tool {tool}")
    return call


def test_upsert_coros_daily_merges_partial_rows(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    db.upsert_coros_daily(conn, [{"day": "2026-12-14", "sleep_score": 80, "hrv": 70.0}], NOW)
    db.upsert_coros_daily(conn, [{"day": "2026-12-14", "resting_hr": 50.0}], NOW)

    row = db.get_coros_day(conn, "2026-12-14")
    assert row["sleep_score"] == 80
    assert row["hrv"] == 70.0
    assert row["resting_hr"] == 50.0
    conn.close()


def test_import_metrics_merges_tools_and_survives_one_failure(tmp_path, monkeypatch):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    texts = {
        "querySleepOverview": "Sleep Overview\n========================\n\n2026-12-14\nSleep Score: 80\nDaily Sleep: 8h 00min (incl. naps)\nMain Sleep (asleep): 8h 00min\nDeep Sleep Ratio: 20%\nLight Sleep Ratio: 50%\nREM Ratio: 20%\nAwake Ratio: 10%\nAwake Time: 30 min\nAwake Count (>5 min): 2\nNaps Total: 0 min",
        "queryRestingHeartRate": "Resting Heart Rate\n========================\n\n2026-12-14: 50 bpm",
        "queryRecoveryStatus": "Recovery Status\n========================\n\nRecovery: 100%\nLevel: Fresh\nEstimated Full Recovery: 0h",
    }

    def call(tool, arguments=None):
        if tool in texts:
            return texts[tool]
        raise coros_import.CorosError("not available in test")

    result = coros_import.import_metrics(conn, call, today=date(2026, 12, 14), days=1)

    row = db.get_coros_day(conn, "2026-12-14")
    assert row["sleep_score"] == 80
    assert row["resting_hr"] == 50.0
    assert row["recovery_pct"] == 100.0
    assert result["errors"]
    conn.close()


def test_import_schedule_creates_and_updates(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    schedule = (Path(__file__).parent / "fixtures" / "coros" / "schedule.txt").read_text()

    def call(tool, arguments=None):
        if tool == "queryTrainingSchedule":
            return schedule
        if tool == "queryTrainingPlanDetails":
            return (Path(__file__).parent / "fixtures" / "coros" / "plan_details.txt").read_text()
        raise coros_import.CorosError("unexpected")

    result = coros_import.import_schedule(conn, call, today=date(2026, 12, 14))

    row = conn.execute("SELECT * FROM planned_sessions WHERE source='coros'").fetchone()
    assert row["external_id"] == "463693016610291715:307"
    assert row["day"] == "2026-12-15"
    assert row["duration_s"] == 3420
    assert row["planned_load"] == 160.0
    assert row["sport"] == "Run"
    assert result["created"] == 1
    conn.close()


def test_reimport_preserves_local_edit_and_deletion(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    schedule = (Path(__file__).parent / "fixtures" / "coros" / "schedule.txt").read_text()

    def call(tool, arguments=None):
        return schedule if tool == "queryTrainingSchedule" else (Path(__file__).parent / "fixtures" / "coros" / "plan_details.txt").read_text()

    coros_import.import_schedule(conn, call, today=date(2026, 12, 14))
    row = conn.execute("SELECT * FROM planned_sessions").fetchone()
    db.update_planned_session(conn, row["id"], {"name": "Ma séance"}, NOW)

    coros_import.import_schedule(conn, call, today=date(2026, 12, 14))
    stored = db.get_planned_session(conn, row["id"])
    assert stored["name"] == "Ma séance"
    assert stored["edited"] == 1
    conn.close()


def test_missing_removed_schedule_row_is_hidden(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    now = "2026-12-14T10:00:00+00:00"
    conn.execute(
        "INSERT INTO planned_sessions (source, external_id, day, sport, name, created_at, updated_at) "
        "VALUES ('coros', 'p:1', '2026-12-15', 'Run', 'Ancienne', ?, ?)",
        (now, now),
    )
    conn.commit()

    def call(tool, arguments=None):
        return "Training Schedule\n========================\n"

    result = coros_import.import_schedule(conn, call, today=date(2026, 12, 14))

    assert result["hidden"] == 1
    assert db.get_planned_sessions(conn, "2026-12-14", "2026-12-20") == []
    conn.close()


def test_plan_details_uses_start_day_end_day_and_ride_sport(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    schedule = (Path(__file__).parent / "fixtures" / "coros" / "schedule.txt").read_text()
    schedule += (
        "\n2026-12-17\nSynthetic Ride\n"
        "Plan ID: 463693016610291715\nidInPlan: 308\n"
        "Distance: 40 km\nEstimated Time: 1:00:00\nLoad: 80 TL\n"
    )
    plan_arguments = []

    def call(tool, arguments=None):
        if tool == "queryTrainingSchedule":
            return schedule
        if tool == "queryTrainingPlanDetails":
            plan_arguments.append(arguments)
            return (Path(__file__).parent / "fixtures" / "coros" / "plan_details.txt").read_text()
        raise coros_import.CorosError("unexpected")

    result = coros_import.import_schedule(conn, call, today=date(2026, 12, 14))

    assert plan_arguments == [
        {"planId": "463693016610291715", "startDay": "20261214", "endDay": "20270110"}
    ]
    ride = conn.execute(
        "SELECT * FROM planned_sessions WHERE day = '2026-12-17'"
    ).fetchone()
    assert ride["sport"] == "Ride"
    assert result["created"] == 2
    conn.close()


def test_rows_without_id_in_plan_are_skipped_with_error(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    schedule = (
        "Training Schedule\n========================\n\n"
        "2026-12-15\nNo id one\nPlan ID: 463693016610291715\n"
        "Distance: 5 km\nEstimated Time: 30:00\nLoad: 50 TL\n\n"
        "2026-12-16\nNo id two\nDistance: 6 km\n"
        "Estimated Time: 35:00\nLoad: 60 TL\n"
    )

    def call(tool, arguments=None):
        if tool == "queryTrainingSchedule":
            return schedule
        return (Path(__file__).parent / "fixtures" / "coros" / "plan_details.txt").read_text()

    result = coros_import.import_schedule(conn, call, today=date(2026, 12, 14))

    assert result["created"] == 0
    assert result["seen"] == 0
    assert any("idInPlan" in error for error in result["errors"])
    assert conn.execute("SELECT * FROM planned_sessions").fetchall() == []
    conn.close()


def test_standalone_row_without_plan_id_is_kept(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    schedule = (
        "Training Schedule\n========================\n\n"
        "2026-12-15\nSolo thing\nidInPlan: 42\n"
        "Distance: 5 km\nEstimated Time: 30:00\nLoad: 50 TL\n"
    )

    result = coros_import.import_schedule(
        conn, lambda tool, arguments=None: schedule, today=date(2026, 12, 14)
    )

    row = conn.execute("SELECT * FROM planned_sessions").fetchone()
    assert result["created"] == 1
    assert row["sport"] == "Autre"
    conn.close()


def test_schedule_failure_does_not_hide_rows(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    schedule = (Path(__file__).parent / "fixtures" / "coros" / "schedule.txt").read_text()

    def call(tool, arguments=None):
        if tool == "queryTrainingSchedule":
            return schedule
        return (Path(__file__).parent / "fixtures" / "coros" / "plan_details.txt").read_text()

    coros_import.import_schedule(conn, call, today=date(2026, 12, 14))

    def failing_call(tool, arguments=None):
        raise coros_import.CorosError("schedule boom")

    result = coros_import.import_schedule(conn, failing_call, today=date(2026, 12, 14))

    assert result["errors"]
    assert result["hidden"] == 0
    assert len(db.get_planned_sessions(conn, "2026-12-14", "2026-12-20")) == 1
    conn.close()


def test_hide_excludes_edited_manual_deleted_and_outside_window(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    schedule = (Path(__file__).parent / "fixtures" / "coros" / "schedule.txt").read_text()

    def call(tool, arguments=None):
        if tool == "queryTrainingSchedule":
            return schedule
        return (Path(__file__).parent / "fixtures" / "coros" / "plan_details.txt").read_text()

    coros_import.import_schedule(conn, call, today=date(2026, 12, 14))
    edited = conn.execute("SELECT * FROM planned_sessions").fetchone()
    db.update_planned_session(conn, edited["id"], {"name": "Edited"}, NOW)
    manual_id = db.insert_planned_session(
        conn, {"day": "2026-12-16", "sport": "Run", "name": "Manual"}, NOW
    )
    for external_id, day, deleted in [
        ("old:9", "2026-01-01", 0),
        ("gone:1", "2026-12-16", 1),
        ("gone:2", "2026-12-17", 0),
    ]:
        conn.execute(
            "INSERT INTO planned_sessions "
            "(source, external_id, day, sport, name, created_at, updated_at, deleted) "
            "VALUES ('coros', ?, ?, 'Run', 'Row', ?, ?, ?)",
            (external_id, day, NOW, NOW, deleted),
        )
    conn.commit()

    def empty_call(tool, arguments=None):
        return "Training Schedule\n========================\n"

    result = coros_import.import_schedule(conn, empty_call, today=date(2026, 12, 14))

    assert result["hidden"] == 1
    assert db.get_planned_session(conn, edited["id"])["deleted"] == 0
    assert db.get_planned_session(conn, manual_id)["deleted"] == 0
    by_external = {
        row["external_id"]: row
        for row in conn.execute("SELECT * FROM planned_sessions WHERE external_id IS NOT NULL")
    }
    assert by_external["old:9"]["deleted"] == 0
    assert by_external["gone:1"]["deleted"] == 1
    assert by_external["gone:2"]["deleted"] == 1
    conn.close()


def test_reimport_without_changes_counts_no_update(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)
    schedule = (Path(__file__).parent / "fixtures" / "coros" / "schedule.txt").read_text()

    def call(tool, arguments=None):
        if tool == "queryTrainingSchedule":
            return schedule
        return (Path(__file__).parent / "fixtures" / "coros" / "plan_details.txt").read_text()

    coros_import.import_schedule(conn, call, today=date(2026, 12, 14))
    before = conn.execute("SELECT * FROM planned_sessions").fetchone()

    result = coros_import.import_schedule(conn, call, today=date(2026, 12, 14))

    after = db.get_planned_session(conn, before["id"])
    assert result["created"] == 0
    assert result["updated"] == 0
    assert after["updated_at"] == before["updated_at"]
    conn.close()


def test_import_all_writes_last_sync_on_partial_success(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)

    def call(tool, arguments=None):
        if tool == "queryRecoveryStatus":
            return "Recovery Status\n========================\n\nRecovery: 90%\nLevel: Good\nEstimated Full Recovery: 4h"
        raise coros_import.CorosError("not available in test")

    result = coros_import.import_all(conn, call, today=date(2026, 12, 14))

    assert result["ok"] is True
    assert result["synced_at"] is not None
    assert result["metrics"]["days"] == 1
    assert db.get_state(conn, "coros_last_sync") == result["synced_at"]
    assert not db.get_state(conn, "coros_last_error")
    conn.close()


def test_import_all_writes_last_error_when_every_call_fails(tmp_path):
    conn = db.connect(tmp_path / "test.sqlite")
    db.init_db(conn)

    def call(tool, arguments=None):
        raise coros_import.CorosError("session expired")

    result = coros_import.import_all(conn, call, today=date(2026, 12, 14))

    assert result["ok"] is False
    assert result["synced_at"] is None
    assert "session expired" in result["error"]
    assert db.get_state(conn, "coros_last_sync") is None
    assert "session expired" in db.get_state(conn, "coros_last_error")
    conn.close()
