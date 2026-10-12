"""The audit log records every change to business data, whoever made it,
with the old value as well as the new one - and never anything that
didn't change.
"""
from app.services import audit, db


async def tenant(owner, property_id, **overrides):
    fields = {
        "name": "Jane Doe",
        "email": "jane@example.com",
        "phone": "555-123-4567",
        "property_id": property_id,
        "rent": 2400,
        "lease_start": "2026-11-01",
        "lease_end": "2027-10-31",
    }
    return await db.add_tenant(owner, {**fields, **overrides})


async def test_owner_changes_are_recorded_with_before_and_after(owner, property_id):
    jane = await tenant(owner, property_id)
    await db.update_tenant(owner, jane["tenant_id"], {"rent": 2500, "email": "jane@example.com"})

    entries = await audit.list_entries(owner, property_id=property_id)
    assert [e["action"] for e in entries] == ["tenant.updated", "tenant.added", "property.added"]
    updated = entries[0]
    assert updated["actor"] == "owner"
    assert updated["details"] == {"rent": {"from": 2400, "to": 2500}}  # email didn't change
    assert updated["tenant_ids"] == [jane["tenant_id"]]
    assert "Jane Doe updated: rent" == updated["summary"]


async def test_an_update_that_changes_nothing_records_nothing(owner, property_id):
    jane = await tenant(owner, property_id)
    await db.update_tenant(owner, jane["tenant_id"], {"rent": 2400})
    assert len(await audit.list_entries(owner, tenant_id=jane["tenant_id"])) == 1


async def test_a_tenant_moving_shows_on_both_properties(owner, property_id):
    other = await db.add_property(owner, {"street": "2 Oak Ave", "city": "Fresno", "state": "CA", "postal_code": "93702"})
    jane = await tenant(owner, property_id)
    await db.update_tenant(owner, jane["tenant_id"], {"property_id": other["property_id"]})

    for pid in (property_id, other["property_id"]):
        assert (await audit.list_entries(owner, property_id=pid))[0]["action"] == "tenant.updated"


async def test_lease_lifecycle_is_recorded(owner, property_id):
    jane = await tenant(owner, property_id)
    lease = await db.create_lease(owner, property_id, [jane["tenant_id"]], "standard", 2400, "2026-11-01", "2027-10-31")
    lease_id = lease["lease_id"]

    await db.update_lease_answers(owner, lease_id, {"pets_allowed": "no"})
    await db.update_lease_answers(owner, lease_id, {"pets_allowed": "no"})  # unchanged: no entry
    await db.update_lease_status(owner, lease_id, "final")
    await db.update_lease_sent_for_signature(
        owner, lease_id, "doc-1", [{"name": "Jane Doe", "email": "jane@example.com", "status": "sent"}], "2026-10-03"
    )
    with audit.acting_as("signwell", document_id="doc-1"):
        await db.update_lease_signed(owner, lease_id, "s3://signed.pdf")

    entries = await audit.list_entries(owner, lease_id=lease_id)
    assert [e["action"] for e in entries] == [
        "lease.signed",
        "lease.sent_for_signature",
        "lease.status_changed",
        "lease.terms_edited",
        "lease.created",
    ]
    signed, sent, status, terms, _ = entries
    assert signed["actor"] == "signwell" and signed["source"] == {"document_id": "doc-1"}
    assert signed["details"]["status"] == {"from": "out_for_signature", "to": "signed"}
    assert sent["summary"] == "Lease sent for signature to Jane Doe"
    assert status["summary"] == "Lease status: draft → final"
    assert terms["details"] == {"pets_allowed": {"from": None, "to": "no"}}
    assert all(e["property_ids"] == [property_id] and e["tenant_ids"] == [jane["tenant_id"]] for e in entries)


async def test_settings_changes_are_recorded_but_signup_defaults_are_not(owner):
    await db.upsert_standard_template(owner, {})
    await db.upsert_standard_template(owner, {"late_fee": 75})
    await db.upsert_standard_template(owner, {"late_fee": 75})
    entries = await audit.list_entries(owner)
    assert [e["action"] for e in entries] == ["settings.updated"]
    assert entries[0]["details"] == {"late_fee": {"from": None, "to": 75}}


async def test_entries_are_private_to_their_owner_and_page_backwards(owner, property_id):
    jane = await tenant(owner, property_id)
    for rent in (2500, 2600, 2700):
        await db.update_tenant(owner, jane["tenant_id"], {"rent": rent})

    other = await db.create_owner("someone-else@example.com", "x", "Other")
    assert await audit.list_entries(other["owner_id"]) == []

    first = await audit.list_entries(owner, property_id=property_id, limit=2)
    rest = await audit.list_entries(owner, property_id=property_id, before=first[-1]["cursor"])
    assert [e["details"]["rent"]["to"] for e in first] == [2700, 2600]
    assert [e["action"] for e in rest] == ["tenant.updated", "tenant.added", "property.added"]


async def test_paging_does_not_skip_entries_written_in_the_same_instant(owner):
    from datetime import datetime, timezone

    same = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for n in range(3):
        await audit.record(owner, "test.entry", f"entry {n}", ts=same)

    seen, cursor = [], None
    while page := await audit.list_entries(owner, before=cursor, limit=1):
        seen.append(page[0]["summary"])
        cursor = page[0]["cursor"]
    assert sorted(seen) == ["entry 0", "entry 1", "entry 2"]


async def test_backfill_records_existing_records_once(owner, property_id):
    from scripts.backfill_audit_log import backfill

    jane = await tenant(owner, property_id)
    await db._db().audit_log.delete_many({"owner_id": db._oid(owner)})  # as if they predated the log

    await backfill(dry_run=False)
    await backfill(dry_run=False)

    entries = await audit.list_entries(owner, property_id=property_id)
    assert sorted(e["action"] for e in entries) == ["property.added", "tenant.added"]
    assert all(e["actor"] == "import" for e in entries)
    assert entries[0]["tenant_ids"] == [jane["tenant_id"]] or entries[1]["tenant_ids"] == [jane["tenant_id"]]


async def test_entries_filter_by_who_and_what(owner, property_id):
    jane = await tenant(owner, property_id)
    await db.update_tenant(owner, jane["tenant_id"], {"rent": 2500})
    with audit.acting_as("assistant", session_id="s-1"):
        await db.update_tenant(owner, jane["tenant_id"], {"rent": 2600})

    assert [e["action"] for e in await audit.list_entries(owner, category="tenant")] == [
        "tenant.updated",
        "tenant.updated",
        "tenant.added",
    ]
    assert [e["details"]["rent"]["to"] for e in await audit.list_entries(owner, actor="assistant")] == [2600]
    assert [e["action"] for e in await audit.list_entries(owner, category="property")] == ["property.added"]
    assert await audit.list_entries(owner, category="ten") == []  # a whole category, not a prefix
