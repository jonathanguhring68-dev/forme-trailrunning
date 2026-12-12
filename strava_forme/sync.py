"""Incremental Strava synchronisation into the local SQLite cache."""

from __future__ import annotations

import asyncio
import sqlite3
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable

from strava_forme import db
from strava_forme.strava_source import (
    ActivityRow,
    default_context,
    fetch_rows,
)

FetchRows = Callable[[datetime | None], Awaitable[list[ActivityRow]]]

# A single sync at a time: two concurrent runs would double the API usage and
# race on ``last_sync``.
_SYNC_LOCK = asyncio.Lock()


def is_syncing() -> bool:
    """Return True while a sync is in progress (the module lock is held)."""
    return _SYNC_LOCK.locked()

# Re-import a week before the last sync so late edits and delayed uploads are
# caught; the activity upsert is idempotent.
_RESYNC_OVERLAP = timedelta(days=7)

_LAST_SYNC_KEY = "last_sync"


def _default_fetch(after: datetime | None) -> Awaitable[list[ActivityRow]]:
    return fetch_rows(default_context(), after)


def _to_db_row(row: ActivityRow) -> dict:
    data = asdict(row)
    # ``to_row`` only keeps the columns used by the UI; the raw Strava payload
    # is not fetched for list summaries.
    data["raw_json"] = None
    return data


def _existing_ids(conn: sqlite3.Connection) -> set[int]:
    return {row[0] for row in conn.execute("SELECT id FROM activities")}


async def sync(
    conn: sqlite3.Connection,
    fetch: FetchRows | None = None,
    now: datetime | None = None,
) -> dict:
    """Pull activities from Strava and upsert them into ``conn``.

    ``last_sync`` is only written after a successful upsert, so a failed fetch
    leaves the previous cursor (and the cache) untouched. Subjective data
    (``feedback``, ``wellness_day``) lives in other tables and is never touched
    here.
    """
    if fetch is None:
        fetch = _default_fetch

    async with _SYNC_LOCK:
        previous_sync = db.get_state(conn, _LAST_SYNC_KEY)
        after = (
            datetime.fromisoformat(previous_sync) - _RESYNC_OVERLAP
            if previous_sync is not None
            else None
        )

        rows = await fetch(after)

        existing = _existing_ids(conn)
        db.upsert_activities(conn, [_to_db_row(row) for row in rows])

        last_sync = (now or datetime.now(timezone.utc)).isoformat()
        db.set_state(conn, _LAST_SYNC_KEY, last_sync)

        incoming = {row.id for row in rows}
        added = len(incoming - existing)
        return {
            "added": added,
            "updated": len(incoming) - added,
            "last_sync": last_sync,
        }
