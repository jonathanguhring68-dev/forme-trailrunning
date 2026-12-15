"""FastAPI application exposing Strava Forme state, sync, and feedback."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from strava_mcp.client import StravaAPIError

from strava_forme import (
    autosync,
    config,
    coros_import,
    coros_source,
    db,
    notify,
    state,
    sync,
)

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


def _run_coros_import() -> dict[str, Any]:
    """Run the full COROS import on its own short-lived connection.

    Synchronous (the COROS CLI calls block), so callers run it via
    ``asyncio.to_thread``. ``app.state.coros_call`` is read at call time so
    tests can inject a fake after startup.
    """
    conn = db.connect()
    try:
        return coros_import.import_all(conn, app.state.coros_call, date.today())
    finally:
        conn.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Create the SQLite schema once so a fresh install works immediately.

    ``launchd`` starts uvicorn against an empty data directory; per-request
    connections still go through ``get_conn`` and the schema is idempotent.
    Also starts the background Strava and COROS syncs unless disabled.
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

    # Both background loops share SYNC_INTERVAL_S (24 h by default).
    if config.coros_sync_enabled():
        app.state.coros_sync_task = asyncio.create_task(
            autosync.run_coros(config.SYNC_INTERVAL_S, _run_coros_import)
        )
    else:
        app.state.coros_sync_task = None

    try:
        yield
    finally:
        tasks = [app.state.auto_sync_task, app.state.coros_sync_task]
        for task in tasks:
            if task is not None:
                task.cancel()
        for task in tasks:
            if task is not None:
                with suppress(asyncio.CancelledError):
                    await task


app = FastAPI(lifespan=lifespan)
app.state.sync_fetch = None
app.state.auto_sync_task = None
app.state.coros_call = coros_source.call_tool
app.state.coros_sync_task = None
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

class PlannedSessionCreate(BaseModel):
    day: str
    sport: str
    start_time: str | None = None
    name: str | None = None
    duration_s: int | None = Field(default=None, ge=0)
    distance_m: float | None = Field(default=None, ge=0)
    elevation_m: float | None = Field(default=None, ge=0)
    target_rpe: int | None = Field(default=None, ge=0, le=10)
    note: str | None = None


class PlannedSessionUpdate(BaseModel):
    day: str | None = None
    sport: str | None = None
    start_time: str | None = None
    name: str | None = None
    duration_s: int | None = Field(default=None, ge=0)
    distance_m: float | None = Field(default=None, ge=0)
    elevation_m: float | None = Field(default=None, ge=0)
    target_rpe: int | None = Field(default=None, ge=0, le=10)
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


@app.post("/api/coros/sync")
async def post_coros_sync() -> dict[str, Any]:
    # The COROS import is synchronous (CLI calls): run it off the event loop
    # on its own connection. Per-tool COROS failures are captured by
    # ``import_all`` into ``ok=False``; only an unexpected exception is a 502.
    try:
        result = await asyncio.to_thread(_run_coros_import)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {
        "ok": bool(result.get("ok")),
        "metrics": result.get("metrics", {}),
        "schedule": result.get("schedule", {}),
        "synced_at": result.get("synced_at"),
        "error": result.get("error"),
    }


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


def _session_dict(row) -> dict[str, Any]:
    return {
        "id": int(row["id"]),
        "source": row["source"],
        "external_id": row["external_id"],
        "day": row["day"],
        "start_time": row["start_time"],
        "sport": row["sport"],
        "name": row["name"],
        "duration_s": row["duration_s"],
        "distance_m": row["distance_m"],
        "elevation_m": row["elevation_m"],
        "target_rpe": row["target_rpe"],
        "planned_load": row["planned_load"],
        "note": row["note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "edited": int(row["edited"] or 0),
        "deleted": int(row["deleted"] or 0),
    }


@app.get("/api/planning")
async def get_planning(conn=Depends(get_conn)) -> dict[str, Any]:
    today = date.today()
    since = (today - timedelta(days=60)).isoformat()
    until = (today + timedelta(days=90)).isoformat()
    rows = db.get_planned_sessions(conn, since, until)
    state_payload = state.build_state(conn, today=today)
    return {
        "today": today.isoformat(),
        "sessions": [_session_dict(row) for row in rows],
        "summary": state_payload["planning"],
    }


@app.post("/api/planning", status_code=201)
async def post_planning(
    payload: PlannedSessionCreate, conn=Depends(get_conn)
) -> dict[str, Any]:
    now = datetime.now(timezone.utc).isoformat()
    session_id = db.insert_planned_session(conn, payload.model_dump(), now)
    row = db.get_planned_session(conn, session_id)
    return {"ok": True, "session": _session_dict(row)}


@app.put("/api/planning/{session_id}")
async def put_planning(
    session_id: int, payload: PlannedSessionUpdate, conn=Depends(get_conn)
) -> dict[str, Any]:
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=422, detail="No fields to update")
    now = datetime.now(timezone.utc).isoformat()
    updated = db.update_planned_session(conn, session_id, values, now)
    if not updated:
        raise HTTPException(status_code=404, detail="Session not found")
    row = db.get_planned_session(conn, session_id)
    return {"ok": True, "session": _session_dict(row)}


@app.delete("/api/planning/{session_id}")
async def delete_planning(session_id: int, conn=Depends(get_conn)) -> dict[str, Any]:
    deleted = db.delete_planned_session(conn, session_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"ok": True}
