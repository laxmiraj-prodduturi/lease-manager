from fastapi import APIRouter, Depends, HTTPException, UploadFile

from app.dependencies import get_current_owner_id
from app.models import DocumentApplyRequest, DocumentApplyResponse, DocumentAnalysisResponse
from app.services import db, documents, gcs

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.post("/analyze", response_model=DocumentAnalysisResponse)
async def analyze(file: UploadFile, owner_id: str = Depends(get_current_owner_id)):
    content = await file.read()
    result, matched_lease_id = await documents.analyze_document(owner_id, file.filename, content)
    gcs_path = gcs.upload_document(owner_id, result.document_type, file.filename, content)

    return DocumentAnalysisResponse(
        **result.model_dump(),
        matched_lease_id=matched_lease_id,
        gcs_path=gcs_path,
        filename=file.filename,
    )


@router.post("/apply", response_model=DocumentApplyResponse)
async def apply(payload: DocumentApplyRequest, owner_id: str = Depends(get_current_owner_id)):
    if not payload.confirmed:
        gcs.delete_object(payload.gcs_path)
        return DocumentApplyResponse(status="cancelled", message="Discarded the uploaded file.")

    if payload.document_type == "insurance":
        if not payload.matched_property_id:
            raise HTTPException(status_code=400, detail="No property matched for this insurance document")
        if await db.get_property(owner_id, payload.matched_property_id) is None:
            raise HTTPException(status_code=404, detail="Property not found")
        record = await db.add_insurance_record(
            owner_id,
            payload.matched_property_id,
            payload.provider,
            payload.policy_number,
            payload.coverage_amount,
            payload.effective_date,
            payload.expiration_date,
            payload.gcs_path,
        )
        return DocumentApplyResponse(
            status="applied",
            message=f"Saved insurance record for {payload.matched_property_id}.",
            insurance_record=record,
        )

    if payload.document_type == "signed_lease":
        if not payload.matched_lease_id:
            raise HTTPException(status_code=400, detail="No matching lease found for this document")
        try:
            await db.update_lease_signed(owner_id, payload.matched_lease_id, payload.gcs_path)
        except ValueError:
            raise HTTPException(status_code=404, detail="Lease not found")
        lease = await db.get_lease(owner_id, payload.matched_lease_id)
        return DocumentApplyResponse(
            status="applied",
            message=f"Marked lease {payload.matched_lease_id} as signed.",
            lease=lease,
        )

    return DocumentApplyResponse(status="applied", message="File saved. No record needed updating.")
