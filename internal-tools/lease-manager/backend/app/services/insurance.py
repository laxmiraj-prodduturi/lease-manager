"""Reading insurance policies into the record: the owner's landlord policy on
each property, and tenants' renter's policies against their leases.

A policy is read once, when it's filed (app/services/documents.py), and
filed from what was read - never from values retyped along the way. Filing
it either adds a record, renews the record for the same policy number, or
fills in what an identical re-upload adds. Anything questionable - a policy
for another address, an insured who isn't the owner, two policies covering
the same dates, a renter's policy below what the lease requires - is kept
on the record as an issue the owner decides, and nothing is changed for it
until they do.

plan() is a pure function of the records and the policy's terms, so the
rules are tested without a database or a model.
"""
import re
from datetime import date

from app.services import db
from app.services.lease_pipeline import DEFAULT_STANDING_DEFAULTS, landlord_legal_names

POLICY_TYPES = ("landlord", "renters", "umbrella", "flood", "earthquake", "other")
POLICY_TYPE_LABELS = {
    "landlord": "Landlord / dwelling",
    "renters": "Renter's",
    "umbrella": "Umbrella",
    "flood": "Flood",
    "earthquake": "Earthquake",
    "other": "Other",
}
TEXT_FIELDS = ("provider", "policy_number", "insured_address")
DATE_FIELDS = ("effective_date", "expiration_date")
MONEY_FIELDS = (
    "premium",
    "deductible",
    "dwelling_coverage",
    "liability_coverage",
    "personal_property_coverage",
    "loss_of_rent_coverage",
)
NAME_LIST_FIELDS = ("named_insured", "additional_insured")
# Everything a policy's terms are; what a renewal replaces and history keeps.
TERM_FIELDS = ("policy_type", *TEXT_FIELDS, *DATE_FIELDS, *MONEY_FIELDS, *NAME_LIST_FIELDS, "coverage_amount")
FIELD_LABELS = {
    "provider": "Insurer",
    "policy_number": "Policy",
    "insured_address": "Insured location",
    "effective_date": "Effective",
    "expiration_date": "Expires",
    "premium": "Premium",
    "deductible": "Deductible",
    "dwelling_coverage": "Dwelling",
    "liability_coverage": "Liability",
    "personal_property_coverage": "Personal property",
    "loss_of_rent_coverage": "Loss of rent",
    "named_insured": "Named insured",
    "additional_insured": "Additional insured",
}

MAX_AMOUNT = 100_000_000
MAX_TEXT = 120
MAX_NAMES = 8
# Insurer names, policy numbers and addresses: letters, digits and the
# punctuation they carry - nothing that reads as a sentence of instructions.
TEXT_RE = re.compile(r"[\w][\w .,'’&#/()-]*", re.UNICODE)
NAME_RE = re.compile(r"[^\W\d_][\w .,'’&()-]*", re.UNICODE)

DIRECTIONS = {"n", "s", "e", "w", "ne", "nw", "se", "sw", "north", "south", "east", "west"}
SUFFIXES = {
    "st", "street", "ave", "av", "avenue", "rd", "road", "dr", "drive", "ln", "lane", "ct", "court", "blvd",
    "boulevard", "way", "pl", "place", "ter", "terrace", "cir", "circle", "pkwy", "parkway", "hwy", "unit", "apt",
}


# --- cleaning -------------------------------------------------------------------


def _text(value, pattern=TEXT_RE) -> str:
    value = " ".join(str(value or "").split())
    return value if value and len(value) <= MAX_TEXT and pattern.fullmatch(value) else ""


def _iso(value) -> str:
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        return ""


def _amount(value) -> float | None:
    try:
        amount = float(str(value).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None
    return amount if 0 < amount < MAX_AMOUNT else None


def headline(terms: dict) -> float:
    """The one limit shown when there's room for one: the dwelling for an
    owner's policy, liability for a renter's (what the lease asks for).
    """
    order = (
        ("liability_coverage", "personal_property_coverage", "dwelling_coverage")
        if terms.get("policy_type") == "renters"
        else ("dwelling_coverage", "liability_coverage", "personal_property_coverage")
    )
    return next((float(terms[f]) for f in order if terms.get(f)), 0.0)


def clean(terms: dict | None) -> dict:
    """Only what can be a policy's terms. These were read off an uploaded
    file by a model and end up on approval cards, in the record and in the
    assistant's context - so anything that isn't a real date, a plausible
    amount or a short plain value is dropped, not passed along.
    """
    terms = terms or {}
    policy_type = terms.get("policy_type")
    out: dict = {"policy_type": policy_type if policy_type in POLICY_TYPES else "other"}
    for f in TEXT_FIELDS:
        out[f] = _text(terms.get(f))
    for f in DATE_FIELDS:
        out[f] = _iso(terms.get(f)) if terms.get(f) else ""
    for f in MONEY_FIELDS:
        out[f] = _amount(terms.get(f))
    for f in NAME_LIST_FIELDS:
        names = [_text(n, NAME_RE) for n in terms.get(f) or []]
        out[f] = [n for n in dict.fromkeys(names) if n][:MAX_NAMES]
    out["coverage_amount"] = headline(out)
    return out


def terms_from_analysis(analysis: dict | None, supplied: dict | None = None) -> dict:
    """The policy's terms from what was read when it was filed. Analyses
    made before insurance_terms existed carry five flat fields instead.
    `supplied` (the owner's own word, through the assistant) only fills
    what the document didn't state - it never overrides the document.
    """
    analysis = analysis or {}
    read = analysis.get("insurance_terms")
    if not read:
        read = {
            # Every policy was the owner's own before types were read.
            "policy_type": "landlord",
            "provider": analysis.get("provider"),
            "policy_number": analysis.get("policy_number"),
            "effective_date": analysis.get("effective_date"),
            "expiration_date": analysis.get("expiration_date"),
            "dwelling_coverage": analysis.get("coverage_amount"),
        }
    terms = clean(read)
    extra = clean(supplied) if supplied else {}
    for f, value in extra.items():
        if f == "policy_type":
            if terms["policy_type"] == "other" and value != "other":
                terms[f] = value
        elif value and not terms.get(f):
            terms[f] = value
    terms["coverage_amount"] = headline(terms)
    return terms


# --- matching -------------------------------------------------------------------


def _key(value: str) -> str:
    return " ".join(re.sub(r"[^\w ]", " ", str(value).casefold()).split())


def _policy_key(value: str) -> str:
    return re.sub(r"[^0-9a-z]", "", str(value).casefold())


def names_match(a: str, b: str) -> bool:
    """One name for the same person or entity, written two ways: "Jane Q.
    Doe" and "jane doe", or "Reddy Family Trust" inside "Laxmi Reddy,
    Trustee of the Reddy Family Trust".
    """
    ka, kb = _key(a), _key(b)
    if not ka or not kb:
        return False
    if ka == kb:
        return True
    shorter, longer = sorted((ka, kb), key=len)
    if len(shorter) >= 8 and f" {shorter} " in f" {longer} ":
        return True
    ta, tb = ka.split(), kb.split()
    # First and last names agree; middle names and initials may not.
    return len(ta) >= 2 and len(tb) >= 2 and ta[0] == tb[0] and ta[-1] == tb[-1]


def _any_match(names: list[str], candidates: list[str]) -> bool:
    return any(names_match(n, c) for n in names for c in candidates)


def address_matches(insured_address: str, property_: dict) -> bool:
    """Whether a policy's insured location is this property: the same
    street number and street name (directions, suffixes and punctuation
    aside - "6670 E. Madison Avenue" is "6670 East Madison Ave").
    """
    street = property_.get("street") or property_.get("address", "").split(",")[0]
    ours = _key(street).split()
    theirs = set(_key(insured_address).split())
    if not ours or not theirs:
        return True  # nothing to compare: not a mismatch
    number = ours[0] if ours[0][:1].isdigit() else ""
    words = {w for w in ours[1 if number else 0:] if w not in DIRECTIONS and w not in SUFFIXES}
    return (not number or number in theirs) and (not words or bool(words & theirs))


def _overlaps(a: dict, b: dict) -> bool:
    a0, a1, b0, b1 = (_iso(x.get(f)) for x in (a, b) for f in DATE_FIELDS)
    if not (a0 and a1 and b0 and b1):
        return False
    return a0 < b1 and b0 < a1


def renters_requirement(template: dict | None, lease: dict | None) -> tuple[bool, float]:
    """(required, minimum liability) under the lease's paragraph 30C: the
    lease's own answer if it has one, else the owner's standing default. A
    lease signed outside the app has no known clause, so nothing is required.
    """
    if not lease or lease.get("template_used") == "uploaded_signed_lease":
        return False, 0.0
    defaults = {**DEFAULT_STANDING_DEFAULTS, **(template or {}).get("standing_defaults", {})}
    saved = lease.get("extra_answers") or {}
    required = saved.get("liability_insurance_required", defaults.get("liability_insurance_required"))
    amount = _amount(saved.get("liability_insurance_amount", defaults.get("liability_insurance_amount"))) or 0.0
    return required in (True, "yes", "true", "True", 1), amount


def landlord_names(template: dict | None) -> list[str]:
    """Every name the owner's policies may be written to: legal names, the
    holding entity, the short name and the signing trustees.
    """
    template = template or {}
    names = [*landlord_legal_names(template)]
    for f in ("landlord_entity_name", "landlord_short_name", "landlord_trustee_1", "landlord_trustee_2", "landlord_trustee_3"):
        if str(template.get(f) or "").strip():
            names.append(str(template[f]).strip())
    return list(dict.fromkeys(names))


def _issue(kind: str, label: str, detail: str, options: list[tuple[str, str]], other: str = "") -> dict:
    return {
        "kind": kind,
        "label": label,
        "detail": detail,
        "options": [{"id": i, "label": text} for i, text in options],
        "other_insurance_id": other,
    }


def _money(value) -> str:
    return f"${float(value):,.0f}"


def _tenant_for(terms: dict, tenants: list[dict]) -> dict | None:
    for tenant in tenants:
        if _any_match(terms["named_insured"], [tenant["name"]]):
            return tenant
    return None


def lease_for_tenant(tenant_id: str, leases: list[dict]) -> dict | None:
    """The tenant's current lease: signed first, then the newest."""
    rank = {"signed": 3, "out_for_signature": 2, "final": 1, "draft": 0}
    theirs = [l for l in leases if tenant_id in (l.get("tenant_ids") or [])]
    return max(theirs, key=lambda l: (rank.get(l.get("status"), 0), l.get("lease_start", "")), default=None)


def requirement_issues(terms: dict, lease: dict | None, template: dict | None) -> list[dict]:
    """Where a renter's policy falls short of what its lease requires."""
    required, amount = renters_requirement(template, lease)
    if not required:
        return []
    issues = []
    liability = terms.get("liability_coverage")
    if liability and amount and liability < amount:
        issues.append(
            _issue(
                "below_required",
                "Liability below what the lease requires",
                f"The policy's liability is {_money(liability)}; the lease requires at least {_money(amount)}.",
                [("confirm", "Accept it")],
            )
        )
    owners = landlord_names(template)
    if owners and terms.get("additional_insured") is not None and not _any_match(terms["additional_insured"], owners):
        named = ", ".join(terms["additional_insured"]) or "no one"
        issues.append(
            _issue(
                "landlord_not_named",
                "You aren't named on the policy",
                f"The lease asks for you to be named (additional insured or interest); this policy names {named}.",
                [("confirm", "Accept it")],
            )
        )
    return issues


def plan(
    property_: dict,
    records: list[dict],
    tenants: list[dict],
    leases: list[dict],
    template: dict | None,
    terms: dict,
) -> dict:
    """What filing this policy at this property does:
      action  add | renew (newer period of a policy on record) | refresh
              (the same period again) | older (an earlier period than on record)
      insurance_id  the record it changes, for anything but add
      tenant_id, lease_id  whose renter's policy it is, if that's known
      issues  what the owner has to decide or confirm
    """
    active = [r for r in records if r.get("status", "active") != "replaced"]
    issues: list[dict] = []
    result: dict = {"action": "add", "insurance_id": "", "tenant_id": "", "lease_id": "", "issues": issues}

    same = None
    if terms.get("policy_number"):
        same = next((r for r in active if _policy_key(r.get("policy_number", "")) == _policy_key(terms["policy_number"])), None)
    if same is not None:
        result["insurance_id"] = same["insurance_id"]
        result["tenant_id"], result["lease_id"] = same.get("tenant_id", ""), same.get("lease_id", "")
        ours, theirs = same.get("expiration_date") or "", terms.get("expiration_date") or ""
        if theirs and theirs > ours:
            result["action"] = "renew"
        elif theirs and ours and theirs < ours:
            result["action"] = "older"
            issues.append(
                _issue(
                    "older_document",
                    "An earlier period of this policy",
                    f"On record: {same.get('effective_date') or '?'} to {ours}. This document: "
                    f"{terms.get('effective_date') or '?'} to {theirs}.",
                    [("keep_record", "Keep the record"), ("use_document", "Use this document")],
                )
            )
            return result
        else:
            result["action"] = "refresh"

    if terms.get("insured_address") and not address_matches(terms["insured_address"], property_):
        issues.append(
            _issue(
                "address_mismatch",
                "Insured location isn't this property",
                f"The policy insures {terms['insured_address']}; this property is "
                f"{property_.get('address') or property_.get('street')}.",
                [("confirm", "It's for this property")],
            )
        )

    if terms["policy_type"] == "renters":
        tenant = None
        if result["tenant_id"]:
            tenant = next((t for t in tenants if t["tenant_id"] == result["tenant_id"]), None)
        tenant = tenant or _tenant_for(terms, tenants)
        if tenant is None:
            named = ", ".join(terms["named_insured"]) or "no one by name"
            issues.append(
                _issue(
                    "tenant_unmatched",
                    "Whose renter's policy is this?",
                    f"It names {named}, who isn't a tenant here.",
                    [*((f"tenant:{t['tenant_id']}", f"It's {t['name']}'s") for t in tenants), ("confirm", "Keep it unlinked")],
                )
            )
        else:
            lease = lease_for_tenant(tenant["tenant_id"], leases)
            result["tenant_id"], result["lease_id"] = tenant["tenant_id"], (lease or {}).get("lease_id", "")
            issues.extend(requirement_issues(terms, lease, template))
    else:
        owners = landlord_names(template)
        if terms["policy_type"] == "landlord" and owners and terms["named_insured"] and not _any_match(terms["named_insured"], owners):
            issues.append(
                _issue(
                    "insured_mismatch",
                    "Named insured isn't you",
                    f"The policy is written to {', '.join(terms['named_insured'])}; your Settings name "
                    f"{', '.join(owners)}.",
                    [("confirm", "It's mine")],
                )
            )
        if result["action"] == "add":
            for other in active:
                if other.get("policy_type", "landlord") == terms["policy_type"] and _overlaps(other, terms):
                    issues.append(
                        _issue(
                            "overlap",
                            "Two policies cover the same dates",
                            f"{other.get('provider') or 'Policy'} {other.get('policy_number', '')} also covers "
                            f"{other.get('effective_date')} to {other.get('expiration_date')}.".replace("  ", " "),
                            [("replace_other", "This one replaces it"), ("keep_both", "Keep both")],
                            other["insurance_id"],
                        )
                    )
                    break
    return result


# --- the database side ----------------------------------------------------------


async def _context(owner_id: str, property_id: str) -> tuple[dict, list[dict], list[dict], list[dict], dict | None]:
    property_ = await db.get_property(owner_id, property_id)
    if property_ is None:
        raise LookupError(f"No property {property_id}")
    records = await db.list_insurance_records(owner_id, property_id)
    tenants = [t for t in await db.list_tenants(owner_id, property_id) if t.get("status") != "past"]
    leases = [l for l in await db.list_leases(owner_id) if l.get("property_id") == property_id]
    template = await db.get_standard_template(owner_id)
    return property_, records, tenants, leases, template


async def preview(owner_id: str, property_id: str, terms: dict) -> dict:
    """What file_policy would do, for an approval card or the assistant."""
    return plan(*(await _context(owner_id, property_id)), terms)


def _snapshot(record: dict) -> dict:
    keep = (*TERM_FIELDS, "storage_uri", "document_id")
    return {k: record.get(k) for k in keep}


def _merge_issues(current: list[dict], new: list[dict]) -> list[dict]:
    kinds = {i["kind"] for i in new}
    return [*new, *(i for i in current if i["kind"] not in kinds)]


async def file_policy(
    owner_id: str, property_id: str, terms: dict, *, document_id: str = "", storage_uri: str = ""
) -> dict:
    """Records a policy read from a filed document. Returns
    {"insurance_id", "action", "issues"} - see plan() for the actions.
    """
    terms = clean(terms)
    property_, records, tenants, leases, template = await _context(owner_id, property_id)
    planned = plan(property_, records, tenants, leases, template, terms)
    link = {"tenant_id": planned["tenant_id"], "lease_id": planned["lease_id"]}
    action = planned["action"]

    if action == "add":
        record = await db.add_insurance_record(
            owner_id,
            property_id,
            terms["provider"],
            terms["policy_number"],
            terms["coverage_amount"],
            terms["effective_date"],
            terms["expiration_date"],
            storage_uri,
            **{k: terms[k] for k in TERM_FIELDS if k not in ("provider", "policy_number", "coverage_amount", *DATE_FIELDS)},
            **link,
            document_id=document_id,
            history=[],
            issues=planned["issues"],
        )
        insurance_id = record["insurance_id"]
    else:
        insurance_id = planned["insurance_id"]
        record = next(r for r in records if r["insurance_id"] == insurance_id)
        if action == "renew":
            # The document's terms, keeping any the new one doesn't state.
            fields = {k: terms[k] if terms.get(k) else record.get(k) for k in TERM_FIELDS}
            fields.update(
                history=[_snapshot(record), *(record.get("history") or [])],
                storage_uri=storage_uri or record.get("storage_uri", ""),
                document_id=document_id or record.get("document_id", ""),
                issues=_merge_issues([], planned["issues"]),
                **link,
            )
            await db.update_insurance_record(owner_id, insurance_id, fields, "Insurance renewed")
        elif action == "refresh":
            fields = {k: terms[k] for k in TERM_FIELDS if terms.get(k) and not record.get(k)}
            fields.update(issues=_merge_issues(record.get("issues") or [], planned["issues"]), **link)
            await db.update_insurance_record(owner_id, insurance_id, fields, "Insurance details added")
        else:  # older: nothing changes until the owner says which is right
            await db.update_insurance_record(
                owner_id,
                insurance_id,
                {
                    "issues": _merge_issues(record.get("issues") or [], planned["issues"]),
                    "pending_terms": {**terms, "storage_uri": storage_uri, "document_id": document_id},
                },
                "Insurance document needs a decision",
            )
    return {"insurance_id": insurance_id, "action": action, "issues": planned["issues"]}


async def resolve(owner_id: str, insurance_id: str, choices: dict[str, str]) -> dict:
    """Settles a record's issues: {issue kind: option id}. Issues not named
    stay open. Raises LookupError for an unknown record, ValueError for an
    issue that isn't open or an option it doesn't offer.
    """
    record = await db.get_insurance_record(owner_id, insurance_id)
    if record is None:
        raise LookupError(f"No insurance record {insurance_id}")
    open_issues = {i["kind"]: i for i in record.get("issues") or []}
    fields: dict = {}
    for kind, option in choices.items():
        issue = open_issues.get(kind)
        if issue is None:
            raise ValueError(f"No open issue {kind!r} on this policy.")
        if option not in {o["id"] for o in issue["options"]}:
            raise ValueError(f"{option!r} isn't one of the choices for {issue['label'].lower()}.")

        if kind == "older_document" and option == "use_document":
            pending = record.get("pending_terms") or {}
            fields.update({k: pending.get(k) for k in TERM_FIELDS if pending.get(k)})
            fields.update(
                history=[_snapshot(record), *(record.get("history") or [])],
                storage_uri=pending.get("storage_uri") or record.get("storage_uri", ""),
                document_id=pending.get("document_id") or record.get("document_id", ""),
            )
        if kind == "older_document":
            fields["pending_terms"] = None
        if kind == "overlap" and option == "replace_other" and issue.get("other_insurance_id"):
            await db.update_insurance_record(
                owner_id, issue["other_insurance_id"], {"status": "replaced"}, "Insurance replaced by a newer policy"
            )
        if kind == "tenant_unmatched" and option.startswith("tenant:"):
            tenant_id = option.split(":", 1)[1]
            leases = await db.list_leases(owner_id)
            lease = lease_for_tenant(tenant_id, leases)
            fields.update(tenant_id=tenant_id, lease_id=(lease or {}).get("lease_id", ""))
            # Now that it's someone's, check it against their lease.
            template = await db.get_standard_template(owner_id)
            for extra in requirement_issues({**record, **fields}, lease, template):
                open_issues.setdefault(extra["kind"], extra)
        open_issues.pop(kind, None)

    fields["issues"] = list(open_issues.values())
    return await db.update_insurance_record(owner_id, insurance_id, fields, "Insurance updated")
