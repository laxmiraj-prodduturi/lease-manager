from fastapi import APIRouter

from app.models import Property
from app.services import sheets

router = APIRouter(prefix="/api/properties", tags=["properties"])


@router.get("", response_model=list[Property])
def get_properties():
    return sheets.list_properties()
