"""Runs: how a message becomes agent work, and how that work is reported.

A run is one unit of assistant work - an owner's message, or the
continuation an approval starts. Starting one returns immediately; the work
happens in a background task and everything it does lands in the run's
event log (store.agent_events), which the browser streams. Nothing about a
conversation lives only in this process: sessions, runs, events and pending
actions are all in Mongo, so any API process can serve any request.

Execution is in-process (asyncio tasks). Moving it to queue workers later
means replacing launch() - the API only ever writes runs and reads events.
"""
import asyncio
import json
import logging
import time
from datetime import timedelta

from google.adk.agents.run_config import RunConfig, StreamingMode
from google.adk.runners import Runner
from google.genai import types

from app.agents import approvals, runctx, store
from app.agents.gate import GatePlugin
from app.agents.sessions import MongoSessionService
from app.services import db
from app.agents.supervisor import AGENT as SUPERVISOR, build_supervisor

logger = logging.getLogger(__name__)

APP_NAME = "lease_manager"
MAX_RUN_SECONDS = 240
MAX_LLM_CALLS = 60
HEARTBEAT_SECONDS = 10
# A run whose heartbeat is older than this belonged to a process that died.
STALE_AFTER = timedelta(seconds=45)
# How long a continuation waits for the run before it to finish.
MAX_QUEUE_WAIT_SECONDS = MAX_RUN_SECONDS + 30

_runner: Runner | None = None
# Strong references, so a running task isn't garbage-collected mid-run.
_tasks: set[asyncio.Task] = set()


class SessionBusy(Exception):
    pass


def runner() -> Runner:
    global _runner
    if _runner is None:
        _runner = Runner(
            app_name=APP_NAME,
            agent=build_supervisor(),
            session_service=MongoSessionService(),
            plugins=[GatePlugin()],
        )
    return _runner


def _launch(coro) -> None:
    task = asyncio.create_task(coro)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


class AttachmentInvalid(ValueError):
    pass


async def _attachments(owner_id: str, session_id: str, file_ids: list[str]) -> list[dict]:
    """The attached files, each a staged upload of this owner's, uploaded
    in this conversation - a document_id from anywhere else is refused.
    """
    files = []
    for document_id in dict.fromkeys(file_ids):
        doc = await db.get_document(owner_id, document_id)
        if doc is None or doc.get("status") != "staged" or doc.get("session_id") != session_id:
            raise AttachmentInvalid(f"Attachment {document_id} isn't an upload in this conversation")
        files.append(
            {
                "document_id": document_id,
                "filename": doc["original_filename"],
                "size": doc["size"],
                "content_type": doc["content_type"],
            }
        )
    return files


def model_message(run: dict) -> str:
    """What the model is given for a run: the owner's text, plus the files
    they attached (by name and document_id) for the supervisor to hand on.
    """
    files = run.get("files") or []
    if not files:
        return run["message"]
    listing = "; ".join(f"{f['filename']} (document_id: {f['document_id']})" for f in files)
    return f"{run['message']}\n\n[Attached files: {listing}]".strip()


async def start_run(owner_id: str, session_id: str, message: str, file_ids: list[str] | None = None) -> dict:
    if await store.session_busy(owner_id, session_id):
        raise SessionBusy(session_id)
    files = await _attachments(owner_id, session_id, file_ids or [])
    run = await store.create_run(owner_id, session_id, message, files=files)
    _launch(_execute(owner_id, run))
    return run


async def resolve_action(owner_id: str, action_id: str, approved: bool) -> dict:
    """Approves (runs) or rejects a pending action, then starts a
    continuation run so the assistant can carry on with the owner's request.
    The action executes inside the continuation run's context, so anything
    it shows the owner (a draft's buttons) appears in that run's stream.
    """
    action = await approvals.claim(owner_id, action_id, approved)
    run = await store.create_run(owner_id, action["session_id"], "", kind="continuation")
    ctx = runctx.RunContext(owner_id=owner_id, run_id=run["run_id"], session_id=action["session_id"])

    if approved:
        result = await approvals.execute(action, ctx)
        status = "failed" if "error" in result else "executed"
    else:
        result, status = {"status": "rejected"}, "rejected"

    await ctx.emit(
        "approval.resolved",
        action_id=action_id,
        title=action["title"],
        status=status,
        **({"error": str(result["error"])} if status == "failed" else {}),
    )
    detail = json.dumps(result, default=str)
    if len(detail) > 2000:
        detail = detail[:2000] + "…"
    note = f"[Approval result] The owner {'approved' if approved else 'rejected'} \"{action['title']}\" ({action_id})."
    if approved:
        note += f" Outcome: {status}. Result: {detail}"
    await store.set_run_message(owner_id, run["run_id"], note)
    run["message"] = note
    _launch(_execute(owner_id, run))
    return {"action_id": action_id, "status": status, "run_id": run["run_id"], "result": result}


async def _heartbeat(owner_id: str, run_id: str) -> None:
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        await store.touch_run(owner_id, run_id)


async def _wait_for_turn(owner_id: str, run: dict) -> None:
    """A continuation can be created while the run that proposed the action
    is still finishing its reply. Wait for it, so two runs never write to
    one session at once.
    """
    deadline = time.monotonic() + MAX_QUEUE_WAIT_SECONDS
    while await store.session_busy(owner_id, run["session_id"], exclude_run_id=run["run_id"]):
        if time.monotonic() > deadline:
            raise TimeoutError("The previous step is still running.")
        await asyncio.sleep(0.5)


async def _ensure_session(owner_id: str, session_id: str) -> None:
    svc = runner().session_service
    if await svc.get_session(app_name=APP_NAME, user_id=owner_id, session_id=session_id) is None:
        await svc.create_session(app_name=APP_NAME, user_id=owner_id, session_id=session_id)


class _TextStream:
    """Batches the supervisor's streamed tokens into message.delta events,
    so the log gets a handful of writes per reply instead of one per token.
    """

    def __init__(self, ctx: runctx.RunContext):
        self.ctx = ctx
        self.buffer = ""
        self.last_flush = time.monotonic()

    async def add(self, text: str) -> None:
        self.buffer += text
        if len(self.buffer) >= 60 or time.monotonic() - self.last_flush > 0.25:
            await self.flush()

    async def flush(self) -> None:
        if self.buffer:
            await self.ctx.emit("message.delta", text=self.buffer)
            self.buffer = ""
        self.last_flush = time.monotonic()


async def _execute(owner_id: str, run: dict) -> None:
    # owner_id is passed separately: run records as returned by the store
    # never carry it (see store._clean).
    run_id, session_id = run["run_id"], run["session_id"]
    ctx = runctx.RunContext(owner_id=owner_id, run_id=run_id, session_id=session_id)
    token = runctx.bind(ctx)
    heartbeat = asyncio.create_task(_heartbeat(owner_id, run_id))
    try:
        await _wait_for_turn(owner_id, run)
        await store.set_run_status(owner_id, run_id, "running")
        shown = {"message": run["message"], "files": run.get("files") or []} if run["kind"] == "user" else {}
        await ctx.emit("run.started", kind=run["kind"], **shown)
        await _ensure_session(owner_id, session_id)

        stream = _TextStream(ctx)
        content = types.Content(role="user", parts=[types.Part(text=model_message(run))])
        config = RunConfig(streaming_mode=StreamingMode.SSE, max_llm_calls=MAX_LLM_CALLS)
        async with asyncio.timeout(MAX_RUN_SECONDS):
            async for event in runner().run_async(
                user_id=owner_id, session_id=session_id, new_message=content, run_config=config
            ):
                if event.author != SUPERVISOR or not event.content or not event.content.parts:
                    continue
                text = "".join(p.text for p in event.content.parts if p.text and not p.thought)
                if not text:
                    continue
                if event.partial:
                    await stream.add(text)
                else:
                    # The aggregated final text replaces whatever deltas the
                    # client assembled - deltas are a preview, this is truth.
                    stream.buffer = ""
                    await ctx.emit("message.done", text=text)

        status = "awaiting_approval" if ctx.awaiting_approval else "completed"
        await store.set_run_status(owner_id, run_id, status)
        await ctx.emit("run.completed", status=status)
    except Exception as e:  # noqa: BLE001 - every failure must end the stream
        logger.exception("agent run %s failed", run_id)
        # The owner sees a plain message; the details go to the log (above)
        # and the run record, never to the page - they can hold internals.
        message = (
            "That took too long and was stopped. Try a smaller request."
            if isinstance(e, TimeoutError)
            else "Something went wrong and the assistant stopped. Try again, or rephrase the request."
        )
        await store.set_run_status(owner_id, run_id, "failed", str(e))
        await ctx.emit("run.failed", error=message)
    finally:
        heartbeat.cancel()
        runctx.unbind(token)


async def sweep_forever() -> None:
    """Fails runs orphaned by a dead process, in every API process. Cheap:
    one indexed query every half minute.
    """
    while True:
        try:
            await store.fail_stale_runs(STALE_AFTER)
        except Exception:  # noqa: BLE001 - the sweeper must outlive one bad pass
            logger.exception("stale-run sweep failed")
        await asyncio.sleep(30)
