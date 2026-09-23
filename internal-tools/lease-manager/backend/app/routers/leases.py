import io

from fastapi import APIRouter, Body, Depends, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

import datetime

from app.dependencies import get_current_owner_id
from app.models import Lease, LeaseGenerateRequest
from app.services import db, signwell, storage
from app.services.lease_pdf import build_pdf
from app.services.lease_pipeline import MissingTemplateError, build_pipeline_answers, load_field_schema, merge_answers
from app.services.lease_validation import blocking_issues, issue_messages, validate_answers

router = APIRouter(prefix="/api/leases", tags=["leases"])

TEMPLATE_NAME = "ca_lease_pdf_pipeline"


async def _load_property_and_tenants(owner_id: str, lease: dict) -> tuple[dict, list[dict]]:
    """The property and every co-tenant on this lease, in the order they
    were named on it (Mongo returns them unordered).
    """
    property_ = await db.get_property(owner_id, lease["property_id"])
    tenant_ids = lease.get("tenant_ids") or []
    found = await db.get_tenants_by_ids(owner_id, tenant_ids)
    by_id = {t["tenant_id"]: t for t in found}
    tenants = [by_id[tid] for tid in tenant_ids if tid in by_id]
    if property_ is None or not tenants:
        raise HTTPException(status_code=404, detail="Lease references missing property/tenant")
    return property_, tenants


async def _get_lease_or_404(owner_id: str, lease_id: str) -> dict:
    lease = await db.get_lease(owner_id, lease_id)
    if lease is None:
        raise HTTPException(status_code=404, detail="Lease not found")
    return lease


async def _build_defaults(owner_id: str, property_: dict, tenants: list[dict], lease: dict) -> dict:
    template = await db.get_standard_template(owner_id)
    try:
        return build_pipeline_answers(template, property_, tenants, lease)
    except MissingTemplateError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("", response_model=list[Lease])
async def get_leases(owner_id: str = Depends(get_current_owner_id)):
    return await db.list_leases(owner_id)


@router.post("/generate", response_model=Lease)
async def generate_lease(payload: LeaseGenerateRequest, owner_id: str = Depends(get_current_owner_id)):
    try:
        created = await db.create_lease(
            owner_id,
            payload.property_id,
            payload.tenant_ids,
            TEMPLATE_NAME,
            payload.rent,
            payload.lease_start,
            payload.lease_end,
            payload.notes or "",
        )
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return created


@router.get("/{lease_id}/review")
async def get_lease_review(lease_id: str, owner_id: str = Depends(get_current_owner_id)):
    """The review form's field schema plus this lease's current answers
    (auto-derived defaults, overlaid with anything already saved from a
    previous visit to the review form).
    """
    lease = await _get_lease_or_404(owner_id, lease_id)
    property_, tenants = await _load_property_and_tenants(owner_id, lease)

    defaults = await _build_defaults(owner_id, property_, tenants, lease)
    saved = lease.get("extra_answers") or {}
    answers = merge_answers(defaults, saved)
    issues = validate_answers(answers, tenant_count=len(tenants))
    return {
        "schema": load_field_schema(),
        "answers": answers,
        "issues": issues,
        # Kept for older clients: the blocking subset, as plain strings.
        "blocking_issues": blocking_issues(issues),
        "status": lease["status"],
    }


@router.post("/{lease_id}/answers")
async def save_lease_answers(
    lease_id: str, payload: dict = Body(...), owner_id: str = Depends(get_current_owner_id)
):
    """Saves the review form's current state so it's used for this lease's
    draft going forward, and so the form can be reopened and re-edited.
    """
    await _get_lease_or_404(owner_id, lease_id)
    answers = payload.get("answers", {})
    await db.update_lease_answers(owner_id, lease_id, answers)
    return {"status": "saved"}


@router.get("/{lease_id}/draft")
async def download_draft(lease_id: str, owner_id: str = Depends(get_current_owner_id)):
    """Regenerates the final lease PDF on demand from the current data,
    overlaid with any answers saved from the lease's review form.
    """
    lease = await _get_lease_or_404(owner_id, lease_id)
    property_, tenants = await _load_property_and_tenants(owner_id, lease)

    defaults = await _build_defaults(owner_id, property_, tenants, lease)
    saved = lease.get("extra_answers") or {}
    answers = merge_answers(defaults, saved)
    issues = validate_answers(answers, tenant_count=len(tenants))
    file_bytes = build_pdf(
        answers,
        property_["address"],
        lease.get("notes", ""),
        answers["agreement_date"],
        issues=issue_messages(issues),
    )
    # Downloading is not a review. A lease only leaves "draft" when someone
    # explicitly marks it ready to sign (POST /leases/{id}/ready) - promoting
    # it here meant "final" only ever meant "somebody clicked download".
    filename = f"lease-{lease_id}.pdf"
    return StreamingResponse(
        io.BytesIO(file_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{lease_id}/ready", response_model=Lease)
async def mark_ready_to_sign(lease_id: str, owner_id: str = Depends(get_current_owner_id)):
    """Marks a reviewed lease ready for signature. Refuses while anything
    blocking stands - that check is the whole point of the endpoint, so it
    re-derives the answers rather than trusting what the client last saw.
    """
    lease = await _get_lease_or_404(owner_id, lease_id)
    property_, tenants = await _load_property_and_tenants(owner_id, lease)
    defaults = await _build_defaults(owner_id, property_, tenants, lease)
    answers = merge_answers(defaults, lease.get("extra_answers") or {})

    blocking = blocking_issues(validate_answers(answers, tenant_count=len(tenants)))
    if blocking:
        raise HTTPException(
            status_code=422,
            detail={"message": "This lease isn't ready to sign yet.", "blocking_issues": blocking},
        )

    await db.update_lease_status(owner_id, lease_id, "final")
    return await db.get_lease(owner_id, lease_id)


# ---------------------------------------------------------------------------
# E-signature (SignWell)
# ---------------------------------------------------------------------------


async def _signing_slots(owner_id: str, tenants: list[dict]) -> list[dict]:
    """Every place this lease gets signed, in signing order: each co-tenant
    first, then the landlord countersigning last, so the lease is only
    executed on the owner's side once all tenants have actually signed.

    These are signature *slots*, not recipients - two slots can belong to
    one person (see signwell.plan_signing). The landlord's invite goes to
    their Settings signing email, falling back to the account's login email,
    so an owner who never filled that in still gets their countersignature
    request somewhere they'll see it.
    """
    template = await db.get_standard_template(owner_id) or {}
    owner = await db.get_owner_by_id(owner_id)

    # The printed form has exactly two Tenant signature slots; a third
    # co-tenant needs the Additional Signature Addendum, which
    # lease_validation already flags.
    slots = [
        {"slot": f"tenant{i + 1}", "name": t["name"], "email": t.get("email", "")}
        for i, t in enumerate(tenants[:2])
    ]
    slots.append(
        {
            "slot": "hp1",
            "name": (
                str(template.get("landlord_trustee_1") or "").strip()
                or str(template.get("landlord_name") or "").strip()
                or (owner or {}).get("name", "Housing Provider")
            ),
            "email": (
                str(template.get("landlord_signing_email") or "").strip()
                or (owner or {}).get("email", "")
            ),
        }
    )
    return slots


@router.post("/{lease_id}/send-for-signature", response_model=Lease)
async def send_for_signature(lease_id: str, owner_id: str = Depends(get_current_owner_id)):
    """Renders the lease with invisible SignWell signature tags and emails
    signing invites to every tenant, then the landlord.

    Re-runs the same blocking validation as /ready rather than trusting the
    lease's stored status: this is the point of no return, since once a
    tenant has the email they've seen the document.
    """
    if not signwell.is_configured():
        raise HTTPException(
            status_code=503,
            detail="SignWell is not configured. Set SIGNWELL_API_KEY in the backend's .env.",
        )

    lease = await _get_lease_or_404(owner_id, lease_id)
    if lease["status"] == "out_for_signature":
        raise HTTPException(
            status_code=409,
            detail="This lease is already out for signature. Refresh its status, or void it in "
            "SignWell before sending again.",
        )
    if lease["status"] == "signed":
        raise HTTPException(status_code=409, detail="This lease is already signed.")

    property_, tenants = await _load_property_and_tenants(owner_id, lease)
    defaults = await _build_defaults(owner_id, property_, tenants, lease)
    answers = merge_answers(defaults, lease.get("extra_answers") or {})

    issues = validate_answers(answers, tenant_count=len(tenants))
    blocking = blocking_issues(issues)
    if blocking:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "This lease isn't ready to send for signature yet.",
                "blocking_issues": blocking,
            },
        )

    # Recipients and tags are built together: a signer number is a position
    # in the recipients list, and that list collapses slots which share an
    # email address into one person.
    recipients, signing_tags = signwell.plan_signing(await _signing_slots(owner_id, tenants))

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
    )

    try:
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
    except signwell.SignWellError as e:
        raise HTTPException(status_code=502, detail=str(e))

    await db.update_lease_sent_for_signature(
        owner_id,
        lease_id,
        document_id=str(document.get("id") or ""),
        recipients=signwell.recipient_progress(document) or recipients,
        sent_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
    )
    return await db.get_lease(owner_id, lease_id)


async def _sync_one_signature(owner_id: str, lease: dict) -> None:
    """Polls one out-for-signature lease and applies whatever changed.

    On completion the executed PDF is stored in S3 *before* the lease is
    promoted to signed, so a lease is never marked signed without the
    document that proves it being safely on file.
    """
    document_id = lease.get("signwell_document_id")
    if not document_id:
        return

    document = await signwell.get_document(document_id)
    await db.update_lease_signature_progress(
        owner_id, lease["lease_id"], signwell.recipient_progress(document)
    )

    if signwell.is_completed(document):
        pdf_bytes = await signwell.completed_pdf(document_id)
        uri = await storage.upload_signed_lease(
            owner_id,
            lease["property_id"],
            lease["tenant_ids"][0],
            f"{lease['lease_id']}-signed.pdf",
            pdf_bytes,
        )
        await db.update_lease_signed(owner_id, lease["lease_id"], uri)
    elif signwell.is_dead(document):
        # Declined, expired or voided: drop back to final so it can be
        # corrected and re-sent, rather than sitting out for signature for
        # a signature that is never coming.
        await db.update_lease_status(owner_id, lease["lease_id"], "final")


@router.post("/signatures/refresh", response_model=list[Lease])
async def refresh_all_signatures(owner_id: str = Depends(get_current_owner_id)):
    """Polls every lease currently out for signature and returns the full
    lease list. This is how signatures land in the app - there's no webhook,
    so nothing updates until someone asks.

    One unreachable document doesn't fail the batch: the others still sync
    and the caller still gets fresh leases back.
    """
    if not signwell.is_configured():
        return await db.list_leases(owner_id)

    for lease in await db.list_leases_awaiting_signature(owner_id):
        try:
            await _sync_one_signature(owner_id, lease)
        except signwell.SignWellError:
            continue
    return await db.list_leases(owner_id)


@router.post("/{lease_id}/signature/refresh", response_model=Lease)
async def refresh_one_signature(lease_id: str, owner_id: str = Depends(get_current_owner_id)):
    lease = await _get_lease_or_404(owner_id, lease_id)
    if lease.get("signwell_document_id"):
        try:
            await _sync_one_signature(owner_id, lease)
        except signwell.SignWellError as e:
            raise HTTPException(status_code=502, detail=str(e))
    return await db.get_lease(owner_id, lease_id)


@router.post("/{lease_id}/signed", response_model=Lease)
async def upload_signed_lease(
    lease_id: str, file: UploadFile, owner_id: str = Depends(get_current_owner_id)
):
    lease = await db.get_lease(owner_id, lease_id)
    if lease is None:
        raise HTTPException(status_code=404, detail="Lease not found")

    content = await file.read()
    uri = await storage.upload_signed_lease(
        owner_id, lease["property_id"], lease["tenant_ids"][0], file.filename, content
    )
    await db.update_lease_signed(owner_id, lease_id, uri)

    return await db.get_lease(owner_id, lease_id)
