"""Reminders: due on the right days, once per milestone, cleared when the
condition is, and reachable from the chat - including sending one.
"""
from datetime import date, timedelta

import pytest

from app.agents import runtime, store
from app.agents.registry import ToolCtx
from app.config import settings
from app.services import audit, db, email, reminders
from tests.test_agent_core import call, launched, run  # noqa: F401 - fixtures

TODAY = date(2026, 10, 4)


def rules(due):
    return sorted((d.rule, d.milestone) for d in due)


def a_lease(end_in_days, status="signed", start_days_ago=300, **extra):
    return {
        "lease_id": "lease-1",
        "property_id": "p1",
        "tenant_ids": ["t1"],
        "status": status,
        "lease_start": (TODAY - timedelta(days=start_days_ago)).isoformat(),
        "lease_end": (TODAY + timedelta(days=end_in_days)).isoformat(),
        "rent": 2000,
        **extra,
    }


PROPS = [{"property_id": "p1", "street": "2580 N McArthur Ave"}]
TENANTS = [{"tenant_id": "t1", "name": "Jane Doe", "email": "jane@example.com", "property_id": "p1", "status": "active"}]
POLICY = [{"insurance_id": "ins-1", "property_id": "p1", "provider": "State Farm", "policy_number": "9", "expiration_date": "2027-06-01"}]


@pytest.mark.parametrize("days, expected", [(95, []), (90, [("lease_ending", "90")]), (58, [("lease_ending", "60")]), (20, [("lease_ending", "30")]), (-3, [("lease_ending", "expired")])])
def test_lease_ending_milestones(days, expected):
    due = reminders.due_reminders(PROPS, TENANTS, [a_lease(days)], POLICY, TODAY)
    assert rules(due) == expected


def test_a_renewal_under_way_silences_the_old_lease():
    renewal = a_lease(400, status="out_for_signature", start_days_ago=-30, lease_id="lease-2")
    due = reminders.due_reminders(PROPS, TENANTS, [a_lease(30), renewal], POLICY, TODAY)
    assert "lease_ending" not in [d.rule for d in due]


@pytest.mark.parametrize(
    "policies, expected",
    [
        ([{**POLICY[0], "expiration_date": (TODAY + timedelta(days=45)).isoformat()}], [("insurance_expiring", "60")]),
        ([{**POLICY[0], "expiration_date": (TODAY + timedelta(days=5)).isoformat()}], [("insurance_expiring", "7")]),
        ([{**POLICY[0], "expiration_date": (TODAY - timedelta(days=1)).isoformat()}], [("insurance_expiring", "expired")]),
        # The renewal is on file: only the latest policy counts.
        (
            [
                {**POLICY[0], "expiration_date": (TODAY + timedelta(days=5)).isoformat()},
                {**POLICY[0], "insurance_id": "ins-2", "expiration_date": (TODAY + timedelta(days=370)).isoformat()},
            ],
            [],
        ),
        ([], [("insurance_missing", "none")]),
        ([{**POLICY[0], "expiration_date": ""}], [("insurance_missing", "no_date")]),
    ],
)
def test_insurance_rules(policies, expected):
    assert rules(reminders.due_reminders(PROPS, TENANTS, [], policies, TODAY)) == expected


def test_lease_paperwork_rules():
    stale_send = a_lease(300, status="out_for_signature", signature_sent_at=(TODAY - timedelta(days=8)).isoformat())
    stale_draft = a_lease(300, status="draft", lease_id="lease-2", generated_date=(TODAY - timedelta(days=15)).isoformat())
    moving_in = a_lease(
        365, status="final", lease_id="lease-3", start_days_ago=-5, security_deposit=2000, extra_answers={"rent_payment_received": "500"}
    )
    no_email_tenants = [{**TENANTS[0], "email": ""}]
    due = reminders.due_reminders(PROPS, no_email_tenants, [stale_send, stale_draft, moving_in], POLICY, TODAY)
    assert rules(due) == [
        ("draft_stale", "stale"),
        ("move_in_balance", "due"),
        ("signature_pending", "stale"),
        ("tenant_email_missing", "missing"),  # only the lease starting within 30 days
    ]
    assert next(d for d in due if d.rule == "move_in_balance").title.startswith("$3,500 move-in balance")


# --- stored reminders --------------------------------------------------------


async def signed_lease(owner, property_id, end: date):
    jane = await db.add_tenant(
        owner,
        {"name": "Jane Doe", "email": "jane@example.com", "property_id": property_id, "rent": 2000, "lease_start": "2025-11-01", "lease_end": end.isoformat()},
    )
    lease = await db.create_lease(owner, property_id, [jane["tenant_id"]], "t", 2000, "2025-11-01", end.isoformat())
    await db.update_lease_status(owner, lease["lease_id"], "signed")
    # Without paragraph 30C, so only the lease's own reminders come due
    # (renter's insurance has its own tests).
    await db.update_lease_answers(owner, lease["lease_id"], {"liability_insurance_required": False})
    await db.add_insurance_record(owner, property_id, "State Farm", "9", 1, "2026-01-01", "2027-06-01", "")
    return jane, lease


async def open_rules(owner, on):
    await reminders.refresh(owner, on)
    docs = await db._db().reminders.find({"owner_id": db._oid(owner), "status": "open"}).to_list(None)
    return {(d["rule"], d["milestone"]): d for d in docs}


async def test_each_milestone_is_its_own_reminder(owner, property_id):
    _, lease = await signed_lease(owner, property_id, TODAY + timedelta(days=58))
    found = await open_rules(owner, TODAY)
    assert list(found) == [("lease_ending", "60")]
    await reminders.refresh(owner, TODAY)  # running twice adds nothing
    assert await db._db().reminders.count_documents({"owner_id": db._oid(owner)}) == 1

    await reminders.dismiss(owner, found[("lease_ending", "60")]["reminder_id"])
    assert await open_rules(owner, TODAY + timedelta(days=10)) == {}  # dismissed stays dismissed
    later = await open_rules(owner, TODAY + timedelta(days=30))
    assert list(later) == [("lease_ending", "30")]  # but the next warning still comes


async def test_a_reminder_clears_itself_when_dealt_with(owner, property_id):
    jane, lease = await signed_lease(owner, property_id, TODAY + timedelta(days=20))
    assert ("lease_ending", "30") in await open_rules(owner, TODAY)

    renewal = await db.create_lease(owner, property_id, [jane["tenant_id"]], "t", 2100, (TODAY + timedelta(days=21)).isoformat(), "2027-10-31")
    await db.update_lease_status(owner, renewal["lease_id"], "out_for_signature")
    assert ("lease_ending", "30") not in await open_rules(owner, TODAY)
    resolved = await db._db().reminders.find_one({"owner_id": db._oid(owner), "rule": "lease_ending"})
    assert resolved["status"] == "resolved"


async def test_snoozed_reminders_come_back(owner, property_id, monkeypatch):
    await signed_lease(owner, property_id, TODAY + timedelta(days=58))
    monkeypatch.setattr(reminders, "today", lambda: TODAY)
    [r] = await reminders.list_reminders(owner)
    await reminders.snooze(owner, r["reminder_id"], 7)
    assert [x["status"] for x in await reminders.list_reminders(owner)] == ["snoozed"]
    monkeypatch.setattr(reminders, "today", lambda: TODAY + timedelta(days=7))
    assert [x["status"] for x in await reminders.list_reminders(owner)] == ["open"]


async def test_owner_reminders_wait_for_their_date(owner, monkeypatch):
    monkeypatch.setattr(reminders, "today", lambda: TODAY)
    created = await reminders.create_custom(owner, "Check the HOA bill", TODAY + timedelta(days=28))
    assert created["status"] == "snoozed"
    assert [r["title"] for r in await reminders.list_reminders(owner, ("open",))] == []
    monkeypatch.setattr(reminders, "today", lambda: TODAY + timedelta(days=28))
    [due] = await reminders.list_reminders(owner, ("open",))
    assert due["title"] == "Check the HOA bill" and due["rule"] == "custom"


# --- from the chat -------------------------------------------------------------


async def test_reminder_bookkeeping_runs_without_a_card(owner, run):
    result = await call(owner, "create_reminder", {"title": "Check the HOA bill", "due_date": "2026-11-01"})
    assert result is None  # not intercepted: it runs straight away
    from app.agents.tools.reminders import CreateArgs, create_reminder

    made = await create_reminder(ToolCtx(owner_id=owner, run=run), CreateArgs(title="Check the HOA bill", due_date=date(2026, 11, 1)))
    assert made["rule"] == "custom" and made["event_date"] == "2026-11-01"


@pytest.fixture
def ses(monkeypatch):
    sent = []

    class FakeSES:
        def send_email(self, **request):
            sent.append(request)
            return {"MessageId": f"msg-{len(sent)}"}

    monkeypatch.setattr(settings, "ses_sender_email", "landlord@example.com")
    monkeypatch.setattr(email, "_client", lambda: FakeSES())
    return sent


async def test_emailing_a_tenant_needs_approval_and_is_audited(owner, property_id, run, launched, ses):
    jane, _ = await signed_lease(owner, property_id, TODAY + timedelta(days=58))
    args = {
        "recipients": "tenants",
        "tenant_ids": [jane["tenant_id"]],
        "subject": "Your lease ends soon",
        "message": "Hi Jane, your lease at 1 Main St ends on Dec 1. Let me know your plans. - Laxmi",
    }
    proposed = await call(owner, "send_reminder_email", args)
    assert proposed["status"] == "awaiting_approval" and ses == []
    card = (await store.get_pending_action(owner, proposed["action_id"]))["summary"]
    assert card["To"] == "Jane Doe <jane@example.com>" and card["Message"].startswith("Hi Jane")

    outcome = await runtime.resolve_action(owner, proposed["action_id"], approved=True)
    assert outcome["status"] == "executed"
    assert ses[0]["Destination"]["ToAddresses"] == ['"Jane Doe" <jane@example.com>'] and ses[0]["Source"] == "landlord@example.com"
    [entry] = await audit.list_entries(owner, category="email")
    assert entry["tenant_ids"] == [jane["tenant_id"]] and entry["details"]["subject"] == "Your lease ends soon"


async def test_no_email_on_file_or_no_email_setup_is_reported(owner, property_id, run, launched, monkeypatch):
    no_email = await db.add_tenant(owner, {"name": "Raj", "property_id": property_id, "rent": 1, "lease_start": "2026-01-01", "lease_end": "2027-01-01"})
    proposed = await call(
        owner,
        "send_reminder_email",
        {"recipients": "tenants", "tenant_ids": [no_email["tenant_id"]], "subject": "Hello", "message": "A reminder message."},
    )
    assert (await store.get_pending_action(owner, proposed["action_id"]))["summary"]["No email on file"] == "Raj"
    outcome = await runtime.resolve_action(owner, proposed["action_id"], approved=True)
    assert outcome["status"] == "failed" and "No email address on file for Raj" in outcome["result"]["error"]

    monkeypatch.setattr(settings, "ses_sender_email", "")
    to_me = await call(owner, "send_reminder_email", {"recipients": "owner", "subject": "Hello", "message": "A reminder message."})
    outcome = await runtime.resolve_action(owner, to_me["action_id"], approved=True)
    assert outcome["status"] == "failed" and "Email isn't set up" in outcome["result"]["error"]


async def test_undated_reminders_are_to_dos(owner, property_id, monkeypatch):
    await db.add_tenant(owner, {"name": "Jane", "property_id": property_id, "rent": 1, "lease_start": "2026-01-01", "lease_end": "2027-01-01"})
    monkeypatch.setattr(reminders, "today", lambda: TODAY)
    [missing] = await reminders.list_reminders(owner)
    assert missing["rule"] == "insurance_missing" and missing["severity"] == "todo" and missing["days_left"] is None
