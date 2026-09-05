from fastapi import APIRouter, HTTPException, UploadFile
from fastapi.responses import StreamingResponse
import io

from app.models import Lease, LeaseGenerateRequest
from app.services import gcs, sheets
from app.services.lease_doc import render_lease_draft

router = APIRouter(prefix="/api/leases", tags=["leases"])

TEMPLATE_NAME = "lease_template.docx"


@router.get("", response_model=list[Lease])
def get_leases():
    return sheets.list_leases()


@router.post("/generate", response_model=Lease)
def generate_lease(payload: LeaseGenerateRequest):
    property_ = sheets.get_property(payload.property_id)
    if property_ is None:
        raise HTTPException(status_code=404, detail="Property not found")

    tenants = sheets.get_tenants_by_ids(payload.tenant_ids)
    if not tenants:
        raise HTTPException(status_code=404, detail="No matching tenants found")

    # One lease row per tenant, so roommates each have their own signed-doc slot.
    created = [
        sheets.add_lease(
            tenant["tenant_id"],
            payload.property_id,
            TEMPLATE_NAME,
            payload.rent,
            payload.lease_start,
            payload.lease_end,
            payload.notes or "",
        )
        for tenant in tenants
    ]
    return created[0]


@router.get("/{lease_id}/draft")
def download_draft(lease_id: str):
    """Regenerates the draft .docx on demand from the current Sheets data + template."""
    lease = sheets.get_lease(lease_id)
    if lease is None:
        raise HTTPException(status_code=404, detail="Lease not found")

    property_ = sheets.get_property(lease["property_id"])
    tenants = sheets.get_tenants_by_ids([lease["tenant_id"]])
    if property_ is None or not tenants:
        raise HTTPException(status_code=404, detail="Lease references missing property/tenant")

    tenant = tenants[0]
    context = {
        "property_address": property_["address"],
        "tenant_name": tenant["name"],
        "tenant_email": tenant["email"],
        "rent": lease["rent"],
        "lease_start": lease["lease_start"],
        "lease_end": lease["lease_end"],
        "generated_date": lease["generated_date"],
        "county": property_.get("county", ""),
        "hoa_name": property_.get("hoa_name", ""),
        "parking_arrangement": property_.get("parking_arrangement", ""),
        "utilities_split": property_.get("utilities_split", ""),
        "keys_issued": property_.get("keys_issued", ""),
        "key_replacement_fee": property_.get("key_replacement_fee", ""),
        "occupants": tenant.get("occupants", ""),
        "pet_policy": tenant.get("pet_policy", ""),
        "security_deposit": tenant.get("security_deposit", ""),
        "move_in_charges_note": tenant.get("move_in_charges_note", ""),
        "additional_provisions": lease.get("notes", ""),
    }
    file_bytes = render_lease_draft(context)
    filename = f"lease-{lease_id}.docx"
    return StreamingResponse(
        io.BytesIO(file_bytes),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/{lease_id}/signed", response_model=Lease)
async def upload_signed_lease(lease_id: str, file: UploadFile):
    lease = sheets.get_lease(lease_id)
    if lease is None:
        raise HTTPException(status_code=404, detail="Lease not found")

    content = await file.read()
    gcs_path = gcs.upload_signed_lease(
        lease["property_id"], lease["tenant_id"], file.filename, content
    )
    sheets.update_lease_signed(lease_id, gcs_path)

    updated = sheets.get_lease(lease_id)
    return updated
