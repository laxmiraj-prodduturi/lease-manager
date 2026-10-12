from fastapi import APIRouter, Depends, HTTPException

from app.dependencies import get_current_owner_id
from app.models import InsuranceRecord, Property, PropertyCreate
from app.services import db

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


@router.delete("/{property_id}")
async def delete_property(property_id: str, owner_id: str = Depends(get_current_owner_id)):
    """Deletes a property with its tenants, leases and insurance records."""
    try:
        return await db.delete_property(owner_id, property_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
