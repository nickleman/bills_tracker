import pytest
from pymongo import AsyncMongoClient
from tinymongo.asyncio import AsyncMongoClient as TinyAsyncMongoClient

from app.database import _make_client


async def test_mongodb_uri_uses_pymongo():
    client = _make_client("mongodb://localhost:27017")
    try:
        assert isinstance(client, AsyncMongoClient)
    finally:
        await client.close()


@pytest.mark.parametrize("backend", ["sqlite", "memory"])
async def test_tinymongo_uri_uses_tinymongo(tmp_path, backend):
    client = _make_client(f"tinymongo://{tmp_path}?backend={backend}")
    try:
        assert isinstance(client, TinyAsyncMongoClient)
        coll = client["t"]["c"]
        await coll.insert_one({"x": 1})
        assert await coll.count_documents({}) == 1
    finally:
        await client.close()


async def test_tinymongo_backend_defaults_to_sqlite(tmp_path):
    client = _make_client(f"tinymongo://{tmp_path}")
    try:
        await client["t"]["c"].insert_one({"x": 1})
        assert any(tmp_path.iterdir())  # persisted to the folder, not memory
    finally:
        await client.close()
