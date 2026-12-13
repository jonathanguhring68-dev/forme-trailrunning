import os
from pathlib import Path

DATA_DIR = Path(
    os.environ.get("STRAVA_FORME_DATA", "~/.local/share/strava-forme")
).expanduser()
DB_PATH = DATA_DIR / "strava_forme.sqlite"
FALLBACK_FACTOR = 6.0
PORT = 8765

MIN_RPE_DURATION_S = 1200
PENDING_WINDOW_DAYS = 7
PENDING_MAX = 7
