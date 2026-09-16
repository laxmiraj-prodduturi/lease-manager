"""One-time backfill: parses every property's existing free-text `address`
into structured street/city/state/postal_code fields, using
app.services.places (Places API New) - see that module's docstring for
why it targets that API surface specifically.

Never overwrites the existing `address` field - only adds the four new
component fields - so nothing already printed on a generated lease changes.

Run manually, not imported by the app at runtime:

    cd backend && source .venv/bin/activate
    python -m scripts.backfill_property_addresses
    python -m scripts.backfill_property_addresses --dry-run
"""
import argparse
import asyncio
import sys

from app.config import settings
from app.services import db, places


async def backfill(dry_run: bool) -> None:
    if not settings.google_places_api_key:
        print("GOOGLE_PLACES_API_KEY is not set in .env - nothing to do.")
        return

    mongo_db = db._db()
    properties = await mongo_db.properties.find(
        {"$or": [{"street": {"$exists": False}}, {"street": ""}]}
    ).to_list(length=None)

    if not properties:
        print("Every property already has structured address fields. Nothing to do.")
        return

    print(f"Found {len(properties)} propert{'y' if len(properties) == 1 else 'ies'} to backfill.")
    updated, failed = 0, 0
    for p in properties:
        address = p.get("address", "")
        print(f"  {p['property_id']}: {address!r}")
        result = await places.lookup_address(address)
        if not result:
            print("    -> no match found, skipping")
            failed += 1
            continue
        parsed = {k: v for k, v in result.items() if k != "formatted_address"}
        print(f"    -> {parsed}")
        if not dry_run:
            await mongo_db.properties.update_one({"_id": p["_id"]}, {"$set": parsed})
        updated += 1

    print(f"\n{'Would update' if dry_run else 'Updated'}: {updated}. Failed to match: {failed}.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    asyncio.run(backfill(args.dry_run))


if __name__ == "__main__":
    sys.exit(main())
