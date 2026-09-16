from fastapi import APIRouter, Depends

from app.dependencies import get_current_owner_id
from app.models import Property, PropertyCreate
from app.services import db

router = APIRouter(prefix="/api/properties", tags=["properties"])


@router.get("", response_model=list[Property])
async def get_properties(owner_id: str = Depends(get_current_owner_id)):
    return await db.list_properties(owner_id)


@router.post("", response_model=Property)
async def create_property(payload: PropertyCreate, owner_id: str = Depends(get_current_owner_id)):
    return await db.add_property(owner_id, payload.model_dump())
