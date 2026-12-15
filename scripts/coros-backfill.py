#!/usr/bin/env python3
"""Import COROS metrics and schedule into the local database (manual).

Unlike the background sync, this script ignores
``STRAVA_FORME_COROS_SYNC``: running it is an explicit manual request.
Stop the launchd service first, run this, then reinstall the service
(see README, « Import initial COROS »).
"""

from __future__ import annotations

import argparse
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from strava_forme import coros_import, coros_source, db  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--days",
        type=int,
        default=30,
        help="number of days of daily metrics to import (default: 30)",
    )
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days must be at least 1")

    conn = db.connect()
    try:
        db.init_db(conn)
        result = coros_import.import_all(
            conn, coros_source.call_tool, date.today(), days=args.days
        )
    finally:
        conn.close()

    metrics = result.get("metrics", {})
    schedule = result.get("schedule", {})
    print(
        "Import COROS terminé : "
        f"{metrics.get('days', 0)} jour(s) de métriques, "
        f"{schedule.get('seen', 0)} séance(s) vue(s) "
        f"({schedule.get('created', 0)} créée(s), "
        f"{schedule.get('updated', 0)} mise(s) à jour, "
        f"{schedule.get('hidden', 0)} masquée(s))."
    )
    for error in result.get("errors", []):
        print(f"Erreur COROS : {error}", file=sys.stderr)
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
