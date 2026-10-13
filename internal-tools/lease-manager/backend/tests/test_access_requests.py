"""Early-access requests from the home page: saved, the owner notified,
the requester sent a confirmation, and bots and floods kept out.
"""
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.config import settings
from app.main import app
from app.services import access_requests, email


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    async def send_account_email(to, subject, body, *, reply_to=None):
        sent.append({"to": to, "subject": subject, "body": body, "reply_to": reply_to})

    monkeypatch.setattr(email, "send_account_email", send_account_email)
    monkeypatch.setattr(settings, "access_request_notify_email", "owner@example.com")
    return sent


def form(**overrides):
    return {
        "name": "Priya Shah",
        "email": f"{uuid.uuid4().hex[:8]}@example.com",
        "phone": "559-555-0100",
        "homes": "2-4",
        "location": "Fresno and Clovis",
        "note": "Two single-family homes, one duplex.",
        **overrides,
    }


async def test_a_request_is_saved_and_both_people_are_emailed(client, outbox):
    body = form()
    res = await client.post("/api/access-requests", json=body)
    assert res.status_code == 200 and res.json() == {"status": "received"}

    saved = await access_requests._col().find_one({"email": body["email"]})
    assert saved["name"] == "Priya Shah" and saved["homes"] == "2-4" and saved["status"] == "new"
    assert "website" not in saved

    to_owner, to_them = outbox
    assert to_owner["to"] == "owner@example.com"
    assert to_owner["reply_to"] == body["email"]  # one click to answer them
    assert "Priya Shah" in to_owner["subject"] and "Fresno and Clovis" in to_owner["body"]
    assert to_them["to"] == body["email"] and to_them["reply_to"] == "owner@example.com"
    assert to_them["body"].startswith("Hi Priya,")


async def test_a_mail_failure_still_keeps_the_request(client, monkeypatch):
    async def refuse(*args, **kwargs):
        raise email.EmailUnavailable("SES didn't send it: address not verified")

    monkeypatch.setattr(email, "send_account_email", refuse)
    monkeypatch.setattr(settings, "access_request_notify_email", "owner@example.com")
    body = form()
    res = await client.post("/api/access-requests", json=body)
    assert res.status_code == 200
    assert await access_requests._col().find_one({"email": body["email"]})


async def test_a_bot_filling_the_hidden_field_is_quietly_dropped(client, outbox):
    body = form(website="http://spam.example")
    res = await client.post("/api/access-requests", json=body)
    assert res.status_code == 200
    assert outbox == []
    assert await access_requests._col().find_one({"email": body["email"]}) is None


@pytest.mark.parametrize(
    "bad",
    [{"email": "not-an-email"}, {"name": ""}, {"homes": "100"}, {"note": "x" * 1001}],
)
async def test_the_form_is_checked(client, outbox, bad):
    res = await client.post("/api/access-requests", json=form(**bad))
    assert res.status_code == 422
    assert outbox == []


async def test_requests_are_rate_limited(client, outbox):
    for _ in range(5):
        assert (await client.post("/api/access-requests", json=form())).status_code == 200
    assert (await client.post("/api/access-requests", json=form())).status_code == 429
