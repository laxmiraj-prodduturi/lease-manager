"""One-time backfill: gives the audit log a starting point by recording one
entry for every property, tenant, lease and insurance record that existed
before the log did.

Each entry is attributed to "import" and dated from its record's ObjectId
(Mongo stamps the creation time into every _id), so a property's history
reads in roughly the right order. It carries the record as it is now -
what changed before the log existed is not recoverable.

Safe to run more than once: entry ids are derived from the record, so a
second run skips everything already imported.

Run manually, not imported by the app at runtime:

    cd backend && source .venv/bin/activate
    python -m scripts.backfill_audit_log --dry-run
    python -m scripts.backfill_audit_log
"""
import argparse
import asyncio

from pymongo.errors import DuplicateKeyError

from app.services import audit, db


def _describe(kind: str, doc: dict) -> dict:
    """(action, summary, refs) for one existing record."""
    if kind == "property":
        return {
            "action": "property.added",
            "summary": f"Property on file: {doc.get('address', '')}",
            "property_ids": [doc["property_id"]],
        }
    if kind == "tenant":
        return {
            "action": "tenant.added",
            "summary": (
                f"Tenant on file: {doc.get('name', '')} · {db._money(doc.get('rent', 0))}/mo · "
                f"{doc.get('lease_start', '')} to {doc.get('lease_end', '')} ({doc.get('status', '')})"
            ),
            "property_ids": [doc.get("property_id")],
            "tenant_ids": [doc["tenant_id"]],
        }
    if kind == "lease":
        return {
            "action": "lease.created",
            "summary": (
                f"Lease on file ({doc.get('status', '').replace('_', ' ')}) · {db._money(doc.get('rent', 0))}/mo · "
                f"{doc.get('lease_start', '')} to {doc.get('lease_end', '')}"
            ),
            "property_ids": [doc.get("property_id")],
            "tenant_ids": doc.get("tenant_ids", []),
            "lease_id": doc["lease_id"],
        }
    return {
        "action": "insurance.added",
        "summary": f"Insurance on file: {doc.get('provider', '')} policy {doc.get('policy_number', '')}",
        "property_ids": [doc.get("property_id")],
    }


COLLECTIONS = (
    ("property", "properties", "property_id"),
    ("tenant", "tenants", "tenant_id"),
    ("lease", "leases", "lease_id"),
    ("insurance", "insurance_records", "insurance_id"),
)


async def backfill(dry_run: bool) -> None:
    mongo = db._db()
    await audit.init_indexes()
    written = skipped = 0
    with audit.acting_as("import"):
        for kind, collection, id_field in COLLECTIONS:
            docs = await mongo[collection].find({}).to_list(length=None)
            for doc in docs:
                owner_id = str(doc["owner_id"])
                entry_id = f"import-{kind}-{doc[id_field]}"
                if await mongo.audit_log.find_one({"owner_id": doc["owner_id"], "entry_id": entry_id}):
                    skipped += 1
                    continue
                if dry_run:
                    print(f"would record {entry_id}: {_describe(kind, doc)['summary']}")
                    written += 1
                    continue
                details = db._strip(doc)
                try:
                    await audit.record(
                        owner_id,
                        ts=doc["_id"].generation_time,
                        entry_id=entry_id,
                        details=details,
                        **_describe(kind, doc),
                    )
                    written += 1
                except DuplicateKeyError:
                    skipped += 1
    verb = "Would record" if dry_run else "Recorded"
    print(f"{verb} {written} entr{'y' if written == 1 else 'ies'}; {skipped} already in the log.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="print what would be recorded, write nothing")
    asyncio.run(backfill(parser.parse_args().dry_run))


if __name__ == "__main__":
    main()
