"""Sending email through AWS SES - for reminders the owner asks the chat
assistant to send (to themselves or to tenants), each one approved first,
and for the app's own emails (password reset links, early-access requests).

Uses the same AWS credentials as S3 (boto3's chain). Needs a verified
sender (SES_SENDER_EMAIL); while the SES account is in the sandbox, every
recipient must be verified in SES too, and SES refuses the rest - that
refusal is reported, never swallowed.
"""
import asyncio
from functools import lru_cache

import boto3

from app.config import settings
from app.services import audit


class EmailUnavailable(Exception):
    pass


def is_configured() -> bool:
    return bool(settings.ses_sender_email)


@lru_cache
def _client():
    return boto3.client("ses", region_name=settings.ses_region or settings.s3_region or None)


async def send(
    owner_id: str,
    to: list[dict],
    subject: str,
    body: str,
    *,
    reply_to: str | None = None,
    property_ids: list[str] | None = None,
    tenant_ids: list[str] | None = None,
) -> dict:
    """Sends one plain-text email to `to` ([{name, email}]) and records it
    in the audit log. Raises EmailUnavailable if email isn't set up or SES
    refuses it.
    """
    if not is_configured():
        raise EmailUnavailable(
            "Email isn't set up yet: SES_SENDER_EMAIL is empty. Reminders still show in the app and the chat."
        )
    addresses = [f'"{r["name"]}" <{r["email"]}>' if r.get("name") else r["email"] for r in to]
    request = {
        "Source": settings.ses_sender_email,
        "Destination": {"ToAddresses": addresses},
        "Message": {"Subject": {"Data": subject}, "Body": {"Text": {"Data": body}}},
    }
    if reply_to:
        request["ReplyToAddresses"] = [reply_to]
    response = await _deliver(request)
    await audit.record(
        owner_id,
        "email.sent",
        f"Email sent to {', '.join(r.get('name') or r['email'] for r in to)}: {subject}",
        property_ids=property_ids or [],
        tenant_ids=tenant_ids or [],
        details={"to": [r["email"] for r in to], "subject": subject, "body": body, "message_id": response.get("MessageId")},
    )
    return {"message_id": response.get("MessageId"), "to": [r["email"] for r in to]}


async def send_account_email(to: str, subject: str, body: str, *, reply_to: str | None = None) -> None:
    """Sends one of the app's own emails (a password reset link, an
    early-access request), from "PropZenIQ". Not audited: a reset body
    holds a secret link that must not sit in the log, and these belong to
    no owner's account.
    """
    if not is_configured():
        raise EmailUnavailable("Email isn't set up yet: SES_SENDER_EMAIL is empty.")
    request = {
        "Source": f'"PropZenIQ" <{settings.ses_sender_email}>',
        "Destination": {"ToAddresses": [to]},
        "Message": {"Subject": {"Data": subject}, "Body": {"Text": {"Data": body}}},
    }
    if reply_to:
        request["ReplyToAddresses"] = [reply_to]
    await _deliver(request)


async def _deliver(request: dict) -> dict:
    try:
        return await asyncio.to_thread(_client().send_email, **request)
    except Exception as e:  # noqa: BLE001 - SES's reason goes back to the owner verbatim
        raise EmailUnavailable(f"SES didn't send it: {e}") from e
