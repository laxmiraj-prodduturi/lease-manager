"""One-time migration: reads the current Properties/Tenants/Leases/Insurance
Google Sheets and loads them into MongoDB as the first real owner account.

Also seeds that owner's `standard_templates` document: the landlord
identity comes from the flags below (no identity is baked into this
script - it belongs to whoever runs the migration), and the standing
lease-policy defaults come from lease_pipeline.DEFAULT_STANDING_DEFAULTS.
Everything seeded here is editable afterwards in the app's Settings page.

Run manually, not imported by the app at runtime:

    cd backend && source .venv/bin/activate
    python -m scripts.migrate_sheets_to_mongo \
        --email you@example.com --name "Your Name" \
        --landlord-name "Full legal name as it appears on a signed lease" \
        --landlord-short-name "Name for 'payable to' lines" \
        --landlord-address "123 Main St, Town, CA 90000" \
        --landlord-phone "555-555-5555" \
        --signer-name "Whoever signs the lease"
    python -m scripts.migrate_sheets_to_mongo --dry-run   # preview counts only, no writes

Any identity flag left off is prompted for interactively.

Upserts by (owner_id, slug), so re-running is safe/idempotent.
"""
import argparse
import asyncio
import getpass
import json
import sys

from app.services import auth, db, sheets

# flag name -> (template field, prompt text). Drives both the argparse
# flags and the interactive fallback, so the two can't drift.
IDENTITY_PROMPTS = {
    "landlord_name": ("landlord_name", "Full legal landlord name (as it appears on a signed lease)"),
    "landlord_short_name": ("landlord_short_name", "Short landlord name (for 'payable to' lines)"),
    "landlord_address": ("landlord_address", "Landlord mailing address"),
    "landlord_phone": ("landlord_phone", "Landlord phone number"),
    "signer_name": ("landlord_trustee_1", "Printed name of whoever signs the lease"),
}

# The standing-policy defaults from build_pipeline_answers(),
# lifted out verbatim so the first template reflects this landlord's actual
# current policy rather than placeholders.
STANDING_DEFAULTS = {
    "rent_payment_method": ["money_order", "cashiers_check", "wire"],
    "rent_apps_accepted": "no",
    "late_charge_amount": "100",
    "moveIn_payment_method": ["money_order", "cashiers_check"],
    "deposit_held_by": "owner",
    "parking_allowed": "yes",
    "parking_description": "Attached garage and driveway",
    "parking_included_in_rent": "included",
    "storage_allowed": "no",
    "utilities_tenant_pays": "Water, sewer, trash, electricity, and gas",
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


async def migrate(email: str, password: str, name: str, identity: dict, dry_run: bool) -> None:
    properties = sheets._worksheet_records(sheets.PROPERTIES_TAB)
    tenants = sheets._worksheet_records(sheets.TENANTS_TAB)
    leases = sheets._worksheet_records(sheets.LEASES_TAB)
    try:
        insurance = sheets._worksheet_records(sheets.INSURANCE_TAB)
    except Exception:
        insurance = []  # Insurance tab may not exist on every sheet.

    print(f"Read from Sheets: {len(properties)} properties, {len(tenants)} tenants, "
          f"{len(leases)} leases, {len(insurance)} insurance records.")

    if dry_run:
        print("Dry run - no writes performed.")
        return

    await db.init_indexes()

    existing = await db.get_owner_by_email(email)
    if existing:
        owner_id = existing["owner_id"]
        print(f"Owner {email} already exists (owner_id={owner_id}); reusing it.")
    else:
        owner = await db.create_owner(email, auth.hash_password(password), name)
        owner_id = owner["owner_id"]
        print(f"Created owner {email} (owner_id={owner_id}).")

    await db.upsert_standard_template(
        owner_id,
        {**identity, "standing_defaults": STANDING_DEFAULTS},
    )
    print("Seeded standard_templates with the identity given on the command line.")

    mongo_db = db._db()

    prop_count = 0
    for p in properties:
        await mongo_db.properties.update_one(
            {"owner_id": db._oid(owner_id), "property_id": p["property_id"]},
            {"$set": {**p, "owner_id": db._oid(owner_id)}},
            upsert=True,
        )
        prop_count += 1

    tenant_count = 0
    for t in tenants:
        await mongo_db.tenants.update_one(
            {"owner_id": db._oid(owner_id), "tenant_id": t["tenant_id"]},
            {"$set": {**t, "owner_id": db._oid(owner_id)}},
            upsert=True,
        )
        tenant_count += 1

    lease_count = 0
    for l in leases:
        row = dict(l)
        extra_answers_json = row.pop("extra_answers_json", None)
        row["extra_answers"] = json.loads(extra_answers_json) if extra_answers_json else {}
        await mongo_db.leases.update_one(
            {"owner_id": db._oid(owner_id), "lease_id": row["lease_id"]},
            {"$set": {**row, "owner_id": db._oid(owner_id)}},
            upsert=True,
        )
        lease_count += 1

    insurance_count = 0
    for i in insurance:
        await mongo_db.insurance_records.update_one(
            {"owner_id": db._oid(owner_id), "insurance_id": i["insurance_id"]},
            {"$set": {**i, "owner_id": db._oid(owner_id)}},
            upsert=True,
        )
        insurance_count += 1

    print(
        f"Migrated: {prop_count} properties, {tenant_count} tenants, "
        f"{lease_count} leases, {insurance_count} insurance records."
    )
    print(f"\nowner_id={owner_id}")
    print(f"email={email}")
    print("\nSet DEV_OWNER_ID in backend/.env to the owner_id above for Milestone 1 testing.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--email")
    parser.add_argument("--password")
    parser.add_argument("--name")
    # Landlord identity for the seeded template. Deliberately not defaulted:
    # this script is run by whoever owns the data, and baking one person's
    # legal name, address and phone number into a shared repo is how that
    # ends up on someone else's lease.
    for flag, prompt in IDENTITY_PROMPTS.items():
        parser.add_argument(f"--{flag.replace('_', '-')}")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if not args.dry_run:
        if not args.email:
            args.email = input("Owner email: ").strip()
        if not args.password:
            args.password = getpass.getpass("Owner password: ")
        if not args.name:
            args.name = input("Owner display name: ").strip()

    identity = {}
    if not args.dry_run:
        for flag, (field, prompt) in IDENTITY_PROMPTS.items():
            value = getattr(args, flag) or input(f"{prompt}: ").strip()
            if not value:
                sys.exit(f"{prompt} is required - the lease can't be rendered without it.")
            identity[field] = value

    asyncio.run(migrate(args.email, args.password, args.name, identity, args.dry_run))


if __name__ == "__main__":
    sys.exit(main())
