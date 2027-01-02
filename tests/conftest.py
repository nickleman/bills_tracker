import os
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from dotenv import dotenv_values

# Resolve MONGO_URI from env or .env file, then rewrite authSource and DB to
# point at the test database — must happen before any app modules are imported
# so pydantic-settings picks up the values at Settings instantiation time.
_env = dotenv_values()
_uri = os.environ.get("MONGO_URI") or _env.get("MONGO_URI", "")
if _uri and not _uri.startswith("tinymongo:"):
    _parsed = urlparse(_uri)
    _params = parse_qs(_parsed.query, keep_blank_values=True)
    _params["authSource"] = ["bills_tracker_test"]
    _new_query = urlencode({k: v[0] for k, v in _params.items()})
    os.environ["MONGO_URI"] = urlunparse(_parsed._replace(query=_new_query))

os.environ["MONGO_DB"] = "bills_tracker_test"

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.database import close_db, connect_db, get_database
from app.main import app
from app.services.category_service import ensure_categories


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
    await db.accounts.delete_many({})
    await db.categories.delete_many({})
    await db.meta.delete_many({})
    await ensure_categories(db)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        yield ac

    # Clean up after each test and close the connection
    await db.bills.delete_many({})
    await db.payments.delete_many({})
    await db.accounts.delete_many({})
    await db.categories.delete_many({})
    await db.meta.delete_many({})
    await close_db()
