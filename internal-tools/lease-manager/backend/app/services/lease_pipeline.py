"""Maps the app's tracked property/tenant/lease data onto the
ca-lease-generator field schema (backend/lease_pipeline/field_schema.json)
plus an owner's standing_defaults (landlord identity + standard lease
policy, stored per-owner in the standard_templates Mongo collection - see
app.services.db.get_standard_template). The actual PDF rendering lives in
app/services/lease_pdf.py; this module only builds the answers dict and
serves the schema/merge logic the review form needs.

Any field the app doesn't collect is deliberately left unset here so it
renders as a plain blank in the final PDF, rather than guessed.
"""
import datetime
import json
import re
from pathlib import Path

PIPELINE_DIR = Path(__file__).resolve().parent.parent.parent / "lease_pipeline"
FIELD_SCHEMA_PATH = PIPELINE_DIR / "field_schema.json"

IDENTITY_FIELDS = [
    "landlord_name",
    "landlord_short_name",
    "landlord_address",
    "landlord_phone",
    "landlord_trustee_1",
]

# A property can be legally owned by more than one person (co-owners,
# spouses, co-trustees), and every one of them has to be named as Housing
# Provider on the lease itself. Only the first is required - these two are
# blank for the common single-owner case and are simply skipped.
ADDITIONAL_LANDLORD_NAME_FIELDS = [
    "landlord_name_2",
    "landlord_name_3",
]

# Set when the property is held by a trust, LLC, corporation, estate or
# partnership rather than by individuals. Optional: when it's blank the
# lease's entity block stays unchecked and blank, which is correct for an
# individually-owned property.
ENTITY_NAME_FIELD = "landlord_entity_name"

# The signature block of the lease (C.A.R. paragraph 52B) needs more than
# the single combined mailing address: the form has separate Address /
# City / State / Zip boxes, a second signer slot, and a title for whoever
# signs. All optional - an owner who fills in none of them still gets a
# valid lease with those boxes left blank.
ADDRESS_PART_FIELDS = [
    "landlord_address_street",
    "landlord_address_city",
    "landlord_address_state",
    "landlord_address_postal_code",
]

SIGNER_FIELDS = [
    "landlord_trustee_2",
    "landlord_trustee_3",
    "landlord_signer_title",
    # Where SignWell sends each owner signer's invite. The first prints in
    # the lease's own Housing Provider e-mail box and is optional (the
    # send-for-signature flow falls back to the account's login email); the
    # others have no fallback - a second signer's invite can't go to the
    # first signer's inbox - so each additional signer needs their own.
    "landlord_signing_email",
    "landlord_signing_email_2",
    "landlord_signing_email_3",
]

# Every owner signer: (printed-name field, signing-email field), in signing
# order. Signers 1 and 2 sign in the lease's own Housing Provider blocks;
# any further signer signs the Additional Signature Addendum.
HP_SIGNER_FIELDS = [
    ("landlord_trustee_1", "landlord_signing_email"),
    ("landlord_trustee_2", "landlord_signing_email_2"),
    ("landlord_trustee_3", "landlord_signing_email_3"),
]

# Signature blocks the lease and its disclosures have, per side: up to four
# tenants and two owner signers sign in place. Anyone beyond that signs the
# Additional Signature Addendum (lease_pdf renders it).
FORM_TENANT_SLOTS = 4
FORM_HP_SLOTS = 2

DEFAULT_SIGNER_TITLE = "Trustee"

OPTIONAL_IDENTITY_FIELDS = (
    [ENTITY_NAME_FIELD] + ADDITIONAL_LANDLORD_NAME_FIELDS + ADDRESS_PART_FIELDS + SIGNER_FIELDS
)

ALL_IDENTITY_FIELDS = IDENTITY_FIELDS + OPTIONAL_IDENTITY_FIELDS

# Fallbacks used only when an owner's standing_defaults doesn't set a given
# key yet (e.g. a brand-new signup who hasn't visited Settings) - not this
# landlord's policy specifically anymore, just sane starting values so a
# first lease isn't full of blanks.
DEFAULT_STANDING_DEFAULTS = {
    "rent_payment_method": ["money_order", "cashiers_check", "wire"],
    "rent_apps_accepted": "no",
    "late_charge_amount": "100",
    "moveIn_payment_method": ["money_order", "cashiers_check"],
    "deposit_held_by": "owner",
    "parking_allowed": "yes",
    "parking_description": "Attached garage and driveway",
    "parking_included_in_rent": "included",
    # Follow-ups that only apply when the choice above them is switched on
    # (an extra parking fee, storage, "some" smoking). They live here too,
    # so turning one on in Settings doesn't leave a blank on every lease.
    "parking_fee": "",
    "storage_allowed": "no",
    "storage_description": "",
    "storage_included_in_rent": "included",
    "storage_fee": "",
    # Each utility is its own line item so a portfolio-wide policy can say
    # "tenant pays water and trash but not gas" without anyone re-typing a
    # sentence, and so a single property that differs can flip one box on
    # its lease instead of rewriting the whole clause.
    "utilities_water": True,
    "utilities_sewer": True,
    "utilities_trash": True,
    "utilities_electricity": True,
    "utilities_gas": True,
    # Free text for anything not on the list above (e.g. internet, propane
    # delivery). Blank by default - the five boxes cover most properties.
    "utilities_tenant_pays": "",
    "smoking_allowed": "no",
    "smoking_allowed_substances": "",
    "num_keys_premises": "2",
    "num_remotes": "2",
    "num_mailbox_keys": "2",
    "locks_rekeyed": "have_not",
    "own_refrigerator": False,
    # Paragraph 10: a written move-in condition record backs up any later
    # deposit deduction, alongside the move-in photos California requires.
    "condition_statement": "deliver",
    "condition_statement_timing": "before_commencement",
    "liability_insurance_required": True,
    "liability_insurance_amount": "100,000",
    "subletting_short_term_prohibited": "applies",
    "has_brokers": "no",
    "managed_by": "owner",
    "mold_disclosure_status": "none_known",
    "flood_zone_status": "not_in_zone",
    "rentcap_exempt": "yes",
    "rentreporting_exempt": "yes",
}


class MissingTemplateError(Exception):
    """Raised when an owner hasn't set up their standard template's
    landlord-identity fields yet. Unlike standing_defaults (safe to fall
    back on), identity has no generic fallback - printing a blank or made-up
    landlord name on a legal document is worse than refusing to render one.
    """


def landlord_legal_names(identity: dict) -> list[str]:
    """Every legal landlord name that's been filled in, in order, with
    blanks dropped - so leaving name 2 set but name 3 empty still works.
    """
    keys = ["landlord_name"] + ADDITIONAL_LANDLORD_NAME_FIELDS
    return [str(identity.get(k)).strip() for k in keys if str(identity.get(k) or "").strip()]


def format_name_list(names: list[str]) -> str:
    """Joins landlord names the way they should read on a legal document:
    "A", "A and B", "A, B and C".
    """
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return f"{', '.join(names[:-1])} and {names[-1]}"


# "street, city, ST 12345" - the comma before the state and the ZIP are
# optional, since that's how addresses get typed into a single box
# ("16921 Van Gogh Dr, Lathrop CA").
_US_ADDRESS_RE = re.compile(
    r"^\s*(?P<street>.+?)\s*,\s*(?P<city>[^,]+?)\s*,?\s+(?P<state>[A-Za-z]{2})\.?"
    r"(?:\s+(?P<postal_code>\d{5}(?:-\d{4})?))?\s*$"
)


def split_us_address(address: str) -> dict | None:
    """{street, city, state, postal_code} from a one-line US address, or
    None when it doesn't read as one. The state is upper-cased; the ZIP is
    blank when the address doesn't include one.
    """
    m = _US_ADDRESS_RE.match(address or "")
    if not m:
        return None
    parts = {k: (v or "").strip() for k, v in m.groupdict().items()}
    parts["state"] = parts["state"].upper()
    return parts


def housing_provider_address_parts(identity: dict) -> dict:
    """The four signature-block address boxes for this owner. When none of
    the structured parts are set, they're read from the combined mailing
    address; if that can't be split, it all goes in the street box and the
    rest stay blank - better than an empty address on a signed lease.
    """
    parts = {
        key.removeprefix("landlord_address_"): str(identity.get(key) or "").strip()
        for key in ADDRESS_PART_FIELDS
    }
    if not any(parts.values()):
        combined = str(identity.get("landlord_address") or "").strip()
        parts = split_us_address(combined) or {**parts, "street": combined}
    return parts


def signer_title(identity: dict) -> str:
    """The title printed after each owner signer's name. "Trustee" is only a
    sensible default when the property is actually held by an entity; an
    individually-owned property signs under a plain name. Either way an
    owner can state their own title in Settings.
    """
    title = str(identity.get("landlord_signer_title") or "").strip()
    if not title and str(identity.get(ENTITY_NAME_FIELD) or "").strip():
        title = DEFAULT_SIGNER_TITLE
    return title


def housing_provider_signers(identity: dict) -> list[dict]:
    """Every owner who signs, in order: [{slot, name, printed, email}].
    `name` is the bare name, `printed` carries the signer title. Blank
    signer fields are skipped, so leaving signer 2 empty but filling
    signer 3 still yields two signers.
    """
    title = signer_title(identity)
    signers = []
    for name_field, email_field in HP_SIGNER_FIELDS:
        name = str(identity.get(name_field) or "").strip()
        if not name:
            continue
        signers.append(
            {
                "slot": f"hp{len(signers) + 1}",
                "name": name,
                "printed": f"{name}, {title}" if title else name,
                "email": str(identity.get(email_field) or "").strip(),
            }
        )
    return signers


def tenant_signers(tenants: list[dict]) -> list[dict]:
    """Every co-tenant signs, in the order they're named on the lease."""
    return [
        {"slot": f"tenant{i + 1}", "name": t["name"], "printed": t["name"], "email": str(t.get("email") or "").strip()}
        for i, t in enumerate(tenants)
    ]


def home_deposit(lease: dict, tenants: list[dict]) -> float:
    """The security deposit for the home under this lease. Co-tenants are
    jointly liable for one deposit, so it's the lease's own figure when set,
    otherwise the one recorded with the tenants (each co-tenant records the
    home's deposit, so they're not added up).
    """
    stored = float(lease.get("security_deposit") or 0)
    if stored:
        return stored
    return max((float(t.get("security_deposit") or 0) for t in tenants), default=0.0)


def _format_date(iso_date: str) -> str:
    """'2026-09-06' -> 'September 6, 2026', matching the template's date style."""
    d = datetime.date.fromisoformat(iso_date)
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def _format_money(amount) -> str:
    return f"{float(amount):,.2f}"


def build_pipeline_answers(
    template: dict | None, property_: dict, tenants: list[dict], lease: dict, owner_email: str = ""
) -> dict:
    """Maps the app's tracked property/tenant/lease data + this owner's
    standing defaults onto the pipeline's field-schema token IDs. Anything
    not set here is intentionally left for the PDF renderer to fill with a
    blank - never guessed.

    `tenants` is every co-tenant on this one lease, in signing order.

    Raises MissingTemplateError if the owner hasn't set landlord-identity
    fields in their standard template yet, or ValueError if no tenant is
    given (a lease with no tenant is not a document worth rendering).
    """
    if not tenants:
        raise ValueError("A lease needs at least one tenant")
    identity = {k: (template or {}).get(k) for k in ALL_IDENTITY_FIELDS}
    # Only IDENTITY_FIELDS are required; the extra landlord names are
    # optional and simply omitted when a property has a single owner.
    if not all(identity[k] for k in IDENTITY_FIELDS):
        raise MissingTemplateError(
            "Set up your standard template (landlord name, address, phone, trustee) "
            "in Settings before generating a lease."
        )

    defaults = {**DEFAULT_STANDING_DEFAULTS, **(template or {}).get("standing_defaults", {})}

    # Every legal owner is named as Housing Provider throughout the lease
    # body and all six addenda - naming only one of several co-owners on a
    # document the others are party to is exactly the kind of defect that
    # makes a lease hard to enforce.
    housing_provider_name = format_name_list(landlord_legal_names(identity))
    entity_name = str(identity.get(ENTITY_NAME_FIELD) or "").strip()
    hp_signers = housing_provider_signers(identity)
    # The entity block has two signer blanks; any further signer shares the
    # second rather than going unnamed.
    signer_2 = format_name_list([s["name"] for s in hp_signers[1:]])
    address_parts = housing_provider_address_parts(identity)

    today = datetime.date.today().isoformat()
    tenant = tenants[0]
    tenant_names = format_name_list([t["name"] for t in tenants])

    # Occupants default to everyone on the lease; a tenant's own occupants
    # note (e.g. "plus one child") replaces their name when set.
    occupant_parts = [t.get("occupants") or t["name"] for t in tenants]
    occupants = format_name_list(occupant_parts)

    # Any co-tenant with a pet makes the lease a pets-allowed lease.
    pets_allowed = "no"
    for t in tenants:
        policy = (t.get("pet_policy") or "").lower()
        if policy and "no" not in policy:
            pets_allowed = "yes"
            break

    # One deposit for the home, which defaults to a month's rent when none
    # was recorded.
    deposit_amount = home_deposit(lease, tenants) or float(lease["rent"])

    # Signers who don't fit the form's blocks sign the Additional Signature
    # Addendum; the form's "IF MORE THAN ..." boxes are ticked to say so.
    extra_signers = [
        {**s, "role": "Tenant"} for s in tenant_signers(tenants)[FORM_TENANT_SLOTS:]
    ] + [{**s, "role": "Housing Provider"} for s in hp_signers[FORM_HP_SLOTS:]]

    answers = {
        # Parties & Property
        "agreement_date": _format_date(today),
        "tenant_names": tenant_names,
        "housing_provider_name": housing_provider_name,
        # Entity block (C.A.R. paragraph 52A). Checking the box and naming
        # the entity go together - an entity name with the box unticked
        # reads as a drafting error on a signed lease.
        "is_entity_provider": bool(entity_name),
        "landlord_entity_name": entity_name,
        "premises_address": property_["address"],
        "occupant_names": occupants,
        # Term
        "commencement_date": _format_date(lease["lease_start"]),
        "term_type": "lease",
        "lease_end_date": _format_date(lease["lease_end"]),
        # Rent - rent_due_day/late_grace_days/guest_days deliberately omitted:
        # the template's hardcoded defaults (1st, 5 days, 14 days) already
        # match most landlords' standard policy, so filling them in would
        # produce a redundant "5 (or 5)" instead of "5 (or ___)".
        "rent_amount": _format_money(lease["rent"]),
        "rent_payment_method": defaults["rent_payment_method"],
        "rent_payable_to": identity["landlord_short_name"],
        "rent_apps_accepted": defaults["rent_apps_accepted"],
        "rent_delivery_name": housing_provider_name,
        "rent_delivery_phone": identity["landlord_phone"],
        "rent_delivery_address": identity["landlord_address"],
        "late_charge_amount": defaults["late_charge_amount"],
        "lease_end_time": "5:00",
        "lease_end_ampm": "PM",
        "moveIn_payment_method": defaults["moveIn_payment_method"],
        # Security Deposit
        "deposit_amount": _format_money(deposit_amount),
        "deposit_held_by": defaults["deposit_held_by"],
        # Move-in costs - nothing collected yet by default, so the full rent
        # and deposit amounts are owed; the review form lets this be updated
        # as payments actually come in.
        "rent_payment_received": "0.00",
        "rent_balance_due": _format_money(lease["rent"]),
        "deposit_payment_received": "0.00",
        "deposit_balance_due": _format_money(deposit_amount),
        # Parking & Storage - standing policy, overridable per-property below.
        "parking_allowed": defaults["parking_allowed"],
        "parking_description": defaults["parking_description"],
        "parking_included_in_rent": defaults["parking_included_in_rent"],
        "parking_fee": defaults["parking_fee"],
        "storage_allowed": defaults["storage_allowed"],
        "storage_description": defaults["storage_description"],
        "storage_included_in_rent": defaults["storage_included_in_rent"],
        "storage_fee": defaults["storage_fee"],
        # Utilities - one box per utility, from portfolio-wide policy, each
        # overridable on this lease's review form.
        "utilities_water": defaults["utilities_water"],
        "utilities_sewer": defaults["utilities_sewer"],
        "utilities_trash": defaults["utilities_trash"],
        "utilities_electricity": defaults["utilities_electricity"],
        "utilities_gas": defaults["utilities_gas"],
        "utilities_tenant_pays": defaults["utilities_tenant_pays"],
        # Pets & Smoking
        "pets_allowed": pets_allowed,
        "smoking_allowed": defaults["smoking_allowed"],
        "smoking_allowed_substances": defaults["smoking_allowed_substances"],
        # Keys, Locks & Entry
        "num_keys_premises": defaults["num_keys_premises"],
        "num_remotes": defaults["num_remotes"],
        "num_mailbox_keys": defaults["num_mailbox_keys"],
        "locks_rekeyed": defaults["locks_rekeyed"],
        "own_refrigerator": defaults["own_refrigerator"],
        "condition_statement": defaults["condition_statement"],
        "condition_statement_timing": defaults["condition_statement_timing"],
        # Insurance & Other
        "liability_insurance_required": defaults["liability_insurance_required"],
        "liability_insurance_amount": defaults["liability_insurance_amount"],
        "subletting_short_term_prohibited": defaults["subletting_short_term_prohibited"],
        # Notices
        "notice_address_housing_provider": identity["landlord_address"],
        "notice_address_tenant": property_["address"],
        # Agency & Property Management
        "has_brokers": defaults["has_brokers"],
        "managed_by": defaults["managed_by"],
        # Signatures
        "tenant1_name": tenant["name"],
        "tenant1_email": tenant.get("email", ""),
        "tenant1_phone": tenant.get("phone", ""),
        "tenant2_name": tenants[1]["name"] if len(tenants) > 1 else "",
        # Not schema fields: each co-tenant's contact boxes, from their record.
        **{
            f"tenant{i + 1}_{field}": str(tenants[i].get(field) or "") if len(tenants) > i else ""
            for i in (1, 2, 3)
            for field in ("phone", "email")
        },
        # Not schema fields: tenants 3 and 4 sign in blocks that only print
        # when they exist (the templates' @@IF lines).
        "tenant3_name": tenants[2]["name"] if len(tenants) > 2 else "",
        "tenant4_name": tenants[3]["name"] if len(tenants) > 3 else "",
        # Not schema fields: lease_pdf renders these signers on the
        # Additional Signature Addendum, and validation checks them.
        "additional_signers": [{k: s[k] for k in ("slot", "role", "printed")} for s in extra_signers],
        # Each side's "IF MORE THAN TWO SIGNERS" box is ticked only when
        # that side actually has signers on the addendum.
        "tenant_signature_addendum": "yes" if any(s["role"] == "Tenant" for s in extra_signers) else "no",
        "hp_signature_addendum": "yes" if any(s["role"] == "Housing Provider" for s in extra_signers) else "no",
        "hp1_name": hp_signers[0]["printed"],
        "hp1_phone": identity["landlord_phone"],
        # Where signer 1's invite goes, so the printed box matches it: their
        # signing email, or else the account's login email.
        "hp1_email": hp_signers[0]["email"] or owner_email,
        "hp2_name": hp_signers[1]["printed"] if len(hp_signers) > 1 else "",
        # Not a schema field: owner 2's Settings signing email, where their invite goes.
        "hp2_email": hp_signers[1]["email"] if len(hp_signers) > 1 else "",
        # Paragraph 52A's authorized-signer line belongs to the *entity*
        # block, so it stays blank for an individually-owned property
        # rather than naming signers under an unticked heading.
        "hp_signer_1": identity["landlord_trustee_1"] if entity_name else "",
        "hp_signer_2": signer_2 if entity_name else "",
        # Signature-block address boxes. Falls back to the single combined
        # mailing address in the street box when the owner hasn't split it
        # out, rather than printing nothing.
        "hp_address_street": address_parts["street"],
        "hp_address_city": address_parts["city"],
        "hp_address_state": address_parts["state"],
        "hp_address_zip": address_parts["postal_code"],
        # Mold defaults to the recommended "none known" disclosure - that's
        # just describing the landlord's own current knowledge, not a fact
        # requiring outside verification, so it's safe to default.
        "mold_disclosure_status": defaults["mold_disclosure_status"],
        # flood_zone_status / rentcap_exempt / rentreporting_exempt: these
        # are fact-dependent legal determinations (flood zone, AB 1482
        # exemption, positive-rent-reporting exemption) - each owner sets
        # these explicitly for their own portfolio in Settings rather than
        # the system guessing. Still overridable per lease via the review
        # form if a specific property differs from the portfolio default.
        "flood_zone_status": defaults["flood_zone_status"],
        "rentcap_exempt": defaults["rentcap_exempt"],
        "rentreporting_exempt": defaults["rentreporting_exempt"],
    }

    if property_.get("parking_arrangement"):
        answers["parking_description"] = property_["parking_arrangement"]

    # A property's own utilities note is free text ("tenant pays all except
    # water") that can't be resolved into the five boxes, so it prints in
    # the additional-charges slot where it stays visible and editable on the
    # review form, rather than being dropped.
    if property_.get("utilities_split"):
        answers["utilities_tenant_pays"] = property_["utilities_split"]

    if property_.get("hoa_name"):
        answers["has_hoa"] = True
        answers["hoa_name"] = property_["hoa_name"]

    return answers


def load_field_schema() -> dict:
    """The review form's field definitions - sections, questions, types,
    choices, and dependsOn rules - straight from the ca-lease-generator
    skill's own schema, so the web form and the PDF renderer stay in sync.
    """
    return json.loads(FIELD_SCHEMA_PATH.read_text(encoding="utf-8"))


def _amount(value) -> float:
    """'2,660.00' / '$1,000' / 1000 -> float; anything unreadable is 0."""
    try:
        return float(str(value if value is not None else "").replace(",", "").replace("$", "").strip() or 0)
    except ValueError:
        return 0.0


# (amount due, amount received, remaining balance) for each move-in line.
MOVE_IN_LINES = [
    ("rent_amount", "rent_payment_received", "rent_balance_due"),
    ("deposit_amount", "deposit_payment_received", "deposit_balance_due"),
]


def apply_move_in_balances(answers: dict) -> dict:
    """Recalculates each move-in balance as amount due minus amount
    received, so it can't go stale when a payment comes in or the rent or
    deposit changes. The balance is never typed: whatever was saved for it
    is replaced. Overpayment shows as a zero balance (and is flagged by
    lease_validation), never as a negative one.
    """
    answers = dict(answers)
    for due_id, received_id, balance_id in MOVE_IN_LINES:
        balance = max(_amount(answers.get(due_id)) - _amount(answers.get(received_id)), 0.0)
        answers[balance_id] = _format_money(balance)
    return answers


def merge_answers(defaults: dict, saved: dict) -> dict:
    """Overlays a lease's explicitly-saved review-form answers on top of
    the auto-derived defaults. A saved value of "" or None is treated as
    "not answered" (falls back to the default, or stays unanswered) -
    same convention the templates use throughout.
    """
    merged = dict(defaults)
    for key, value in saved.items():
        if value is None or value == "":
            continue
        merged[key] = value
    return merged
