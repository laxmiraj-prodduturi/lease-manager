"""Tenant agent tools: listing, adding and correcting tenants."""
from datetime import date
from typing import Annotated, Optional

from pydantic import BaseModel, Field, StringConstraints, model_validator

from app.agents.registry import Approval, Effect, Refused, ToolCtx, tool
from app.services import db, lease_terms

AGENT = "tenants"

# A sanity check, not RFC 5322: catches the dropped "@" or missing domain a
# chat transcription produces, without pulling in email-validator. Blank is
# allowed - contact details can be added later (only signing needs an email).
Email = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^$|^[^@\s]+@[^@\s]+\.[^@\s]+$")]
Phone = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^$|^.{7,}$")]


class ListTenantsArgs(BaseModel):
    property_id: Optional[str] = Field(default=None, description="Only tenants at this property, if given.")


class AddTenantArgs(BaseModel):
    name: str = Field(min_length=1, description="Tenant's full name.")
    email: Email = Field(default="", description="Tenant's email address, if known. Can be added later.")
    phone: Phone = Field(default="", description="Tenant's phone number, if known. Can be added later.")
    property_id: str = Field(description="The property_id (from list_properties) they're renting.")
    rent: float = Field(ge=0, description="Their current agreed monthly rent in dollars.")
    lease_start: date = Field(description="Lease start date (YYYY-MM-DD).")
    lease_end: date = Field(description="Lease end date (YYYY-MM-DD).")
    occupants: str = Field(default="", description="Everyone living in the unit, free text.")
    pet_policy: str = Field(default="", description="Pet policy agreed for this tenant, free text.")
    security_deposit: float = Field(default=0, ge=0, description="Security deposit in dollars.")
    move_in_charges_note: str = Field(default="", description="Breakdown of move-in charges, free text.")

    @model_validator(mode="after")
    def _term_order(self):
        if self.lease_end <= self.lease_start:
            raise ValueError("lease_end must be after lease_start")
        return self


class UpdateTenantArgs(BaseModel):
    """Only the fields being changed. Omitted (null) fields stay as they are."""

    tenant_id: str = Field(description="The tenant_id (from list_tenants) to update.")
    name: Optional[str] = Field(default=None, min_length=1)
    email: Optional[Email] = None
    phone: Optional[Phone] = None
    rent: Optional[float] = Field(default=None, ge=0, description="Monthly rent in dollars.")
    lease_start: Optional[date] = None
    lease_end: Optional[date] = None
    occupants: Optional[str] = None
    pet_policy: Optional[str] = None
    security_deposit: Optional[float] = Field(default=None, ge=0)
    move_in_charges_note: Optional[str] = None

    def changes(self) -> dict:
        return self.model_dump(mode="json", exclude={"tenant_id"}, exclude_none=True)


@tool(agent=AGENT, args=ListTenantsArgs, shared_with=("leases", "signing", "documents", "reminders"))
async def list_tenants(ctx: ToolCtx, args: ListTenantsArgs) -> list[dict]:
    """Lists tenants with their tenant_id, property_id, contact details,
    current agreed rent and lease dates - optionally for one property.
    """
    return await db.list_tenants(ctx.owner_id, args.property_id)


async def _property_label(ctx: ToolCtx, property_id: str) -> str:
    prop = await db.get_property(ctx.owner_id, property_id)
    return prop["address"] if prop else f"(unknown property {property_id})"


async def _add_tenant_card(ctx: ToolCtx, args: AddTenantArgs) -> tuple[str, dict]:
    if await db.get_property(ctx.owner_id, args.property_id) is None:
        raise Refused(f"No property {args.property_id}. Use a property_id from list_properties - never a made-up one.")
    owners = await lease_terms.owner_names(ctx.owner_id)
    if lease_terms.without_owners([args.name], owners)[1]:
        raise Refused(f"{args.name} is you, the owner (Settings) - the owner is never added as a tenant.")
    card = {
        "Name": args.name,
        "Email": args.email or "Not given yet - add later",
        "Phone": args.phone or "Not given yet - add later",
        "Property": await _property_label(ctx, args.property_id),
        "Rent": f"${args.rent:,.2f}/month",
        "Lease": f"{args.lease_start.isoformat()} → {args.lease_end.isoformat()}",
    }
    if args.security_deposit:
        card["Security deposit"] = f"${args.security_deposit:,.2f}"
    for label, value in (("Occupants", args.occupants), ("Pets", args.pet_policy), ("Move-in", args.move_in_charges_note)):
        if value:
            card[label] = value
    return "Add tenant", card


@tool(agent=AGENT, args=AddTenantArgs, effect=Effect.WRITE, approval=Approval.REQUIRED, summarize=_add_tenant_card)
async def add_tenant(ctx: ToolCtx, args: AddTenantArgs) -> dict:
    """Adds a new tenant to a property. Never use this for someone already on
    file - correct them with update_tenant instead, or their history splits
    across two records. Needs the owner's approval.
    """
    if await db.get_property(ctx.owner_id, args.property_id) is None:
        return {"error": f"No property found with id {args.property_id}"}
    return await db.add_tenant(ctx.owner_id, args.model_dump(mode="json"))


async def _update_tenant_card(ctx: ToolCtx, args: UpdateTenantArgs) -> tuple[str, dict]:
    tenant = await db.get_tenant(ctx.owner_id, args.tenant_id)
    who = tenant["name"] if tenant else args.tenant_id
    card = {"Tenant": who}
    for field, new in args.changes().items():
        old = (tenant or {}).get(field)
        label = field.replace("_", " ").capitalize()
        card[label] = f"{old} → {new}" if old not in (None, "") else str(new)
    return f"Update {who}", card


@tool(agent=AGENT, args=UpdateTenantArgs, effect=Effect.WRITE, approval=Approval.REQUIRED, summarize=_update_tenant_card)
async def update_tenant(ctx: ToolCtx, args: UpdateTenantArgs) -> dict:
    """Corrects or fills in details on an existing tenant - a typo, a rent
    change, missing lease dates. Pass only the fields being changed; pass an
    empty string to clear a text field. Needs the owner's approval.
    """
    changes = args.changes()
    if not changes:
        return {"error": "No fields to change were given."}
    try:
        return await db.update_tenant(ctx.owner_id, args.tenant_id, changes)
    except (LookupError, ValueError) as e:
        return {"error": str(e)}
