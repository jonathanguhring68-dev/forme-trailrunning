import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from strava_forme import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS activities (
  id INTEGER PRIMARY KEY, day TEXT NOT NULL, start_date TEXT NOT NULL,
  start_date_local TEXT NOT NULL, name TEXT, sport TEXT NOT NULL,
  distance_m REAL NOT NULL DEFAULT 0, moving_time_s INTEGER NOT NULL DEFAULT 0,
  elapsed_time_s INTEGER NOT NULL DEFAULT 0, elevation_m REAL NOT NULL DEFAULT 0,
  suffer_score INTEGER, average_hr REAL, summary_polyline TEXT, raw_json TEXT);
CREATE INDEX IF NOT EXISTS idx_activities_day ON activities(day);
CREATE TABLE IF NOT EXISTS feedback (
  activity_id INTEGER PRIMARY KEY REFERENCES activities(id) ON DELETE CASCADE,
  rpe INTEGER NOT NULL CHECK (rpe BETWEEN 0 AND 10), note TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS wellness_day (
  day TEXT PRIMARY KEY, sleep INTEGER, fatigue INTEGER, soreness INTEGER,
  stress INTEGER, mood INTEGER, note TEXT,
  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS planned_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL,
  external_id TEXT,
  day TEXT NOT NULL,
  start_time TEXT,
  sport TEXT NOT NULL,
  name TEXT,
  duration_s INTEGER,
  distance_m REAL,
  elevation_m REAL,
  target_rpe INTEGER,
  planned_load REAL,
  note TEXT,
  raw_json TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  edited INTEGER NOT NULL DEFAULT 0,
  deleted INTEGER NOT NULL DEFAULT 0,
  UNIQUE(source, external_id)
);
CREATE INDEX IF NOT EXISTS idx_planned_day ON planned_sessions(day);
CREATE TABLE IF NOT EXISTS sync_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS coros_daily (
  day TEXT PRIMARY KEY,
  sleep_total_s INTEGER,
  sleep_score INTEGER,
  sleep_deep_s INTEGER,
  sleep_light_s INTEGER,
  sleep_rem_s INTEGER,
  sleep_awake_s INTEGER,
  sleep_awake_count INTEGER,
  sleep_naps_s INTEGER,
  sleep_window TEXT,
  hrv REAL,
  hrv_baseline REAL,
  hrv_range_low REAL,
  hrv_range_high REAL,
  resting_hr REAL,
  stress REAL,
  recovery_pct REAL,
  recovery_level TEXT,
  recovery_full_s INTEGER,
  training_load_short REAL,
  training_load_long REAL,
  load_ratio REAL,
  training_comment TEXT,
  vo2max REAL,
  threshold_pace TEXT,
  steps INTEGER,
  calories INTEGER,
  exercise_s INTEGER,
  raw_json TEXT,
  fetched_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_coros_daily_day ON coros_daily(day);
"""

_ACTIVITY_COLUMNS = [
    "id",
    "day",
    "start_date",
    "start_date_local",
    "name",
    "sport",
    "distance_m",
    "moving_time_s",
    "elapsed_time_s",
    "elevation_m",
    "suffer_score",
    "average_hr",
    "summary_polyline",
    "raw_json",
]

_UPSERT_ACTIVITY_SQL = """
INSERT INTO activities (
  id, day, start_date, start_date_local, name, sport,
  distance_m, moving_time_s, elapsed_time_s, elevation_m,
  suffer_score, average_hr, summary_polyline, raw_json
) VALUES (
  :id, :day, :start_date, :start_date_local, :name, :sport,
  :distance_m, :moving_time_s, :elapsed_time_s, :elevation_m,
  :suffer_score, :average_hr, :summary_polyline, :raw_json
)
ON CONFLICT(id) DO UPDATE SET
  day=excluded.day,
  start_date=excluded.start_date,
  start_date_local=excluded.start_date_local,
  name=excluded.name,
  sport=excluded.sport,
  distance_m=excluded.distance_m,
  moving_time_s=excluded.moving_time_s,
  elapsed_time_s=excluded.elapsed_time_s,
  elevation_m=excluded.elevation_m,
  suffer_score=excluded.suffer_score,
  average_hr=excluded.average_hr,
  summary_polyline=excluded.summary_polyline,
  raw_json=excluded.raw_json
"""


def connect(path: str | Path | None = None) -> sqlite3.Connection:
    db_path = Path(path) if path is not None else config.DB_PATH
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def _migrate(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(activities)")}
    if "summary_polyline" not in columns:
        conn.execute("ALTER TABLE activities ADD COLUMN summary_polyline TEXT")


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    _migrate(conn)
    conn.commit()


def upsert_activities(conn: sqlite3.Connection, rows: list[dict]) -> int:
    if not rows:
        return 0
    conn.executemany(_UPSERT_ACTIVITY_SQL, rows)
    conn.commit()
    return len(rows)


def get_activities(
    conn: sqlite3.Connection, since_day: str | None = None
) -> list[sqlite3.Row]:
    if since_day is None:
        cur = conn.execute(
            "SELECT * FROM activities ORDER BY start_date_local ASC, id ASC"
        )
    else:
        cur = conn.execute(
            "SELECT * FROM activities WHERE day >= ? ORDER BY start_date_local ASC, id ASC",
            (since_day,),
        )
    return cur.fetchall()


def get_activity(
    conn: sqlite3.Connection, activity_id: int
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM activities WHERE id = ?", (activity_id,)
    ).fetchone()


def get_feedback(conn: sqlite3.Connection) -> dict[int, dict]:
    rows = conn.execute(
        "SELECT activity_id, rpe, note, created_at, updated_at FROM feedback"
    ).fetchall()
    return {row["activity_id"]: dict(row) for row in rows}


def upsert_feedback(
    conn: sqlite3.Connection,
    activity_id: int,
    rpe: int,
    note: str | None,
    now: str,
) -> None:
    conn.execute(
        """
        INSERT INTO feedback (activity_id, rpe, note, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(activity_id) DO UPDATE SET
          rpe=excluded.rpe,
          note=excluded.note,
          updated_at=excluded.updated_at
        """,
        (activity_id, rpe, note, now, now),
    )
    conn.commit()


def upsert_wellness(
    conn: sqlite3.Connection, day: str, values: dict, now: str
) -> None:
    conn.execute(
        """
        INSERT INTO wellness_day (
          day, sleep, fatigue, soreness, stress, mood, note, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(day) DO UPDATE SET
          sleep=excluded.sleep,
          fatigue=excluded.fatigue,
          soreness=excluded.soreness,
          stress=excluded.stress,
          mood=excluded.mood,
          note=excluded.note,
          updated_at=excluded.updated_at
        """,
        (
            day,
            values.get("sleep"),
            values.get("fatigue"),
            values.get("soreness"),
            values.get("stress"),
            values.get("mood"),
            values.get("note"),
            now,
            now,
        ),
    )
    conn.commit()


def get_wellness(conn: sqlite3.Connection, since_day: str) -> dict[str, dict]:
    rows = conn.execute(
        """
        SELECT day, sleep, fatigue, soreness, stress, mood, note, created_at, updated_at
        FROM wellness_day
        WHERE day >= ?
        ORDER BY day ASC
        """,
        (since_day,),
    ).fetchall()
    return {row["day"]: dict(row) for row in rows}


def get_wellness_day(conn: sqlite3.Connection, day: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM wellness_day WHERE day = ?", (day,)
    ).fetchone()
    return dict(row) if row is not None else None


_COROS_DAILY_COLUMNS = [
    "day",
    "sleep_total_s",
    "sleep_score",
    "sleep_deep_s",
    "sleep_light_s",
    "sleep_rem_s",
    "sleep_awake_s",
    "sleep_awake_count",
    "sleep_naps_s",
    "sleep_window",
    "hrv",
    "hrv_baseline",
    "hrv_range_low",
    "hrv_range_high",
    "resting_hr",
    "stress",
    "recovery_pct",
    "recovery_level",
    "recovery_full_s",
    "training_load_short",
    "training_load_long",
    "load_ratio",
    "training_comment",
    "vo2max",
    "threshold_pace",
    "steps",
    "calories",
    "exercise_s",
    "raw_json",
    "fetched_at",
]

_COROS_DAILY_DATA_COLUMNS = [
    column
    for column in _COROS_DAILY_COLUMNS
    if column not in ("day", "fetched_at")
]


def get_coros_day(conn: sqlite3.Connection, day: str) -> dict | None:
    row = conn.execute(
        "SELECT * FROM coros_daily WHERE day = ?", (day,)
    ).fetchone()
    return dict(row) if row is not None else None


def get_coros_days(conn: sqlite3.Connection, since_day: str) -> dict[str, dict]:
    rows = conn.execute(
        """
        SELECT * FROM coros_daily
        WHERE day >= ?
        ORDER BY day ASC
        """,
        (since_day,),
    ).fetchall()
    return {row["day"]: dict(row) for row in rows}


def get_coros_sleep_scores(
    conn: sqlite3.Connection, since_day: str
) -> dict[str, float | int | None]:
    """Return ``{day: sleep_score}`` without loading full rows (incl. raw_json)."""
    rows = conn.execute(
        """
        SELECT day, sleep_score FROM coros_daily
        WHERE day >= ?
        ORDER BY day ASC
        """,
        (since_day,),
    ).fetchall()
    return {row["day"]: row["sleep_score"] for row in rows}


def upsert_coros_daily(
    conn: sqlite3.Connection, rows: list[dict], now: str
) -> None:
    if not rows:
        return
    for row in rows:
        day = row.get("day") if isinstance(row, dict) else None
        if not day:
            continue
        columns = [
            column for column in _COROS_DAILY_DATA_COLUMNS if column in row
        ]
        insert_columns = ["day", *columns, "fetched_at"]
        placeholders = ", ".join("?" for _ in insert_columns)
        assignments = [
            f"{column} = COALESCE(excluded.{column}, coros_daily.{column})"
            for column in columns
        ]
        assignments.append("fetched_at = excluded.fetched_at")
        params = [day, *[row[column] for column in columns], now]
        conn.execute(
            f"""
            INSERT INTO coros_daily ({", ".join(insert_columns)})
            VALUES ({placeholders})
            ON CONFLICT(day) DO UPDATE SET {", ".join(assignments)}
            """,
            params,
        )
    conn.commit()


_PLANNED_FIELDS = [
    "day",
    "start_time",
    "sport",
    "name",
    "duration_s",
    "distance_m",
    "elevation_m",
    "target_rpe",
    "note",
]


def get_planned_sessions(
    conn: sqlite3.Connection, since_day: str, until_day: str
) -> list[sqlite3.Row]:
    return conn.execute(
        """
        SELECT * FROM planned_sessions
        WHERE deleted = 0 AND day BETWEEN ? AND ?
        ORDER BY day ASC, start_time ASC, id ASC
        """,
        (since_day, until_day),
    ).fetchall()


def get_planned_session(
    conn: sqlite3.Connection, session_id: int
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM planned_sessions WHERE id = ?", (session_id,)
    ).fetchone()


def insert_planned_session(
    conn: sqlite3.Connection, values: dict, now: str
) -> int:
    cur = conn.execute(
        """
        INSERT INTO planned_sessions (
          source, external_id, day, start_time, sport, name,
          duration_s, distance_m, elevation_m, target_rpe, note,
          created_at, updated_at, edited, deleted
        ) VALUES ('manual', NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0)
        """,
        (
            values.get("day"),
            values.get("start_time"),
            values.get("sport"),
            values.get("name"),
            values.get("duration_s"),
            values.get("distance_m"),
            values.get("elevation_m"),
            values.get("target_rpe"),
            values.get("note"),
            now,
            now,
        ),
    )
    conn.commit()
    return cur.lastrowid


def update_planned_session(
    conn: sqlite3.Connection, session_id: int, values: dict, now: str
) -> bool:
    row = conn.execute(
        "SELECT source FROM planned_sessions WHERE id = ?", (session_id,)
    ).fetchone()
    if row is None:
        return False
    assignments = [f"{field} = ?" for field in _PLANNED_FIELDS if field in values]
    params = [values[field] for field in _PLANNED_FIELDS if field in values]
    assignments.append("updated_at = ?")
    params.append(now)
    if row["source"] == "coros":
        assignments.append("edited = 1")
    params.append(session_id)
    conn.execute(
        f"UPDATE planned_sessions SET {', '.join(assignments)} WHERE id = ?",
        params,
    )
    conn.commit()
    return True


def delete_planned_session(conn: sqlite3.Connection, session_id: int) -> bool:
    row = conn.execute(
        "SELECT source FROM planned_sessions WHERE id = ?", (session_id,)
    ).fetchone()
    if row is None:
        return False
    if row["source"] == "manual":
        conn.execute("DELETE FROM planned_sessions WHERE id = ?", (session_id,))
    else:
        conn.execute(
            "UPDATE planned_sessions SET deleted = 1, updated_at = ? WHERE id = ?",
            (datetime.now(timezone.utc).isoformat(), session_id),
        )
    conn.commit()
    return True


def get_state(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute(
        "SELECT value FROM sync_state WHERE key = ?", (key,)
    ).fetchone()
    if row is None:
        return None
    return row["value"]


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        """
        INSERT INTO sync_state (key, value) VALUES (?, ?)
        ON CONFLICT(key) DO UPDATE SET value=excluded.value
        """,
        (key, value),
    )
    conn.commit()


def save_feedback_and_wellness(
    conn: sqlite3.Connection,
    activity_id: int,
    rpe: int,
    note: str | None,
    day: str,
    wellness_values: dict,
    now: str,
) -> None:
    """Persist feedback and the day's wellness in a single transaction."""
    conn.execute(
        """
        INSERT INTO feedback (activity_id, rpe, note, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(activity_id) DO UPDATE SET
          rpe=excluded.rpe,
          note=COALESCE(excluded.note, note),
          updated_at=excluded.updated_at
        """,
        (activity_id, rpe, note, now, now),
    )
    conn.execute(
        """
        INSERT INTO wellness_day (
          day, sleep, fatigue, soreness, stress, mood, note, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(day) DO UPDATE SET
          sleep=COALESCE(excluded.sleep, sleep),
          fatigue=COALESCE(excluded.fatigue, fatigue),
          soreness=COALESCE(excluded.soreness, soreness),
          stress=COALESCE(excluded.stress, stress),
          mood=COALESCE(excluded.mood, mood),
          note=COALESCE(excluded.note, note),
          updated_at=excluded.updated_at
        """,
        (
            day,
            wellness_values.get("sleep"),
            wellness_values.get("fatigue"),
            wellness_values.get("soreness"),
            wellness_values.get("stress"),
            wellness_values.get("mood"),
            wellness_values.get("note"),
            now,
            now,
        ),
    )
    conn.commit()
