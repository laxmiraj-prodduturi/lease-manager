from fastapi import APIRouter, Depends

from app.dependencies import get_current_owner_id
from app.models import Tenant, TenantCreate
from app.services import db

router = APIRouter(prefix="/api/tenants", tags=["tenants"])


@router.get("", response_model=list[Tenant])
async def get_tenants(property_id: str | None = None, owner_id: str = Depends(get_current_owner_id)):
    return await db.list_tenants(owner_id, property_id)


@router.post("", response_model=Tenant)
async def create_tenant(tenant: TenantCreate, owner_id: str = Depends(get_current_owner_id)):
    return await db.add_tenant(owner_id, tenant.model_dump())
