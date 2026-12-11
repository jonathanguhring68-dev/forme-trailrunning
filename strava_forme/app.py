"""FastAPI application exposing Strava Forme state, sync, and feedback."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from strava_mcp.client import StravaAPIError

from strava_forme import db, state, sync

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI()
app.state.sync_fetch = None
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
async def get_state(days: int = 730, conn=Depends(get_conn)) -> dict[str, Any]:
    return state.build_state(conn, days=days)


@app.get("/api/pending")
async def get_pending(conn=Depends(get_conn)) -> dict[str, Any]:
    result = state.build_state(conn)
    return {"pending": result["pending"]}


@app.post("/api/sync")
async def post_sync(conn=Depends(get_conn)) -> dict[str, Any]:
    if sync.is_syncing():
        raise HTTPException(status_code=409, detail="Sync already in progress")
    try:
        return await sync.sync(conn, fetch=app.state.sync_fetch)
    except StravaAPIError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc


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
