"""Deleting test data: dependents go with what they belong to, a shared
lease survives losing one co-tenant, and the audit log keeps the history.
"""
import pytest

from app.services import audit, db


async def tenant(owner, property_id, name):
    return await db.add_tenant(
        owner,
        {"name": name, "property_id": property_id, "rent": 2000, "lease_start": "2026-11-01", "lease_end": "2027-10-31"},
    )


async def lease(owner, property_id, *tenants):
    ids = [t["tenant_id"] for t in tenants]
    return await db.create_lease(owner, property_id, ids, "t", 2000, "2026-11-01", "2027-10-31")


async def test_deleting_a_tenant_drops_their_own_lease_but_keeps_a_shared_one(owner, property_id):
    jane, john = await tenant(owner, property_id, "Jane"), await tenant(owner, property_id, "John")
    own = await lease(owner, property_id, jane)
    shared = await lease(owner, property_id, jane, john)

    result = await db.delete_tenant(owner, jane["tenant_id"])
    assert result["leases_deleted"] == [own["lease_id"]]
    assert result["removed_from_leases"] == [shared["lease_id"]]
    assert await db.get_lease(owner, own["lease_id"]) is None
    assert (await db.get_lease(owner, shared["lease_id"]))["tenant_ids"] == [john["tenant_id"]]
    assert [t["name"] for t in await db.list_tenants(owner)] == ["John"]


async def test_deleting_a_property_takes_everything_on_it(owner, property_id):
    other = await db.add_property(owner, {"street": "9 Elm St", "city": "Fresno", "state": "CA", "postal_code": "93701"})
    keep = await tenant(owner, other["property_id"], "Keep")
    jane = await tenant(owner, property_id, "Jane")
    await lease(owner, property_id, jane)
    await db.add_insurance_record(owner, property_id, "Acme", "P-1", 500000, "2026-01-01", "2027-01-01", "s3://x")

    result = await db.delete_property(owner, property_id)
    assert result["tenants"] == ["Jane"] and len(result["leases"]) == 1 and result["insurance_records"] == 1
    assert await db.get_property(owner, property_id) is None
    assert await db.list_leases(owner) == []
    assert await db.list_insurance_records(owner) == []
    assert [t["tenant_id"] for t in await db.list_tenants(owner)] == [keep["tenant_id"]]


async def test_deletes_are_audited_and_history_survives(owner, property_id):
    jane = await tenant(owner, property_id, "Jane")
    drafted = await lease(owner, property_id, jane)
    await db.delete_lease(owner, drafted["lease_id"])
    await db.delete_property(owner, property_id)

    actions = [e["action"] for e in await audit.list_entries(owner, property_id=property_id)]
    assert actions[:2] == ["property.deleted", "lease.deleted"]
    assert "tenant.added" in actions and "property.added" in actions


async def test_deleting_something_missing_or_someone_elses_is_refused(owner, property_id):
    other = await db.create_owner("deleter@example.com", "x", "Other")
    for delete, ref in ((db.delete_property, property_id), (db.delete_tenant, "ten-nope"), (db.delete_lease, "lease-nope")):
        with pytest.raises(LookupError):
            await delete(other["owner_id"], ref)
    assert await db.get_property(owner, property_id) is not None
