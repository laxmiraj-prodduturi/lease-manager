"""The assistant's API: start a run, stream its events, resolve approvals.

Replaces the old blocking POST /api/chat. A run returns straight away and
its progress streams over Server-Sent Events, replayed from Mongo, so a
refresh or dropped connection resumes where it left off and any API process
can serve the stream.
"""
import asyncio
import json

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.agents import approvals, runtime, store
from app.dependencies import get_current_owner_id

router = APIRouter(prefix="/api/agent", tags=["agent"])

TERMINAL_EVENTS = ("run.completed", "run.failed")
POLL_SECONDS = 0.25
KEEPALIVE_SECONDS = 15


class RunRequest(BaseModel):
    session_id: str = Field(min_length=8, max_length=64)
    message: str = Field(min_length=1, max_length=4000)


@router.post("/runs")
async def start_run(payload: RunRequest, owner_id: str = Depends(get_current_owner_id)):
    try:
        run = await runtime.start_run(owner_id, payload.session_id, payload.message.strip())
    except runtime.SessionBusy:
        raise HTTPException(status_code=409, detail="The assistant is still working on the last message.")
    return {"run_id": run["run_id"], "status": run["status"]}


@router.get("/runs/{run_id}")
async def get_run(run_id: str, owner_id: str = Depends(get_current_owner_id)):
    run = await store.get_run(owner_id, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Run not found")
    return run


@router.get("/runs/{run_id}/events")
async def stream_run_events(
    run_id: str,
    request: Request,
    after: int = 0,
    last_event_id: str | None = Header(default=None),
    owner_id: str = Depends(get_current_owner_id),
):
    """SSE stream of one run's events, ending after its terminal event.
    Resumes from Last-Event-ID (the browser sends it on reconnect) or ?after.
    """
    if await store.get_run(owner_id, run_id) is None:
        raise HTTPException(status_code=404, detail="Run not found")
    cursor = int(last_event_id) if last_event_id and last_event_id.isdigit() else after

    async def events():
        nonlocal cursor
        idle = 0.0
        while not await request.is_disconnected():
            batch = await store.run_events_after(owner_id, run_id, cursor)
            for event in batch:
                cursor = event["seq"]
                yield f"id: {cursor}\ndata: {json.dumps(event, default=str)}\n\n"
                if event["type"] in TERMINAL_EVENTS:
                    return
            if batch:
                idle = 0.0
                continue
            idle += POLL_SECONDS
            if idle >= KEEPALIVE_SECONDS:
                idle = 0.0
                yield ": keepalive\n\n"
            await asyncio.sleep(POLL_SECONDS)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/sessions/{session_id}/events")
async def session_history(session_id: str, owner_id: str = Depends(get_current_owner_id)):
    """Every event in one conversation, oldest first - enough for the panel
    to rebuild the transcript and timeline after a page reload.
    """
    return await store.session_events(owner_id, session_id)


@router.post("/sessions/{session_id}/close")
async def close_session(session_id: str, owner_id: str = Depends(get_current_owner_id)):
    """Ends a conversation when the owner starts a new chat. The new chat gets
    a fresh session id, so none of this one's history reaches the model;
    closing only cancels the approvals it left waiting.
    """
    if await store.session_busy(owner_id, session_id):
        raise HTTPException(status_code=409, detail="The assistant is still working on the last message.")
    return {"cancelled": await store.cancel_session_actions(owner_id, session_id)}


@router.get("/actions")
async def list_actions(
    status: str = "pending", session_id: str | None = None, owner_id: str = Depends(get_current_owner_id)
):
    return await store.list_pending_actions(owner_id, status, session_id)


async def _resolve(owner_id: str, action_id: str, approved: bool) -> dict:
    if await store.get_pending_action(owner_id, action_id) is None:
        raise HTTPException(status_code=404, detail="Action not found")
    try:
        return await runtime.resolve_action(owner_id, action_id, approved)
    except approvals.ActionNotPending:
        raise HTTPException(status_code=409, detail="This action was already approved, rejected or expired.")


@router.post("/actions/{action_id}/approve")
async def approve_action(action_id: str, owner_id: str = Depends(get_current_owner_id)):
    return await _resolve(owner_id, action_id, True)


@router.post("/actions/{action_id}/reject")
async def reject_action(action_id: str, owner_id: str = Depends(get_current_owner_id)):
    return await _resolve(owner_id, action_id, False)
