"""Tests run against a throwaway database on the local MongoDB, dropped at
the end. The database name is set before anything imports app.config.
"""
import os
import uuid

os.environ["MONGO_DB_NAME"] = f"lease_manager_test_{uuid.uuid4().hex[:8]}"

import pytest  # noqa: E402

from app.agents import store  # noqa: E402
from app.services import access_requests, audit, db, password_reset, reminders  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
async def database():
    await db.init_indexes()
    await audit.init_indexes()
    await reminders.init_indexes()
    await password_reset.init_indexes()
    await access_requests.init_indexes()
    await store.init_indexes()
    yield
    await db._db().client.drop_database(os.environ["MONGO_DB_NAME"])


@pytest.fixture
async def owner():
    created = await db.create_owner(f"{uuid.uuid4().hex[:8]}@example.com", "x", "Test Owner")
    return created["owner_id"]


@pytest.fixture
async def property_id(owner):
    prop = await db.add_property(
        owner, {"street": "1 Main St", "city": "Fresno", "state": "CA", "postal_code": "93701"}
    )
    return prop["property_id"]


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    """Rate limits are in-process; each test starts with clean windows."""
    from app.services import rate_limit

    for limit in rate_limit.ALL:
        limit.reset()
    yield
