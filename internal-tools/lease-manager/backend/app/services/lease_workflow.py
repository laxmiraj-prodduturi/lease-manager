"""A lease's life after it's created: review answers, the ready-to-sign
gate, sending for e-signature, and syncing signature progress back.

Shared by the REST routes (app/routers/leases.py) and the agents' tools, so
the chat assistant and the Review page apply exactly the same validation.
Raises domain errors, never HTTPException - each caller maps them to its
own surface (an HTTP status, or an error the model can read).
"""
import datetime

from app.services import attachments, audit, db, document_filing, signwell
from app.services.lease_pdf import build_pdf
from app.services.lease_pipeline import (
    MOVE_IN_LINES,
    MissingTemplateError,
    apply_move_in_balances,
    build_pipeline_answers,
    housing_provider_signers,
    load_field_schema,
    merge_answers,
    tenant_signers,
)
from app.services.lease_validation import blocking_issues, issue_messages, validate_answers


class LeaseNotFound(LookupError):
    pass


class LeaseDataMissing(LookupError):
    """The lease points at a property or tenant that no longer exists."""


class LeaseNotReady(Exception):
    def __init__(self, message: str, blocking: list[str]):
        super().__init__(message)
        self.message = message
        self.blocking = blocking


class LeaseStateConflict(Exception):
    pass


class SigningUnavailable(Exception):
    pass


# Re-exported so callers catch one module's errors.
TemplateMissing = MissingTemplateError
SigningFailed = signwell.SignWellError


async def get_lease(owner_id: str, lease_id: str) -> dict:
    lease = await db.get_lease(owner_id, lease_id)
    if lease is None:
        raise LeaseNotFound("Lease not found")
    return lease


async def load_property_and_tenants(owner_id: str, lease: dict) -> tuple[dict, list[dict]]:
    """The property and every co-tenant on this lease, in the order they
    were named on it (Mongo returns them unordered).
    """
    property_ = await db.get_property(owner_id, lease["property_id"])
    tenant_ids = lease.get("tenant_ids") or []
    found = await db.get_tenants_by_ids(owner_id, tenant_ids)
    by_id = {t["tenant_id"]: t for t in found}
    tenants = [by_id[tid] for tid in tenant_ids if tid in by_id]
    if property_ is None or not tenants:
        raise LeaseDataMissing("Lease references missing property/tenant")
    return property_, tenants


async def current_answers(owner_id: str, lease: dict) -> tuple[dict, dict, list[dict]]:
    """(property, answers, tenants): the auto-derived defaults overlaid with
    anything saved from the review form. Raises TemplateMissing if the owner
    hasn't filled in Settings yet.
    """
    property_, tenants = await load_property_and_tenants(owner_id, lease)
    template = await db.get_standard_template(owner_id)
    owner = await db.get_owner_by_id(owner_id) or {}
    defaults = build_pipeline_answers(template, property_, tenants, lease, owner_email=owner.get("email", ""))
    answers = apply_move_in_balances(merge_answers(defaults, lease.get("extra_answers") or {}))
    return property_, answers, tenants


async def review(owner_id: str, lease_id: str) -> dict:
    lease = await get_lease(owner_id, lease_id)
    _, answers, tenants = await current_answers(owner_id, lease)
    issues = validate_answers(answers, signers=await signing_slots(owner_id, tenants))
    return {
        "schema": load_field_schema(),
        "answers": answers,
        "issues": issues,
        "blocking_issues": blocking_issues(issues),
        "status": lease["status"],
    }


# Answers that are always calculated (see apply_move_in_balances), so a
# saved copy would only ever be stale.
COMPUTED_ANSWERS = {balance_id for _, _, balance_id in MOVE_IN_LINES}


async def save_answers(owner_id: str, lease_id: str, answers: dict) -> None:
    await get_lease(owner_id, lease_id)
    answers = {k: v for k, v in answers.items() if k not in COMPUTED_ANSWERS}
    await db.update_lease_answers(owner_id, lease_id, answers)


async def render_draft(owner_id: str, lease_id: str) -> bytes:
    lease = await get_lease(owner_id, lease_id)
    property_, answers, tenants = await current_answers(owner_id, lease)
    issues = validate_answers(answers, signers=await signing_slots(owner_id, tenants))
    return build_pdf(
        answers,
        property_["address"],
        lease.get("notes", ""),
        answers["agreement_date"],
        issues=issue_messages(issues),
        appendix=await attachments.lease_attachments(),
    )


async def mark_ready(owner_id: str, lease_id: str) -> dict:
    """Marks a reviewed lease ready for signature. Refuses while anything
    blocking stands - it re-derives the answers rather than trusting what a
    client last saw.
    """
    lease = await get_lease(owner_id, lease_id)
    _, answers, tenants = await current_answers(owner_id, lease)
    blocking = blocking_issues(validate_answers(answers, signers=await signing_slots(owner_id, tenants)))
    if blocking:
        raise LeaseNotReady("This lease isn't ready to sign yet.", blocking)
    await db.update_lease_status(owner_id, lease_id, "final")
    return await db.get_lease(owner_id, lease_id)


async def signing_slots(owner_id: str, tenants: list[dict]) -> list[dict]:
    """Every place this lease gets signed, in signing order: each co-tenant
    first, then each owner signer, so the lease is only executed on the
    owner's side once all tenants have actually signed. Signers beyond the
    form's two blocks per side sign the Additional Signature Addendum.

    These are signature *slots*, not recipients - two slots can belong to
    one person (see signwell.plan_signing). The first owner signer's invite
    goes to their Settings signing email, falling back to the account's
    login email, so an owner who never filled that in still gets their
    countersignature request somewhere they'll see it. Further owner
    signers have no fallback: their invite can't go to someone else.
    """
    template = await db.get_standard_template(owner_id) or {}
    owner = await db.get_owner_by_id(owner_id) or {}

    slots = [{k: s[k] for k in ("slot", "name", "email")} for s in tenant_signers(tenants)]
    hp = [{k: s[k] for k in ("slot", "name", "email")} for s in housing_provider_signers(template)]
    if not hp:
        hp = [{"slot": "hp1", "name": str(template.get("landlord_name") or "").strip() or owner.get("name", "Housing Provider"), "email": ""}]
    hp[0]["email"] = hp[0]["email"] or owner.get("email", "")
    return slots + hp


async def send_for_signature(owner_id: str, lease_id: str) -> dict:
    """Renders the lease with invisible SignWell signature tags and emails
    signing invites to every tenant, then the landlord.

    Re-runs the same blocking validation as mark_ready rather than trusting
    the lease's stored status: this is the point of no return, since once a
    tenant has the email they've seen the document.
    """
    if not signwell.is_configured():
        raise SigningUnavailable("SignWell is not configured. Set SIGNWELL_API_KEY in the backend's .env.")

    lease = await get_lease(owner_id, lease_id)
    if lease["status"] == "out_for_signature":
        raise LeaseStateConflict(
            "This lease is already out for signature. Refresh its status, or void it in "
            "SignWell before sending again."
        )
    if lease["status"] == "signed":
        raise LeaseStateConflict("This lease is already signed.")

    property_, answers, tenants = await current_answers(owner_id, lease)
    blocking = blocking_issues(validate_answers(answers, signers=await signing_slots(owner_id, tenants)))
    if blocking:
        raise LeaseNotReady("This lease isn't ready to send for signature yet.", blocking)

    slots = await signing_slots(owner_id, tenants)
    no_email = [s["name"] for s in slots if not s["email"]]
    if no_email:
        raise LeaseNotReady(
            "Everyone who signs needs an email address for their invite.",
            [f"{name} has no email address on file." for name in no_email],
        )
    # Recipients and tags are built together: a signer number is a position
    # in the recipients list, and that list collapses slots which share an
    # email address into one person.
    recipients, signing_tags = signwell.plan_signing(slots)

    pdf_bytes = build_pdf(
        answers,
        property_["address"],
        lease.get("notes", ""),
        answers["agreement_date"],
        # No warning banner on the copy people sign: validation already
        # passed, and a red "NOT READY TO SIGN" box on the document a tenant
        # is being asked to sign would be worse than useless.
        issues=None,
        signing_tags=signing_tags,
        appendix=await attachments.lease_attachments(),
    )

    document = await signwell.send_for_signature(
        pdf_bytes=pdf_bytes,
        file_name=f"lease-{lease_id}.pdf",
        document_name=f"Residential Lease — {property_['address']}",
        subject=f"Please sign your lease for {property_['address']}",
        message=(
            "Your residential lease agreement is ready for signature. Please review the "
            "whole document, then sign where indicated."
        ),
        recipients=recipients,
    )

    await db.update_lease_sent_for_signature(
        owner_id,
        lease_id,
        document_id=str(document.get("id") or ""),
        recipients=signwell.recipient_progress(document) or recipients,
        sent_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
    )
    return await db.get_lease(owner_id, lease_id)


async def sync_signature(owner_id: str, lease: dict) -> None:
    """Polls one out-for-signature lease and applies whatever changed.

    On completion the executed PDF is stored in S3 *before* the lease is
    promoted to signed, so a lease is never marked signed without the
    document that proves it being safely on file.
    """
    document_id = lease.get("signwell_document_id")
    if not document_id:
        return

    document = await signwell.get_document(document_id)
    await db.update_lease_signature_progress(owner_id, lease["lease_id"], signwell.recipient_progress(document))

    if signwell.is_completed(document):
        pdf_bytes = await signwell.completed_pdf(document_id)
        # The signers finished it, not whoever happened to refresh.
        with audit.acting_as("signwell", document_id=document_id):
            filed = await document_filing.store_and_file(
                owner_id,
                property_id=lease["property_id"],
                document_type="signed_lease",
                content=pdf_bytes,
                original_filename=f"{lease['lease_id']}-signed.pdf",
                source="signwell",
                lease_id=lease["lease_id"],
                tenant_ids=lease.get("tenant_ids") or [],
            )
            await db.update_lease_signed(owner_id, lease["lease_id"], filed["storage_uri"])
    elif signwell.is_dead(document):
        # Declined, expired or voided: drop back to final so it can be
        # corrected and re-sent, rather than sitting out for signature for
        # a signature that is never coming.
        with audit.acting_as("signwell", document_id=document_id):
            await db.update_lease_status(owner_id, lease["lease_id"], "final")


async def refresh_all_signatures(owner_id: str) -> list[dict]:
    """Polls every lease currently out for signature and returns the full
    lease list. There's no webhook, so nothing updates until someone asks.

    One unreachable document doesn't fail the batch: the others still sync
    and the caller still gets fresh leases back.
    """
    if signwell.is_configured():
        for lease in await db.list_leases_awaiting_signature(owner_id):
            try:
                await sync_signature(owner_id, lease)
            except signwell.SignWellError:
                continue
    return await db.list_leases(owner_id)
