"""Reading a signed lease back into the record: its tenants, term, rent and
deposit, as the document states them.

The signed copy is what binds, but the record is what the owner typed and
what reminders, rent and the dashboard run on - so the record is never
silently overwritten. A term the record doesn't have yet is filled in from
the document. A term the two disagree on is kept as an open conflict on the
lease, shown to the owner (the lease row, the assistant), until they say
which value is right.

compare() is a pure function of (lease, tenants, terms), so the rules are
tested without a database or a model.
"""
import logging
import re
from datetime import date, datetime, timezone

from app.config import settings
from app.services import db, documents, insurance, places

log = logging.getLogger(__name__)

LABELS = {
    "tenants": "Tenants",
    "lease_start": "Lease start",
    "lease_end": "Lease end",
    "rent": "Monthly rent",
    "security_deposit": "Security deposit",
}
MONEY_FIELDS = ("rent", "security_deposit")
DATE_FIELDS = ("lease_start", "lease_end")
MAX_AMOUNT = 1_000_000
MAX_TENANTS = 10
MAX_NAME_LENGTH = 80
# Letters (any script), spaces and the punctuation real names carry.
NAME_RE = re.compile(r"[^\W\d_][\w .,'’-]*", re.UNICODE)


def _name_key(name: str) -> str:
    return " ".join(name.split()).casefold()


def _show(field: str, value) -> str:
    if field in MONEY_FIELDS:
        return f"${float(value):,.2f}".replace(".00", "")
    return str(value)


def _blank(field: str, value) -> bool:
    if field in MONEY_FIELDS:
        return not value  # None or 0: nothing recorded
    return not str(value or "").strip()


def _iso_date(value) -> str:
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        return ""


def _amount(value) -> float | None:
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return None
    return amount if 0 < amount < MAX_AMOUNT else None


def clean(terms: dict | None) -> dict:
    """Only what can be a lease term. These values were read off an uploaded
    file by a model, and they end up on approval cards and in the
    assistant's context - so anything that isn't a real date, a plausible
    amount or a short name is dropped, never passed along as text.
    """
    terms = terms or {}
    names = []
    for name in terms.get("tenant_names") or []:
        name = " ".join(str(name).split())
        if name and len(name) <= MAX_NAME_LENGTH and NAME_RE.fullmatch(name):
            names.append(name)
    state = str(terms.get("premises_state") or "").strip().upper()
    postal = str(terms.get("premises_postal_code") or "").strip()
    return {
        "tenant_names": names[:MAX_TENANTS],
        **{f: _iso_date(terms.get(f)) if terms.get(f) else "" for f in DATE_FIELDS},
        **{f: _amount(terms.get(f)) for f in MONEY_FIELDS},
        "premises_street": insurance._text(terms.get("premises_street")),
        "premises_city": insurance._text(terms.get("premises_city"), insurance.NAME_RE),
        "premises_state": state if re.fullmatch(r"[A-Z]{2}", state) else "",
        "premises_postal_code": postal if re.fullmatch(r"\d{5}(-\d{4})?", postal) else "",
    }


def compare(lease: dict, tenants: list[dict], terms: dict, owners: list[str] = ()) -> tuple[dict, list[dict]]:
    """(fill, conflicts): the terms the record is missing and the document
    supplies, and every term both have but disagree on. A term the document
    leaves blank says nothing either way. `owners` are the owner's own
    names, which a lease names as landlord, never as a tenant.
    """
    terms = clean(terms)
    terms["tenant_names"], _ = without_owners(terms["tenant_names"], list(owners))
    fill: dict = {}
    conflicts: list[dict] = []
    for field in (*DATE_FIELDS, *MONEY_FIELDS):
        found = terms.get(field)
        if _blank(field, found):
            continue
        on_file = lease.get(field)
        if _blank(field, on_file):
            fill[field] = float(found) if field in MONEY_FIELDS else str(found).strip()
            continue
        same = (
            abs(float(on_file) - float(found)) < 0.005
            if field in MONEY_FIELDS
            else str(on_file).strip() == str(found).strip()
        )
        if not same:
            conflicts.append(
                {
                    "field": field,
                    "label": LABELS[field],
                    "on_file": _show(field, on_file),
                    "in_document": _show(field, found),
                    "can_apply": True,
                }
            )

    named = [n for n in terms.get("tenant_names") or [] if n and n.strip()]
    recorded = [t["name"] for t in tenants]
    if named and {_name_key(n) for n in named} != {_name_key(n) for n in recorded}:
        conflicts.append(
            {
                "field": "tenants",
                "label": LABELS["tenants"],
                "on_file": " & ".join(recorded) or "No tenants",
                "in_document": " & ".join(named),
                # People aren't renamed or added from here: that's done on
                # the tenant, where who they are can be checked.
                "can_apply": False,
            }
        )
    return fill, conflicts


async def record_from_document(owner_id: str, lease_id: str, document_id: str, terms: dict) -> dict:
    """Applies what a signed copy of this lease says: fills in the terms
    the record is missing, and stores the rest of the differences for the
    owner to decide. Returns {"filled": {...}, "conflicts": [...]}.
    """
    lease = await db.get_lease(owner_id, lease_id)
    if lease is None:
        raise LookupError(f"No lease {lease_id}")
    tenants = await db.get_tenants_by_ids(owner_id, lease.get("tenant_ids") or [])
    terms = clean(terms)
    fill, conflicts = compare(lease, tenants, terms, await owner_names(owner_id))
    if fill:
        await db.update_lease_terms(owner_id, lease_id, fill, "the signed lease")
    signed_terms = {
        **terms,
        "document_id": document_id,
        "read_at": datetime.now(timezone.utc).isoformat(),
    }
    await db.set_lease_term_review(owner_id, lease_id, {"signed_terms": signed_terms, "term_conflicts": conflicts})
    return {"filled": fill, "conflicts": conflicts}


async def _unmatched_signed_lease(owner_id: str, document_id: str, property_id: str | None = None) -> tuple[dict, dict, str]:
    """(document, cleaned terms, the property it's for) for a signed lease
    that isn't linked to a lease yet and names its tenants - or ValueError
    saying why not. The document may still be just attached (staged) or
    filed unassigned, as long as `property_id` says where it belongs; the
    caller files or moves it there before set_up_from_document.
    """
    doc = await db.get_document(owner_id, document_id)
    if doc is None or doc.get("status") not in ("staged", "filed"):
        raise ValueError(f"No document {document_id}.")
    name = doc.get("file_name") or doc.get("original_filename") or document_id
    analysis = doc.get("analysis") or {}
    if doc.get("status") == "staged" and not analysis:
        raise ValueError(f"{name} hasn't been read yet - call analyze_document first.")
    kind = doc.get("document_type") if doc.get("status") == "filed" else analysis.get("document_type")
    if kind != "signed_lease":
        raise ValueError(f"{name} isn't a signed lease (it's {str(kind or 'unknown').replace('_', ' ')}).")
    if doc.get("lease_id"):
        raise ValueError(f"{name} is already linked to a lease.")
    filed_under = doc.get("property_id") if doc.get("status") == "filed" and doc.get("property_id") != "unassigned" else None
    if filed_under and property_id and property_id != filed_under:
        raise ValueError(f"{name} is filed under another property ({filed_under}).")
    terms = clean(analysis.get("lease_terms"))
    if not terms["tenant_names"]:
        raise ValueError(f"No tenant names could be read from {name}.")
    target = filed_under or property_id
    new_property = None
    if target and await db.get_property(owner_id, target) is None:
        raise ValueError(f"No property {target}.")
    if not target:
        # Where the lease says: a property on record at that address, or a
        # new one from it.
        target, new_property = await property_for_premises(owner_id, terms)
        if not (target or new_property):
            raise ValueError(
                f"{name} doesn't state a complete property address that could be read. Pass the "
                "property_id it belongs to (add the property first if it's new)."
            )
    return doc, terms, target, new_property


async def property_for_premises(owner_id: str, terms: dict) -> tuple[str | None, dict | None]:
    """(property_id, None) for a property on record at the lease's address,
    (None, {street, city, state, postal_code}) for one to add, or (None,
    None) when the lease doesn't give a usable address. A new address is
    checked against Google Places when it's set up, so the property is
    added the way the Add Property form would add it.
    """
    street = terms.get("premises_street") or ""
    if not street:
        return None, None
    for prop in await db.list_properties(owner_id):
        if insurance.address_matches(street, prop) and (
            not terms.get("premises_postal_code") or not prop.get("postal_code") or terms["premises_postal_code"][:5] == prop["postal_code"][:5]
        ):
            return prop["property_id"], None
    read = {
        "street": street,
        "city": terms.get("premises_city") or "",
        "state": terms.get("premises_state") or "",
        "postal_code": terms.get("premises_postal_code") or "",
    }
    found = await places.lookup_address(", ".join(v for v in read.values() if v))
    if found and found.get("street") and insurance.address_matches(street, {"street": found["street"]}):
        read = {k: found.get(k) or read[k] for k in read}
    if not all(read.values()):
        return None, None
    return None, read


async def _tenants_by_name(owner_id: str, property_id: str) -> dict[str, dict]:
    return {_name_key(t["name"]): t for t in await db.list_tenants(owner_id, property_id)}


async def owner_names(owner_id: str) -> list[str]:
    """The owner's own names (Settings), which a lease names as landlord."""
    return insurance.landlord_names(await db.get_standard_template(owner_id))


def without_owners(names: list[str], owners: list[str]) -> tuple[list[str], list[str]]:
    """(tenants, owners): a lease's parties with the owner's own names set
    apart - the landlord signs the lease too, and is never its tenant.
    """
    kept = [n for n in names if not any(insurance.names_match(n, o) for o in owners)]
    return kept, [n for n in names if n not in kept]


def has_ended(terms: dict, on: date | None = None) -> bool:
    end = terms.get("lease_end") or ""
    return bool(end) and end < (on or date.today()).isoformat()


async def _set_up_plan(owner_id: str, document_id: str, property_id: str | None = None) -> tuple[dict, dict, dict]:
    doc, terms, target, new_property = await _unmatched_signed_lease(owner_id, document_id, property_id)
    tenants, owners = without_owners(terms["tenant_names"], await owner_names(owner_id))
    if not tenants:
        raise ValueError("The only party read from the lease is you, the owner - no tenants to add.")
    existing = await _tenants_by_name(owner_id, target) if target else {}
    plan = {
        "property_id": target,
        # Set up first when the lease is for a property not on record yet.
        "new_property": new_property,
        "tenants": tenants,
        "not_tenants": owners,
        "ended": has_ended(terms),
        "new_tenants": [n for n in tenants if _name_key(n) not in existing],
        "existing_tenants": [n for n in tenants if _name_key(n) in existing],
    }
    return doc, terms, plan


async def set_up_preview(owner_id: str, document_id: str, property_id: str | None = None) -> dict:
    """What set_up_from_document would do, for the approval card - and a
    ValueError if it can't be done, so no card is shown for it.
    """
    doc, terms, plan = await _set_up_plan(owner_id, document_id, property_id)
    return {
        "file_name": doc.get("file_name") or doc.get("original_filename"),
        "status": doc.get("status"),
        "filed_under": doc.get("property_id") if doc.get("status") == "filed" else None,
        "terms": terms,
        **plan,
    }


async def set_up_from_document(owner_id: str, document_id: str) -> dict:
    """Records a lease that was signed outside the app from its filed copy:
    adds each tenant it names who isn't already at that property, creates
    the lease - signed, linked to this file - with the terms the document
    states. The values come from what was read off the document when it was
    filed, never from anyone retyping them.

    A lease that has already ended is history: its new tenants are added as
    past tenants, and tenants already on record are linked to it untouched -
    so an old lease never changes who lives there now, or their rent.
    """
    doc, terms, plan = await _set_up_plan(owner_id, document_id)
    if doc.get("status") != "filed" or doc.get("property_id") != plan["property_id"]:
        raise ValueError(f"{document_id} has to be filed under its property first.")
    property_id = plan["property_id"]
    existing = await _tenants_by_name(owner_id, property_id)
    ended = plan["ended"]
    rent = terms["rent"] or 0
    deposit = terms["security_deposit"] or 0
    tenant_ids, added = [], []
    for name in plan["tenants"]:
        tenant = existing.get(_name_key(name))
        if tenant is not None:
            # Already on record: fill in what it's missing, never overwrite
            # it - and nothing at all from a lease that's over.
            blanks = {
                f: v
                for f, v in (("rent", rent), ("security_deposit", deposit), ("lease_start", terms["lease_start"]), ("lease_end", terms["lease_end"]))
                if v and _blank(f, tenant.get(f)) and not ended
            }
            if blanks:
                tenant = await db.update_tenant(owner_id, tenant["tenant_id"], blanks)
        else:
            tenant = await db.add_tenant(
                owner_id,
                {
                    "name": name,
                    "property_id": property_id,
                    "rent": rent,
                    "lease_start": terms["lease_start"],
                    "lease_end": terms["lease_end"],
                    "security_deposit": deposit,
                    "status": "past" if ended else "active",
                },
            )
            existing[_name_key(name)] = tenant
            added.append(name)
        tenant_ids.append(tenant["tenant_id"])

    lease = await db.create_lease(
        owner_id,
        property_id,
        list(dict.fromkeys(tenant_ids)),
        "uploaded_signed_lease",
        rent,
        terms["lease_start"],
        terms["lease_end"],
        notes=f"Signed outside the app; recorded from {doc.get('file_name')}.",
        security_deposit=deposit,
    )
    await db.update_lease_signed(owner_id, lease["lease_id"], doc.get("storage_uri", ""))
    await db.set_lease_term_review(
        owner_id,
        lease["lease_id"],
        {"signed_terms": {**terms, "document_id": document_id, "read_at": datetime.now(timezone.utc).isoformat()}, "term_conflicts": []},
    )
    await db.link_document_to_lease(owner_id, document_id, lease["lease_id"], lease["tenant_ids"])
    return {
        "lease_id": lease["lease_id"],
        "ended": ended,
        "tenants_added": added,
        "tenants_added_as": "past" if ended else "active",
        "tenants_already_on_record": [n for n in plan["tenants"] if n not in added],
        # The owner signs the lease too; leaving them off is correct and
        # final - nothing further to do about these names.
        "owner_names_not_tenants": plan["not_tenants"],
        "done": "Property, tenants and lease are all set up from this document; nothing else to add for it.",
        "tenant_ids": lease["tenant_ids"],
    }


async def read_signed_copy(owner_id: str, lease_id: str, document: dict, content: bytes) -> dict | None:
    """Reads a signed copy that was filed straight against its lease (the
    lease's upload button) and applies its terms. Best effort: without an
    OpenAI key, or if the read fails, the lease is still signed and on
    file - there's just nothing to compare, and None says so.
    """
    if not settings.openai_api_key:
        return None
    try:
        result, _ = await documents.analyze_document(owner_id, f"{document['document_id']}.{document['ext']}", content)
    except Exception:  # noqa: BLE001 - a failed read must never undo the upload
        log.exception("Couldn't read signed lease %s", document["document_id"])
        return None
    await db.set_document_analysis(owner_id, document["document_id"], result.model_dump())
    if result.lease_terms is None:
        return None
    return await record_from_document(owner_id, lease_id, document["document_id"], result.lease_terms.model_dump())


async def resolve(owner_id: str, lease_id: str, choices: dict[str, str]) -> dict:
    """Settles open conflicts: "document" takes the signed copy's value,
    "record" keeps the lease's. Conflicts not named stay open. Raises
    LookupError for an unknown lease and ValueError for a field that has
    no open conflict or can't take the document's value.
    """
    lease = await db.get_lease(owner_id, lease_id)
    if lease is None:
        raise LookupError(f"No lease {lease_id}")
    open_conflicts = {c["field"]: c for c in lease.get("term_conflicts") or []}
    signed = lease.get("signed_terms") or {}
    updates: dict = {}
    for field, choice in choices.items():
        conflict = open_conflicts.get(field)
        if conflict is None:
            raise ValueError(f"No open difference for {field!r} on this lease.")
        if choice == "document":
            if not conflict.get("can_apply", True):
                raise ValueError(
                    f"{conflict['label']} can't be taken from the document here - update the tenant records instead."
                )
            updates[field] = signed.get(field)
        elif choice != "record":
            raise ValueError(f"Choose 'document' or 'record' for {field!r}, not {choice!r}.")
    if updates:
        await db.update_lease_terms(owner_id, lease_id, updates, "the signed lease")
    remaining = [c for f, c in open_conflicts.items() if f not in choices]
    await db.set_lease_term_review(owner_id, lease_id, {"term_conflicts": remaining})
    return await db.get_lease(owner_id, lease_id)
