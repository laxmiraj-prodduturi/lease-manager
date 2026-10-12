"""One-time password-reset links.

The emailed link carries a random token; only its SHA-256 is stored, so a
database read can't be turned into a working link. A token works once,
within TOKEN_TTL, and asking for a new link (or using one) voids the
owner's other outstanding links. Mongo's TTL index sweeps expired ones.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from bson import ObjectId
from pymongo import ASCENDING

from app.services import audit, db

TOKEN_TTL = timedelta(hours=1)


def _col():
    return db._db().password_resets


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


async def init_indexes() -> None:
    await _col().create_index("token_hash", unique=True)
    await _col().create_index([("owner_id", ASCENDING)])
    await _col().create_index("expires_at", expireAfterSeconds=0)


async def create(owner_id: str) -> str:
    """Returns a fresh token for `owner_id`, replacing any earlier one."""
    token = secrets.token_urlsafe(32)
    now = datetime.now(timezone.utc)
    await _col().delete_many({"owner_id": owner_id})
    await _col().insert_one(
        {"owner_id": owner_id, "token_hash": _hash(token), "created_at": now, "expires_at": now + TOKEN_TTL}
    )
    return token


async def redeem(token: str, password_hash: str) -> str | None:
    """Sets the owner's password if `token` is valid and unused, and returns
    their owner_id; None if it's unknown, used or expired.
    """
    # find_one_and_delete, so two simultaneous uses can't both succeed.
    doc = await _col().find_one_and_delete(
        {"token_hash": _hash(token), "expires_at": {"$gt": datetime.now(timezone.utc)}}
    )
    if doc is None:
        return None
    owner_id = doc["owner_id"]
    await db._db().owners.update_one(
        {"_id": ObjectId(owner_id)},
        {"$set": {"password_hash": password_hash, "password_changed_at": datetime.now(timezone.utc).isoformat()}},
    )
    await _col().delete_many({"owner_id": owner_id})
    await audit.record(owner_id, "auth.password_reset", "Password reset from an emailed link")
    return owner_id
