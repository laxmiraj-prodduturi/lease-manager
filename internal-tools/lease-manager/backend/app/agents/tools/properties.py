"""Portfolio agent tools: the owner's properties and address resolution."""
from pydantic import BaseModel, Field

from app.agents.registry import Approval, Effect, ToolCtx, tool
from app.services import db, places

AGENT = "portfolio"


class NoArgs(BaseModel):
    pass


class PropertyRef(BaseModel):
    property_id: str = Field(description="A property_id from list_properties.")


class AddressQuery(BaseModel):
    query: str = Field(
        description="The address as the owner described it, as complete as possible "
        "(street, city, and state/zip if given)."
    )


class AddPropertyArgs(BaseModel):
    street: str = Field(description="Street address, from lookup_address.")
    city: str = Field(description="City, from lookup_address.")
    state: str = Field(description="Two-letter state code, from lookup_address.", min_length=2, max_length=2)
    postal_code: str = Field(description="ZIP/postal code, from lookup_address.")
    unit_count: int = Field(default=1, ge=1, description="Number of units at this property.")
    county: str = Field(default="", description="County name, optional.")
    hoa_name: str = Field(default="", description="HOA name, optional.")


@tool(agent=AGENT, args=NoArgs, shared_with=("tenants", "leases", "signing", "documents", "reminders"))
async def list_properties(ctx: ToolCtx, args: NoArgs) -> list[dict]:
    """Lists every rental property with its property_id, address, unit count,
    current rent (sum of its active tenants' rent - 0 if vacant), and current
    active tenant name(s).
    """
    return await db.list_properties(ctx.owner_id)


@tool(agent=AGENT, args=PropertyRef)
async def get_property(ctx: ToolCtx, args: PropertyRef) -> dict:
    """Full details for one property: address parts, county, HOA, parking,
    utilities, keys, current tenants and rent.
    """
    found = await db.get_property_detail(ctx.owner_id, args.property_id)
    return found or {"error": f"No property found with id {args.property_id}"}


@tool(agent=AGENT, args=AddressQuery)
async def lookup_address(ctx: ToolCtx, args: AddressQuery) -> dict:
    """Validates a free-text address and parses it into street, city, state
    and postal_code using Google Places. Always resolve an address through
    this before adding a property - never guess the parts yourself.
    """
    result = await places.lookup_address(args.query)
    if result is None:
        return {"error": "No matching address found. Ask for a more complete address (street, city, state or zip)."}
    return result


def _add_property_card(ctx: ToolCtx, args: AddPropertyArgs) -> tuple[str, dict]:
    card = {
        "Address": db.format_address(args.street, args.city, args.state, args.postal_code),
        "Units": args.unit_count,
    }
    if args.county:
        card["County"] = args.county
    if args.hoa_name:
        card["HOA"] = args.hoa_name
    return "Add property", card


@tool(agent=AGENT, args=AddPropertyArgs, effect=Effect.WRITE, approval=Approval.REQUIRED, summarize=_add_property_card)
async def add_property(ctx: ToolCtx, args: AddPropertyArgs) -> dict:
    """Adds a new rental property. The address parts must come from
    lookup_address. Needs the owner's approval: calling this shows them a
    card with the resolved address, and nothing is saved until they approve.
    """
    created = await db.add_property(ctx.owner_id, args.model_dump())
    await ctx.artifact("property_added", property_id=created["property_id"], address=created["address"])
    return created
