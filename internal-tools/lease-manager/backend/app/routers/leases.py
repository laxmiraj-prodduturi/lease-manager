import io

from fastapi import APIRouter, Body, Depends, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from app.dependencies import get_current_owner_id
from app.models import Lease, LeaseGenerateRequest
from app.services import db, storage
from app.services.lease_pdf import build_pdf
from app.services.lease_pipeline import MissingTemplateError, build_pipeline_answers, load_field_schema, merge_answers
from app.services.lease_validation import validate_answers

router = APIRouter(prefix="/api/leases", tags=["leases"])

TEMPLATE_NAME = "ca_lease_pdf_pipeline"


async def _load_property_and_tenant(owner_id: str, lease: dict) -> tuple[dict, dict]:
    property_ = await db.get_property(owner_id, lease["property_id"])
    tenants = await db.get_tenants_by_ids(owner_id, [lease["tenant_id"]])
    if property_ is None or not tenants:
        raise HTTPException(status_code=404, detail="Lease references missing property/tenant")
    return property_, tenants[0]


async def _get_lease_or_404(owner_id: str, lease_id: str) -> dict:
    lease = await db.get_lease(owner_id, lease_id)
    if lease is None:
        raise HTTPException(status_code=404, detail="Lease not found")
    return lease


async def _build_defaults(owner_id: str, property_: dict, tenant: dict, lease: dict) -> dict:
    template = await db.get_standard_template(owner_id)
    try:
        return build_pipeline_answers(template, property_, tenant, lease)
    except MissingTemplateError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.get("", response_model=list[Lease])
async def get_leases(owner_id: str = Depends(get_current_owner_id)):
    return await db.list_leases(owner_id)


@router.post("/generate", response_model=Lease)
async def generate_lease(payload: LeaseGenerateRequest, owner_id: str = Depends(get_current_owner_id)):
    try:
        created = await db.create_leases(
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
    return created[0]


@router.get("/{lease_id}/review")
async def get_lease_review(lease_id: str, owner_id: str = Depends(get_current_owner_id)):
    """The review form's field schema plus this lease's current answers
    (auto-derived defaults, overlaid with anything already saved from a
    previous visit to the review form).
    """
    lease = await _get_lease_or_404(owner_id, lease_id)
    property_, tenant = await _load_property_and_tenant(owner_id, lease)

    defaults = await _build_defaults(owner_id, property_, tenant, lease)
    saved = lease.get("extra_answers") or {}
    answers = merge_answers(defaults, saved)
    return {
        "schema": load_field_schema(),
        "answers": answers,
        "blocking_issues": validate_answers(answers),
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
    property_, tenant = await _load_property_and_tenant(owner_id, lease)

    defaults = await _build_defaults(owner_id, property_, tenant, lease)
    saved = lease.get("extra_answers") or {}
    answers = merge_answers(defaults, saved)
    issues = validate_answers(answers)
    file_bytes = build_pdf(
        answers,
        property_["address"],
        lease.get("notes", ""),
        answers["agreement_date"],
        issues=issues,
    )
    if not issues and lease["status"] == "draft":
        await db.update_lease_status(owner_id, lease_id, "final")
    filename = f"lease-{lease_id}.pdf"
    return StreamingResponse(
        io.BytesIO(file_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{lease_id}/signed", response_model=Lease)
async def upload_signed_lease(
    lease_id: str, file: UploadFile, owner_id: str = Depends(get_current_owner_id)
):
    lease = await db.get_lease(owner_id, lease_id)
    if lease is None:
        raise HTTPException(status_code=404, detail="Lease not found")

    content = await file.read()
    uri = await storage.upload_signed_lease(
        owner_id, lease["property_id"], lease["tenant_id"], file.filename, content
    )
    await db.update_lease_signed(owner_id, lease_id, uri)

    return await db.get_lease(owner_id, lease_id)
