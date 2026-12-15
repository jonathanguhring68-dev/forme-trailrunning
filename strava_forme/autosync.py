"""Background Strava synchronisation loop.

``run`` is started once by the application lifespan. It is deliberately plain:
the only wait point is the injected ``sleep`` (``asyncio.sleep`` in production),
so tests can drive it without waiting for real time.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone

from strava_forme import db, sync

_LAST_SYNC_KEY = "last_sync"
_COROS_LAST_SYNC_KEY = "coros_last_sync"

logger = logging.getLogger(__name__)


def next_delay(now: datetime, last_sync: str | None, interval_s: float) -> float:
    """Seconds to wait before the next sync.

    No cursor (first run) or an unreadable one means "sync now". A cursor
    without a timezone is treated as UTC because ``datetime.isoformat`` of a
    naive value is what an older build may have written.
    """
    if last_sync is None:
        return 0.0
    try:
        last = datetime.fromisoformat(last_sync)
    except ValueError:
        return 0.0
    if last.tzinfo is None:
        last = last.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return max(0.0, interval_s - (now - last).total_seconds())


async def run(interval_s: float, fetch=None, on_added=None, sleep=asyncio.sleep):
    """Sync in a loop forever, waiting ``interval_s`` between successful runs.

    Every iteration reads ``last_sync`` on a short-lived connection, waits the
    remaining delay, then syncs on its own connection. A failure is logged and
    retried after a full interval; the loop never dies on a Strava error.
    """
    while True:
        conn = db.connect()
        try:
            last_sync = db.get_state(conn, _LAST_SYNC_KEY)
        finally:
            conn.close()

        await sleep(next_delay(datetime.now(timezone.utc), last_sync, interval_s))

        conn = db.connect()
        try:
            result = await sync.sync(conn, fetch=fetch)
            if on_added is not None and result.get("added", 0) > 0:
                on_added(conn)
        except Exception:
            logger.exception(
                "Background Strava sync failed; retrying in %ss", interval_s
            )
            await sleep(interval_s)
        finally:
            conn.close()


async def run_coros(interval_s: float, import_fn, sleep=asyncio.sleep):
    """Import COROS data in a loop forever, waiting ``interval_s`` between runs.

    Mirrors ``run``: every iteration reads ``coros_last_sync`` on a
    short-lived connection, waits the remaining delay, then calls the
    synchronous ``import_fn`` (which opens its own connections) via
    ``asyncio.to_thread`` so the event loop is not blocked. A failure is
    logged and retried after a full interval; the loop never dies on a
    COROS error.
    """
    while True:
        conn = db.connect()
        try:
            last_sync = db.get_state(conn, _COROS_LAST_SYNC_KEY)
        finally:
            conn.close()

        await sleep(next_delay(datetime.now(timezone.utc), last_sync, interval_s))

        try:
            result = await asyncio.to_thread(import_fn)
        except Exception:
            logger.exception(
                "Background COROS sync failed; retrying in %ss", interval_s
            )
            await sleep(interval_s)
        else:
            # ``import_all`` captures per-tool COROS failures (e.g. an expired
            # session) and reports them as ``{"ok": False, ...}`` instead of
            # raising. Without this branch ``coros_last_sync`` stays stale,
            # ``next_delay`` is 0, and the loop would hammer the COROS CLI.
            if isinstance(result, dict) and not result.get("ok"):
                detail = result.get("error")
                if not detail:
                    nested = list(result.get("errors") or [])
                    for part in ("metrics", "schedule"):
                        sub = result.get(part)
                        if isinstance(sub, dict):
                            nested.extend(sub.get("errors") or [])
                    detail = "; ".join(str(item) for item in nested)
                logger.error(
                    "Background COROS sync reported failure: %s; "
                    "retrying in %ss",
                    detail,
                    interval_s,
                )
                await sleep(interval_s)
