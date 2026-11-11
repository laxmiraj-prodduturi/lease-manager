"""Approval-gated tool calls: proposing them, and running them once approved.

The model never executes a write. When it calls an approval-gated tool the
gate stores the validated arguments here and the run pauses; the owner's
Approve click runs exactly those stored arguments, directly, with no model
in between. So the model can't skip the confirmation, and what runs can't
drift from what the card showed.
"""
import hashlib
import json

from pydantic import ValidationError

from app.agents import registry, runctx, store
from app.services import audit


def _idempotency_key(session_id: str, tool: str, args: dict) -> str:
    canonical = json.dumps(args, sort_keys=True, default=str)
    return hashlib.sha256(f"{session_id}|{tool}|{canonical}".encode()).hexdigest()


async def propose(run: runctx.RunContext, spec: registry.ToolSpec, args) -> dict:
    """Stores the call as a pending action and announces it to the UI.
    Returns what the model sees instead of a result.
    """
    ctx = registry.ToolCtx(owner_id=run.owner_id, run=run)
    try:
        title, summary = await spec.card(ctx, args)
    except registry.Refused as e:
        await run.emit("tool.failed", tool=spec.name, error=str(e)[:400])
        return {
            "error": str(e),
            "note": (
                "No approval card was shown: this can't succeed as asked. Don't call it again "
                "unchanged - fix the cause the error names, or report it."
            ),
        }
    stored_args = args.model_dump(mode="json")
    action, created = await store.create_pending_action(
        run.owner_id,
        run.run_id,
        run.session_id,
        spec.name,
        stored_args,
        title,
        summary,
        _idempotency_key(run.session_id, spec.name, stored_args),
    )
    if created:
        await run.emit(
            "approval.required",
            action_id=action["action_id"],
            tool=spec.name,
            effect=spec.effect.value,
            title=title,
            summary=summary,
        )
    run.awaiting_approval = True
    return {
        "status": "awaiting_approval",
        "action_id": action["action_id"],
        "note": (
            "Nothing has been changed yet. The owner has been shown an approval card for this "
            "action. Stop here: tell them briefly what is waiting for their approval and do not "
            "call this tool again for the same change."
        ),
    }


class ActionNotPending(Exception):
    pass


async def claim(owner_id: str, action_id: str, approved: bool) -> dict:
    """Atomically takes one pending action out of "pending". Only one caller
    wins, so a double-clicked Approve - or Approve racing Reject from two
    tabs - resolves the action exactly once.
    """
    action = await store.claim_pending_action(owner_id, action_id, "executing" if approved else "rejected")
    if action is None:
        raise ActionNotPending(action_id)
    if not approved:
        await store.finish_pending_action(owner_id, action_id, "rejected", {"status": "rejected"})
    return action


async def execute(action: dict, run: runctx.RunContext) -> dict:
    """Runs a claimed action's stored arguments - exactly what the owner
    saw on the card - and records the outcome on the action.
    """
    owner_id, action_id = run.owner_id, action["action_id"]
    spec = registry.get(action["tool"])
    try:
        if spec is None:
            raise LookupError(f"Tool {action['tool']} no longer exists")
        args = spec.validate(action["args"])
        # Whatever this writes is the assistant's doing, on the owner's
        # approval - the audit log links it back to this chat.
        with audit.acting_as("assistant", session_id=run.session_id, run_id=run.run_id, action_id=action_id):
            result = await spec.fn(registry.ToolCtx(owner_id=owner_id, run=run), args)
    except (ValidationError, LookupError, ValueError) as e:
        result = {"error": str(e)}
    except Exception as e:  # noqa: BLE001 - recorded on the action, never lost
        result = {"error": f"Unexpected error: {e}"}

    if isinstance(result, list):
        result = {"result": result}
    await store.finish_pending_action(owner_id, action_id, "failed" if "error" in result else "executed", result)
    return result
