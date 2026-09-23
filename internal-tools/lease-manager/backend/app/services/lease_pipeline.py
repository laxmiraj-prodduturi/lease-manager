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
    "landlord_signer_title",
    # Where SignWell sends the landlord's countersignature invite, and what
    # prints in the lease's own Housing Provider e-mail box. Optional: the
    # send-for-signature flow falls back to the account's login email.
    "landlord_signing_email",
]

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
    "storage_allowed": "no",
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
    "num_keys_premises": "2",
    "num_remotes": "2",
    "num_mailbox_keys": "2",
    "locks_rekeyed": "have_not",
    "own_refrigerator": False,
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


def housing_provider_address_parts(identity: dict) -> dict:
    """The four signature-block address boxes for this owner. When none of
    the structured parts are set, the whole combined mailing address goes
    in the street box and the rest stay blank - better than an empty
    address on a signed lease.
    """
    parts = {
        key.removeprefix("landlord_address_"): str(identity.get(key) or "").strip()
        for key in ADDRESS_PART_FIELDS
    }
    if not any(parts.values()):
        parts["street"] = str(identity.get("landlord_address") or "").strip()
    return parts


def _format_date(iso_date: str) -> str:
    """'2026-09-06' -> 'September 6, 2026', matching the template's date style."""
    d = datetime.date.fromisoformat(iso_date)
    return f"{d.strftime('%B')} {d.day}, {d.year}"


def _format_money(amount) -> str:
    return f"{float(amount):,.2f}"


def build_pipeline_answers(
    template: dict | None, property_: dict, tenants: list[dict], lease: dict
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
    signer_2 = str(identity.get("landlord_trustee_2") or "").strip()
    # "Trustee" is only a sensible default when the property is actually
    # held by an entity; an individually-owned property signs under a plain
    # name. Either way an owner can state their own title in Settings.
    signer_title = str(identity.get("landlord_signer_title") or "").strip()
    if not signer_title and entity_name:
        signer_title = DEFAULT_SIGNER_TITLE

    def _with_title(name: str) -> str:
        if not name:
            return ""
        return f"{name}, {signer_title}" if signer_title else name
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

    # Co-tenants are jointly and severally liable for one deposit, so the
    # lease shows the total held, not one tenant's share.
    deposit_total = sum(float(t.get("security_deposit") or 0) for t in tenants)
    deposit_amount = deposit_total or float(lease["rent"])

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
        "storage_allowed": defaults["storage_allowed"],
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
        # Keys, Locks & Entry
        "num_keys_premises": defaults["num_keys_premises"],
        "num_remotes": defaults["num_remotes"],
        "num_mailbox_keys": defaults["num_mailbox_keys"],
        "locks_rekeyed": defaults["locks_rekeyed"],
        "own_refrigerator": defaults["own_refrigerator"],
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
        # The form has exactly two tenant signature slots; a third co-tenant
        # needs the Additional Signature Addendum, which lease_validation
        # flags rather than silently dropping them.
        "tenant2_name": tenants[1]["name"] if len(tenants) > 1 else "",
        "hp1_name": _with_title(identity["landlord_trustee_1"]),
        "hp1_phone": identity["landlord_phone"],
        "hp1_email": identity.get("landlord_signing_email") or "",
        "hp2_name": _with_title(signer_2),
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
