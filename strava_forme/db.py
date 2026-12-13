import sqlite3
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
CREATE TABLE IF NOT EXISTS sync_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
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
