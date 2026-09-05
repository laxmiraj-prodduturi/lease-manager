from fastapi import APIRouter

from app.models import Tenant, TenantCreate
from app.services import sheets

router = APIRouter(prefix="/api/tenants", tags=["tenants"])


@router.get("", response_model=list[Tenant])
def get_tenants(property_id: str | None = None):
    return sheets.list_tenants(property_id)


@router.post("", response_model=Tenant)
def create_tenant(tenant: TenantCreate):
    return sheets.add_tenant(tenant.model_dump())
