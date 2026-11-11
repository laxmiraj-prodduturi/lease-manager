"""Reminders: what needs the owner's attention, and when.

Most reminders come from data the app already has - a lease's end date, an
insurance policy's expiration date, a lease left out for signature - so the
owner never enters them. A daily-or-on-demand refresh (refresh()) works out
which are due today, records each one once per milestone (a lease's 90-,
60- and 30-day warnings are three reminders, so dismissing the first
doesn't silence the others), and resolves any whose condition has cleared:
a renewal signed, a new policy filed, the move-in balance paid.

The owner (directly or through the chat assistant) can also add their own
dated reminders ("custom"), snooze any reminder, or dismiss it.

Rules are pure functions of (records, today), so they're tested with fixed
dates; today is the owner's calendar day (settings.reminder_timezone).
"""
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from pymongo import ASCENDING

from app.config import settings
from app.services import db, insurance

LEASE_ENDING_DAYS = (90, 60, 30)
INSURANCE_EXPIRING_DAYS = (60, 30, 7)
RENTERS_EXPIRING_DAYS = (30, 7)
SIGNATURE_STALE_DAYS = 7
DRAFT_STALE_DAYS = 14
MOVE_IN_DAYS = 7
CONTACT_DAYS = 30

RULES = {
    "lease_ending": "Lease ending",
    "insurance_expiring": "Insurance expiring",
    "insurance_missing": "No insurance on file",
    "renters_insurance_missing": "No renter's insurance",
    "renters_insurance_expiring": "Renter's insurance expiring",
    "signature_pending": "Waiting on signatures",
    "draft_stale": "Draft lease not finished",
    "move_in_balance": "Move-in money due",
    "tenant_email_missing": "Tenant email missing",
    "custom": "Reminder",
}

# How urgent each reminder is, for ordering: overdue first; then undated
# to-dos (something missing, like a policy or an email); then by days left.
SEVERITY = ("overdue", "todo", "soon", "upcoming")


def today() -> date:
    return datetime.now(ZoneInfo(settings.reminder_timezone)).date()


def _date(value) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10])
    except (TypeError, ValueError):
        return None


@dataclass
class Due:
    """One reminder a rule says is due today."""

    rule: str
    subject_id: str  # the lease / insurance record / property / custom id it's about
    milestone: str  # which warning this is ("60", "expired", ...) - one reminder per milestone
    title: str
    detail: str
    event_date: str | None = None
    property_ids: list[str] = field(default_factory=list)
    lease_id: str | None = None
    tenant_ids: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.rule}:{self.subject_id}:{self.milestone}"


def _milestone(days_left: int, steps: tuple[int, ...]) -> str | None:
    """The warning a date `days_left` away is in: the smallest step that
    still covers it (58 days -> "60"), "expired" once it has passed, or
    None while it's further off than the first warning.
    """
    if days_left < 0:
        return "expired"
    covering = [s for s in steps if days_left <= s]
    return str(min(covering)) if covering else None


def _in_days(days_left: int) -> str:
    if days_left < 0:
        return f"{-days_left} day{'s' if days_left != -1 else ''} ago"
    if days_left == 0:
        return "today"
    return f"in {days_left} day{'s' if days_left != 1 else ''}"


def due_reminders(
    properties: list[dict],
    tenants: list[dict],
    leases: list[dict],
    policies: list[dict],
    on: date,
    requirements: dict[str, tuple[bool, float]] | None = None,
) -> list[Due]:
    """Every rule's reminders that are due on `on`, from the owner's records."""
    address = {p["property_id"]: p.get("street") or p.get("address", "") for p in properties}
    tenant_by_id = {t["tenant_id"]: t for t in tenants}
    due: list[Due] = []

    def names(lease: dict) -> str:
        return " & ".join(tenant_by_id[t]["name"] for t in lease.get("tenant_ids", []) if t in tenant_by_id) or "the tenants"

    # --- leases -----------------------------------------------------------
    for lease in leases:
        pid = lease.get("property_id")
        where = address.get(pid, "a deleted property")
        base = {"property_ids": [pid], "lease_id": lease["lease_id"], "tenant_ids": lease.get("tenant_ids", [])}
        status = lease.get("status")
        start, end = _date(lease.get("lease_start")), _date(lease.get("lease_end"))

        # A lease signed outside the app and recorded after it had already
        # ended is history, not news.
        recorded_after_end = bool(
            end
            and lease.get("template_used") == "uploaded_signed_lease"
            and (_date(lease.get("generated_date")) or date.min) > end
        )
        if status == "signed" and end and not recorded_after_end:
            # Superseded once a later lease for the same property is under way.
            renewed = any(
                other["lease_id"] != lease["lease_id"]
                and other.get("property_id") == pid
                and other.get("status") in ("final", "out_for_signature", "signed")
                and (_date(other.get("lease_start")) or date.min) > (start or date.min)
                for other in leases
            )
            days_left = (end - on).days
            milestone = _milestone(days_left, LEASE_ENDING_DAYS)
            if milestone and not renewed:
                ended = days_left < 0
                due.append(
                    Due(
                        "lease_ending",
                        lease["lease_id"],
                        milestone,
                        f"{'Lease ended' if ended else 'Lease ends'} at {where} {_in_days(days_left)}",
                        f"{names(lease)}'s lease {'ended' if ended else 'ends'} {end.isoformat()}. Decide whether to "
                        "renew, and give any required notice in time.",
                        end.isoformat(),
                        **base,
                    )
                )

        if status == "out_for_signature":
            sent = _date(lease.get("signature_sent_at"))
            if sent and (on - sent).days >= SIGNATURE_STALE_DAYS:
                due.append(
                    Due(
                        "signature_pending",
                        lease["lease_id"],
                        "stale",
                        f"Lease at {where} still out for signature",
                        f"Sent {sent.isoformat()} ({(on - sent).days} days ago) to {names(lease)}; not everyone has signed.",
                        sent.isoformat(),
                        **base,
                    )
                )

        if status == "draft":
            made = _date(lease.get("generated_date"))
            if made and (on - made).days >= DRAFT_STALE_DAYS:
                due.append(
                    Due(
                        "draft_stale",
                        lease["lease_id"],
                        "stale",
                        f"Draft lease at {where} not finished",
                        f"Drafted {made.isoformat()} for {names(lease)} and not reviewed since.",
                        made.isoformat(),
                        **base,
                    )
                )

        if status != "signed" and start and 0 <= (start - on).days <= MOVE_IN_DAYS:
            answers = lease.get("extra_answers") or {}
            owed = float(lease.get("rent") or 0) + float(lease.get("security_deposit") or 0)
            paid = sum(_money(answers.get(k)) for k in ("rent_payment_received", "deposit_payment_received"))
            if owed - paid > 0.005:
                due.append(
                    Due(
                        "move_in_balance",
                        lease["lease_id"],
                        "due",
                        f"${owed - paid:,.0f} move-in balance due at {where}",
                        f"{names(lease)} move in {_in_days((start - on).days)} ({start.isoformat()}); "
                        f"${paid:,.0f} of ${owed:,.0f} received.",
                        start.isoformat(),
                        **base,
                    )
                )

        if status in ("draft", "final") and start and 0 <= (start - on).days <= CONTACT_DAYS:
            missing = [tenant_by_id[t]["name"] for t in lease.get("tenant_ids", []) if t in tenant_by_id and not tenant_by_id[t].get("email")]
            if missing:
                due.append(
                    Due(
                        "tenant_email_missing",
                        lease["lease_id"],
                        "missing",
                        f"Tenant email missing for the lease at {where}",
                        f"No email on file for {', '.join(missing)}; the lease can't be sent for e-signature without it.",
                        start.isoformat(),
                        **base,
                    )
                )

    # --- insurance --------------------------------------------------------
    # The owner's own policy on each property. Records from before policy
    # types were read are the owner's; a replaced policy is superseded.
    in_force = [p for p in policies if p.get("status", "active") != "replaced"]
    owners_policies = [p for p in in_force if p.get("policy_type", "landlord") == "landlord"]
    occupied = {t["property_id"] for t in tenants if t.get("status") == "active"}
    latest: dict[str, dict] = {}
    for policy in owners_policies:
        pid = policy.get("property_id")
        current = latest.get(pid)
        if current is None or (_date(policy.get("expiration_date")) or date.min) > (_date(current.get("expiration_date")) or date.min):
            latest[pid] = policy
    for pid in address:
        policy = latest.get(pid)
        if policy is None:
            if pid in occupied:
                due.append(
                    Due(
                        "insurance_missing",
                        pid,
                        "none",
                        f"No insurance on file for {address[pid]}",
                        "Add the landlord policy (attach it in the chat) so its renewal can be tracked.",
                        property_ids=[pid],
                    )
                )
            continue
        expires = _date(policy.get("expiration_date"))
        if expires is None:
            due.append(
                Due(
                    "insurance_missing",
                    policy["insurance_id"],
                    "no_date",
                    f"Insurance for {address[pid]} has no expiration date",
                    f"{policy.get('provider') or 'The policy'} {policy.get('policy_number', '')} - add its expiration date "
                    "so its renewal can be tracked.".strip(),
                    property_ids=[pid],
                )
            )
            continue
        days_left = (expires - on).days
        milestone = _milestone(days_left, INSURANCE_EXPIRING_DAYS)
        if milestone:
            expired = days_left < 0
            due.append(
                Due(
                    "insurance_expiring",
                    policy["insurance_id"],
                    milestone,
                    f"Insurance for {address[pid]} {'expired' if expired else 'expires'} {_in_days(days_left)}",
                    f"{policy.get('provider') or 'Policy'} {policy.get('policy_number', '')} "
                    f"{'expired' if expired else 'expires'} {expires.isoformat()}. File the renewal when it arrives.",
                    expires.isoformat(),
                    property_ids=[pid],
                )
            )

    # --- renter's insurance (lease paragraph 30C) ----------------------------
    # Only for a lease that requires it (requirements: lease_id -> (required,
    # minimum)), once it's signed and running or about to start.
    renters = [p for p in in_force if p.get("policy_type") == "renters"]
    for lease in leases:
        required, minimum = (requirements or {}).get(lease["lease_id"], (False, 0))
        start, end = _date(lease.get("lease_start")), _date(lease.get("lease_end"))
        if not required or lease.get("status") != "signed" or (end and end < on) or (start and (start - on).days > MOVE_IN_DAYS):
            continue
        pid = lease.get("property_id")
        where = address.get(pid, "a deleted property")
        tenant_ids = lease.get("tenant_ids", [])
        base = {"property_ids": [pid], "lease_id": lease["lease_id"], "tenant_ids": tenant_ids}
        theirs = [p for p in renters if p.get("lease_id") == lease["lease_id"] or p.get("tenant_id") in tenant_ids]
        if not theirs:
            amount = f" of at least ${minimum:,.0f}" if minimum else ""
            due.append(
                Due(
                    "renters_insurance_missing",
                    lease["lease_id"],
                    "none",
                    f"No renter's insurance on file for {names(lease)} at {where}",
                    f"The lease requires tenant liability insurance{amount} naming you. Ask for a copy and attach it "
                    "in the chat, or upload it on the property's Insurance tab.",
                    **base,
                )
            )
            continue
        policy = max(theirs, key=lambda p: _date(p.get("expiration_date")) or date.min)
        expires = _date(policy.get("expiration_date"))
        if expires is None:
            continue
        days_left = (expires - on).days
        milestone = _milestone(days_left, RENTERS_EXPIRING_DAYS)
        if milestone:
            expired = days_left < 0
            due.append(
                Due(
                    "renters_insurance_expiring",
                    policy["insurance_id"],
                    milestone,
                    f"{names(lease)}'s renter's insurance {'expired' if expired else 'expires'} {_in_days(days_left)}",
                    f"{policy.get('provider') or 'The policy'} {policy.get('policy_number', '')} "
                    f"{'expired' if expired else 'expires'} {expires.isoformat()}. Ask for the renewal.",
                    expires.isoformat(),
                    **base,
                )
            )
    return due


def _money(value) -> float:
    try:
        return float(str(value if value is not None else "").replace(",", "").replace("$", "").strip() or 0)
    except ValueError:
        return 0.0


# ---------------------------------------------------------------------------
# Storage and refresh
# ---------------------------------------------------------------------------


def _col():
    return db._db().reminders


async def init_indexes() -> None:
    await _col().create_index([("owner_id", ASCENDING), ("key", ASCENDING)], unique=True)
    await _col().create_index([("owner_id", ASCENDING), ("reminder_id", ASCENDING)], unique=True)
    await _col().create_index([("owner_id", ASCENDING), ("status", ASCENDING)])


def _clean(doc: dict) -> dict:
    doc = db._strip(doc)
    for k, v in list(doc.items()):
        if isinstance(v, datetime):
            doc[k] = v.replace(tzinfo=v.tzinfo or timezone.utc).isoformat()
    return doc


def _severity(doc: dict, on: date) -> str:
    event = _date(doc.get("event_date"))
    if event is None:
        return "todo"
    days = (event - on).days
    if days < 0 or doc.get("milestone") in ("expired", "stale"):
        return "overdue"
    return "soon" if days <= 14 else "upcoming"


async def refresh(owner_id: str, on: date | None = None) -> dict:
    """Brings the owner's reminders up to date for `on` (default today):
    records newly due ones, resolves rule reminders whose condition has
    cleared, and wakes snoozed ones whose snooze has ended. Cheap enough to
    run on every read.
    """
    on = on or today()
    oid = db._oid(owner_id)
    store = db._db()
    properties = await store.properties.find({"owner_id": oid}).to_list(length=None)
    tenants = await store.tenants.find({"owner_id": oid}).to_list(length=None)
    leases = await store.leases.find({"owner_id": oid}).to_list(length=None)
    policies = await store.insurance_records.find({"owner_id": oid}).to_list(length=None)
    template = await db.get_standard_template(owner_id)
    requirements = {l["lease_id"]: insurance.renters_requirement(template, l) for l in leases}
    due = {d.key: d for d in due_reminders(properties, tenants, leases, policies, on, requirements)}

    now = datetime.now(timezone.utc)
    created = 0
    for d in due.values():
        result = await _col().update_one(
            {"owner_id": oid, "key": d.key},
            {
                "$setOnInsert": {
                    "reminder_id": f"rem-{uuid.uuid4().hex[:10]}",
                    "status": "open",
                    "created_at": now,
                },
                # Title and detail follow the data ("in 58 days" -> "in 57 days").
                "$set": {
                    "rule": d.rule,
                    "subject_id": d.subject_id,
                    "milestone": d.milestone,
                    "title": d.title,
                    "detail": d.detail,
                    "event_date": d.event_date,
                    "property_ids": d.property_ids,
                    "lease_id": d.lease_id,
                    "tenant_ids": d.tenant_ids,
                    "last_seen": on.isoformat(),
                },
            },
            upsert=True,
        )
        created += int(result.upserted_id is not None)

    # A rule reminder that's no longer due has been dealt with.
    resolved = await _col().update_many(
        {"owner_id": oid, "rule": {"$ne": "custom"}, "status": {"$in": ["open", "snoozed"]}, "key": {"$nin": list(due)}},
        {"$set": {"status": "resolved", "resolved_at": now}},
    )
    await _col().update_many(
        {"owner_id": oid, "status": "snoozed", "snoozed_until": {"$lte": on.isoformat()}},
        {"$set": {"status": "open"}, "$unset": {"snoozed_until": ""}},
    )
    return {"created": created, "resolved": resolved.modified_count}


async def list_reminders(owner_id: str, include: tuple[str, ...] = ("open", "snoozed"), property_id: str | None = None) -> list[dict]:
    """The owner's reminders, refreshed first, most urgent first."""
    on = today()
    await refresh(owner_id, on)
    query: dict = {"owner_id": db._oid(owner_id), "status": {"$in": list(include)}}
    if property_id:
        query["property_ids"] = property_id
    docs = [_clean(d) for d in await _col().find(query).to_list(length=None)]
    for doc in docs:
        doc["severity"] = _severity(doc, on)
        event = _date(doc.get("event_date"))
        doc["days_left"] = (event - on).days if event else None
    order = {s: i for i, s in enumerate(SEVERITY)}
    docs.sort(key=lambda d: (d["status"] != "open", order[d["severity"]], d["days_left"] if d["days_left"] is not None else 0))
    return docs


async def get(owner_id: str, reminder_id: str) -> dict | None:
    doc = await _col().find_one({"owner_id": db._oid(owner_id), "reminder_id": reminder_id})
    return _clean(doc) if doc else None


async def snooze(owner_id: str, reminder_id: str, days: int) -> dict:
    until = today() + timedelta(days=days)
    doc = await _col().find_one_and_update(
        {"owner_id": db._oid(owner_id), "reminder_id": reminder_id, "status": {"$in": ["open", "snoozed"]}},
        {"$set": {"status": "snoozed", "snoozed_until": until.isoformat()}},
        return_document=True,
    )
    if doc is None:
        raise LookupError(f"No open reminder {reminder_id}")
    return _clean(doc)


async def dismiss(owner_id: str, reminder_id: str) -> dict:
    doc = await _col().find_one_and_update(
        {"owner_id": db._oid(owner_id), "reminder_id": reminder_id, "status": {"$in": ["open", "snoozed"]}},
        {"$set": {"status": "dismissed", "dismissed_at": datetime.now(timezone.utc)}},
        return_document=True,
    )
    if doc is None:
        raise LookupError(f"No open reminder {reminder_id}")
    return _clean(doc)


async def create_custom(
    owner_id: str, title: str, due_date: date, note: str = "", property_id: str | None = None, lease_id: str | None = None
) -> dict:
    """A reminder the owner asked for ("remind me Nov 1 to check the HOA
    bill"). It shows from `due_date` on (snoozed until then) and stays until
    dismissed.
    """
    if property_id and await db.get_property(owner_id, property_id) is None:
        raise LookupError(f"No property found with id {property_id}")
    reminder_id = f"rem-{uuid.uuid4().hex[:10]}"
    on = today()
    row = {
        "reminder_id": reminder_id,
        "key": f"custom:{reminder_id}:once",
        "rule": "custom",
        "subject_id": reminder_id,
        "milestone": "once",
        "title": title.strip(),
        "detail": note.strip(),
        "event_date": due_date.isoformat(),
        "property_ids": [property_id] if property_id else [],
        "lease_id": lease_id,
        "tenant_ids": [],
        "status": "open" if due_date <= on else "snoozed",
        "created_at": datetime.now(timezone.utc),
    }
    if due_date > on:
        row["snoozed_until"] = due_date.isoformat()
    await _col().insert_one({**row, "owner_id": db._oid(owner_id)})
    return _clean(row)
