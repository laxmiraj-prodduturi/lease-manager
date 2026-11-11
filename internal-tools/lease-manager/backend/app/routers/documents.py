"""Filed documents: listing them, and viewing or downloading one.

Documents are uploaded and filed through the chat assistant (see
app/services/document_filing.py) or stored directly by the lease flows; this
router only reads them. Files are never public: viewing one redirects to a
short-lived presigned S3 link, issued only for this owner's own objects.
"""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import RedirectResponse

from app.dependencies import get_current_owner_id
from app.models import Document
from app.services import db, insurance, lease_terms, storage

router = APIRouter(prefix="/api/documents", tags=["documents"])

LINK_SECONDS = 300


@router.get("", response_model=list[Document])
async def list_documents(property_id: str | None = None, owner_id: str = Depends(get_current_owner_id)):
    """Filed documents, newest first - all of them, or one property's
    ("unassigned" for those filed without a property), each with its key
    facts (see key_facts).
    """
    docs = await db.list_documents(owner_id, property_id)
    leases = {l["lease_id"]: l for l in await db.list_leases(owner_id)}
    tenants = {t["tenant_id"]: t["name"] for t in await db.list_tenants(owner_id)}
    policies = {p["insurance_id"]: p for p in await db.list_insurance_records(owner_id)}
    return [{**d, "key_facts": key_facts(d, leases, tenants, policies)} for d in docs]


def key_facts(doc: dict, leases: dict, tenants: dict, policies: dict) -> dict:
    """The few facts worth showing for a document: who and until when.
    The record it's linked to comes first - it holds what the owner
    confirmed - and what was read off the file fills in for an unlinked one.
    """
    analysis = doc.get("analysis") or {}
    kind = doc.get("document_type")
    if kind in ("signed_lease", "lease_draft"):
        lease = leases.get(doc.get("lease_id") or "")
        if lease:
            names = [tenants[t] for t in lease.get("tenant_ids", []) if t in tenants]
            return {"tenants": names, "lease_end": lease.get("lease_end", "")}
        read = lease_terms.clean(analysis.get("lease_terms"))
        return {"tenants": read["tenant_names"], "lease_end": read["lease_end"]}
    if kind == "insurance":
        policy = policies.get(doc.get("insurance_id") or "")
        # A renewed record carries the newest term: an earlier copy of the
        # policy shows what it itself says.
        if policy is None or (analysis and policy.get("document_id") != doc["document_id"]):
            policy = insurance.terms_from_analysis(analysis) if analysis else (policy or {})
        return {"insurer": policy.get("provider", ""), "expires": policy.get("expiration_date", "")}
    return {}


@router.get("/{document_id}/file")
async def open_document(document_id: str, download: bool = False, owner_id: str = Depends(get_current_owner_id)):
    doc = await db.get_document(owner_id, document_id)
    if doc is None or doc.get("status") != "filed":
        raise HTTPException(status_code=404, detail="Document not found")
    try:
        url = await storage.download_url(
            owner_id,
            doc["storage_uri"],
            expires_in_seconds=LINK_SECONDS,
            file_name=doc.get("file_name"),
            content_type=doc.get("content_type"),
            inline=not download,
        )
    except storage.NotOwnedError:
        raise HTTPException(status_code=404, detail="Document not found")
    return RedirectResponse(url, status_code=307)
