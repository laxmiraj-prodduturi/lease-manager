import io
from contextlib import contextmanager

from fastapi import APIRouter, Body, Depends, HTTPException, UploadFile
from fastapi.responses import StreamingResponse

from app.dependencies import get_current_owner_id
from app.models import Lease, LeaseGenerateRequest, TermResolution
from app.services import db, document_filing, lease_terms, lease_workflow
from app.services.lease_workflow import (
    LeaseDataMissing,
    LeaseNotFound,
    LeaseNotReady,
    LeaseStateConflict,
    SigningFailed,
    SigningUnavailable,
    TemplateMissing,
)

router = APIRouter(prefix="/api/leases", tags=["leases"])

TEMPLATE_NAME = "ca_lease_pdf_pipeline"


@contextmanager
def _http_errors():
    """Maps lease_workflow's domain errors onto the status codes these
    routes have always returned.
    """
    try:
        yield
    except (LeaseNotFound, LeaseDataMissing) as e:
        raise HTTPException(status_code=404, detail=str(e))
    except TemplateMissing as e:
        raise HTTPException(status_code=422, detail=str(e))
    except LeaseNotReady as e:
        raise HTTPException(status_code=422, detail={"message": e.message, "blocking_issues": e.blocking})
    except LeaseStateConflict as e:
        raise HTTPException(status_code=409, detail=str(e))
    except SigningUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except SigningFailed as e:
        raise HTTPException(status_code=502, detail=str(e))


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
            payload.security_deposit,
        )
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return created


@router.get("/{lease_id}/review")
async def get_lease_review(lease_id: str, owner_id: str = Depends(get_current_owner_id)):
    """The review form's field schema plus this lease's current answers
    (auto-derived defaults, overlaid with anything already saved from a
    previous visit to the review form). blocking_issues is kept for older
    clients: the blocking subset of issues, as plain strings.
    """
    with _http_errors():
        return await lease_workflow.review(owner_id, lease_id)


@router.post("/{lease_id}/answers")
async def save_lease_answers(
    lease_id: str, payload: dict = Body(...), owner_id: str = Depends(get_current_owner_id)
):
    """Saves the review form's current state so it's used for this lease's
    draft going forward, and so the form can be reopened and re-edited.
    """
    with _http_errors():
        await lease_workflow.save_answers(owner_id, lease_id, payload.get("answers", {}))
    return {"status": "saved"}


@router.get("/{lease_id}/draft")
async def download_draft(lease_id: str, owner_id: str = Depends(get_current_owner_id)):
    """Regenerates the final lease PDF on demand from the current data,
    overlaid with any answers saved from the lease's review form.

    Downloading is not a review. A lease only leaves "draft" when someone
    explicitly marks it ready to sign (POST /leases/{id}/ready).
    """
    with _http_errors():
        file_bytes = await lease_workflow.render_draft(owner_id, lease_id)
    filename = f"lease-{lease_id}.pdf"
    return StreamingResponse(
        io.BytesIO(file_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{lease_id}/ready", response_model=Lease)
async def mark_ready_to_sign(lease_id: str, owner_id: str = Depends(get_current_owner_id)):
    with _http_errors():
        return await lease_workflow.mark_ready(owner_id, lease_id)


# ---------------------------------------------------------------------------
# E-signature (SignWell)
# ---------------------------------------------------------------------------


@router.post("/{lease_id}/send-for-signature", response_model=Lease)
async def send_for_signature(lease_id: str, owner_id: str = Depends(get_current_owner_id)):
    with _http_errors():
        return await lease_workflow.send_for_signature(owner_id, lease_id)


@router.post("/signatures/refresh", response_model=list[Lease])
async def refresh_all_signatures(owner_id: str = Depends(get_current_owner_id)):
    return await lease_workflow.refresh_all_signatures(owner_id)


@router.post("/{lease_id}/signature/refresh", response_model=Lease)
async def refresh_one_signature(lease_id: str, owner_id: str = Depends(get_current_owner_id)):
    with _http_errors():
        lease = await lease_workflow.get_lease(owner_id, lease_id)
        if lease.get("signwell_document_id"):
            await lease_workflow.sync_signature(owner_id, lease)
    return await db.get_lease(owner_id, lease_id)


@router.post("/{lease_id}/signed", response_model=Lease)
async def upload_signed_lease(
    lease_id: str, file: UploadFile, owner_id: str = Depends(get_current_owner_id)
):
    lease = await db.get_lease(owner_id, lease_id)
    if lease is None:
        raise HTTPException(status_code=404, detail="Lease not found")

    content = await file.read(document_filing.MAX_UPLOAD_BYTES + 1)
    try:
        filed = await document_filing.store_and_file(
            owner_id,
            property_id=lease["property_id"],
            document_type="signed_lease",
            content=content,
            original_filename=file.filename or "signed-lease.pdf",
            source="upload",
            lease_id=lease_id,
            tenant_ids=lease.get("tenant_ids") or [],
        )
    except document_filing.UploadRejected as e:
        raise HTTPException(status_code=422, detail=str(e))
    await db.update_lease_signed(owner_id, lease_id, filed["storage_uri"])
    # Any differences from the record come back as the lease's term_conflicts.
    await lease_terms.read_signed_copy(owner_id, lease_id, filed, content)

    return await db.get_lease(owner_id, lease_id)


@router.post("/{lease_id}/term-conflicts/resolve", response_model=Lease)
async def resolve_term_conflicts(
    lease_id: str, payload: TermResolution, owner_id: str = Depends(get_current_owner_id)
):
    try:
        return await lease_terms.resolve(owner_id, lease_id, payload.choices)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.delete("/{lease_id}")
async def delete_lease(lease_id: str, owner_id: str = Depends(get_current_owner_id)):
    """Deletes a lease record. A lease already out for signature is not
    voided in SignWell - void it there too if the invites should stop.
    """
    try:
        return await db.delete_lease(owner_id, lease_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
