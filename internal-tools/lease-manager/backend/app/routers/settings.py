from fastapi import APIRouter, Body, Depends

from app.dependencies import get_current_owner_id
from app.services import db
from app.services.lease_pipeline import (
    ALL_IDENTITY_FIELDS,
    DEFAULT_STANDING_DEFAULTS,
    IDENTITY_FIELDS,
    load_field_schema,
)

router = APIRouter(prefix="/api/settings", tags=["settings"])

# Sections of field_schema.json worth scanning for portfolio-wide standing
# policy - a coarse pre-filter. The actual per-field cut is
# DEFAULT_STANDING_DEFAULTS below, since some of these sections (e.g.
# "rent") mix genuine policy (late_charge_amount, rent_payment_method) with
# per-lease facts (rent_amount) or fields build_pipeline_answers actually
# sources from landlord identity instead (rent_payable_to,
# rent_delivery_*) - showing those in Settings would silently do nothing
# when saved, so only fields build_pipeline_answers truly reads from
# standing_defaults are ever shown here.
TEMPLATE_SCHEMA_SECTIONS = {
    "rent",
    "move_in_costs",
    "security_deposit",
    "parking_storage",
    "utilities",
    "pets_smoking",
    "keys_entry",
    "condition_maintenance",
    "insurance_misc",
    "notices",
    "agency_broker",
    "management",
    "addenda_common",
}

# Ordered as they should appear in the form. Anything in
# ADDITIONAL_LANDLORD_NAME_FIELDS is optional - a single-owner property
# leaves names 2 and 3 blank and they're dropped from the lease entirely.
IDENTITY_LABELS = {
    "landlord_entity_name": "Trust or LLC name, if the property is held by an entity",
    "landlord_name": "Full legal landlord name (as it should appear on a signed lease)",
    "landlord_name_2": "Second full legal landlord name (co-owner / co-trustee, if any)",
    "landlord_name_3": "Third full legal landlord name (co-owner / co-trustee, if any)",
    "landlord_short_name": "Short landlord name (for \"payable to\" lines)",
    "landlord_address": "Landlord mailing address",
    "landlord_phone": "Landlord phone number",
    "landlord_trustee_1": "Signer's printed name (e.g. a trustee or the owner)",
    "landlord_trustee_2": "Second signer's printed name, if two people sign",
    "landlord_signer_title": "Signer's title as it prints next to their name (default: Trustee)",
    "landlord_signing_email": "Landlord email for signature requests (defaults to your login email)",
    "landlord_address_street": "Signature-block street address (defaults to the mailing address above)",
    "landlord_address_city": "Signature-block city",
    "landlord_address_state": "Signature-block state",
    "landlord_address_postal_code": "Signature-block ZIP",
}


@router.get("")
async def get_settings(owner_id: str = Depends(get_current_owner_id)):
    """The curated standing-policy schema, plus this owner's current
    template answers (landlord identity + standing_defaults, flattened
    into one answers dict keyed the same way the lease review form is).
    """
    template = await db.get_standard_template(owner_id) or {}
    updated_at = template.get("updated_at")
    full_schema = load_field_schema()

    sections = []
    for section in full_schema["sections"]:
        if section["id"] not in TEMPLATE_SCHEMA_SECTIONS:
            continue
        fields = [f for f in section["fields"] if f["id"] in DEFAULT_STANDING_DEFAULTS]
        if fields:
            sections.append({**section, "fields": fields})

    identity_fields = [
        {
            "id": field_id,
            "q": label,
            "type": "text",
            # Drives the * marker and the "required" hint in the form; only
            # IDENTITY_FIELDS actually block lease generation when blank.
            "optional": field_id not in IDENTITY_FIELDS,
        }
        for field_id, label in IDENTITY_LABELS.items()
    ]

    standing_defaults = {**DEFAULT_STANDING_DEFAULTS, **template.get("standing_defaults", {})}
    answers = {**{k: template.get(k, "") for k in ALL_IDENTITY_FIELDS}, **standing_defaults}

    return {
        "identity_fields": identity_fields,
        "sections": sections,
        "answers": answers,
        # The code-level fallbacks, so the UI can show which values this
        # owner has actually customised versus which are still the stock
        # defaults - and offer to revert one without the owner having to
        # remember what the default was.
        "defaults": {**{k: "" for k in ALL_IDENTITY_FIELDS}, **DEFAULT_STANDING_DEFAULTS},
        # Set by upsert_standard_template's $currentDate on every save; None
        # for an owner who has never opened Settings.
        "updated_at": updated_at.isoformat() if updated_at is not None else None,
    }


@router.post("")
async def save_settings(payload: dict = Body(...), owner_id: str = Depends(get_current_owner_id)):
    """Saves the identity fields and standing_defaults from the Settings
    form. Only known standing-default keys are stored, so a stray field
    can't silently create an entry build_pipeline_answers never reads.
    """
    answers = payload.get("answers", {})
    identity = {k: v for k, v in answers.items() if k in ALL_IDENTITY_FIELDS}
    standing_defaults = {k: v for k, v in answers.items() if k in DEFAULT_STANDING_DEFAULTS}

    await db.upsert_standard_template(owner_id, {**identity, "standing_defaults": standing_defaults})
    return {"status": "saved"}
