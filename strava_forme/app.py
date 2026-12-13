"""FastAPI application exposing Strava Forme state, sync, and feedback."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from strava_mcp.client import StravaAPIError

from strava_forme import autosync, config, db, notify, state, sync

STATIC_DIR = Path(__file__).parent / "static"


def _notify_new_activity(conn) -> None:
    """Notify about the newest activity after a sync that added rows.

    The sync result does not list new ids, so we use the newest activity by
    ``start_date_local`` (tie-broken by id): a full import can add older
    history, but the activity worth rating is still the most recent one.
    Best-effort: a notifier failure must never change the sync response.
    """
    try:
        row = conn.execute(
            "SELECT id, name FROM activities "
            "ORDER BY start_date_local DESC, id DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return
        name = row["name"] or "Sortie"
        app.state.notify(
            "Nouvelle sortie",
            f"{name} — note ton RPE",
            f"http://localhost:8765/?rpe={row['id']}",
        )
    except Exception:
        pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Create the SQLite schema once so a fresh install works immediately.

    ``launchd`` starts uvicorn against an empty data directory; per-request
    connections still go through ``get_conn`` and the schema is idempotent.
    Also starts the background Strava sync unless it is disabled.
    """
    conn = db.connect()
    try:
        db.init_db(conn)
    finally:
        conn.close()

    if config.auto_sync_enabled():
        app.state.auto_sync_task = asyncio.create_task(
            autosync.run(
                config.SYNC_INTERVAL_S,
                fetch=app.state.sync_fetch,
                on_added=_notify_new_activity,
            )
        )
    else:
        app.state.auto_sync_task = None

    try:
        yield
    finally:
        task = app.state.auto_sync_task
        if task is not None:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task


app = FastAPI(lifespan=lifespan)
app.state.sync_fetch = None
app.state.auto_sync_task = None
# Injectable for tests: replace with a no-op so no desktop notification pops.
app.state.notify = notify.notify
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


async def get_conn():
    conn = db.connect()
    try:
        yield conn
    finally:
        conn.close()


@app.get("/", include_in_schema=False)
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


class FeedbackPayload(BaseModel):
    activity_id: int
    rpe: int = Field(ge=0, le=10)
    sleep: int | None = Field(default=None, ge=1, le=5)
    fatigue: int | None = Field(default=None, ge=1, le=5)
    soreness: int | None = Field(default=None, ge=1, le=5)
    stress: int | None = Field(default=None, ge=1, le=5)
    mood: int | None = Field(default=None, ge=1, le=5)
    note: str | None = None


@app.get("/api/state")
async def get_state(
    days: int = Query(default=730, ge=366, le=3650), conn=Depends(get_conn)
) -> dict[str, Any]:
    # ge=366 keeps week/month KPIs, the 7-day pending window and the client-side
    # current-year KPI covered even on a leap year.
    return state.build_state(conn, days=days)


@app.get("/api/pending")
async def get_pending(conn=Depends(get_conn)) -> dict[str, Any]:
    result = state.build_state(conn)
    return {"pending": result["pending"]}


@app.get("/api/activities/{activity_id}")
async def get_activity_detail(
    activity_id: int, conn=Depends(get_conn)
) -> dict[str, Any]:
    detail = state.build_activity_detail(conn, activity_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="Activity not found")
    return detail


@app.post("/api/sync")
async def post_sync(conn=Depends(get_conn)) -> dict[str, Any]:
    if sync.is_syncing():
        raise HTTPException(status_code=409, detail="Sync already in progress")
    try:
        result = await sync.sync(conn, fetch=app.state.sync_fetch)
    except StravaAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    if result.get("added", 0) > 0:
        _notify_new_activity(conn)
    return result


@app.post("/api/feedback", status_code=201)
async def post_feedback(
    payload: FeedbackPayload, conn=Depends(get_conn)
) -> dict[str, Any]:
    row = conn.execute(
        "SELECT day FROM activities WHERE id = ?",
        (payload.activity_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Activity not found")

    now = datetime.now(timezone.utc).isoformat()
    wellness_values = {
        "sleep": payload.sleep,
        "fatigue": payload.fatigue,
        "soreness": payload.soreness,
        "stress": payload.stress,
        "mood": payload.mood,
        "note": payload.note,
    }
    db.save_feedback_and_wellness(
        conn,
        activity_id=payload.activity_id,
        rpe=payload.rpe,
        note=payload.note,
        day=row["day"],
        wellness_values=wellness_values,
        now=now,
    )
    return {"ok": True, "activity_id": payload.activity_id}
