"""Lease agent tools: drafting leases and getting them ready to sign."""
from datetime import date
from typing import Optional

from pydantic import BaseModel, Field, model_validator

from app.agents.registry import Approval, Effect, ToolCtx, tool
from app.services import db, lease_workflow
from app.services.lease_workflow import LeaseDataMissing, LeaseNotFound, LeaseNotReady, TemplateMissing

AGENT = "leases"
TEMPLATE_NAME = "ca_lease_pdf_pipeline"


class NoArgs(BaseModel):
    pass


class LeaseRef(BaseModel):
    lease_id: str = Field(
        description="A lease_id from list_leases. If the owner names a lease by position or "
        "description ('lease 3', 'the Fresno lease'), resolve it with list_leases first."
    )


class GenerateLeaseArgs(BaseModel):
    property_id: str = Field(description="The property_id (from list_properties).")
    tenant_ids: list[str] = Field(
        min_length=1,
        description="Every tenant_id (from list_tenants) to name on this lease. Co-tenants sharing "
        "a home go on ONE lease together - pass them all here.",
    )
    rent: float = Field(
        gt=0,
        description="Monthly rent for the whole home under this lease. Co-tenants share one rent: "
        "each co-tenant's stored rent is already the home's rent, so use it as-is and never add "
        "co-tenants' amounts together.",
    )
    security_deposit: Optional[float] = Field(
        default=None,
        ge=0,
        description="Security deposit for the whole home, if the owner stated one. Leave unset to "
        "use the deposit recorded with the tenants (shared the same way as rent).",
    )
    lease_start: date = Field(description="Lease start date (YYYY-MM-DD).")
    lease_end: date = Field(description="Lease end date (YYYY-MM-DD).")
    notes: str = Field(default="", description="Additional provisions to include, optional.")

    @model_validator(mode="after")
    def _term_order(self):
        if self.lease_end <= self.lease_start:
            raise ValueError("lease_end must be after lease_start")
        return self


def _draft_links(lease_id: str) -> dict:
    return {"lease_id": lease_id, "draft_download_path": f"/api/leases/{lease_id}/draft"}


@tool(agent=AGENT, args=NoArgs, shared_with=("documents", "reminders"))
async def list_leases(ctx: ToolCtx, args: NoArgs) -> list[dict]:
    """Lists every lease with its lease_id, property_id, tenant_ids, rent,
    term and status (draft, final, out_for_signature, signed).
    """
    leases = await db.list_leases(ctx.owner_id)
    # The review form's saved answers are large and only meaningful to the
    # Review page; the model doesn't need them to pick a lease.
    return [{k: v for k, v in lease.items() if k != "extra_answers"} for lease in leases]


@tool(agent=AGENT, args=LeaseRef, shared_with=("signing",))
async def check_lease(ctx: ToolCtx, args: LeaseRef) -> dict:
    """Checks one lease against the signing rules: its status, and every
    blocking issue and warning found in its current answers. Use this to tell the owner what's left before it can be
    marked ready or sent for signature.
    """
    try:
        review = await lease_workflow.review(ctx.owner_id, args.lease_id)
    except (LeaseNotFound, LeaseDataMissing, TemplateMissing) as e:
        return {"error": str(e)}
    return {
        "lease_id": args.lease_id,
        "status": review["status"],
        "blocking_issues": review["blocking_issues"],
        "warnings": [i["message"] for i in review["issues"] if i["level"] != "blocking"],
    }


async def _generate_lease_card(ctx: ToolCtx, args: GenerateLeaseArgs) -> tuple[str, dict]:
    prop = await db.get_property(ctx.owner_id, args.property_id)
    tenants = await db.get_tenants_by_ids(ctx.owner_id, args.tenant_ids)
    names = {t["tenant_id"]: t["name"] for t in tenants}
    card = {
        "Property": prop["address"] if prop else f"(unknown property {args.property_id})",
        "Tenants": ", ".join(names.get(tid, f"(unknown {tid})") for tid in args.tenant_ids),
        "Rent": f"${args.rent:,.2f}/month for the home",
        "Term": f"{args.lease_start.isoformat()} → {args.lease_end.isoformat()}",
    }
    if args.security_deposit is not None:
        card["Security deposit"] = f"${args.security_deposit:,.2f}"
    if args.notes:
        card["Notes"] = args.notes
    return "Generate lease draft", card


@tool(agent=AGENT, args=GenerateLeaseArgs, effect=Effect.WRITE, approval=Approval.REQUIRED, summarize=_generate_lease_card)
async def generate_lease(ctx: ToolCtx, args: GenerateLeaseArgs) -> dict:
    """Creates one draft lease naming every tenant passed in. Needs the
    owner's approval. Once created, the app shows Review and Download
    buttons itself - never write a link for it.
    """
    try:
        lease = await db.create_lease(
            ctx.owner_id,
            args.property_id,
            args.tenant_ids,
            TEMPLATE_NAME,
            args.rent,
            args.lease_start.isoformat(),
            args.lease_end.isoformat(),
            args.notes,
            args.security_deposit,
        )
    except LookupError as e:
        return {"error": str(e)}
    await ctx.artifact("lease_draft", **_draft_links(lease["lease_id"]))
    return {**lease, "note": "The owner now sees Review and Download buttons for this draft."}


@tool(agent=AGENT, args=LeaseRef)
async def show_lease_draft(ctx: ToolCtx, args: LeaseRef) -> dict:
    """Shows the owner Review and Download buttons for an existing lease's
    draft. Use this whenever they want to see, review or download a lease
    that wasn't just generated. Never write a link yourself.
    """
    if await db.get_lease(ctx.owner_id, args.lease_id) is None:
        return {"error": f"No lease found with id {args.lease_id}"}
    await ctx.artifact("lease_draft", **_draft_links(args.lease_id))
    return {"shown": True, "note": "The owner now sees Review and Download buttons for this lease."}


async def _mark_ready_card(ctx: ToolCtx, args: LeaseRef) -> tuple[str, dict]:
    lease = await db.get_lease(ctx.owner_id, args.lease_id)
    prop = await db.get_property(ctx.owner_id, lease["property_id"]) if lease else None
    return "Mark lease ready to sign", {
        "Lease": args.lease_id,
        "Property": prop["address"] if prop else "—",
        "Effect": "Locks in the reviewed draft as final, ready to send for signature.",
    }


@tool(agent=AGENT, args=LeaseRef, effect=Effect.WRITE, approval=Approval.REQUIRED, summarize=_mark_ready_card)
async def mark_lease_ready(ctx: ToolCtx, args: LeaseRef) -> dict:
    """Marks a reviewed lease as final and ready to sign. Refused while any
    blocking issue stands - call check_lease first. Needs the owner's approval.
    """
    try:
        return await lease_workflow.mark_ready(ctx.owner_id, args.lease_id)
    except LeaseNotReady as e:
        return {"error": e.message, "blocking_issues": e.blocking}
    except (LeaseNotFound, LeaseDataMissing, TemplateMissing) as e:
        return {"error": str(e)}
