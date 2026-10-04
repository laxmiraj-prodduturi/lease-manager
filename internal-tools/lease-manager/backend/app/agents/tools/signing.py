"""Signing agent tools: e-signature through SignWell, and signed copies."""
from typing import Optional

from pydantic import BaseModel, Field

from app.agents.registry import Approval, Effect, ToolCtx, tool
from app.config import settings
from app.services import db, lease_workflow, signwell
from app.services.lease_workflow import (
    LeaseDataMissing,
    LeaseNotFound,
    LeaseNotReady,
    LeaseStateConflict,
    SigningFailed,
    SigningUnavailable,
    TemplateMissing,
)

AGENT = "signing"


class NoArgs(BaseModel):
    pass


class LeaseRef(BaseModel):
    lease_id: str = Field(description="A lease_id from list_lease_signatures.")


class RefreshArgs(BaseModel):
    lease_id: Optional[str] = Field(
        default=None, description="One lease to refresh; omit to refresh every lease out for signature."
    )


def _signature_view(lease: dict) -> dict:
    return {
        "lease_id": lease["lease_id"],
        "property_id": lease["property_id"],
        "status": lease["status"],
        "sent_at": lease.get("signature_sent_at", ""),
        "recipients": lease.get("signature_recipients") or [],
    }


@tool(agent=AGENT, args=NoArgs)
async def list_lease_signatures(ctx: ToolCtx, args: NoArgs) -> list[dict]:
    """Lists every lease with its signing status (draft, final,
    out_for_signature, signed) and, for those sent, each signer's progress.
    """
    return [_signature_view(lease) for lease in await db.list_leases(ctx.owner_id)]


@tool(agent=AGENT, args=RefreshArgs, effect=Effect.WRITE)
async def refresh_signature_status(ctx: ToolCtx, args: RefreshArgs) -> dict | list:
    """Pulls the latest signing progress from SignWell and applies it - a
    completed lease is stored and marked signed. Safe to call any time: it
    only records what SignWell already says, so it needs no approval.
    """
    try:
        if args.lease_id:
            lease = await lease_workflow.get_lease(ctx.owner_id, args.lease_id)
            if lease.get("signwell_document_id"):
                await lease_workflow.sync_signature(ctx.owner_id, lease)
            return _signature_view(await db.get_lease(ctx.owner_id, args.lease_id))
        return [_signature_view(lease) for lease in await lease_workflow.refresh_all_signatures(ctx.owner_id)]
    except (LeaseNotFound, SigningFailed) as e:
        return {"error": str(e)}


async def _send_card(ctx: ToolCtx, args: LeaseRef) -> tuple[str, dict]:
    lease = await db.get_lease(ctx.owner_id, args.lease_id)
    card: dict = {"Lease": args.lease_id}
    if lease:
        prop = await db.get_property(ctx.owner_id, lease["property_id"])
        tenants = await db.get_tenants_by_ids(ctx.owner_id, lease.get("tenant_ids") or [])
        card["Property"] = prop["address"] if prop else "—"
        card["Signers"] = ", ".join(f"{t['name']} <{t.get('email') or 'NO EMAIL - add one first'}>" for t in tenants) + ", then you"
    card["Effect"] = "Emails signing invites to real people. This can't be undone from here."
    if not signwell.is_configured():
        card["Warning"] = "SignWell isn't configured - this will fail until SIGNWELL_API_KEY is set."
    elif settings.signwell_test_mode:
        card["Mode"] = "SignWell test mode (not legally binding)"
    return "Send lease for e-signature", card


@tool(agent=AGENT, args=LeaseRef, effect=Effect.EXTERNAL, approval=Approval.REQUIRED, summarize=_send_card)
async def send_for_signature(ctx: ToolCtx, args: LeaseRef) -> dict:
    """Emails signing invites for a lease: each tenant first, then the owner
    countersigns. The lease must pass the signing checks first. Always needs
    the owner's approval, because it contacts real people.
    """
    try:
        lease = await lease_workflow.send_for_signature(ctx.owner_id, args.lease_id)
    except LeaseNotReady as e:
        return {"error": e.message, "blocking_issues": e.blocking}
    except (LeaseNotFound, LeaseDataMissing, TemplateMissing, LeaseStateConflict, SigningUnavailable, SigningFailed) as e:
        return {"error": str(e)}
    await ctx.artifact("signature_sent", lease_id=args.lease_id)
    return _signature_view(lease)


@tool(agent=AGENT, args=LeaseRef)
async def request_signed_upload(ctx: ToolCtx, args: LeaseRef) -> dict:
    """Shows the owner a file picker to upload a lease they had signed
    outside SignWell (on paper, or another service). The upload itself
    happens in the app, not through you.
    """
    if await db.get_lease(ctx.owner_id, args.lease_id) is None:
        return {"error": f"No lease found with id {args.lease_id}"}
    await ctx.artifact("upload_signed_lease", lease_id=args.lease_id)
    return {"shown": True, "note": "The owner now sees an upload button for the signed PDF."}
