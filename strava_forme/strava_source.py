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
    )


def default_context() -> StdioStravaAuthContext:
    """Build the single-user auth context used by the stdio app."""
    return StdioStravaAuthContext()


async def fetch_rows(
    context: StravaAuthContext, after: datetime | None
) -> list[ActivityRow]:
    """Fetch every activity since ``after`` (``None`` means a full import)."""
    async with StravaClient(context) as client:
        activities, _ = await client.get_activities(after=after, max_activities=None)
    return [to_row(activity) for activity in activities]
