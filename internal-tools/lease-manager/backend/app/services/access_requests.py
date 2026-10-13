"""Early-access requests from the public home page.

A request is saved before any email goes out, so a mail failure never
loses one. Then two emails: the owner gets the details (Reply-To set to
the requester, so answering is one click), and the requester gets a
short confirmation. Neither email failing fails the request.

While the SES account is in the sandbox, SES only delivers to verified
addresses, so the requester's confirmation is refused until production
access is granted; that refusal is logged, not raised.
"""
import logging
from datetime import datetime, timezone

from pymongo import DESCENDING

from app.config import settings
from app.services import db, email

log = logging.getLogger(__name__)

HOME_COUNTS = ("1", "2-4", "5-10", "11+")


def _col():
    return db._db().access_requests


async def init_indexes() -> None:
    await _col().create_index([("created_at", DESCENDING)])
    await _col().create_index("email")


async def submit(request: dict, client_ip: str) -> dict:
    """Saves `request` ({name, email, phone, homes, location, note}) and
    sends both emails. Returns {"notified": bool, "confirmed": bool}.
    """
    doc = {**request, "client_ip": client_ip, "created_at": datetime.now(timezone.utc), "status": "new"}
    await _col().insert_one(doc)
    return {"notified": await _notify_owner(request), "confirmed": await _confirm(request)}


async def _notify_owner(r: dict) -> bool:
    to = settings.access_request_notify_email.strip()
    if not to:
        log.warning("Access request from %s saved, but ACCESS_REQUEST_NOTIFY_EMAIL is empty", r["email"])
        return False
    lines = [
        f"{r['name']} asked for early access to PropZenIQ.",
        "",
        f"Email:    {r['email']}",
        f"Phone:    {r['phone'] or '-'}",
        f"Homes:    {r['homes']}",
        f"Where:    {r['location'] or '-'}",
        "",
        "Note:",
        r["note"] or "-",
        "",
        "Reply to this email to answer them directly. To let them in, add their",
        "email to SIGNUP_ALLOWLIST in deploy/.env on the server and restart the app.",
    ]
    return await _send(to, f"Early access request: {r['name']} ({r['homes']} homes)", "\n".join(lines), reply_to=r["email"])


async def _confirm(r: dict) -> bool:
    first = r["name"].split()[0]
    body = (
        f"Hi {first},\n\n"
        "Thanks for asking about PropZenIQ. We've got your request, and we'll be in touch "
        "by email once there's a spot for you. We're adding landlords a few at a time.\n\n"
        "What you sent us:\n"
        f"  Homes: {r['homes']}\n"
        f"  Where: {r['location'] or '-'}\n\n"
        "If anything changes, just reply to this email.\n\n"
        "PropZenIQ\n"
        "https://propzeniq.com\n"
    )
    reply_to = settings.access_request_notify_email.strip() or None
    return await _send(r["email"], "We got your PropZenIQ request", body, reply_to=reply_to)


async def _send(to: str, subject: str, body: str, *, reply_to: str | None) -> bool:
    try:
        await email.send_account_email(to, subject, body, reply_to=reply_to)
        return True
    except email.EmailUnavailable as e:
        log.warning("Access request email to %s not sent: %s", to, e)
        return False
