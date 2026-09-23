"""MongoDB data-access layer - replaces sheets.py's role as the system of
record. Every function takes owner_id as its first parameter and every
query is scoped by it; this is the one place allowed to touch the database
so that discipline lives in a single, auditable module (see app/routers/*,
which always resolve owner_id via Depends(get_current_owner_id) and never
import motor directly).

Mongo's _id is always a fresh ObjectId. The human-readable slugs this app
already used (e.g. "2454-sacramento", "lease-7b4007cf") are kept as plain
string fields for continuity with PDFs/GCS paths, but are never a bare
unique key - two different owners could independently pick the same
address-derived property_id, so every uniqueness constraint is a compound
index on (owner_id, slug).

Every function returns plain JSON-safe dicts shaped exactly like sheets.py
did (no bson types, no _id), so app/models.py's response models and the
routers need no changes beyond await/async.
"""
import uuid
from datetime import date, datetime, timezone

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ReturnDocument

from app.config import settings

_client: AsyncIOMotorClient | None = None


def _db():
    global _client
    if _client is None:
        _client = AsyncIOMotorClient(settings.mongo_uri)
    return _client[settings.mongo_db_name]


def _new_id(prefix: str) -> str:
    # 32 bits of entropy scoped to one owner's collection - a collision here
    # would raise on the (owner_id, slug) unique index rather than silently
    # overwrite anything; not worth a retry loop at this scale.
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _oid(owner_id: str) -> ObjectId:
    return ObjectId(owner_id)


def _strip(doc: dict | None) -> dict | None:
    """Drops Mongo's _id/owner_id from a document before handing it back to
    callers outside this module - they only ever dealt in business ids.
    """
    if doc is None:
        return None
    doc = dict(doc)
    doc.pop("_id", None)
    doc.pop("owner_id", None)
    return doc


async def init_indexes() -> None:
    db = _db()
    await db.owners.create_index("email", unique=True)
    await db.standard_templates.create_index("owner_id", unique=True)
    await db.properties.create_index([("owner_id", 1), ("property_id", 1)], unique=True)
    await db.tenants.create_index([("owner_id", 1), ("tenant_id", 1)], unique=True)
    await db.tenants.create_index([("owner_id", 1), ("property_id", 1)])
    await db.leases.create_index([("owner_id", 1), ("lease_id", 1)], unique=True)
    # Multikey index: a lease now holds every co-tenant on one agreement.
    await db.leases.create_index([("owner_id", 1), ("tenant_ids", 1)])
    await db.leases.create_index([("owner_id", 1), ("status", 1)])
    await db.insurance_records.create_index([("owner_id", 1), ("insurance_id", 1)], unique=True)
    await db.insurance_records.create_index([("owner_id", 1), ("property_id", 1)])


# ---------------------------------------------------------------------------
# Owners / standard templates
# ---------------------------------------------------------------------------


async def create_owner(email: str, password_hash: str, name: str) -> dict:
    doc = {
        "email": email.lower(),
        "password_hash": password_hash,
        "name": name,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "is_active": True,
    }
    result = await _db().owners.insert_one(doc)
    return {**_strip(doc), "owner_id": str(result.inserted_id)}


async def get_owner_by_email(email: str) -> dict | None:
    doc = await _db().owners.find_one({"email": email.lower()})
    if doc is None:
        return None
    return {**_strip(doc), "owner_id": str(doc["_id"])}


async def get_owner_by_id(owner_id: str) -> dict | None:
    doc = await _db().owners.find_one({"_id": _oid(owner_id)})
    if doc is None:
        return None
    return {**_strip(doc), "owner_id": str(doc["_id"])}


async def get_standard_template(owner_id: str) -> dict | None:
    doc = await _db().standard_templates.find_one({"owner_id": _oid(owner_id)})
    return _strip(doc)


async def upsert_standard_template(owner_id: str, fields: dict) -> dict:
    await _db().standard_templates.update_one(
        {"owner_id": _oid(owner_id)},
        {"$set": fields, "$currentDate": {"updated_at": True}},
        upsert=True,
    )
    return await get_standard_template(owner_id)


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------


async def _property_stats(owner_id: str) -> tuple[dict[str, list[str]], dict[str, float]]:
    """(active tenant names, summed active rent) per property_id.

    Property.rent and Property.current_tenants aren't stored - rent is a per
    tenant field now - so they're derived here, in one place, for both the
    list and single-property reads.
    """
    tenants = await _db().tenants.find({"owner_id": _oid(owner_id)}).to_list(length=None)
    names: dict[str, list[str]] = {}
    rent: dict[str, float] = {}
    for t in tenants:
        if t.get("status") == "active":
            names.setdefault(t["property_id"], []).append(t["name"])
            rent[t["property_id"]] = rent.get(t["property_id"], 0) + t.get("rent", 0)
    return names, rent


async def list_properties(owner_id: str) -> list[dict]:
    properties = await _db().properties.find({"owner_id": _oid(owner_id)}).to_list(length=None)
    names, rent = await _property_stats(owner_id)
    return [
        {
            **_strip(p),
            "current_tenants": names.get(p["property_id"], []),
            "rent": rent.get(p["property_id"], 0),
        }
        for p in properties
    ]


async def get_property(owner_id: str, property_id: str) -> dict | None:
    """The stored property document only. Callers that need the derived
    rent/current_tenants (i.e. anything serialising a Property response)
    want get_property_detail instead; this stays raw because most callers
    use it purely as an ownership/existence check.
    """
    doc = await _db().properties.find_one({"owner_id": _oid(owner_id), "property_id": property_id})
    return _strip(doc)


async def get_property_detail(owner_id: str, property_id: str) -> dict | None:
    """One property with the same derived fields list_properties adds, so a
    single-property read serialises identically to a row from the list.
    """
    doc = await get_property(owner_id, property_id)
    if doc is None:
        return None
    names, rent = await _property_stats(owner_id)
    return {
        **doc,
        "current_tenants": names.get(property_id, []),
        "rent": rent.get(property_id, 0),
    }


def format_address(street: str, city: str, state: str, postal_code: str) -> str:
    """Composes the single combined address string the lease-document
    pipeline needs (premises_address, notice_address_tenant) from
    structured components. Also used by the address backfill script so
    both places agree on the exact same format.
    """
    return f"{street}, {city}, {state} {postal_code}".strip()


async def add_property(owner_id: str, fields: dict) -> dict:
    property_id = fields.get("property_id") or _new_id("prop")
    street = fields.get("street", "")
    city = fields.get("city", "")
    state = fields.get("state", "")
    postal_code = fields.get("postal_code", "")
    row = {
        "property_id": property_id,
        "address": format_address(street, city, state, postal_code),
        "street": street,
        "city": city,
        "state": state,
        "postal_code": postal_code,
        "unit_count": fields.get("unit_count", 1),
        "notes": fields.get("notes", ""),
        "county": fields.get("county", ""),
        "hoa_name": fields.get("hoa_name", ""),
        "parking_arrangement": fields.get("parking_arrangement", ""),
        "utilities_split": fields.get("utilities_split", ""),
        "keys_issued": fields.get("keys_issued", ""),
        "key_replacement_fee": fields.get("key_replacement_fee", ""),
    }
    await _db().properties.insert_one({**row, "owner_id": _oid(owner_id)})
    # A freshly created property has no tenants yet, so rent (now derived
    # from active tenants - see list_properties) is always 0 here.
    return {**row, "current_tenants": [], "rent": 0}


# ---------------------------------------------------------------------------
# Tenants
# ---------------------------------------------------------------------------


async def list_tenants(owner_id: str, property_id: str | None = None) -> list[dict]:
    query: dict = {"owner_id": _oid(owner_id)}
    if property_id:
        query["property_id"] = property_id
    docs = await _db().tenants.find(query).to_list(length=None)
    return [_strip(d) for d in docs]


async def get_tenants_by_ids(owner_id: str, tenant_ids: list[str]) -> list[dict]:
    docs = await _db().tenants.find(
        {"owner_id": _oid(owner_id), "tenant_id": {"$in": tenant_ids}}
    ).to_list(length=None)
    return [_strip(d) for d in docs]


async def get_tenant(owner_id: str, tenant_id: str) -> dict | None:
    return _strip(await _db().tenants.find_one({"owner_id": _oid(owner_id), "tenant_id": tenant_id}))


# Everything about a tenant that can legitimately be corrected later.
# tenant_id and owner_id are deliberately absent: they're identity, not data,
# and letting either be edited would silently move a tenant between owners.
TENANT_EDITABLE_FIELDS = (
    "name",
    "email",
    "phone",
    "property_id",
    "rent",
    "lease_start",
    "lease_end",
    "status",
    "occupants",
    "pet_policy",
    "security_deposit",
    "move_in_charges_note",
)


async def update_tenant(owner_id: str, tenant_id: str, fields: dict) -> dict:
    """Applies a partial update to one tenant and returns the updated record.

    Only TENANT_EDITABLE_FIELDS are written, so a stray key can't add junk to
    the document or overwrite the ids that scope it. A key whose value is None
    is treated as "not supplied" and left alone - that's what makes this safe
    to call from a form or an agent that only knows about one or two fields.

    Raises LookupError if the tenant doesn't exist for this owner, and
    ValueError if the update names a property this owner doesn't have -
    reparenting a tenant onto someone else's property would otherwise be a
    silent cross-owner leak.
    """
    updates = {k: v for k, v in fields.items() if k in TENANT_EDITABLE_FIELDS and v is not None}
    if not updates:
        existing = await get_tenant(owner_id, tenant_id)
        if existing is None:
            raise LookupError(f"No tenant found with id {tenant_id}")
        return existing

    if "property_id" in updates and await get_property(owner_id, updates["property_id"]) is None:
        raise ValueError(f"No property found with id {updates['property_id']}")

    doc = await _db().tenants.find_one_and_update(
        {"owner_id": _oid(owner_id), "tenant_id": tenant_id},
        {"$set": updates},
        return_document=ReturnDocument.AFTER,
    )
    if doc is None:
        raise LookupError(f"No tenant found with id {tenant_id}")
    return _strip(doc)


async def add_tenant(owner_id: str, tenant: dict) -> dict:
    row = {
        "tenant_id": _new_id("ten"),
        "name": tenant["name"],
        "email": tenant["email"],
        "phone": tenant["phone"],
        "property_id": tenant["property_id"],
        "rent": tenant.get("rent", 0),
        "lease_start": tenant["lease_start"],
        "lease_end": tenant["lease_end"],
        "status": "active",
        "occupants": tenant.get("occupants", ""),
        "pet_policy": tenant.get("pet_policy", ""),
        "security_deposit": tenant.get("security_deposit", 0),
        "move_in_charges_note": tenant.get("move_in_charges_note", ""),
    }
    await _db().tenants.insert_one({**row, "owner_id": _oid(owner_id)})
    return row


# ---------------------------------------------------------------------------
# Leases
# ---------------------------------------------------------------------------


async def list_leases(owner_id: str) -> list[dict]:
    docs = await _db().leases.find({"owner_id": _oid(owner_id)}).to_list(length=None)
    return [_strip(d) for d in docs]


async def get_lease(owner_id: str, lease_id: str) -> dict | None:
    doc = await _db().leases.find_one({"owner_id": _oid(owner_id), "lease_id": lease_id})
    return _strip(doc)


async def add_lease(
    owner_id: str,
    tenant_ids: list[str],
    property_id: str,
    template_used: str,
    rent: float,
    lease_start: str,
    lease_end: str,
    notes: str = "",
) -> dict:
    """One lease document covering every tenant named on it. Co-tenants
    sign a single agreement (jointly and severally liable for the whole
    rent); issuing them separate leases for the same premises would read
    as either duplicate rent obligations or contradictory terms.
    """
    row = {
        "lease_id": _new_id("lease"),
        "tenant_ids": list(tenant_ids),
        "property_id": property_id,
        "template_used": template_used,
        "generated_date": date.today().isoformat(),
        "signed_doc_link": "",
        "status": "draft",
        "rent": rent,
        "lease_start": lease_start,
        "lease_end": lease_end,
        "notes": notes,
        "extra_answers": {},
    }
    await _db().leases.insert_one({**row, "owner_id": _oid(owner_id)})
    return row


async def create_lease(
    owner_id: str,
    property_id: str,
    tenant_ids: list[str],
    template_used: str,
    rent: float,
    lease_start: str,
    lease_end: str,
    notes: str = "",
) -> dict:
    """Validates the property/tenants exist for this owner, then creates a
    single lease naming all of them. Raises LookupError if the property or
    none of the tenant_ids are found.
    """
    if await get_property(owner_id, property_id) is None:
        raise LookupError(f"No property found with id {property_id}")

    tenants = await get_tenants_by_ids(owner_id, tenant_ids)
    if not tenants:
        raise LookupError(f"No matching tenants found for ids {tenant_ids}")

    # Keep the caller's order so tenant 1 on the lease is the one they
    # listed first, rather than whatever order Mongo returned.
    found = {t["tenant_id"] for t in tenants}
    ordered = [tid for tid in tenant_ids if tid in found]
    return await add_lease(
        owner_id, ordered, property_id, template_used, rent, lease_start, lease_end, notes
    )


async def update_lease_signed(owner_id: str, lease_id: str, signed_doc_link: str) -> None:
    result = await _db().leases.update_one(
        {"owner_id": _oid(owner_id), "lease_id": lease_id},
        {"$set": {"signed_doc_link": signed_doc_link, "status": "signed"}},
    )
    if result.matched_count == 0:
        raise ValueError(f"Lease {lease_id} not found")


async def update_lease_sent_for_signature(
    owner_id: str, lease_id: str, document_id: str, recipients: list[dict], sent_at: str
) -> None:
    """Records the SignWell document a lease was sent to, and moves it to
    out_for_signature. The document id is what every later status poll and
    the completed-PDF fetch hang off, so it's written in the same update as
    the status - a lease can never be out_for_signature without one.
    """
    result = await _db().leases.update_one(
        {"owner_id": _oid(owner_id), "lease_id": lease_id},
        {
            "$set": {
                "signwell_document_id": document_id,
                "signature_recipients": recipients,
                "signature_sent_at": sent_at,
                "status": "out_for_signature",
            }
        },
    )
    if result.matched_count == 0:
        raise ValueError(f"Lease {lease_id} not found")


async def update_lease_signature_progress(
    owner_id: str, lease_id: str, recipients: list[dict]
) -> None:
    """Mirrors per-recipient signing progress from a status poll. Display
    only - it deliberately doesn't touch `status`, since promoting a lease
    to signed also requires the completed PDF to be safely stored first.
    """
    result = await _db().leases.update_one(
        {"owner_id": _oid(owner_id), "lease_id": lease_id},
        {"$set": {"signature_recipients": recipients}},
    )
    if result.matched_count == 0:
        raise ValueError(f"Lease {lease_id} not found")


async def list_leases_awaiting_signature(owner_id: str) -> list[dict]:
    """Every lease of this owner's currently out for signature - the set a
    status refresh has to poll.
    """
    cursor = _db().leases.find(
        {"owner_id": _oid(owner_id), "status": "out_for_signature"}
    )
    return [_strip(doc) for doc in await cursor.to_list(length=None)]


async def update_lease_status(owner_id: str, lease_id: str, status: str) -> None:
    result = await _db().leases.update_one(
        {"owner_id": _oid(owner_id), "lease_id": lease_id}, {"$set": {"status": status}}
    )
    if result.matched_count == 0:
        raise ValueError(f"Lease {lease_id} not found")


async def update_lease_answers(owner_id: str, lease_id: str, answers: dict) -> None:
    """Saves the full lease-review form state for a lease, as a native
    subdocument, so it can be reloaded/re-edited and overlaid on top of the
    auto-derived defaults at draft time.
    """
    result = await _db().leases.update_one(
        {"owner_id": _oid(owner_id), "lease_id": lease_id}, {"$set": {"extra_answers": answers}}
    )
    if result.matched_count == 0:
        raise ValueError(f"Lease {lease_id} not found")


async def find_draft_lease_by_tenant_name(owner_id: str, tenant_name: str) -> dict | None:
    """Best-effort match for an uploaded signed-lease document: finds a
    tenant by case-insensitive name match, then their most recently
    generated draft lease.
    """
    oid = _oid(owner_id)
    name = tenant_name.strip().lower()
    tenants = await _db().tenants.find({"owner_id": oid}).to_list(length=None)
    tenant_ids = {t["tenant_id"] for t in tenants if t["name"].strip().lower() == name}
    if not tenant_ids:
        return None

    candidates = await _db().leases.find(
        {"owner_id": oid, "tenant_ids": {"$in": list(tenant_ids)}, "status": "draft"}
    ).to_list(length=None)
    if not candidates:
        return None
    return _strip(max(candidates, key=lambda lease: lease["generated_date"]))


# ---------------------------------------------------------------------------
# Insurance
# ---------------------------------------------------------------------------


async def list_insurance_records(owner_id: str, property_id: str | None = None) -> list[dict]:
    query: dict = {"owner_id": _oid(owner_id)}
    if property_id:
        query["property_id"] = property_id
    docs = await _db().insurance_records.find(query).to_list(length=None)
    return [_strip(d) for d in docs]


async def add_insurance_record(
    owner_id: str,
    property_id: str,
    provider: str,
    policy_number: str,
    coverage_amount: float,
    effective_date: str,
    expiration_date: str,
    storage_uri: str,
) -> dict:
    row = {
        "insurance_id": _new_id("ins"),
        "property_id": property_id,
        "provider": provider,
        "policy_number": policy_number,
        "coverage_amount": coverage_amount,
        "effective_date": effective_date,
        "expiration_date": expiration_date,
        "storage_uri": storage_uri,
        "uploaded_date": date.today().isoformat(),
    }
    await _db().insurance_records.insert_one({**row, "owner_id": _oid(owner_id)})
    return row
