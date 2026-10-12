"""The audit log: a permanent, structured record of every change to an
owner's business data - properties, tenants, leases, insurance, settings.

Unlike the assistant's chats (kept 30 days after their last activity), these
entries never expire. They're what a new conversation starts from once an
old one is gone, and the history shown on each property.

Entries are written by app/services/db.py, the one module that writes
business data, so a change is recorded whoever made it - the owner through
a page, the assistant through an approved action, or SignWell completing a
signature. Who it was comes from acting_as(), which the assistant's approval
path and the signature sync set around their writes; anything else is the
owner.
"""
import re
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone

from bson import ObjectId
from bson.errors import InvalidId
from pymongo import DESCENDING

from app.services import db

ACTORS = ("owner", "assistant", "signwell", "import")

# {"actor": ..., plus for the assistant "session_id", "run_id", "action_id"}
_source: ContextVar[dict | None] = ContextVar("audit_source", default=None)


@contextmanager
def acting_as(actor: str, **source):
    """Attributes every change made inside the block to `actor`. The
    assistant passes the chat (session_id), run and approved action, so an
    entry links back to the conversation it came from while that exists.
    """
    if actor not in ACTORS:
        raise ValueError(f"Unknown actor {actor}")
    token = _source.set({"actor": actor, **source})
    try:
        yield
    finally:
        _source.reset(token)


async def init_indexes() -> None:
    entries = db._db().audit_log
    await entries.create_index([("owner_id", 1), ("entry_id", 1)], unique=True)
    # Multikey: an entry can touch two properties (a tenant moving) or
    # several tenants (co-tenants on one lease).
    await entries.create_index([("owner_id", 1), ("property_ids", 1), ("ts", -1)])
    await entries.create_index([("owner_id", 1), ("tenant_ids", 1), ("ts", -1)])
    await entries.create_index([("owner_id", 1), ("lease_id", 1), ("ts", -1)])
    await entries.create_index([("owner_id", 1), ("ts", -1)])


def changes(before: dict, after: dict, fields) -> dict:
    """{field: {"from": old, "to": new}} for every field that actually
    changed - what an update entry records, so the history shows the old
    value and not only the new one.
    """
    return {
        f: {"from": before.get(f), "to": after.get(f)}
        for f in fields
        if f in after and before.get(f) != after.get(f)
    }


async def record(
    owner_id: str,
    action: str,
    summary: str,
    *,
    property_ids: list[str] | None = None,
    tenant_ids: list[str] | None = None,
    lease_id: str | None = None,
    details: dict | None = None,
    ts: datetime | None = None,
    entry_id: str | None = None,
) -> dict:
    """Appends one entry. `action` is a stable dotted name (tenant.updated)
    to filter on; `summary` is the one line a person reads.
    """
    source = _source.get() or {"actor": "owner"}
    row = {
        "entry_id": entry_id or f"aud-{uuid.uuid4().hex[:12]}",
        "ts": ts or datetime.now(timezone.utc),
        "action": action,
        "summary": summary,
        "actor": source["actor"],
        "source": {k: v for k, v in source.items() if k != "actor"},
        "property_ids": [p for p in dict.fromkeys(property_ids or []) if p],
        "tenant_ids": list(dict.fromkeys(tenant_ids or [])),
        "lease_id": lease_id,
        "details": details or {},
    }
    await db._db().audit_log.insert_one({**row, "owner_id": db._oid(owner_id)})
    return _clean(row)


def _clean(doc: dict) -> dict:
    cursor = f"{doc['ts'].isoformat()}|{doc['_id']}" if "_id" in doc else None
    doc = db._strip(doc)
    doc["ts"] = doc["ts"].replace(tzinfo=doc["ts"].tzinfo or timezone.utc).isoformat()
    if cursor:
        doc["cursor"] = cursor
    return doc


class BadCursor(ValueError):
    pass


def _after_cursor(cursor: str) -> dict:
    """Entries older than the one `cursor` names. Timestamps alone can tie
    (a backfill writes many in the same millisecond), so _id breaks the tie.
    """
    try:
        ts, oid = cursor.split("|")
        ts, oid = datetime.fromisoformat(ts), ObjectId(oid)
    except (ValueError, InvalidId) as e:
        raise BadCursor(cursor) from e
    return {"$or": [{"ts": {"$lt": ts}}, {"ts": ts, "_id": {"$lt": oid}}]}


async def list_entries(
    owner_id: str,
    *,
    property_id: str | None = None,
    tenant_id: str | None = None,
    lease_id: str | None = None,
    actor: str | None = None,
    category: str | None = None,
    before: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """Newest first. `before` (the `cursor` of the last entry on the
    previous page) pages back through older history. `actor` is one of
    ACTORS; `category` is what was changed - the part of the action before
    the dot ("lease" matches lease.created, lease.signed, ...).
    """
    query: dict = {"owner_id": db._oid(owner_id)}
    if property_id:
        query["property_ids"] = property_id
    if tenant_id:
        query["tenant_ids"] = tenant_id
    if lease_id:
        query["lease_id"] = lease_id
    if actor:
        query["actor"] = actor
    if category:
        query["action"] = {"$regex": f"^{re.escape(category)}\\."}
    if before:
        query.update(_after_cursor(before))
    cursor = db._db().audit_log.find(query).sort([("ts", DESCENDING), ("_id", DESCENDING)]).limit(limit)
    return [_clean(d) for d in await cursor.to_list(length=None)]
