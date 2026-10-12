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
from app.services import db, storage

router = APIRouter(prefix="/api/documents", tags=["documents"])

LINK_SECONDS = 300


@router.get("", response_model=list[Document])
async def list_documents(property_id: str | None = None, owner_id: str = Depends(get_current_owner_id)):
    """Filed documents, newest first - all of them, or one property's
    ("unassigned" for those filed without a property).
    """
    return await db.list_documents(owner_id, property_id)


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
