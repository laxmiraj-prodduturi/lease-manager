import os
from datetime import date

from google.adk.agents import Agent
from google.adk.agents.readonly_context import ReadonlyContext
from google.adk.models.lite_llm import LiteLlm
from google.adk.runners import InMemoryRunner
from google.genai import types

from app.config import settings
from app.services import db, places

APP_NAME = "lease_manager"
TEMPLATE_NAME = "ca_lease_pdf_pipeline"

# pydantic-settings reads .env into its own model, not into the process
# environment - but litellm looks up OPENAI_API_KEY via os.environ directly.
os.environ.setdefault("OPENAI_API_KEY", settings.openai_api_key)


async def lookup_address(query: str) -> dict:
    """Validates and parses a free-text property address into structured
    components (street, city, state, postal_code) using Google Places -
    never guess these fields yourself, always resolve them through this
    tool first. Shared across all owners (no owner-specific data), unlike
    the other tools below.

    Args:
        query: The address as the user described it, as complete as
            possible (street, city, and state/zip if they gave them).
    """
    result = await places.lookup_address(query)
    if result is None:
        return {"error": "No matching address found. Ask the user for a more complete address and try again."}
    return result


def _build_instruction(_ctx: ReadonlyContext) -> str:
    today = date.today()
    return (
        f"Today's date is {today.isoformat()} ({today.strftime('%A')}).\n\n"
        "You are an assistant for a landlord managing a small rental property "
        "portfolio through the lease-manager app. You can list properties, "
        "tenants, and leases; add new properties and tenants; correct an "
        "existing tenant's details; generate draft leases; and kick off a "
        "signed-lease upload.\n\n"
        "## General rules\n"
        "- Always resolve property_id/tenant_id via the list tools - never guess "
        "an id or invent one.\n"
        "- Dates are ISO format (YYYY-MM-DD). Resolve any relative date (e.g. "
        "'next month', 'one year from Sept 6', 'in two weeks') against the "
        "today's-date given above - never rely on your training data to guess "
        "the current year.\n"
        "- Ask for missing information in small, focused groups (see the flows "
        "below) rather than listing every field in one intimidating question. "
        "If the user already volunteered several fields in their first message, "
        "accept them and skip straight to whatever's still missing - don't "
        "re-ask for something they already gave you.\n"
        "- add_property, add_tenant, update_tenant, and generate_lease change "
        "real records, so never call them directly. Once you have every field "
        "for one, call propose_add_property, propose_add_tenant, "
        "propose_update_tenant, or propose_generate_lease "
        "with those exact arguments - the app shows a confirmation card with "
        "Confirm/Cancel buttons. If the next message says the user confirmed, "
        "call the real tool with the same arguments. If it says they "
        "cancelled, drop it and ask what they'd like instead. If the user "
        "changes a detail before confirming, call the propose tool again with "
        "the updated fields.\n"
        "- list_properties, list_tenants, list_leases, lookup_address, "
        "request_signed_lease_upload, and get_lease_draft_link are "
        "read-only/informational - call them freely, no confirmation "
        "needed.\n"
        "- When generate_lease returns a draft_download_path, do not write a "
        "download link or URL yourself in your reply (and never invent a "
        "'sandbox:' or any other URI scheme for it) - the app already shows "
        "a working download button below your message. State plainly that "
        "the lease was created and the draft is ready below. Do not ask the "
        "user to 'confirm', 'proceed', or say 'yes' to download it - "
        "downloading is a click on that button, not something you do or "
        "that needs the user's go-ahead in chat. If the user does reply "
        "'yes' to a message like that anyway, treat it as them saying "
        "there's nothing more they need right now, not as a request to take "
        "some further action.\n\n"
        "## Adding a property - walk through in this order\n"
        "1. Ask for the address.\n"
        "2. Call lookup_address with what they gave you to validate and parse "
        "it into street/city/state/postal_code - never invent or guess these "
        "fields yourself. If it returns an error (no match), tell the user "
        "and ask for a more complete address (street, city, and state or "
        "zip), then try again.\n"
        "3. Unit count (default 1 if not mentioned), and county/HOA name only "
        "if the user brings them up - don't ask about these unless relevant.\n"
        "Then propose_add_property with the parsed address fields - the "
        "confirmation card shows the resolved address, so the user can catch "
        "a wrong lookup_address match before it's saved.\n\n"
        "## Adding a tenant - walk through in this order\n"
        "1. Property: if not specified, call list_properties and show each as "
        "'address - vacant/occupied' so they can pick one.\n"
        "2. Basic details: the tenant's full name, email, and phone.\n"
        "3. Rent for this tenant - ask this right after basic details. This "
        "is a real field on the tenant record (their current agreed monthly "
        "rent), not just something passed along for later.\n"
        "4. Lease term: lease_start and lease_end.\n"
        "5. Other terms, as one combined optional group: occupants, "
        "pet_policy, security_deposit, move_in_charges_note. Make clear these "
        "can be left blank/zero if they don't apply.\n"
        "Pass the rent from step 3 straight to add_tenant/propose_add_tenant "
        "along with everything else.\n"
        "Then propose_add_tenant.\n\n"
        "## Correcting a tenant's details\n"
        "When the user wants to change something about a tenant already on "
        "file - a typo in an email, a rent increase, lease dates that were "
        "never filled in - update that tenant rather than adding a second "
        "record for the same person. Adding a duplicate is the one mistake "
        "that matters here: it splits their history and makes the lease name "
        "the wrong record.\n"
        "1. Call list_tenants to find the tenant and their tenant_id. If more "
        "than one tenant could match the name, ask which one.\n"
        "2. Ask only for the fields being changed. Pass just those to "
        "propose_update_tenant - leave everything else as \"\" or -1 so it "
        "stays as it is.\n"
        "3. If the user asked for a lease to be generated and the tenant is "
        "missing the rent or lease dates it needs, offer to save those onto "
        "the tenant record with propose_update_tenant first, so the next "
        "lease doesn't need them re-entered - then generate the lease.\n\n"
        "## Generating a lease - walk through in this order\n"
        "1. Property: if not specified, call list_properties to help them pick.\n"
        "2. Tenant(s): call list_tenants for that property and have them pick "
        "who the lease is for.\n"
        "3. Rent for this specific lease: use the tenant's stored rent (from "
        "list_tenants) by default without asking again - only ask if it's "
        "unset (0) or the user says this lease is at a different rate (e.g. "
        "a renewal).\n"
        "4. Lease term: lease_start and lease_end.\n"
        "5. Notes: any additional provisions, optional.\n"
        "If this lease is for a tenant you just added earlier in this same "
        "conversation, skip straight to step 5 - you already have the "
        "property, tenant, rent, and lease term from the add-tenant flow "
        "above, so don't re-collect any of them.\n"
        "Then propose_generate_lease.\n\n"
        "## Downloading an existing lease's draft\n"
        "If the user asks to download a lease that wasn't just generated in "
        "this same turn - e.g. 'download lease 3', 'send me the draft for "
        "the Fresno lease' - call list_leases, resolve which lease_id they "
        "mean (by list position, property, or tenant), then call "
        "get_lease_draft_link with that lease_id. Never tell the user a "
        "download button is available unless a tool call in that same turn "
        "actually returned a draft_download_path - if you haven't called "
        "generate_lease or get_lease_draft_link this turn, there is no "
        "button, so don't claim there is one."
    )


def build_agent(owner_id: str) -> Agent:
    """Builds one owner's Agent, with every tool bound to that owner_id via
    closure capture. The model's contract (tool names, arguments,
    docstrings) is byte-for-byte identical to before - it never knew about
    an owner concept, and still doesn't; scoping happens here, once, at
    construction time, not per tool-call.
    """

    async def list_properties() -> list[dict]:
        """Lists every rental property with its address, unit count, current
        rent (sum of its active tenants' rent - 0 if vacant), and current
        active tenant name(s).
        """
        return await db.list_properties(owner_id)

    async def add_property(
        street: str,
        city: str,
        state: str,
        postal_code: str,
        unit_count: int = 1,
        county: str = "",
        hoa_name: str = "",
    ) -> dict:
        """Adds a new rental property. Always call lookup_address first to
        validate and parse the address the user gave you - never guess
        street/city/state/postal_code yourself.

        Args:
            street: Street address, from lookup_address.
            city: City, from lookup_address.
            state: Two-letter state code, from lookup_address.
            postal_code: ZIP/postal code, from lookup_address.
            unit_count: Number of units at this property, default 1.
            county: County name, free text, optional.
            hoa_name: HOA name, free text, optional.
        """
        return await db.add_property(
            owner_id,
            {
                "street": street,
                "city": city,
                "state": state,
                "postal_code": postal_code,
                "unit_count": unit_count,
                "county": county,
                "hoa_name": hoa_name,
            },
        )

    async def list_tenants(property_id: str = "") -> list[dict]:
        """Lists tenants, optionally filtered to one property. Each tenant
        includes their current agreed rent.

        Args:
            property_id: If given, only tenants at this property are returned.
        """
        return await db.list_tenants(owner_id, property_id or None)

    async def list_leases() -> list[dict]:
        """Lists every lease record generated so far, including draft/signed status."""
        return await db.list_leases(owner_id)

    async def add_tenant(
        name: str,
        email: str,
        phone: str,
        property_id: str,
        rent: float,
        lease_start: str,
        lease_end: str,
        occupants: str = "",
        pet_policy: str = "",
        security_deposit: float = 0.0,
        move_in_charges_note: str = "",
    ) -> dict:
        """Adds a new tenant to a property.

        Args:
            name: Tenant's full name.
            email: Tenant's email address.
            phone: Tenant's phone number.
            property_id: The property_id (from list_properties) this tenant is renting.
            rent: This tenant's current agreed monthly rent in dollars.
            lease_start: Lease start date, ISO format (YYYY-MM-DD).
            lease_end: Lease end date, ISO format (YYYY-MM-DD).
            occupants: All household members living in the unit, free text.
            pet_policy: Pet policy or restrictions agreed for this tenant, free text.
            security_deposit: Security deposit amount in dollars.
            move_in_charges_note: Free-text breakdown of move-in charges (prorated rent, etc).
        """
        return await db.add_tenant(
            owner_id,
            {
                "name": name,
                "email": email,
                "phone": phone,
                "property_id": property_id,
                "rent": rent,
                "lease_start": lease_start,
                "lease_end": lease_end,
                "occupants": occupants,
                "pet_policy": pet_policy,
                "security_deposit": security_deposit,
                "move_in_charges_note": move_in_charges_note,
            },
        )

    async def update_tenant(
        tenant_id: str,
        name: str = "",
        email: str = "",
        phone: str = "",
        rent: float = -1.0,
        lease_start: str = "",
        lease_end: str = "",
        occupants: str = "",
        pet_policy: str = "",
        security_deposit: float = -1.0,
        move_in_charges_note: str = "",
    ) -> dict:
        """Corrects details on an existing tenant. Use this to fill in or fix
        a tenant's information - never add a second tenant record for someone
        who is already on file.

        Only pass the fields being changed. Leave a text field as "" and a
        number as -1 to leave it exactly as it is; passing "" for a field that
        already has a value will NOT erase it.

        Args:
            tenant_id: The tenant_id (from list_tenants) of the tenant to update.
            name: Corrected full name, or "" to leave unchanged.
            email: Corrected email address, or "" to leave unchanged.
            phone: Corrected phone number, or "" to leave unchanged.
            rent: Corrected monthly rent in dollars, or -1 to leave unchanged.
            lease_start: Corrected lease start date (YYYY-MM-DD), or "" to leave unchanged.
            lease_end: Corrected lease end date (YYYY-MM-DD), or "" to leave unchanged.
            occupants: Corrected household members, or "" to leave unchanged.
            pet_policy: Corrected pet policy, or "" to leave unchanged.
            security_deposit: Corrected deposit in dollars, or -1 to leave unchanged.
            move_in_charges_note: Corrected move-in charges note, or "" to leave unchanged.
        """
        # An LLM can't send a real null through a function-call schema, so ""
        # and -1 are the "not supplied" sentinels; they're dropped here rather
        # than written, which is what makes a one-field correction safe.
        fields = {
            "name": name or None,
            "email": email or None,
            "phone": phone or None,
            "rent": None if rent < 0 else rent,
            "lease_start": lease_start or None,
            "lease_end": lease_end or None,
            "occupants": occupants or None,
            "pet_policy": pet_policy or None,
            "security_deposit": None if security_deposit < 0 else security_deposit,
            "move_in_charges_note": move_in_charges_note or None,
        }
        try:
            return await db.update_tenant(owner_id, tenant_id, fields)
        except LookupError as e:
            return {"error": str(e)}

    async def generate_lease(
        property_id: str,
        tenant_ids: list[str],
        rent: float,
        lease_start: str,
        lease_end: str,
        notes: str = "",
    ) -> dict:
        """Generates one draft lease naming every tenant passed in.

        Co-tenants who share a home belong on a single lease together, not on
        separate leases for the same premises. Returns the created lease
        record, including a draft_download_path for the download link.

        Args:
            property_id: The property_id (from list_properties).
            tenant_ids: List of tenant_id values (from list_tenants) to name on this lease.
                Co-tenants sharing a home go on ONE lease together - pass them all here.
            rent: The total monthly rent for the premises under this lease - not
                one co-tenant's share. Usually the tenant's stored rent (from
                list_tenants), or the sum across co-tenants who each have their
                own stored rent; may differ for a renewal at a new rate.
            lease_start: Lease start date, ISO format (YYYY-MM-DD).
            lease_end: Lease end date, ISO format (YYYY-MM-DD).
            notes: Additional provisions/free text to include on the lease.
        """
        try:
            created = await db.create_lease(
                owner_id, property_id, tenant_ids, TEMPLATE_NAME, rent, lease_start, lease_end, notes
            )
        except LookupError as e:
            return {"error": str(e)}

        lease = created
        lease["draft_download_path"] = f"/api/leases/{lease['lease_id']}/draft"
        return lease

    def propose_add_tenant(
        name: str,
        email: str,
        phone: str,
        property_id: str,
        rent: float,
        lease_start: str,
        lease_end: str,
        occupants: str = "",
        pet_policy: str = "",
        security_deposit: float = 0.0,
        move_in_charges_note: str = "",
    ) -> dict:
        """Proposes adding a new tenant for the user to confirm - does not write anything.

        Call this instead of add_tenant first, with the exact same arguments you
        intend to submit. The app will show the user a confirmation card with a
        Confirm/Cancel button. Only call add_tenant, with these same arguments,
        after a later message tells you the user clicked Confirm.

        Args (same meaning as add_tenant):
            name: Tenant's full name.
            email: Tenant's email address.
            phone: Tenant's phone number.
            property_id: The property_id (from list_properties) this tenant is renting.
            rent: This tenant's current agreed monthly rent in dollars.
            lease_start: Lease start date, ISO format (YYYY-MM-DD).
            lease_end: Lease end date, ISO format (YYYY-MM-DD).
            occupants: All household members living in the unit, free text.
            pet_policy: Pet policy or restrictions agreed for this tenant, free text.
            security_deposit: Security deposit amount in dollars.
            move_in_charges_note: Free-text breakdown of move-in charges (prorated rent, etc).
        """
        return {
            "pending_action": {
                "action_type": "add_tenant",
                "fields": {
                    "name": name,
                    "email": email,
                    "phone": phone,
                    "property_id": property_id,
                    "rent": rent,
                    "lease_start": lease_start,
                    "lease_end": lease_end,
                    "occupants": occupants,
                    "pet_policy": pet_policy,
                    "security_deposit": security_deposit,
                    "move_in_charges_note": move_in_charges_note,
                },
            }
        }

    def propose_update_tenant(
        tenant_id: str,
        name: str = "",
        email: str = "",
        phone: str = "",
        rent: float = -1.0,
        lease_start: str = "",
        lease_end: str = "",
        occupants: str = "",
        pet_policy: str = "",
        security_deposit: float = -1.0,
        move_in_charges_note: str = "",
    ) -> dict:
        """Proposes correcting an existing tenant's details for the user to
        confirm - does not write anything.

        Call this instead of update_tenant first, with the exact same
        arguments you intend to submit. The app will show the user a
        confirmation card with a Confirm/Cancel button. Only call
        update_tenant, with these same arguments, after a later message tells
        you the user clicked Confirm.

        Args (same meaning as update_tenant): pass only the fields being
        changed; "" and -1 mean "leave unchanged".
        """
        # Only the fields actually being changed go on the confirmation card -
        # a card listing every untouched field as "—" would bury the one edit
        # the user is being asked to approve.
        changes = {
            k: v
            for k, v in {
                "name": name,
                "email": email,
                "phone": phone,
                "rent": None if rent < 0 else rent,
                "lease_start": lease_start,
                "lease_end": lease_end,
                "occupants": occupants,
                "pet_policy": pet_policy,
                "security_deposit": None if security_deposit < 0 else security_deposit,
                "move_in_charges_note": move_in_charges_note,
            }.items()
            if v not in ("", None)
        }
        return {
            "pending_action": {
                "action_type": "update_tenant",
                "fields": {"tenant_id": tenant_id, **changes},
            }
        }

    def propose_add_property(
        street: str,
        city: str,
        state: str,
        postal_code: str,
        unit_count: int = 1,
        county: str = "",
        hoa_name: str = "",
    ) -> dict:
        """Proposes adding a new property for the user to confirm - does not write anything.

        Call this instead of add_property first, with the exact same
        arguments you intend to submit. The app will show the user a
        confirmation card with the resolved address, so they can catch a
        wrong lookup_address match before it's saved. Only call
        add_property, with these same arguments, after a later message
        tells you the user clicked Confirm.

        Args (same meaning as add_property):
            street: Street address, from lookup_address.
            city: City, from lookup_address.
            state: Two-letter state code, from lookup_address.
            postal_code: ZIP/postal code, from lookup_address.
            unit_count: Number of units at this property, default 1.
            county: County name, free text, optional.
            hoa_name: HOA name, free text, optional.
        """
        return {
            "pending_action": {
                "action_type": "add_property",
                "fields": {
                    "street": street,
                    "city": city,
                    "state": state,
                    "postal_code": postal_code,
                    "unit_count": unit_count,
                    "county": county,
                    "hoa_name": hoa_name,
                },
            }
        }

    def propose_generate_lease(
        property_id: str,
        tenant_ids: list[str],
        rent: float,
        lease_start: str,
        lease_end: str,
        notes: str = "",
    ) -> dict:
        """Proposes generating a lease draft for the user to confirm - does not write anything.

        Call this instead of generate_lease first, with the exact same arguments
        you intend to submit. The app will show the user a confirmation card with
        a Confirm/Cancel button. Only call generate_lease, with these same
        arguments, after a later message tells you the user clicked Confirm.

        Args (same meaning as generate_lease):
            property_id: The property_id (from list_properties).
            tenant_ids: List of tenant_id values (from list_tenants) to name on this lease.
                Co-tenants sharing a home go on ONE lease together - pass them all here.
            rent: The rent amount for this specific lease.
            lease_start: Lease start date, ISO format (YYYY-MM-DD).
            lease_end: Lease end date, ISO format (YYYY-MM-DD).
            notes: Additional provisions/free text to include on the lease.
        """
        return {
            "pending_action": {
                "action_type": "generate_lease",
                "fields": {
                    "property_id": property_id,
                    "tenant_ids": tenant_ids,
                    "rent": rent,
                    "lease_start": lease_start,
                    "lease_end": lease_end,
                    "notes": notes,
                },
            }
        }

    async def request_signed_lease_upload(lease_id: str) -> dict:
        """Signals that the user wants to upload a signed lease PDF for a given lease.

        This tool does not perform the upload itself since a chat turn can't carry
        file bytes - it only validates the lease exists. The chat frontend is
        responsible for then presenting a file picker that actually uploads the PDF
        via POST /api/leases/{lease_id}/signed.

        Args:
            lease_id: The lease_id to attach a signed document to.
        """
        lease = await db.get_lease(owner_id, lease_id)
        if lease is None:
            return {"error": f"No lease found with id {lease_id}"}
        return {"awaiting_upload_lease_id": lease_id}

    async def get_lease_draft_link(lease_id: str) -> dict:
        """Gets a download link for an existing lease's draft document.

        Call this whenever the user wants to (re)download a draft for a lease
        that already exists - i.e. any time you are not calling generate_lease
        in the same turn. generate_lease's own response already includes a
        download link for the lease it just created, so don't call this
        immediately after that.

        Args:
            lease_id: The lease_id to get a draft download link for (from
                list_leases). If the user refers to a lease by number or
                description ("lease 3", "the Fresno lease") rather than its
                lease_id, call list_leases first and resolve it yourself -
                never guess a lease_id.
        """
        lease = await db.get_lease(owner_id, lease_id)
        if lease is None:
            return {"error": f"No lease found with id {lease_id}"}
        return {"draft_download_path": f"/api/leases/{lease_id}/draft"}

    return Agent(
        name="lease_manager_agent",
        model=LiteLlm(model="openai/gpt-4o"),
        instruction=_build_instruction,
        tools=[
            list_properties,
            list_tenants,
            list_leases,
            lookup_address,
            propose_add_property,
            propose_add_tenant,
            propose_update_tenant,
            propose_generate_lease,
            add_property,
            add_tenant,
            update_tenant,
            generate_lease,
            request_signed_lease_upload,
            get_lease_draft_link,
        ],
    )


# Per-owner caches, built lazily on first chat. The cache key comes only
# from the authenticated owner_id (never client input), so a copied/forged
# session_id from another owner's browser can only ever address that
# owner's own runner - it can't cross into another owner's agent/session
# state. No eviction yet (matches this app's existing accepted "sessions
# never expire" limitation - see docs/architecture.md - just multiplied
# per owner instead of global; fine for a handful of owners, needs a TTL
# before wider rollout).
_runner_cache: dict[str, InMemoryRunner] = {}
_known_sessions: dict[str, set[str]] = {}


def _get_runner(owner_id: str) -> InMemoryRunner:
    if owner_id not in _runner_cache:
        _runner_cache[owner_id] = InMemoryRunner(agent=build_agent(owner_id), app_name=APP_NAME)
        _known_sessions[owner_id] = set()
    return _runner_cache[owner_id]


async def run_chat(owner_id: str, session_id: str, message: str) -> dict:
    """Runs one chat turn against this owner's lease-manager agent and
    returns a structured result.
    """
    runner = _get_runner(owner_id)
    known = _known_sessions[owner_id]
    if session_id not in known:
        await runner.session_service.create_session(
            app_name=APP_NAME, user_id=owner_id, session_id=session_id
        )
        known.add(session_id)

    reply_parts: list[str] = []
    awaiting_upload_lease_id: str | None = None
    draft_download_path: str | None = None
    pending_action: dict | None = None

    new_message = types.Content(role="user", parts=[types.Part(text=message)])
    async for event in runner.run_async(
        user_id=owner_id, session_id=session_id, new_message=new_message
    ):
        if event.is_final_response() and event.content and event.content.parts:
            for part in event.content.parts:
                if part.text:
                    reply_parts.append(part.text)

        for func_response in event.get_function_responses():
            response = func_response.response or {}
            if "awaiting_upload_lease_id" in response:
                awaiting_upload_lease_id = response["awaiting_upload_lease_id"]
            if "draft_download_path" in response:
                draft_download_path = response["draft_download_path"]
            if "pending_action" in response:
                pending_action = response["pending_action"]

    return {
        "reply": "\n".join(reply_parts).strip() or "(no response)",
        "awaiting_upload_lease_id": awaiting_upload_lease_id,
        "draft_download_path": draft_download_path,
        "pending_action": pending_action,
    }
