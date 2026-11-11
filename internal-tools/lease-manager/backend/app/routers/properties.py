import logging

from fastapi import APIRouter, Depends, HTTPException, UploadFile

from app.config import settings
from app.dependencies import get_current_owner_id
from app.models import InsuranceRecord, InsuranceResolution, Property, PropertyCreate
from app.services import db, document_filing, documents, insurance

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/properties", tags=["properties"])


@router.get("", response_model=list[Property])
async def get_properties(owner_id: str = Depends(get_current_owner_id)):
    return await db.list_properties(owner_id)


@router.post("", response_model=Property)
async def create_property(payload: PropertyCreate, owner_id: str = Depends(get_current_owner_id)):
    return await db.add_property(owner_id, payload.model_dump())


@router.get("/{property_id}", response_model=Property)
async def get_property(property_id: str, owner_id: str = Depends(get_current_owner_id)):
    """One property, so the detail page survives a reload or a shared link
    rather than depending on the list page having been visited first.
    """
    property_ = await db.get_property_detail(owner_id, property_id)
    if property_ is None:
        raise HTTPException(status_code=404, detail="Property not found")
    return property_


@router.get("/{property_id}/insurance", response_model=list[InsuranceRecord])
async def get_property_insurance(property_id: str, owner_id: str = Depends(get_current_owner_id)):
    """Insurance records already on file for this property. These are written
    by the document-upload flow; until now nothing could read them back.
    """
    if await db.get_property(owner_id, property_id) is None:
        raise HTTPException(status_code=404, detail="Property not found")
    return await db.list_insurance_records(owner_id, property_id)


@router.post("/{property_id}/insurance")
async def upload_insurance(property_id: str, file: UploadFile, owner_id: str = Depends(get_current_owner_id)):
    """Reads an uploaded policy and files it under this property: added,
    renewing the policy on record, or with issues for the owner to decide.
    It's read before it's stored, so a file that isn't a policy is turned
    away rather than filed as one.
    """
    if await db.get_property(owner_id, property_id) is None:
        raise HTTPException(status_code=404, detail="Property not found")
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="Reading policies needs the assistant, which isn't set up (OPENAI_API_KEY).")
    content = await file.read(document_filing.MAX_UPLOAD_BYTES + 1)
    try:
        _, ext = document_filing._check(content)
    except document_filing.UploadRejected as e:
        raise HTTPException(status_code=422, detail=str(e))
    try:
        result, _ = await documents.analyze_document(owner_id, f"upload.{ext}", content)
    except Exception:  # noqa: BLE001 - the model or the PDF reader failing is the same to the owner
        log.exception("Couldn't read an uploaded policy")
        raise HTTPException(status_code=502, detail="The policy couldn't be read. Try again, or attach it in the chat.")
    if result.document_type != "insurance":
        kind = result.document_type.replace("_", " ")
        raise HTTPException(
            status_code=422,
            detail=f"This doesn't look like an insurance policy (it reads as {kind}). Attach it in the chat to file it as that.",
        )

    filed = await document_filing.store_and_file(
        owner_id,
        property_id=property_id,
        document_type="insurance",
        content=content,
        original_filename=file.filename or "policy.pdf",
        source="upload",
    )
    analysis = result.model_dump()
    await db.set_document_analysis(owner_id, filed["document_id"], analysis)
    outcome = await insurance.file_policy(
        owner_id,
        property_id,
        insurance.terms_from_analysis(analysis),
        document_id=filed["document_id"],
        storage_uri=filed["storage_uri"],
    )
    record = await db.get_insurance_record(owner_id, outcome["insurance_id"])
    return {"action": outcome["action"], "record": InsuranceRecord(**record)}


@router.post("/{property_id}/insurance/{insurance_id}/resolve", response_model=InsuranceRecord)
async def resolve_insurance(
    property_id: str, insurance_id: str, payload: InsuranceResolution, owner_id: str = Depends(get_current_owner_id)
):
    record = await db.get_insurance_record(owner_id, insurance_id)
    if record is None or record["property_id"] != property_id:
        raise HTTPException(status_code=404, detail="Policy not found")
    try:
        return await insurance.resolve(owner_id, insurance_id, payload.choices)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.delete("/{property_id}")
async def delete_property(property_id: str, owner_id: str = Depends(get_current_owner_id)):
    """Deletes a property with its tenants, leases and insurance records."""
    try:
        return await db.delete_property(owner_id, property_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
