"""One-time migration: lease.tenant_id (single) -> lease.tenant_ids (list).

A lease used to be created per tenant, so two co-tenants sharing a home got
two separate lease documents for the same premises. A lease now names every
co-tenant on one agreement, which is how co-tenancy actually works (joint
and several liability for the whole rent).

This converts existing rows in place: {"tenant_id": "ten-x"} becomes
{"tenant_ids": ["ten-x"]}. It does NOT try to merge the old per-tenant
leases back into one - that needs a human decision about which rows were
meant to be the same agreement, and merging would silently change what a
lease says. Run with --report first to see whether you have any such
candidates.

    cd backend && source .venv/bin/activate
    python -m scripts.migrate_lease_tenant_ids --report
    python -m scripts.migrate_lease_tenant_ids

Idempotent: rows already carrying tenant_ids are left alone.
"""
import argparse
import asyncio
from collections import defaultdict

from app.services import db


async def report() -> None:
    d = db._db()
    total = await d.leases.count_documents({})
    old = await d.leases.count_documents({"tenant_id": {"$exists": True}})
    new = await d.leases.count_documents({"tenant_ids": {"$exists": True}})
    print(f"leases: {total} total | {old} with tenant_id | {new} with tenant_ids")

    # Leases that look like they were one agreement split per tenant:
    # same owner, property and term, different tenants.
    groups = defaultdict(list)
    async for lease in d.leases.find({}):
        key = (str(lease["owner_id"]), lease["property_id"], lease.get("lease_start"), lease.get("lease_end"))
        groups[key].append(lease)

    split = {k: v for k, v in groups.items() if len(v) > 1}
    if not split:
        print("no leases look like a split co-tenancy - nothing needs merging by hand")
        return
    print("\nsame property and term, separate leases - check whether these were meant")
    print("to be one agreement (merge by hand if so, this script won't guess):")
    for (_, property_id, start, end), rows in split.items():
        ids = ", ".join(r["lease_id"] for r in rows)
        print(f"  {property_id} {start}..{end}: {ids}")


async def migrate() -> None:
    d = db._db()
    cursor = d.leases.find({"tenant_id": {"$exists": True}})
    converted = 0
    async for lease in cursor:
        tenant_ids = lease.get("tenant_ids") or [lease["tenant_id"]]
        await d.leases.update_one(
            {"_id": lease["_id"]},
            {"$set": {"tenant_ids": tenant_ids}, "$unset": {"tenant_id": ""}},
        )
        converted += 1
    print(f"converted {converted} lease(s) to tenant_ids")

    remaining = await d.leases.count_documents({"tenant_id": {"$exists": True}})
    missing = await d.leases.count_documents({"tenant_ids": {"$exists": False}})
    print(f"left with tenant_id: {remaining} | left without tenant_ids: {missing}")
    if remaining or missing:
        raise SystemExit("migration incomplete - inspect the rows above before using the app")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", action="store_true", help="show what would change, write nothing")
    args = parser.parse_args()
    asyncio.run(report() if args.report else migrate())
