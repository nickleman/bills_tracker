import os

# Override the database name before any app modules are imported so pydantic-settings
# picks up the env var at Settings instantiation time.
os.environ.setdefault("MONGO_DB", "bills_tracker_test")

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport

from app.main import app
from app.database import connect_db, close_db, get_database


@pytest_asyncio.fixture
async def client():
    """
    Provides an async HTTP test client.

    PyMongo's AsyncMongoClient is connected manually here because httpx's
    ASGITransport does not guarantee that ASGI lifespan startup/shutdown
    events are fired.  Making connect_db() idempotent means there is no
    double-connect if the lifespan does run.
    """
    await connect_db()
    db = get_database()

    # Clean slate before each test
    await db.bills.delete_many({})
    await db.payments.delete_many({})

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac

    # Clean up after each test and close the connection
    await db.bills.delete_many({})
    await db.payments.delete_many({})
    await close_db()
