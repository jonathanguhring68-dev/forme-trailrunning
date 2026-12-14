#!/usr/bin/env python3
"""Fill route polylines for activities imported before the column existed.

Stops nothing by itself: stop the launchd service first, run this, then
reinstall the service (see README, « Remplir les tracés »).
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from strava_forme import backfill, db  # noqa: E402  (after sys.path setup)


def main() -> int:
    conn = db.connect()
    try:
        db.init_db(conn)
        result = asyncio.run(backfill.backfill(conn))
        print(
            "Import terminé : "
            f"{result.get('added', 0)} ajoutée(s), "
            f"{result.get('updated', 0)} mise(s) à jour."
        )
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
