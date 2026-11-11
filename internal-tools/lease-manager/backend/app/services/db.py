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

Every function that changes business data also writes an entry to the
audit log (app/services/audit.py), so the history can't miss a write path.
"""
import uuid
from datetime import date, datetime, timedelta, timezone

from bson import ObjectId
from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import ReturnDocument

from app.config import settings
from app.services import audit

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


def _money(amount) -> str:
    try:
        return f"${float(amount):,.0f}"
    except (TypeError, ValueError):
        return str(amount)


def _field_list(fields) -> str:
    names = [f.replace("_", " ") for f in fields]
    return ", ".join(names[:5]) + (f" and {len(names) - 5} more" if len(names) > 5 else "")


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
    await db.documents.create_index([("owner_id", 1), ("document_id", 1)], unique=True)
    await db.documents.create_index([("owner_id", 1), ("property_id", 1), ("filed_at", -1)])
    await db.documents.create_index([("owner_id", 1), ("sha256", 1)])
    await db.documents.create_index([("owner_id", 1), ("storage_key", 1)])
    # Only staged (never filed) uploads carry expires_at; filing removes it.
    await db.documents.create_index("expires_at", expireAfterSeconds=0)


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
    before = await _db().standard_templates.find_one_and_update(
        {"owner_id": _oid(owner_id)},
        {"$set": fields, "$currentDate": {"updated_at": True}},
        upsert=True,
        return_document=ReturnDocument.BEFORE,
    )
    changed = audit.changes(before or {}, fields, fields.keys())
    if changed:
        await audit.record(
            owner_id, "settings.updated", f"Lease defaults updated: {_field_list(changed)}", details=changed
        )
    return await get_standard_template(owner_id)


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------


# How far along a lease is; a tenant's current lease is their furthest-along
# one (a signed lease outranks a newer draft that was never sent).
LEASE_STATUS_RANK = {"draft": 1, "final": 2, "out_for_signature": 3, "signed": 4}


def households(tenants: list[dict], leases: list[dict]) -> list[dict]:
    """The homes currently being rented: one entry per group of active
    tenants renting together, with that home's rent and deposit.

    Rent and deposit belong to the home, not to each person: co-tenants
    share one rent and one deposit, so they're never added up per tenant.
    A household on a lease takes the lease's figures. Tenants not on a
    lease yet group by property and term (as the Leases table does), and
    each records the home's amounts, so the group takes the highest.
    """
    current: dict[str, dict] = {}
    for lease in leases:
        rank = (LEASE_STATUS_RANK.get(lease.get("status"), 0), lease.get("lease_start", ""))
        for tid in lease.get("tenant_ids", []):
            held = current.get(tid)
            if held is None or rank > held["rank"]:
                current[tid] = {"rank": rank, "lease": lease}

    groups: dict[str, dict] = {}
    for t in tenants:
        if t.get("status") != "active":
            continue
        lease = current.get(t["tenant_id"], {}).get("lease")
        key = f"lease:{lease['lease_id']}" if lease else f"{t['property_id']}|{t.get('lease_start')}|{t.get('lease_end')}"
        group = groups.setdefault(key, {"property_id": t["property_id"], "lease": lease, "tenants": []})
        group["tenants"].append(t)

    homes = []
    for group in groups.values():
        lease, members = group["lease"], group["tenants"]
        rent = max(float(t.get("rent") or 0) for t in members)
        deposit = max(float(t.get("security_deposit") or 0) for t in members)
        if lease:
            rent = float(lease.get("rent") or 0)
            # Leases from before the deposit moved onto the lease have none
            # stored; the tenants' recorded figure still applies to them.
            deposit = float(lease.get("security_deposit") or 0) or deposit
        homes.append(
            {
                "property_id": group["property_id"],
                "lease_id": lease["lease_id"] if lease else None,
                "tenant_names": [t["name"] for t in members],
                "rent": rent,
                "deposit": deposit,
            }
        )
    return homes


async def _property_stats(owner_id: str) -> dict[str, dict]:
    """{property_id: {current_tenants, rent, deposits_held}} for every
    property with active tenants.

    None of these are stored on the property, so they're derived here, in
    one place, for both the list and single-property reads.
    """
    oid = _oid(owner_id)
    tenants = await _db().tenants.find({"owner_id": oid}).to_list(length=None)
    leases = await _db().leases.find({"owner_id": oid}).to_list(length=None)
    stats: dict[str, dict] = {}
    for home in households(tenants, leases):
        entry = stats.setdefault(home["property_id"], {"current_tenants": [], "rent": 0.0, "deposits_held": 0.0})
        entry["current_tenants"] += home["tenant_names"]
        entry["rent"] += home["rent"]
        entry["deposits_held"] += home["deposit"]
    return stats


def _with_stats(doc: dict, stats: dict[str, dict]) -> dict:
    return {**doc, **stats.get(doc["property_id"], {"current_tenants": [], "rent": 0, "deposits_held": 0})}


async def list_properties(owner_id: str) -> list[dict]:
    properties = await _db().properties.find({"owner_id": _oid(owner_id)}).to_list(length=None)
    stats = await _property_stats(owner_id)
    return [_with_stats(_strip(p), stats) for p in properties]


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
    return _with_stats(doc, await _property_stats(owner_id))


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
    await audit.record(
        owner_id, "property.added", f"Property added: {row['address']}", property_ids=[property_id], details=row
    )
    # A freshly created property has no tenants yet, so rent (now derived
    # from active tenants - see list_properties) is always 0 here.
    return {**row, "current_tenants": [], "rent": 0, "deposits_held": 0}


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

    before = await _db().tenants.find_one_and_update(
        {"owner_id": _oid(owner_id), "tenant_id": tenant_id},
        {"$set": updates},
        return_document=ReturnDocument.BEFORE,
    )
    if before is None:
        raise LookupError(f"No tenant found with id {tenant_id}")
    after = {**before, **updates}
    changed = audit.changes(before, after, updates.keys())
    if changed:
        await audit.record(
            owner_id,
            "tenant.updated",
            f"{after['name']} updated: {_field_list(changed)}",
            # Both properties, if the tenant moved, so it shows on each.
            property_ids=[before["property_id"], after["property_id"]],
            tenant_ids=[tenant_id],
            details=changed,
        )
    return _strip(after)


async def add_tenant(owner_id: str, tenant: dict) -> dict:
    row = {
        "tenant_id": _new_id("ten"),
        "name": tenant["name"],
        "email": tenant.get("email", ""),
        "phone": tenant.get("phone", ""),
        "property_id": tenant["property_id"],
        "rent": tenant.get("rent", 0),
        "lease_start": tenant["lease_start"],
        "lease_end": tenant["lease_end"],
        # "past" for someone recorded from a lease that has already ended.
        "status": tenant.get("status", "active"),
        "occupants": tenant.get("occupants", ""),
        "pet_policy": tenant.get("pet_policy", ""),
        "security_deposit": tenant.get("security_deposit", 0),
        "move_in_charges_note": tenant.get("move_in_charges_note", ""),
    }
    await _db().tenants.insert_one({**row, "owner_id": _oid(owner_id)})
    await audit.record(
        owner_id,
        "tenant.added",
        f"Tenant added: {row['name']} · {_money(row['rent'])}/mo · {row['lease_start']} to {row['lease_end']}",
        property_ids=[row["property_id"]],
        tenant_ids=[row["tenant_id"]],
        details=row,
    )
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
    security_deposit: float = 0,
) -> dict:
    """One lease document covering every tenant named on it. Co-tenants
    sign a single agreement (jointly and severally liable for the whole
    rent); issuing them separate leases for the same premises would read
    as either duplicate rent obligations or contradictory terms. So the
    rent and deposit are the home's, held here on the lease.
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
        "security_deposit": security_deposit,
        "lease_start": lease_start,
        "lease_end": lease_end,
        "notes": notes,
        "extra_answers": {},
    }
    await _db().leases.insert_one({**row, "owner_id": _oid(owner_id)})
    await audit.record(
        owner_id,
        "lease.created",
        f"Lease drafted · {_money(rent)}/mo · {lease_start} to {lease_end}",
        property_ids=[property_id],
        tenant_ids=row["tenant_ids"],
        lease_id=row["lease_id"],
        details={k: row[k] for k in ("template_used", "rent", "security_deposit", "lease_start", "lease_end", "notes")},
    )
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
    security_deposit: float | None = None,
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
    if security_deposit is None:
        # Each co-tenant records the home's deposit, so it's not added up.
        security_deposit = max(float(t.get("security_deposit") or 0) for t in tenants)
    return await add_lease(
        owner_id, ordered, property_id, template_used, rent, lease_start, lease_end, notes, security_deposit
    )


async def _update_lease(owner_id: str, lease_id: str, updates: dict) -> dict:
    """Applies one $set to a lease and returns the document as it was
    before, which is what its audit entry needs (the old status, the
    property and tenants the lease belongs to).
    """
    before = await _db().leases.find_one_and_update(
        {"owner_id": _oid(owner_id), "lease_id": lease_id},
        {"$set": updates},
        return_document=ReturnDocument.BEFORE,
    )
    if before is None:
        raise ValueError(f"Lease {lease_id} not found")
    return before


async def _record_lease(owner_id: str, lease: dict, action: str, summary: str, details: dict) -> None:
    await audit.record(
        owner_id,
        action,
        summary,
        property_ids=[lease.get("property_id")],
        tenant_ids=lease.get("tenant_ids", []),
        lease_id=lease["lease_id"],
        details=details,
    )


async def update_lease_signed(owner_id: str, lease_id: str, signed_doc_link: str) -> None:
    before = await _update_lease(owner_id, lease_id, {"signed_doc_link": signed_doc_link, "status": "signed"})
    await _record_lease(
        owner_id,
        before,
        "lease.signed",
        "Lease signed",
        {"status": {"from": before.get("status"), "to": "signed"}, "signed_doc_link": signed_doc_link},
    )


async def update_lease_sent_for_signature(
    owner_id: str, lease_id: str, document_id: str, recipients: list[dict], sent_at: str
) -> None:
    """Records the SignWell document a lease was sent to, and moves it to
    out_for_signature. The document id is what every later status poll and
    the completed-PDF fetch hang off, so it's written in the same update as
    the status - a lease can never be out_for_signature without one.
    """
    before = await _update_lease(
        owner_id,
        lease_id,
        {
            "signwell_document_id": document_id,
            "signature_recipients": recipients,
            "signature_sent_at": sent_at,
            "status": "out_for_signature",
        },
    )
    sent_to = [{k: r.get(k) for k in ("name", "email")} for r in recipients]
    await _record_lease(
        owner_id,
        before,
        "lease.sent_for_signature",
        "Lease sent for signature to " + ", ".join(r["name"] or r["email"] or "?" for r in sent_to),
        {"document_id": document_id, "recipients": sent_to},
    )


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
    before = await _update_lease(owner_id, lease_id, {"status": status})
    if before.get("status") != status:
        old = (before.get("status") or "none").replace("_", " ")
        await _record_lease(
            owner_id,
            before,
            "lease.status_changed",
            f"Lease status: {old} → {status.replace('_', ' ')}",
            {"status": {"from": before.get("status"), "to": status}},
        )


# The terms a lease and each of its co-tenants both carry, and so change together.
LEASE_TERM_FIELDS = ("rent", "security_deposit", "lease_start", "lease_end")


async def update_lease_terms(owner_id: str, lease_id: str, terms: dict, source: str) -> None:
    """Changes a lease's rent, deposit or dates, and every co-tenant's copy
    of them with it, so the lease and its tenants can't disagree. `source`
    says where the new values came from, for the history.
    """
    updates = {k: v for k, v in terms.items() if k in LEASE_TERM_FIELDS}
    if not updates:
        return
    before = await _update_lease(owner_id, lease_id, updates)
    changed = audit.changes(before, {**before, **updates}, updates.keys())
    if changed:
        await _record_lease(
            owner_id, before, "lease.terms_updated", f"Lease terms updated from {source}: {_field_list(changed)}", changed
        )
    for tenant_id in before.get("tenant_ids", []):
        try:
            await update_tenant(owner_id, tenant_id, updates)
        except LookupError:
            continue  # a tenant deleted since; the lease still updates


async def set_lease_term_review(owner_id: str, lease_id: str, fields: dict) -> None:
    """Stores what a signed copy says (signed_terms) and the differences
    the owner still has to decide on (term_conflicts).
    """
    await _update_lease(owner_id, lease_id, {k: fields[k] for k in ("signed_terms", "term_conflicts") if k in fields})


async def update_lease_answers(owner_id: str, lease_id: str, answers: dict) -> None:
    """Saves the full lease-review form state for a lease, as a native
    subdocument, so it can be reloaded/re-edited and overlaid on top of the
    auto-derived defaults at draft time.
    """
    before = await _update_lease(owner_id, lease_id, {"extra_answers": answers})
    previous = before.get("extra_answers") or {}
    changed = audit.changes(previous, answers, sorted({*previous, *answers}))
    if changed:
        await _record_lease(
            owner_id, before, "lease.terms_edited", f"Lease terms edited: {_field_list(changed)}", changed
        )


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
    **extra,
) -> dict:
    """`extra` carries the rest of what a policy states (policy_type,
    coverages, named insureds, tenant_id for a renter's policy, ...) - see
    app/services/insurance.py, which is what fills it.
    """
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
        "status": "active",
        **extra,
    }
    await _db().insurance_records.insert_one({**row, "owner_id": _oid(owner_id)})
    await audit.record(
        owner_id,
        "insurance.added",
        f"Insurance added: {provider} policy {policy_number} · {_money(coverage_amount)} coverage",
        property_ids=[property_id],
        tenant_ids=[row["tenant_id"]] if row.get("tenant_id") else None,
        details=row,
    )
    return row


async def get_insurance_record(owner_id: str, insurance_id: str) -> dict | None:
    return _strip(await _db().insurance_records.find_one({"owner_id": _oid(owner_id), "insurance_id": insurance_id}))


async def update_insurance_record(owner_id: str, insurance_id: str, fields: dict, summary: str) -> dict:
    """Changes a policy record (a renewal, a resolved issue, being replaced)
    and records what changed. Raises LookupError if it isn't this owner's.
    """
    before = await _db().insurance_records.find_one_and_update(
        {"owner_id": _oid(owner_id), "insurance_id": insurance_id},
        {"$set": fields},
        return_document=ReturnDocument.BEFORE,
    )
    if before is None:
        raise LookupError(f"No insurance record {insurance_id}")
    after = {**before, **fields}
    # Issues and history are bookkeeping; the entry is about the policy's terms.
    changed = audit.changes(before, after, [k for k in fields if k not in ("issues", "history")])
    if changed:
        await audit.record(
            owner_id,
            "insurance.updated",
            f"{summary}: {_field_list(changed)}",
            property_ids=[before["property_id"]],
            tenant_ids=[after["tenant_id"]] if after.get("tenant_id") else None,
            details=changed,
        )
    return _strip(after)


# ---------------------------------------------------------------------------
# Deleting
# ---------------------------------------------------------------------------
#
# Deletes remove the records, not their history: the audit log keeps an
# entry for each, with what was removed. Files already stored (signed PDFs,
# insurance documents) are left in storage.


async def delete_lease(owner_id: str, lease_id: str) -> dict:
    doc = await _db().leases.find_one_and_delete({"owner_id": _oid(owner_id), "lease_id": lease_id})
    if doc is None:
        raise LookupError(f"No lease found with id {lease_id}")
    await _record_lease(
        owner_id,
        doc,
        "lease.deleted",
        f"Lease deleted ({str(doc.get('status', '')).replace('_', ' ')}) · {_money(doc.get('rent', 0))}/mo",
        {k: doc.get(k) for k in ("status", "rent", "security_deposit", "lease_start", "lease_end", "signwell_document_id")},
    )
    return {"lease_id": lease_id}


async def delete_tenant(owner_id: str, tenant_id: str) -> dict:
    """Deletes a tenant, and every lease that names only them. A lease shared
    with co-tenants stays, without this tenant on it.
    """
    oid = _oid(owner_id)
    doc = await _db().tenants.find_one_and_delete({"owner_id": oid, "tenant_id": tenant_id})
    if doc is None:
        raise LookupError(f"No tenant found with id {tenant_id}")

    leases = await _db().leases.find({"owner_id": oid, "tenant_ids": tenant_id}).to_list(length=None)
    sole = [l["lease_id"] for l in leases if l["tenant_ids"] == [tenant_id]]
    shared = [l["lease_id"] for l in leases if l["tenant_ids"] != [tenant_id]]
    if sole:
        await _db().leases.delete_many({"owner_id": oid, "lease_id": {"$in": sole}})
    if shared:
        await _db().leases.update_many(
            {"owner_id": oid, "lease_id": {"$in": shared}}, {"$pull": {"tenant_ids": tenant_id}}
        )

    summary = f"Tenant deleted: {doc['name']}"
    if sole:
        summary += f" (and {len(sole)} lease{'s' if len(sole) > 1 else ''} naming only them)"
    await audit.record(
        owner_id,
        "tenant.deleted",
        summary,
        property_ids=[doc.get("property_id")],
        tenant_ids=[tenant_id],
        details={"tenant": _strip(doc), "leases_deleted": sole, "removed_from_leases": shared},
    )
    return {"tenant_id": tenant_id, "leases_deleted": sole, "removed_from_leases": shared}


async def delete_property(owner_id: str, property_id: str) -> dict:
    """Deletes a property with everything that belongs to it: its tenants,
    leases and insurance records.
    """
    oid = _oid(owner_id)
    doc = await _db().properties.find_one_and_delete({"owner_id": oid, "property_id": property_id})
    if doc is None:
        raise LookupError(f"No property found with id {property_id}")

    scope = {"owner_id": oid, "property_id": property_id}
    tenants = await _db().tenants.find(scope).to_list(length=None)
    leases = await _db().leases.find(scope).to_list(length=None)
    removed = {
        "tenants": [t["name"] for t in tenants],
        "leases": [l["lease_id"] for l in leases],
        "insurance_records": (await _db().insurance_records.delete_many(scope)).deleted_count,
    }
    await _db().tenants.delete_many(scope)
    await _db().leases.delete_many(scope)

    await audit.record(
        owner_id,
        "property.deleted",
        f"Property deleted: {doc.get('address', property_id)}",
        property_ids=[property_id],
        tenant_ids=[t["tenant_id"] for t in tenants],
        details={"property": _strip(doc), **removed},
    )
    return {"property_id": property_id, **removed}


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------
#
# One record per uploaded file. A chat upload starts "staged" (stored, not
# yet tied to anything) and expires unless it's filed; filing gives it its
# property, type, final storage key and any records it created. Files
# stored directly (an upload button, a SignWell-completed lease) are
# created already filed. app/services/document_filing.py drives all of it.

STAGED_DOCUMENT_TTL = timedelta(days=7)


async def create_staged_document(owner_id: str, fields: dict) -> dict:
    now = datetime.now(timezone.utc)
    row = {
        "document_id": _new_id("doc"),
        "status": "staged",
        "uploaded_at": now,
        **fields,
    }
    await _db().documents.insert_one({**row, "owner_id": _oid(owner_id), "expires_at": now + STAGED_DOCUMENT_TTL})
    return row


def _document(doc: dict | None) -> dict | None:
    doc = _strip(doc)
    if doc is None:
        return None
    doc.pop("expires_at", None)
    for key in ("uploaded_at", "filed_at"):
        if isinstance(doc.get(key), datetime):
            doc[key] = doc[key].replace(tzinfo=doc[key].tzinfo or timezone.utc).isoformat()
    return doc


async def get_document(owner_id: str, document_id: str) -> dict | None:
    return _document(await _db().documents.find_one({"owner_id": _oid(owner_id), "document_id": document_id}))


async def set_document_analysis(owner_id: str, document_id: str, analysis: dict) -> None:
    await _db().documents.update_one(
        {"owner_id": _oid(owner_id), "document_id": document_id}, {"$set": {"analysis": analysis}}
    )


async def assign_document(owner_id: str, document_id: str, fields: dict) -> dict:
    """Moves a filed document under a property (its new property_id and
    storage location), and records the move.
    """
    before = await _db().documents.find_one_and_update(
        {"owner_id": _oid(owner_id), "document_id": document_id, "status": "filed"},
        {"$set": fields},
        return_document=ReturnDocument.BEFORE,
    )
    if before is None:
        raise LookupError(f"No filed document {document_id}")
    after = _document({**before, **fields})
    await audit.record(
        owner_id,
        "document.moved",
        f"Document filed under a property: {after.get('file_name')}",
        property_ids=[before.get("property_id"), after.get("property_id")],
        details={"document_id": document_id, "from": before.get("file_name"), "to": after.get("file_name")},
    )
    return after


async def link_document_to_lease(owner_id: str, document_id: str, lease_id: str, tenant_ids: list[str]) -> None:
    """Links a filed document to the lease it turned out to belong to."""
    await _db().documents.update_one(
        {"owner_id": _oid(owner_id), "document_id": document_id},
        {"$set": {"lease_id": lease_id, "tenant_ids": list(tenant_ids)}},
    )


async def storage_key_taken(owner_id: str, storage_key: str) -> bool:
    return await _db().documents.count_documents({"owner_id": _oid(owner_id), "storage_key": storage_key}, limit=1) > 0


async def find_filed_documents_by_hash(owner_id: str, sha256: str) -> list[dict]:
    cursor = _db().documents.find({"owner_id": _oid(owner_id), "sha256": sha256, "status": "filed"})
    return [_document(d) for d in await cursor.to_list(length=None)]


async def list_documents(owner_id: str, property_id: str | None = None) -> list[dict]:
    query: dict = {"owner_id": _oid(owner_id), "status": "filed"}
    if property_id:
        query["property_id"] = property_id
    cursor = _db().documents.find(query).sort("filed_at", -1)
    return [_document(d) for d in await cursor.to_list(length=None)]


def _filed_summary(doc: dict) -> str:
    kind = str(doc.get("document_type", "document")).replace("_", " ")
    return f"Document filed ({kind}): {doc.get('file_name', '')}"


async def mark_document_filed(owner_id: str, document_id: str, fields: dict) -> dict:
    """Moves a staged upload to filed, with its property, type and final
    storage location. Raises LookupError if it isn't a staged upload of this
    owner's (already filed, expired, or someone else's).
    """
    updates = {**fields, "status": "filed", "filed_at": datetime.now(timezone.utc)}
    doc = await _db().documents.find_one_and_update(
        {"owner_id": _oid(owner_id), "document_id": document_id, "status": "staged"},
        {"$set": updates, "$unset": {"expires_at": ""}},
        return_document=ReturnDocument.AFTER,
    )
    if doc is None:
        raise LookupError(f"No staged upload {document_id} - it may have been filed already or expired")
    filed = _document(doc)
    await audit.record(
        owner_id,
        "document.filed",
        _filed_summary(filed),
        property_ids=[filed.get("property_id")],
        tenant_ids=filed.get("tenant_ids") or [],
        lease_id=filed.get("lease_id"),
        details={k: filed.get(k) for k in ("document_id", "document_type", "file_name", "original_filename", "storage_uri", "details")},
    )
    return filed


async def add_filed_document(owner_id: str, fields: dict) -> dict:
    """Records a file that was stored directly under its final name."""
    now = datetime.now(timezone.utc)
    row = {"document_id": _new_id("doc"), "status": "filed", "uploaded_at": now, "filed_at": now, **fields}
    await _db().documents.insert_one({**row, "owner_id": _oid(owner_id)})
    filed = _document(row)
    await audit.record(
        owner_id,
        "document.filed",
        _filed_summary(filed),
        property_ids=[filed.get("property_id")],
        tenant_ids=filed.get("tenant_ids") or [],
        lease_id=filed.get("lease_id"),
        details={k: filed.get(k) for k in ("document_id", "document_type", "file_name", "original_filename", "storage_uri")},
    )
    return filed


async def find_unsigned_lease_by_tenant_name(owner_id: str, tenant_name: str, property_id: str | None = None) -> dict | None:
    """The lease a signed copy most likely belongs to: one naming a tenant
    with this name (case-insensitive) that isn't signed yet - preferring the
    given property, then the furthest-along status, then the newest.
    """
    oid = _oid(owner_id)
    name = tenant_name.strip().lower()
    tenants = await _db().tenants.find({"owner_id": oid}).to_list(length=None)
    tenant_ids = [t["tenant_id"] for t in tenants if t["name"].strip().lower() == name]
    if not tenant_ids:
        return None
    candidates = await _db().leases.find(
        {"owner_id": oid, "tenant_ids": {"$in": tenant_ids}, "status": {"$ne": "signed"}}
    ).to_list(length=None)
    if not candidates:
        return None
    best = max(
        candidates,
        key=lambda l: (
            l.get("property_id") == property_id,
            LEASE_STATUS_RANK.get(l.get("status"), 0),
            l.get("generated_date", ""),
        ),
    )
    return _strip(best)
