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

SYNC_INTERVAL_S = int(os.environ.get("STRAVA_FORME_SYNC_INTERVAL_S", str(24 * 3600)))


def auto_sync_enabled() -> bool:
    return os.environ.get("STRAVA_FORME_AUTO_SYNC", "1") != "0"


def coros_sync_enabled() -> bool:
    return os.environ.get("STRAVA_FORME_COROS_SYNC", "1") != "0"
