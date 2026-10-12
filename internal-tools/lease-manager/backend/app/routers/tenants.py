from fastapi import APIRouter, Depends, HTTPException

from app.dependencies import get_current_owner_id
from app.models import Tenant, TenantCreate, TenantUpdate
from app.services import db

router = APIRouter(prefix="/api/tenants", tags=["tenants"])


@router.get("", response_model=list[Tenant])
async def get_tenants(property_id: str | None = None, owner_id: str = Depends(get_current_owner_id)):
    return await db.list_tenants(owner_id, property_id)


@router.post("", response_model=Tenant)
async def create_tenant(tenant: TenantCreate, owner_id: str = Depends(get_current_owner_id)):
    return await db.add_tenant(owner_id, tenant.model_dump())


@router.patch("/{tenant_id}", response_model=Tenant)
async def update_tenant(
    tenant_id: str, updates: TenantUpdate, owner_id: str = Depends(get_current_owner_id)
):
    """Corrects one tenant's details. Partial by design: unset fields are
    left as they are, so filling in a tenant's missing lease dates doesn't
    require resending their whole record.
    """
    try:
        return await db.update_tenant(owner_id, tenant_id, updates.model_dump(exclude_unset=True))
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))


@router.delete("/{tenant_id}")
async def delete_tenant(tenant_id: str, owner_id: str = Depends(get_current_owner_id)):
    """Deletes a tenant, and any lease naming only them; they're removed
    from leases shared with co-tenants.
    """
    try:
        return await db.delete_tenant(owner_id, tenant_id)
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
