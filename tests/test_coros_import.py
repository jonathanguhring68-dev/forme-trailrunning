from datetime import date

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
