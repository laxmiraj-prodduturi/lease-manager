"""Forgot password: an emailed one-time link sets a new password and logs
the owner in; the request never reveals whether an account exists.
"""
import re
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app
from app.services import auth, db, email, password_reset


@pytest.fixture
async def client():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    async def send_account_email(to, subject, body):
        sent.append({"to": to, "subject": subject, "body": body})

    monkeypatch.setattr(email, "send_account_email", send_account_email)
    return sent


@pytest.fixture
async def account():
    address = f"{uuid.uuid4().hex[:8]}@example.com"
    owner = await db.create_owner(address, auth.hash_password("old-password-1"), "Reset Owner")
    return owner


def _token(message: dict) -> str:
    return re.search(r"\?reset=(\S+)", message["body"]).group(1)


async def test_a_reset_link_sets_a_new_password_and_logs_in(client, outbox, account):
    asked = await client.post("/api/auth/forgot-password", json={"email": account["email"].upper()})
    assert asked.status_code == 200 and asked.json() == {"status": "sent"}
    assert len(outbox) == 1 and outbox[0]["to"] == account["email"]

    reset = await client.post(
        "/api/auth/reset-password", json={"token": _token(outbox[0]), "password": "new-password-1"}
    )
    assert reset.status_code == 200 and reset.json()["email"] == account["email"]
    assert "session" in reset.cookies

    old = await client.post("/api/auth/login", json={"email": account["email"], "password": "old-password-1"})
    new = await client.post("/api/auth/login", json={"email": account["email"], "password": "new-password-1"})
    assert old.status_code == 401 and new.status_code == 200


async def test_an_unknown_email_gets_the_same_answer_and_no_email(client, outbox):
    asked = await client.post("/api/auth/forgot-password", json={"email": "nobody@example.com"})
    assert asked.status_code == 200 and asked.json() == {"status": "sent"}
    assert outbox == []


async def test_a_link_works_once(client, outbox, account):
    await client.post("/api/auth/forgot-password", json={"email": account["email"]})
    token = _token(outbox[0])
    first = await client.post("/api/auth/reset-password", json={"token": token, "password": "new-password-1"})
    again = await client.post("/api/auth/reset-password", json={"token": token, "password": "new-password-2"})
    assert first.status_code == 200
    assert again.status_code == 400 and "expired" in again.json()["detail"]


async def test_a_newer_link_voids_the_older_one(client, outbox, account):
    await client.post("/api/auth/forgot-password", json={"email": account["email"]})
    await client.post("/api/auth/forgot-password", json={"email": account["email"]})
    older, newer = _token(outbox[0]), _token(outbox[1])
    stale = await client.post("/api/auth/reset-password", json={"token": older, "password": "new-password-1"})
    fresh = await client.post("/api/auth/reset-password", json={"token": newer, "password": "new-password-1"})
    assert stale.status_code == 400 and fresh.status_code == 200


async def test_an_expired_link_is_refused(client, account):
    token = await password_reset.create(account["owner_id"])
    await password_reset._col().update_many(
        {"owner_id": account["owner_id"]}, {"$set": {"expires_at": password_reset.datetime(2000, 1, 1)}}
    )
    expired = await client.post("/api/auth/reset-password", json={"token": token, "password": "new-password-1"})
    assert expired.status_code == 400


async def test_the_new_password_must_be_long_enough(client, account):
    token = await password_reset.create(account["owner_id"])
    weak = await client.post("/api/auth/reset-password", json={"token": token, "password": "short"})
    assert weak.status_code == 422


async def test_reset_requests_are_rate_limited(client, outbox, account):
    for _ in range(5):
        assert (await client.post("/api/auth/forgot-password", json={"email": account["email"]})).status_code == 200
    blocked = await client.post("/api/auth/forgot-password", json={"email": account["email"]})
    assert blocked.status_code == 429


async def test_the_link_stays_out_of_the_activity_log(client, outbox, account):
    await client.post("/api/auth/forgot-password", json={"email": account["email"]})
    token = _token(outbox[0])
    await client.post("/api/auth/reset-password", json={"token": token, "password": "new-password-1"})
    entries = await db._db().audit_log.find({"owner_id": db._oid(account["owner_id"])}).to_list(None)
    assert [e["action"] for e in entries] == ["auth.password_reset"]
    assert not any(token in str(e) for e in entries)
