from typing import Any, cast
from urllib.parse import parse_qs, urlparse

from pymongo import AsyncMongoClient
from pymongo.asynchronous.database import AsyncDatabase

from app.config import settings

TINYMONGO_SCHEME = "tinymongo"

_client: Any = None


def _make_client(uri: str) -> Any:
    """Build the async client for ``uri``.

    ``tinymongo:///path/to/folder?backend=sqlite`` stores data locally through
    TinyMongo (install the ``tinymongo`` extra); any other URI goes to MongoDB.
    """
    parsed = urlparse(uri)
    if parsed.scheme != TINYMONGO_SCHEME:
        return AsyncMongoClient(uri)
    from tinymongo.asyncio import AsyncMongoClient as TinyAsyncMongoClient

    backend = parse_qs(parsed.query).get("backend", ["sqlite"])[0]
    return TinyAsyncMongoClient(tinymongo_folder=parsed.path or "tinymongo", backend=backend)


def get_database() -> AsyncDatabase:
    if _client is None:
        raise RuntimeError("Database not connected. Ensure the app lifespan has started.")
    # TinyMongo's database mirrors AsyncDatabase's API without subclassing it.
    return cast(AsyncDatabase, _client[settings.mongo_db])


async def connect_db() -> None:
    global _client
    if _client is not None:
        return
    _client = _make_client(settings.mongo_uri)
    db = get_database()
    await db.bills.create_index("due_date")
    await db.bills.create_index("status")
    await db.payments.create_index("bill_id")
    await db.payments.create_index("paid_date")
    await db.payments.create_index("account_id")
    await db.bills.create_index("account_id")
    await db.categories.create_index("key", unique=True)


async def close_db() -> None:
    global _client
    if _client is not None:
        await _client.close()
        _client = None
