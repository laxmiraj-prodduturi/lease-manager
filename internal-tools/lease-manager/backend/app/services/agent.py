import os

from google.adk.agents import Agent
from google.adk.models.lite_llm import LiteLlm
from google.adk.runners import InMemoryRunner
from google.genai import types

from app.config import settings
from app.services import sheets

APP_NAME = "lease_manager"
USER_ID = "landlord"  # single-admin tool, no multi-user auth
TEMPLATE_NAME = "lease_template.docx"

# pydantic-settings reads .env into its own model, not into the process
# environment - but litellm looks up OPENAI_API_KEY via os.environ directly.
os.environ.setdefault("OPENAI_API_KEY", settings.openai_api_key)


def list_properties() -> list[dict]:
    """Lists every rental property with its address, rent, unit count, and current active tenant name(s)."""
    return sheets.list_properties()


def list_tenants(property_id: str = "") -> list[dict]:
    """Lists tenants, optionally filtered to one property.

    Args:
        property_id: If given, only tenants at this property are returned.
    """
    return sheets.list_tenants(property_id or None)


def list_leases() -> list[dict]:
    """Lists every lease record generated so far, including draft/signed status."""
    return sheets.list_leases()


def add_tenant(
    name: str,
    email: str,
    phone: str,
    property_id: str,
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
        lease_start: Lease start date, ISO format (YYYY-MM-DD).
        lease_end: Lease end date, ISO format (YYYY-MM-DD).
        occupants: All household members living in the unit, free text.
        pet_policy: Pet policy or restrictions agreed for this tenant, free text.
        security_deposit: Security deposit amount in dollars.
        move_in_charges_note: Free-text breakdown of move-in charges (prorated rent, etc).
    """
    return sheets.add_tenant(
        {
            "name": name,
            "email": email,
            "phone": phone,
            "property_id": property_id,
            "lease_start": lease_start,
            "lease_end": lease_end,
            "occupants": occupants,
            "pet_policy": pet_policy,
            "security_deposit": security_deposit,
            "move_in_charges_note": move_in_charges_note,
        }
    )


def generate_lease(
    property_id: str,
    tenant_ids: list[str],
    rent: float,
    lease_start: str,
    lease_end: str,
    notes: str = "",
) -> dict:
    """Generates a draft lease for one or more tenants at a property.

    One lease row is created per tenant id, so roommates each get their own
    signed-document slot. Returns the first created lease record, including a
    draft_download_path that can be turned into a download link.

    Args:
        property_id: The property_id (from list_properties).
        tenant_ids: List of tenant_id values (from list_tenants) to generate leases for.
        rent: The rent amount for this specific lease (may differ from the property's
            list rent, e.g. a renewal at a new rate).
        lease_start: Lease start date, ISO format (YYYY-MM-DD).
        lease_end: Lease end date, ISO format (YYYY-MM-DD).
        notes: Additional provisions/free text to include on the lease.
    """
    try:
        created = sheets.create_leases(
            property_id, tenant_ids, TEMPLATE_NAME, rent, lease_start, lease_end, notes
        )
    except LookupError as e:
        return {"error": str(e)}

    lease = created[0]
    lease["draft_download_path"] = f"/api/leases/{lease['lease_id']}/draft"
    return lease


def propose_add_tenant(
    name: str,
    email: str,
    phone: str,
    property_id: str,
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
                "lease_start": lease_start,
                "lease_end": lease_end,
                "occupants": occupants,
                "pet_policy": pet_policy,
                "security_deposit": security_deposit,
                "move_in_charges_note": move_in_charges_note,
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
        tenant_ids: List of tenant_id values (from list_tenants) to generate leases for.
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


def request_signed_lease_upload(lease_id: str) -> dict:
    """Signals that the user wants to upload a signed lease PDF for a given lease.

    This tool does not perform the upload itself since a chat turn can't carry
    file bytes - it only validates the lease exists. The chat frontend is
    responsible for then presenting a file picker that actually uploads the PDF
    via POST /api/leases/{lease_id}/signed.

    Args:
        lease_id: The lease_id to attach a signed document to.
    """
    lease = sheets.get_lease(lease_id)
    if lease is None:
        return {"error": f"No lease found with id {lease_id}"}
    return {"awaiting_upload_lease_id": lease_id}


AGENT = Agent(
    name="lease_manager_agent",
    model=LiteLlm(model="openai/gpt-4o"),
    instruction=(
        "You are an assistant for a landlord managing a small rental property "
        "portfolio through the lease-manager app. You can list properties, "
        "tenants, and leases; add new tenants; generate draft leases; and kick "
        "off a signed-lease upload.\n\n"
        "## General rules\n"
        "- Always resolve property_id/tenant_id via the list tools - never guess "
        "an id or invent one.\n"
        "- Dates are ISO format (YYYY-MM-DD).\n"
        "- Ask for missing information in small, focused groups (see the flows "
        "below) rather than listing every field in one intimidating question. "
        "If the user already volunteered several fields in their first message, "
        "accept them and skip straight to whatever's still missing - don't "
        "re-ask for something they already gave you.\n"
        "- add_tenant and generate_lease create real records, so never call "
        "them directly. Once you have every field for one, call "
        "propose_add_tenant or propose_generate_lease with those exact "
        "arguments - the app shows a confirmation card with Confirm/Cancel "
        "buttons. If the next message says the user confirmed, call the real "
        "tool with the same arguments. If it says they cancelled, drop it and "
        "ask what they'd like instead. If the user changes a detail before "
        "confirming, call the propose tool again with the updated fields.\n"
        "- list_properties, list_tenants, list_leases, and "
        "request_signed_lease_upload are read-only/informational - call them "
        "freely, no confirmation needed.\n\n"
        "## Adding a tenant - walk through in this order\n"
        "1. Property: if not specified, call list_properties and show each as "
        "'address - rent - vacant/occupied' so they can pick one.\n"
        "2. Basic details: the tenant's full name, email, and phone.\n"
        "3. Lease term: lease_start and lease_end.\n"
        "4. Other terms, as one combined optional group: occupants, "
        "pet_policy, security_deposit, move_in_charges_note. Make clear these "
        "can be left blank/zero if they don't apply.\n"
        "Note: a tenant record has no rent field of its own - rent is set "
        "separately, per lease, in the generate-a-lease flow below (so the "
        "same tenant can be re-leased later at a different rent). Don't ask "
        "about rent here.\n"
        "Then propose_add_tenant.\n\n"
        "## Generating a lease - walk through in this order\n"
        "1. Property: if not specified, call list_properties to help them pick.\n"
        "2. Tenant(s): call list_tenants for that property and have them pick "
        "who the lease is for.\n"
        "3. Rent for this specific lease (may differ from the property's "
        "listed rent, e.g. a renewal).\n"
        "4. Lease term: lease_start and lease_end.\n"
        "5. Notes: any additional provisions, optional.\n"
        "Then propose_generate_lease."
    ),
    tools=[
        list_properties,
        list_tenants,
        list_leases,
        propose_add_tenant,
        propose_generate_lease,
        add_tenant,
        generate_lease,
        request_signed_lease_upload,
    ],
)

_runner = InMemoryRunner(agent=AGENT, app_name=APP_NAME)
_known_sessions: set[str] = set()


async def run_chat(session_id: str, message: str) -> dict:
    """Runs one chat turn against the lease-manager agent and returns a structured result."""
    if session_id not in _known_sessions:
        await _runner.session_service.create_session(
            app_name=APP_NAME, user_id=USER_ID, session_id=session_id
        )
        _known_sessions.add(session_id)

    reply_parts: list[str] = []
    awaiting_upload_lease_id: str | None = None
    draft_download_path: str | None = None
    pending_action: dict | None = None

    new_message = types.Content(role="user", parts=[types.Part(text=message)])
    async for event in _runner.run_async(
        user_id=USER_ID, session_id=session_id, new_message=new_message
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
