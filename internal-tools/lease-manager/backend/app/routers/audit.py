"""The audit log, read-only: what changed, when, and who did it - for a
property's history page and, later, for the assistant to look up.
"""
from fastapi import APIRouter, Depends, HTTPException, Query

from app.dependencies import get_current_owner_id
from app.services import audit

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("")
async def list_audit_entries(
    property_id: str | None = None,
    tenant_id: str | None = None,
    lease_id: str | None = None,
    actor: str | None = Query(default=None, pattern="^(owner|assistant|signwell|import)$"),
    category: str | None = Query(default=None, pattern="^[a-z_]+$"),
    before: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    owner_id: str = Depends(get_current_owner_id),
):
    try:
        return await audit.list_entries(
            owner_id,
            property_id=property_id,
            tenant_id=tenant_id,
            lease_id=lease_id,
            actor=actor,
            category=category,
            before=before,
            limit=limit,
        )
    except audit.BadCursor:
        raise HTTPException(status_code=422, detail="before must be the cursor of an earlier entry")
