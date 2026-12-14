"""One-off full re-import to fill columns added after the initial sync."""

from __future__ import annotations

import sqlite3

from strava_forme import sync


async def backfill(conn: sqlite3.Connection, fetch=None) -> dict:
    conn.execute("DELETE FROM sync_state WHERE key = 'last_sync'")
    conn.commit()
    return await sync.sync(conn, fetch=fetch)
