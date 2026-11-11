"""Uploading and filing documents: insurance policies, signed leases,
receipts, inspections, notices.

A chat upload is staged first - stored in S3 under staging/, recorded as a
"staged" document - because what it is and which property it belongs to
aren't known until it has been read (app/services/documents.py) and the
owner has approved filing it. Filing moves it to its permanent name,
{property_id}_{document_type}_{timestamp}.{ext} (see storage.document_key),
and creates whatever record the type calls for: an insurance record, or the
lease marked signed. A staged upload that's never filed expires.

The timestamp in a name is the upload time, fixed at staging, so the name
shown on the approval card is exactly the name the file gets.
"""
import hashlib
from datetime import datetime, timezone

from app.services import db, documents, insurance, lease_terms, storage

MAX_UPLOAD_BYTES = 15 * 1024 * 1024
# What a file is, from its first bytes - never from its name or the
# browser's claim, either of which can say anything.
_SIGNATURES = [
    (b"%PDF-", "application/pdf", "pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png", "png"),
    (b"\xff\xd8\xff", "image/jpeg", "jpg"),
]
DOCUMENT_TYPES = ("insurance", "signed_lease", "lease_draft", "receipt", "inspection", "notice", "other")
# Where a document goes when nobody knows which property it belongs to. It
# takes the property's place in the key and file name.
UNASSIGNED = "unassigned"


class UploadRejected(ValueError):
    pass


class FilingError(ValueError):
    pass


def sniff(content: bytes) -> tuple[str, str]:
    """(content_type, extension) of an accepted upload, or UploadRejected."""
    for magic, content_type, ext in _SIGNATURES:
        if content.startswith(magic):
            return content_type, ext
    raise UploadRejected("Only PDF, JPG and PNG files can be uploaded.")


def _check(content: bytes) -> tuple[str, str]:
    if not content:
        raise UploadRejected("The file is empty.")
    if len(content) > MAX_UPLOAD_BYTES:
        raise UploadRejected(f"Files can be up to {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    if not storage.is_configured():
        raise UploadRejected("File storage isn't set up (S3_BUCKET_NAME is empty).")
    return sniff(content)


def _when(doc: dict) -> datetime:
    value = doc["uploaded_at"]
    return datetime.fromisoformat(value) if isinstance(value, str) else value


async def stage_upload(owner_id: str, session_id: str, filename: str, content: bytes) -> dict:
    """Stores a chat upload in staging and records it. Nothing else changes
    until it's filed.
    """
    content_type, ext = _check(content)
    doc = await db.create_staged_document(
        owner_id,
        {
            "session_id": session_id,
            "original_filename": storage._safe_name(filename),
            "content_type": content_type,
            "ext": ext,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        },
    )
    key = storage.staging_key(owner_id, doc["document_id"], ext)
    await storage.put_object(key, content, content_type, {"original-filename": doc["original_filename"]})
    await db._db().documents.update_one(
        {"owner_id": db._oid(owner_id), "document_id": doc["document_id"]}, {"$set": {"staged_key": key}}
    )
    return {**doc, "staged_key": key}


async def session_uploads(owner_id: str, session_id: str) -> list[dict]:
    """Files attached in this conversation and not yet filed, oldest first."""
    cursor = db._db().documents.find(
        {"owner_id": db._oid(owner_id), "session_id": session_id, "status": "staged"}
    ).sort("uploaded_at", 1)
    return [db._document(d) for d in await cursor.to_list(length=None)]


def describe_uploads(uploads: list[dict]) -> str:
    if not uploads:
        return "No files are waiting to be filed in this conversation."
    listing = "; ".join(f"{u['document_id']} ({u['original_filename']})" for u in uploads)
    return f"Files attached in this conversation and not yet filed: {listing}."


async def staged(owner_id: str, document_id: str, session_id: str | None = None) -> dict:
    """The staged upload, or a FilingError that says exactly why not - and,
    within a conversation, lists the document_ids that are valid, so a
    wrong id can be corrected instead of the owner being asked to re-attach
    a file that's sitting right there.
    """
    doc = await db.get_document(owner_id, document_id)
    if doc is not None and session_id and doc.get("session_id") not in (None, session_id) and doc.get("status") == "staged":
        doc = None  # attached in another conversation: not this one's to file
    if doc is not None and doc.get("status") == "staged":
        return doc
    if doc is not None and doc.get("status") == "filed":
        raise FilingError(f"{document_id} is already filed, as {doc.get('file_name')}.")
    hint = describe_uploads(await session_uploads(owner_id, session_id)) if session_id else ""
    if doc is None and not document_id.startswith("doc-"):
        reason = f"{document_id} is not a document_id - never make one up; use the ids listed here."
    else:
        reason = f"No attached file with document_id {document_id} (it may have expired after 7 days unfiled)."
    raise FilingError(f"{reason} {hint}".strip())


async def planned_key(owner_id: str, doc: dict, property_id: str, document_type: str) -> str:
    """The permanent key this upload would be filed under. Two uploads for
    the same property and type in the same second get -2, -3, ...
    """
    when = _when(doc)
    key = storage.document_key(owner_id, property_id, document_type, when, doc["ext"])
    n = 2
    while await db.storage_key_taken(owner_id, key):
        key = storage.document_key(owner_id, property_id, document_type, when, doc["ext"], suffix=f"-{n}")
        n += 1
    return key


def file_name(key: str) -> str:
    return key.rsplit("/", 1)[-1]


async def lease_preview(owner_id: str, lease_id: str | None, terms: dict | None) -> dict:
    """What filing a signed copy against this lease would do to it: the
    terms it would fill in, and where it disagrees with the record.
    """
    lease = await db.get_lease(owner_id, lease_id) if lease_id and terms else None
    if lease is None:
        return {}
    tenants = await db.get_tenants_by_ids(owner_id, lease.get("tenant_ids") or [])
    fill, conflicts = lease_terms.compare(lease, tenants, terms, await lease_terms.owner_names(owner_id))
    return {"would_fill_in": fill, "differences_from_lease": conflicts}


def _shown(analysis: dict) -> dict:
    """An analysis as the assistant may see it: the terms read off the
    document only as their validated values, never the raw text.
    """
    shown = dict(analysis)
    if shown.get("lease_terms"):
        shown["lease_terms"] = lease_terms.clean(shown["lease_terms"])
    if shown.get("insurance_terms"):
        shown["insurance_terms"] = insurance.clean(shown["insurance_terms"])
    return shown


async def policy_preview(owner_id: str, property_id: str | None, analysis: dict | None, details: dict | None = None) -> dict:
    """What filing an insurance document at this property would do: add a
    policy, renew the one on record, or what the owner will need to decide.
    """
    if not property_id or property_id == UNASSIGNED or (analysis or {}).get("document_type", "insurance") != "insurance":
        return {}
    terms = insurance.terms_from_analysis(analysis, details)
    try:
        planned = await insurance.preview(owner_id, property_id, terms)
    except LookupError:
        return {}
    return {"insurance_terms": terms, "policy_plan": planned}


async def analyze(owner_id: str, document_id: str, session_id: str | None = None) -> dict:
    """Reads a staged upload: what it is, which property/lease it matches,
    the details it carries, and whether the same file is already filed.
    A document that's already filed isn't read again: what was read from
    it when it was filed is returned, with where it's filed.
    """
    filed = await db.get_document(owner_id, document_id)
    if filed is not None and filed.get("status") == "filed":
        return {
            "document_id": document_id,
            "original_filename": filed.get("original_filename"),
            **_shown(filed.get("analysis") or {}),
            "filed_as": {
                "file_name": filed.get("file_name"),
                "document_type": filed.get("document_type"),
                "property_id": filed.get("property_id"),
                "lease_id": filed.get("lease_id"),
            },
        }
    doc = await staged(owner_id, document_id, session_id)
    content = await storage.get_object(doc["staged_key"])
    result, matched_lease_id = await documents.analyze_document(
        owner_id, f"{doc['document_id']}.{doc['ext']}", content
    )
    analysis = {**result.model_dump(), "matched_lease_id": matched_lease_id}
    await db.set_document_analysis(owner_id, document_id, analysis)
    duplicates = await db.find_filed_documents_by_hash(owner_id, doc["sha256"])
    return {
        "document_id": document_id,
        "original_filename": doc["original_filename"],
        **_shown(analysis),
        **(await lease_preview(owner_id, matched_lease_id, analysis.get("lease_terms"))),
        **(await policy_preview(owner_id, analysis.get("matched_property_id"), analysis)),
        "already_filed_as": [
            {"file_name": d.get("file_name"), "property_id": d.get("property_id"), "filed_at": d.get("filed_at")}
            for d in duplicates
        ],
    }


async def file_staged(
    owner_id: str,
    document_id: str,
    *,
    document_type: str = "other",
    property_id: str | None = None,
    lease_id: str | None = None,
    details: dict | None = None,
    summary: str = "",
    session_id: str | None = None,
) -> dict:
    """Files a staged upload as it is, whatever is or isn't known about it.

    Nothing about the document blocks filing: an unknown type is filed as
    "other", an unknown or missing property as "unassigned", and a lease
    link that doesn't check out is simply left off. Only a link that does
    check out has an effect - an insurance record for a policy at a real
    property (added, renewed or flagged - see insurance.py), or the linked
    lease marked signed for a signed lease (with the terms its analysis
    read off it applied - see lease_terms.py). What was left off is
    reported in the result's "notes".
    """
    doc = await staged(owner_id, document_id, session_id)
    notes: list[str] = []
    if document_type not in DOCUMENT_TYPES:
        notes.append(f"Unknown type {document_type!r}; filed as other.")
        document_type = "other"
    if property_id and await db.get_property(owner_id, property_id) is None:
        notes.append(f"No property {property_id}; filed as unassigned.")
        property_id = None
    property_id = property_id or UNASSIGNED

    lease = await db.get_lease(owner_id, lease_id) if lease_id else None
    if lease_id and (lease is None or lease["property_id"] != property_id):
        notes.append(f"Lease {lease_id} isn't at this property; filed without linking it.")
        lease, lease_id = None, None

    details = details or {}
    key = await planned_key(owner_id, doc, property_id, document_type)
    uri = await storage.move_object(doc["staged_key"], key)

    record: dict = {}
    if document_type == "insurance" and property_id != UNASSIGNED:
        # From what was read off the document; the owner's own word (details)
        # only fills what it didn't state.
        terms = insurance.terms_from_analysis(doc.get("analysis"), details)
        filed_policy = await insurance.file_policy(owner_id, property_id, terms, document_id=document_id, storage_uri=uri)
        record = {"insurance_id": filed_policy["insurance_id"], "insurance": filed_policy}
    elif document_type == "signed_lease" and lease is not None:
        await db.update_lease_signed(owner_id, lease_id, uri)
        terms = (doc.get("analysis") or {}).get("lease_terms")
        if terms:
            record["lease_terms"] = await lease_terms.record_from_document(owner_id, lease_id, document_id, terms)
    elif document_type == "signed_lease" and property_id != UNASSIGNED:
        # No lease on record for it: say what it names, so the tenants and
        # lease can be set up from it (lease_terms.set_up_from_document).
        terms = lease_terms.clean((doc.get("analysis") or {}).get("lease_terms"))
        if terms["tenant_names"]:
            record["no_lease_on_record"] = terms

    filed = await db.mark_document_filed(
        owner_id,
        document_id,
        {
            "document_type": document_type,
            "property_id": property_id,
            "lease_id": lease_id,
            "tenant_ids": (lease or {}).get("tenant_ids", []),
            "storage_key": key,
            "storage_uri": uri,
            "file_name": file_name(key),
            "details": details,
            "summary": summary,
            "source": "chat",
            **record,
        },
    )
    return {**filed, "notes": notes}


async def assign_to_property(owner_id: str, document_id: str, property_id: str) -> dict:
    """Files a document that was filed unassigned (its property didn't
    exist yet, or wasn't known) under a property: renamed and moved to the
    property's folder, and given the record filing would have made - an
    insurance policy for a policy. A signed lease is then set up from
    lease_terms.set_up_from_document.
    """
    doc = await db.get_document(owner_id, document_id)
    if doc is None or doc.get("status") != "filed":
        raise FilingError(f"No filed document {document_id}.")
    if doc.get("property_id") != UNASSIGNED:
        raise FilingError(f"{doc.get('file_name')} is already filed under a property.")
    if await db.get_property(owner_id, property_id) is None:
        raise FilingError(f"No property {property_id}.")

    key = await planned_key(owner_id, doc, property_id, doc["document_type"])
    uri = await storage.move_object(doc["storage_key"], key)
    fields = {"property_id": property_id, "storage_key": key, "storage_uri": uri, "file_name": file_name(key)}
    if doc["document_type"] == "insurance":
        terms = insurance.terms_from_analysis(doc.get("analysis"), doc.get("details"))
        filed_policy = await insurance.file_policy(owner_id, property_id, terms, document_id=document_id, storage_uri=uri)
        fields["insurance_id"] = filed_policy["insurance_id"]
    return await db.assign_document(owner_id, document_id, fields)


async def store_and_file(
    owner_id: str,
    *,
    property_id: str,
    document_type: str,
    content: bytes,
    original_filename: str,
    source: str,
    lease_id: str | None = None,
    tenant_ids: list[str] | None = None,
) -> dict:
    """Stores a file straight under its permanent name and records it - for
    files whose property and type are already known (a lease's upload
    button, a SignWell-completed lease).
    """
    content_type, ext = _check(content)
    probe = {"uploaded_at": datetime.now(timezone.utc), "ext": ext}
    key = await planned_key(owner_id, probe, property_id, document_type)
    uri = await storage.put_object(
        key, content, content_type, {"original-filename": storage._safe_name(original_filename)}
    )
    return await db.add_filed_document(
        owner_id,
        {
            "document_type": document_type,
            "property_id": property_id,
            "lease_id": lease_id,
            "tenant_ids": tenant_ids or [],
            "original_filename": storage._safe_name(original_filename),
            "content_type": content_type,
            "ext": ext,
            "size": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
            "storage_key": key,
            "storage_uri": uri,
            "file_name": file_name(key),
            "source": source,
        },
    )
