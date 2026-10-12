"""Persistence for the agent runtime: runs, their event log, and pending
actions awaiting the owner's approval.

Same discipline as app/services/db.py, which this module extends rather than
bypasses: every read and write is scoped by owner_id, and callers get plain
JSON-safe dicts back (no _id, no bson types). It lives here rather than in
db.py because none of it is business data - it's the agent's own working
state, and keeping it apart keeps db.py about properties, tenants and leases.
"""
import uuid
from datetime import datetime, timedelta, timezone

from pymongo import ASCENDING, ReturnDocument

from app.services.db import _db

# How long a conversation, its run history and its event log are kept after
# the last activity. A pending approval left this long is expired, not run.
RETENTION = timedelta(days=30)
APPROVAL_TTL = timedelta(days=7)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else value


def _clean(doc: dict | None) -> dict | None:
    if doc is None:
        return None
    doc = {k: _iso(v) for k, v in doc.items() if k not in ("_id", "owner_id", "expires_at")}
    return doc


async def init_indexes() -> None:
    db = _db()
    await db.agent_sessions.create_index([("app_name", 1), ("user_id", 1), ("id", 1)], unique=True)
    await db.agent_sessions.create_index("expires_at", expireAfterSeconds=0)
    await db.agent_user_state.create_index([("app_name", 1), ("user_id", 1)], unique=True)
    await db.agent_runs.create_index([("owner_id", 1), ("run_id", 1)], unique=True)
    await db.agent_runs.create_index([("owner_id", 1), ("session_id", 1), ("created_at", 1)])
    await db.agent_runs.create_index("status")
    await db.agent_runs.create_index("expires_at", expireAfterSeconds=0)
    await db.agent_events.create_index([("run_id", 1), ("seq", 1)], unique=True)
    await db.agent_events.create_index([("owner_id", 1), ("session_id", 1), ("ts", 1), ("seq", 1)])
    await db.agent_events.create_index("expires_at", expireAfterSeconds=0)
    await db.pending_actions.create_index([("owner_id", 1), ("action_id", 1)], unique=True)
    await db.pending_actions.create_index([("owner_id", 1), ("status", 1), ("created_at", 1)])
    await db.pending_actions.create_index([("owner_id", 1), ("idempotency_key", 1)], unique=True)
    await db.pending_actions.create_index("expires_at", expireAfterSeconds=0)


# ---------------------------------------------------------------------------
# Runs
# ---------------------------------------------------------------------------


async def create_run(
    owner_id: str, session_id: str, message: str, kind: str = "user", files: list[dict] | None = None
) -> dict:
    now = _now()
    doc = {
        "run_id": f"run-{uuid.uuid4().hex[:12]}",
        "owner_id": owner_id,
        "session_id": session_id,
        # "user" for an owner's message; "continuation" for the follow-up a
        # resolved approval starts, whose message is a system note, not text
        # the owner typed - the transcript shows it differently.
        "kind": kind,
        "message": message,
        # Files the owner attached to this message: [{document_id, filename,
        # size, content_type}], shown as chips and handed to the model.
        "files": files or [],
        "status": "queued",
        "event_seq": 0,
        "tool_calls": 0,
        "error": None,
        "created_at": now,
        "updated_at": now,
        "expires_at": now + RETENTION,
    }
    await _db().agent_runs.insert_one(doc)
    return _clean(doc)


async def get_run(owner_id: str, run_id: str) -> dict | None:
    return _clean(await _db().agent_runs.find_one({"owner_id": owner_id, "run_id": run_id}))


async def set_run_status(owner_id: str, run_id: str, status: str, error: str | None = None) -> None:
    update = {"status": status, "updated_at": _now()}
    if error is not None:
        update["error"] = error
    await _db().agent_runs.update_one({"owner_id": owner_id, "run_id": run_id}, {"$set": update})


async def count_tool_call(owner_id: str, run_id: str) -> int:
    """Increments and returns the run's tool-call counter - the gate's limit
    is checked against the post-increment value, so concurrent calls can't
    both slip under it.
    """
    doc = await _db().agent_runs.find_one_and_update(
        {"owner_id": owner_id, "run_id": run_id},
        {"$inc": {"tool_calls": 1}},
        return_document=ReturnDocument.AFTER,
        projection={"tool_calls": 1},
    )
    return doc["tool_calls"] if doc else 0


async def touch_run(owner_id: str, run_id: str) -> None:
    """Heartbeat: a live run refreshes updated_at so the sweeper can tell it
    from one whose process died.
    """
    await _db().agent_runs.update_one({"owner_id": owner_id, "run_id": run_id}, {"$set": {"updated_at": _now()}})


async def set_run_message(owner_id: str, run_id: str, message: str) -> None:
    await _db().agent_runs.update_one({"owner_id": owner_id, "run_id": run_id}, {"$set": {"message": message}})


async def session_busy(owner_id: str, session_id: str, exclude_run_id: str | None = None) -> bool:
    """True while a run in this conversation is still going. Two concurrent
    runs on one ADK session would interleave their events and corrupt it.
    """
    query: dict = {"owner_id": owner_id, "session_id": session_id, "status": {"$in": ["queued", "running"]}}
    if exclude_run_id:
        query["run_id"] = {"$ne": exclude_run_id}
    return await _db().agent_runs.find_one(query, projection={"_id": 1}) is not None


async def fail_stale_runs(stale_after: timedelta) -> int:
    """Fails runs whose heartbeat stopped - their process died mid-run (a
    restart or crash; the executor is in-process). Heartbeat-based rather
    than "everything running at startup", so one worker restarting never
    fails a run another live worker is still executing.
    """
    db = _db()
    stale = await db.agent_runs.find(
        {"status": {"$in": ["queued", "running"]}, "updated_at": {"$lt": _now() - stale_after}},
        projection={"owner_id": 1, "run_id": 1, "session_id": 1},
    ).to_list(None)
    for run in stale:
        result = await db.agent_runs.update_one(
            {"_id": run["_id"], "status": {"$in": ["queued", "running"]}},
            {"$set": {"status": "failed", "error": "Interrupted", "updated_at": _now()}},
        )
        if result.modified_count:
            await append_event(
                run["owner_id"], run["run_id"], run["session_id"], "run.failed",
                {"error": "The assistant was interrupted (server restart). Please send your message again."},
            )
    return len(stale)


# ---------------------------------------------------------------------------
# Events
# ---------------------------------------------------------------------------


async def append_event(owner_id: str, run_id: str, session_id: str, type_: str, data: dict) -> dict:
    db = _db()
    run = await db.agent_runs.find_one_and_update(
        {"owner_id": owner_id, "run_id": run_id},
        {"$inc": {"event_seq": 1}},
        return_document=ReturnDocument.AFTER,
        projection={"event_seq": 1},
    )
    if run is None:
        raise LookupError(f"No run {run_id}")
    now = _now()
    doc = {
        "owner_id": owner_id,
        "run_id": run_id,
        "session_id": session_id,
        "seq": run["event_seq"],
        "type": type_,
        "data": data,
        "ts": now,
        "expires_at": now + RETENTION,
    }
    await db.agent_events.insert_one(doc)
    return _clean(doc)


async def run_events_after(owner_id: str, run_id: str, after_seq: int) -> list[dict]:
    cursor = _db().agent_events.find(
        {"owner_id": owner_id, "run_id": run_id, "seq": {"$gt": after_seq}}
    ).sort("seq", ASCENDING)
    return [_clean(d) for d in await cursor.to_list(None)]


async def session_events(owner_id: str, session_id: str, types: list[str] | None = None) -> list[dict]:
    query: dict = {"owner_id": owner_id, "session_id": session_id}
    if types:
        query["type"] = {"$in": types}
    cursor = _db().agent_events.find(query).sort([("ts", ASCENDING), ("seq", ASCENDING)])
    return [_clean(d) for d in await cursor.to_list(None)]


# ---------------------------------------------------------------------------
# Pending actions
# ---------------------------------------------------------------------------


async def create_pending_action(
    owner_id: str,
    run_id: str,
    session_id: str,
    tool: str,
    args: dict,
    title: str,
    summary: dict,
    idempotency_key: str,
) -> tuple[dict, bool]:
    """Stores an action awaiting approval. Returns (action, created).

    The same tool with the same arguments in the same conversation is one
    action, not two: a model that re-proposes while the first card is still
    open gets the existing action back instead of stacking a duplicate.
    """
    db = _db()
    existing = await db.pending_actions.find_one({"owner_id": owner_id, "idempotency_key": idempotency_key})
    if existing is not None and existing["status"] == "pending":
        return _clean(existing), False

    now = _now()
    doc = {
        "action_id": f"act-{uuid.uuid4().hex[:12]}",
        "owner_id": owner_id,
        "run_id": run_id,
        "session_id": session_id,
        "tool": tool,
        "args": args,
        "title": title,
        "summary": summary,
        "status": "pending",
        "result": None,
        "created_at": now,
        "resolved_at": None,
        "expires_at": now + APPROVAL_TTL,
        "idempotency_key": idempotency_key,
    }
    if existing is not None:
        # A resolved action with the same key: the owner is legitimately
        # asking for the same thing again (e.g. after rejecting it). Retire
        # the old key so the unique index admits the new proposal.
        await db.pending_actions.update_one(
            {"_id": existing["_id"]},
            {"$set": {"idempotency_key": f"{idempotency_key}:{existing['action_id']}"}},
        )
    await db.pending_actions.insert_one(doc)
    return _clean(doc), True


async def get_pending_action(owner_id: str, action_id: str) -> dict | None:
    return _clean(await _db().pending_actions.find_one({"owner_id": owner_id, "action_id": action_id}))


async def list_pending_actions(owner_id: str, status: str = "pending", session_id: str | None = None) -> list[dict]:
    query: dict = {"owner_id": owner_id, "status": status}
    if session_id:
        query["session_id"] = session_id
    cursor = _db().pending_actions.find(query).sort("created_at", ASCENDING)
    return [_clean(d) for d in await cursor.to_list(None)]


async def claim_pending_action(owner_id: str, action_id: str, new_status: str) -> dict | None:
    """Atomically moves an action out of "pending". Only one caller can win,
    which is what makes a double-clicked Approve run the action once.
    """
    doc = await _db().pending_actions.find_one_and_update(
        {"owner_id": owner_id, "action_id": action_id, "status": "pending"},
        {"$set": {"status": new_status, "resolved_at": _now()}},
        return_document=ReturnDocument.AFTER,
    )
    return _clean(doc)


async def finish_pending_action(owner_id: str, action_id: str, status: str, result: dict) -> None:
    await _db().pending_actions.update_one(
        {"owner_id": owner_id, "action_id": action_id}, {"$set": {"status": status, "result": result}}
    )


async def cancel_session_actions(owner_id: str, session_id: str) -> int:
    """Retires every action still awaiting approval in one conversation.
    Used when the owner starts a new chat: the old one's cards are no longer
    on screen, so leaving them pending would strand them until they expire.
    Nothing is run and no continuation is started - the conversation is over.
    """
    result = await _db().pending_actions.update_many(
        {"owner_id": owner_id, "session_id": session_id, "status": "pending"},
        {"$set": {"status": "cancelled", "resolved_at": _now()}},
    )
    return result.modified_count
