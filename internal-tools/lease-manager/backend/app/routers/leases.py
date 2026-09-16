import io

from fastapi import APIRouter, Body, Depends, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from app.dependencies import get_current_owner_id
from app.models import Lease, LeaseGenerateRequest
from app.services import db, storage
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
