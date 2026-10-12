"""Reminders agent tools: what needs the owner's attention, their own dated
reminders, and reminder emails to the owner or to tenants.

Snoozing, dismissing and adding a reminder only change the owner's own
to-do list, so they run straight away (like ticking a box). Sending an
email reaches a real person, so it always shows an approval card first.
"""
from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.agents.registry import Approval, Effect, ToolCtx, tool
from app.services import db, email, reminders

AGENT = "reminders"


class ListArgs(BaseModel):
    property_id: Optional[str] = Field(default=None, description="Only this property's reminders, if given.")
    include_snoozed: bool = Field(default=True, description="Also list snoozed reminders.")


class ReminderRef(BaseModel):
    reminder_id: str = Field(description="A reminder_id (rem-...) from list_reminders.")


class SnoozeArgs(ReminderRef):
    days: int = Field(default=7, ge=1, le=180, description="How many days to snooze for.")


class CreateArgs(BaseModel):
    title: str = Field(min_length=3, max_length=140, description="What to be reminded of, as a short line.")
    due_date: date = Field(description="The day it should come up (YYYY-MM-DD).")
    note: str = Field(default="", max_length=1000, description="Optional detail.")
    property_id: Optional[str] = Field(default=None, description="The property it's about, if any.")


class SendArgs(BaseModel):
    recipients: Literal["owner", "tenants"] = Field(
        description="'owner' to email the owner themselves; 'tenants' to email the tenants in tenant_ids."
    )
    tenant_ids: list[str] = Field(default_factory=list, description="For 'tenants': each tenant_id to email.")
    subject: str = Field(min_length=3, max_length=150)
    message: str = Field(
        min_length=10,
        max_length=4000,
        description="The full plain-text email, written to the recipient, signed off with the owner's name. "
        "Only facts from the records - dates, addresses, amounts.",
    )
    reminder_id: Optional[str] = Field(default=None, description="The reminder this follows up, if any.")

    @model_validator(mode="after")
    def _who(self):
        if self.recipients == "tenants" and not self.tenant_ids:
            raise ValueError("tenant_ids is required when emailing tenants")
        return self


def _brief(r: dict) -> dict:
    keep = ("reminder_id", "rule", "title", "detail", "event_date", "days_left", "severity", "status", "snoozed_until", "property_ids", "lease_id", "tenant_ids")
    return {k: r.get(k) for k in keep if r.get(k) not in (None, [], "")}


@tool(agent=AGENT, args=ListArgs, shared_with=("leases", "signing", "documents"))
async def list_reminders(ctx: ToolCtx, args: ListArgs) -> dict:
    """What needs the owner's attention, most urgent first: leases ending,
    insurance expiring or missing, leases waiting on signatures, unfinished
    drafts, move-in money due, missing tenant emails, and the owner's own
    reminders. Always current - it re-checks the records first.
    """
    include = ("open", "snoozed") if args.include_snoozed else ("open",)
    found = await reminders.list_reminders(ctx.owner_id, include, args.property_id)
    return {"today": reminders.today().isoformat(), "reminders": [_brief(r) for r in found]}


@tool(agent=AGENT, args=SnoozeArgs, effect=Effect.WRITE)
async def snooze_reminder(ctx: ToolCtx, args: SnoozeArgs) -> dict:
    """Hides a reminder for some days; it comes back after."""
    try:
        return _brief(await reminders.snooze(ctx.owner_id, args.reminder_id, args.days))
    except LookupError as e:
        return {"error": str(e)}


@tool(agent=AGENT, args=ReminderRef, effect=Effect.WRITE)
async def dismiss_reminder(ctx: ToolCtx, args: ReminderRef) -> dict:
    """Dismisses a reminder for good. A lease or policy still gets its next
    warning (e.g. the 30-day one after dismissing the 60-day one).
    """
    try:
        return _brief(await reminders.dismiss(ctx.owner_id, args.reminder_id))
    except LookupError as e:
        return {"error": str(e)}


@tool(agent=AGENT, args=CreateArgs, effect=Effect.WRITE)
async def create_reminder(ctx: ToolCtx, args: CreateArgs) -> dict:
    """Adds the owner's own reminder for a date ("remind me Nov 1 to check
    the HOA bill"). It appears with their other reminders from that day on.
    """
    try:
        created = await reminders.create_custom(ctx.owner_id, args.title, args.due_date, args.note, args.property_id)
    except LookupError as e:
        return {"error": str(e)}
    await ctx.artifact("reminder_created", reminder_id=created["reminder_id"], title=created["title"], due_date=created["event_date"])
    return _brief(created)


async def _recipients(ctx: ToolCtx, args: SendArgs) -> tuple[list[dict], list[str]]:
    """([{name, email}], [names with no email on file])."""
    if args.recipients == "owner":
        template = await db.get_standard_template(ctx.owner_id) or {}
        owner = await db.get_owner_by_id(ctx.owner_id) or {}
        address = str(template.get("landlord_signing_email") or "").strip() or owner.get("email", "")
        return ([{"name": owner.get("name", ""), "email": address}] if address else []), ([] if address else ["you"])
    tenants = await db.get_tenants_by_ids(ctx.owner_id, args.tenant_ids)
    found = {t["tenant_id"]: t for t in tenants}
    to = [{"name": t["name"], "email": t["email"]} for t in tenants if t.get("email")]
    missing = [found[i]["name"] if i in found else f"unknown tenant {i}" for i in args.tenant_ids if not found.get(i, {}).get("email")]
    return to, missing


async def _send_card(ctx: ToolCtx, args: SendArgs) -> tuple[str, dict]:
    to, missing = await _recipients(ctx, args)
    card = {"To": ", ".join(f"{r['name']} <{r['email']}>" for r in to) or "—"}
    if missing:
        card["No email on file"] = ", ".join(missing)
    card["Subject"] = args.subject
    card["Message"] = args.message
    card["Effect"] = "Emails a real person. This can't be undone from here." if args.recipients == "tenants" else "Emails you."
    if not email.is_configured():
        card["Warning"] = "Email isn't set up (SES_SENDER_EMAIL) - this will fail until it is."
    return ("Email tenants" if args.recipients == "tenants" else "Email me a reminder"), card


@tool(agent=AGENT, args=SendArgs, effect=Effect.EXTERNAL, approval=Approval.REQUIRED, summarize=_send_card)
async def send_reminder_email(ctx: ToolCtx, args: SendArgs) -> dict:
    """Emails a reminder - to the owner, or to tenants (e.g. that their
    lease ends soon). Always needs the owner's approval: the card shows the
    exact recipients and message.
    """
    to, missing = await _recipients(ctx, args)
    if missing:
        return {"error": f"No email address on file for {', '.join(missing)}. Add it first."}
    property_ids: list[str] = []
    if args.reminder_id:
        reminder = await reminders.get(ctx.owner_id, args.reminder_id)
        property_ids = (reminder or {}).get("property_ids", [])
    try:
        sent = await email.send(
            ctx.owner_id,
            to,
            args.subject,
            args.message,
            property_ids=property_ids,
            tenant_ids=args.tenant_ids if args.recipients == "tenants" else [],
        )
    except email.EmailUnavailable as e:
        return {"error": str(e)}
    await ctx.artifact("email_sent", to=", ".join(r["name"] or r["email"] for r in to), subject=args.subject)
    return sent
