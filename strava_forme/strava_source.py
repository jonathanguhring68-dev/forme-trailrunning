"""Strava API source: map Strava activities onto rows stored in SQLite."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from strava_mcp.client import StravaAuthContext, StravaClient
from strava_mcp.models import SummaryActivity
from strava_mcp.stdio_auth import StdioStravaAuthContext


@dataclass(frozen=True)
class ActivityRow:
    """One Strava activity reduced to the columns the SQLite schema stores."""

    id: int
    day: str
    start_date: str
    start_date_local: str
    name: str
    sport: str
    distance_m: float
    moving_time_s: int
    elapsed_time_s: int
    elevation_m: float
    suffer_score: int | None
    average_hr: float | None
    summary_polyline: str | None = None


def _as_datetime(value: datetime | str) -> datetime:
    if isinstance(value, str):
        return datetime.fromisoformat(value)
    return value


def _iso_day(value: datetime | str) -> str:
    """Return the local calendar day of ``value`` as ``YYYY-MM-DD``."""
    return _as_datetime(value).date().isoformat()


def _iso_datetime(value: datetime | str) -> str:
    return _as_datetime(value).isoformat()


def to_row(activity: SummaryActivity) -> ActivityRow:
    """Convert a Strava ``SummaryActivity`` to a row ready for SQLite."""
    return ActivityRow(
        id=activity.id,
        day=_iso_day(activity.start_date_local),
        start_date=_iso_datetime(activity.start_date),
        start_date_local=_iso_datetime(activity.start_date_local),
        name=activity.name,
        sport=activity.type,
        distance_m=activity.distance,
        moving_time_s=activity.moving_time,
        elapsed_time_s=activity.elapsed_time,
        elevation_m=activity.total_elevation_gain,
        suffer_score=activity.suffer_score,
        average_hr=activity.average_heartrate,
        summary_polyline=(
            activity.map.summary_polyline if activity.map is not None else None
        ),
    )


def default_context() -> StdioStravaAuthContext:
    """Build the single-user auth context used by the stdio app."""
    return StdioStravaAuthContext()


def _epoch(value: datetime | str) -> float:
    """Order datetimes that may be a mix of aware ``datetime`` and ISO strings."""
    return _as_datetime(value).timestamp()


async def fetch_rows(
    context: StravaAuthContext, after: datetime | None
) -> list[ActivityRow]:
    """Fetch every activity since ``after`` (``None`` means a full import).

    ``StravaClient.get_activities`` stops after a fixed number of API calls and
    signals that with ``is_exhausted=False``; the rest of the history is only
    reachable by asking again with ``before`` set to the oldest activity seen.
    Paginate until Strava is exhausted (or a batch adds nothing), otherwise a
    full import would silently cut off older activities and ``sync`` would
    advance ``last_sync`` past them for good.
    """
    rows: list[ActivityRow] = []
    seen: set[int] = set()
    before: datetime | None = None

    async with StravaClient(context) as client:
        while True:
            activities, exhausted = await client.get_activities(
                after=after, before=before, max_activities=None
            )
            if not activities:
                break

            for activity in activities:
                if activity.id in seen:
                    continue
                seen.add(activity.id)
                rows.append(to_row(activity))

            if exhausted:
                break

            oldest = min(activities, key=lambda activity: _epoch(activity.start_date))
            next_before = _as_datetime(oldest.start_date)
            if before is not None and _epoch(next_before) >= _epoch(before):
                # ``before`` did not move backwards: the API would return the
                # same page again, so stop instead of looping forever.
                break
            before = next_before

    return rows
